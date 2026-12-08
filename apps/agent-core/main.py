from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from routers.chat import router as chat_router
from src.dependencies import lifespan, get_pool
from src.graph import app_graph as graph
from src.sse import graph_to_sse
from dotenv import load_dotenv
from loguru import logger
import os
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage

load_dotenv()

app = FastAPI(lifespan=lifespan)

logger.add("/tmp/agent.log", rotation="10 MB", level="INFO")


# CORS Configuration
origins = os.environ.get(
    "ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:5173,http://localhost:8080",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)


class ChatMessage(BaseModel):
    role: str
    content: str


class StreamRequest(BaseModel):
    messages: list[ChatMessage]
    user_id: str
    role: str | None = None
    organization_id: str | None = None
    thread_id: str | None = None


@app.post("/stream")
async def stream_chat(request: Request, body: StreamRequest):
    lc_messages = []
    for m in body.messages:
        if m.role == "human":
            lc_messages.append(HumanMessage(content=m.content))
        else:
            lc_messages.append(AIMessage(content=m.content))

    # Identity is ALWAYS derived from the verified agent token. No bypass.
    auth_header = request.headers.get("authorization", "")
    if not auth_header:
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        from auth.jwt import verify_token
        payload = verify_token(auth_header)
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {e}")

    user_id = payload.userId
    user_role = payload.role or "SUPPORT_AGENT"
    org_id = payload.organizationId

    config = {
        "configurable": {
            "user_id": user_id,
            "thread_id": body.thread_id or __import__("uuid").uuid4().hex,
            "role": user_role,
            "organization_id": org_id,
        }
    }
    logger.info(f"Stream: user={user_id}, role={user_role}, org={org_id}")

    # Record run ownership for checkpoint/resume authorization (best-effort).
    if config["configurable"]["thread_id"]:
        try:
            from db.client import record_agent_run
            await record_agent_run(config["configurable"]["thread_id"], user_id, org_id)
        except Exception as e:
            logger.warning(f"Could not record agent run: {e}")

    stream = graph.astream(
        {
            "messages": lc_messages,
            "user_id": user_id,
            "user_role": user_role,
            "organization_id": org_id,
            "thread_id": config["configurable"]["thread_id"],
            "step_count": 0,
        },
        config=config,
        stream_mode=["messages", "updates"],
        version="v2",
    )

    from fastapi.responses import StreamingResponse
    return StreamingResponse(
        graph_to_sse(stream),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/health")
async def health():
    is_mock = os.environ.get("LLM_PROVIDER", "cohere").lower().strip() == "mock"
    if is_mock:
        return {"status": "ok", "service": "agent-core", "version": "1.0.0", "postgres": False, "mock": True}
    pool = await get_pool()
    async with pool.acquire() as conn:
        pg_ok = bool(await conn.fetchval("SELECT 1"))
    return {"status": "ok", "service": "agent-core", "version": "1.0.0", "postgres": pg_ok}


class ResumeRequest(BaseModel):
    thread_id: str
    decision: str  # "APPROVED" or "REJECTED"
    comments: str = ""


@app.post("/resume")
async def resume_approval(request: Request, body: ResumeRequest):
    """Resume a paused graph after a human approval decision."""
    from langchain_core.runnables import RunnableConfig
    from langgraph.types import Command

    # Verify the caller's identity before resuming a paused run.
    auth_header = request.headers.get("authorization", "")
    if not auth_header:
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        from auth.jwt import verify_token
        payload = verify_token(auth_header)
        caller_user_id = payload.userId
        caller_org_id = payload.organizationId
        caller_role = (payload.role or "").upper()
        caller_org_role = (payload.orgRole or "").upper()
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")

    # Ownership check: fail closed. If we cannot verify the owner, deny.
    try:
        from db.client import get_agent_run_owner
        owner = await get_agent_run_owner(body.thread_id)
    except Exception as e:
        logger.error(f"Ownership lookup failed for thread {body.thread_id}: {e}")
        raise HTTPException(
            status_code=503, detail="Unable to verify run ownership"
        )

    if owner is None:
        # Unknown thread — never allow resuming an unowned run.
        raise HTTPException(status_code=404, detail="Run not found")
    # Tenant boundary is absolute: a caller from another org can never resume.
    if owner["organization_id"] and owner["organization_id"] != caller_org_id:
        raise HTTPException(status_code=403, detail="Not authorized to resume this run")
    # Within the tenant, resume is allowed for the run owner OR for a
    # TEAM_LEAD/ADMIN approver (the HITL approver is routinely a different
    # person from the agent who proposed the action). The approver-authority
    # check below still gates APPROVED decisions; a non-owner SUPPORT_AGENT
    # is rejected here.
    _caller_support_role = (
        caller_role
        if caller_role in ("TEAM_LEAD", "ADMIN", "SUPPORT_AGENT", "SUPPORT_OPS")
        else caller_org_role
    )
    if owner["user_id"] != caller_user_id and _caller_support_role not in ("TEAM_LEAD", "ADMIN"):
        raise HTTPException(status_code=403, detail="Not authorized to resume this run")

    # Approver authority (fix 3): only an authenticated TEAM_LEAD/ADMIN with
    # active membership in this org may approve side-effecting fixes.
    decision_upper = (body.decision or "").upper()
    approver_role = None
    if decision_upper == "APPROVED":
        approver_role = caller_role if caller_role in ("TEAM_LEAD", "ADMIN", "SUPPORT_AGENT", "SUPPORT_OPS") else caller_org_role
        if approver_role not in ("TEAM_LEAD", "ADMIN"):
            raise HTTPException(status_code=403, detail="Approval requires TEAM_LEAD or ADMIN authority")
        # Recheck membership immediately.
        try:
            from src.security.membership import is_membership_active
            if not await is_membership_active(caller_user_id, caller_org_id or ""):
                raise HTTPException(status_code=403, detail="Approver membership not active")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=503, detail="Unable to verify approver membership")

    config = RunnableConfig(configurable={"thread_id": body.thread_id})

    # Only an actually-paused run may be resumed. This prevents a second
    # /resume from re-dispatching an action that already executed.
    try:
        pre_state = await graph.aget_state(config)
        pending = any(
            getattr(t, "interrupts", None) for t in (getattr(pre_state, "tasks", ()) or ())
        )
    except Exception as e:  # noqa: BLE001
        logger.error(f"Unable to read run state for {body.thread_id}: {e}")
        raise HTTPException(status_code=503, detail="Unable to verify run state")
    if not pending:
        raise HTTPException(
            status_code=409, detail="Run is not awaiting approval"
        )

    try:
        result = await graph.ainvoke(
            Command(resume={
                "decision": body.decision,
                "comments": body.comments,
                "approver_id": caller_user_id,
                "approver_role": approver_role if decision_upper == "APPROVED" else None,
                "organization_id": caller_org_id,
            }),
            config=config
        )

        from src.support import audit as audit_log

        summary = ""
        if isinstance(result, dict):
            for m in reversed(result.get("messages", []) or []):
                if getattr(m, "type", "") == "ai" and getattr(m, "content", ""):
                    summary = m.content
                    break

        return {
            "success": True,
            "thread_id": body.thread_id,
            "decision": body.decision,
            "summary": summary,
            "audit": audit_log.get_events(body.thread_id),
            "executed_count": audit_log.count(body.thread_id, "EXECUTED"),
        }
    except Exception as e:
        logger.error(f"Error resuming graph: {e}")
        return {
            "success": False,
            "error": str(e)
        }
