"""
Chat Router - POST /agent/chat (SSE streaming) + /agent/audit.

Streams the REAL graph execution: real tools, the centralized policy engine,
tenant filtering, and the HITL approval interrupt. A thread_id is always
established so an approval pause can be resumed (POST /resume).

Events emitted:
  - thread_id        {threadId}
  - messages/partial [{content, type}]
  - custom           {type: "ui", name, props}
  - custom           {type: "approval_required", thread_id, payload}
  - end              {}
  - error            {message}
"""
import json
import uuid
from typing import List, Optional

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from loguru import logger

from src.graph import app_graph as graph
from src.support import audit as audit_log

router = APIRouter(prefix="/agent", tags=["chat"])


class ChatMessage(BaseModel):
    role: str
    content: str


class StreamRequest(BaseModel):
    messages: List[ChatMessage]
    user_id: str
    user_role: Optional[str] = None
    organization_id: Optional[str] = None
    thread_id: Optional[str] = None
    configurable: Optional[dict] = None


def _verify(request: Request):
    auth = request.headers.get("authorization")
    if not auth:
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        from auth.jwt import verify_token
        return verify_token(auth)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


def _extract_ui(msg) -> Optional[dict]:
    content = getattr(msg, "content", "")
    if not content or not isinstance(content, str):
        return None
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(parsed, dict):
        return parsed.get("__ui__")
    return None


@router.post("/chat")
async def chat(request: Request, body: StreamRequest):
    identity = _verify(request)

    # Identity ONLY from the verified token.
    effective_role = identity.role or "SUPPORT_AGENT"
    effective_org = identity.organizationId
    thread_id = body.thread_id or str(uuid.uuid4())

    # Record run ownership for /resume authorization (best effort).
    try:
        from db.client import record_agent_run
        await record_agent_run(thread_id, identity.userId, effective_org)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not record agent run {thread_id}: {e}")

    from langchain_core.messages import HumanMessage, AIMessage

    langchain_messages = []
    for msg in body.messages:
        if msg.role == "user":
            langchain_messages.append(HumanMessage(content=msg.content))
        elif msg.role == "assistant":
            langchain_messages.append(AIMessage(content=msg.content))

    initial_state = {
        "messages": langchain_messages,
        "user_id": identity.userId,
        "user_role": effective_role,
        "organization_id": effective_org,
        "thread_id": thread_id,
        "step_count": 0,
    }

    from langchain_core.runnables import RunnableConfig
    config = RunnableConfig(configurable={"thread_id": thread_id})

    async def event_generator():
        emitted_interrupt = False
        try:
            yield {"event": "thread_id", "data": json.dumps({"threadId": thread_id})}

            async for chunk in graph.astream(
                initial_state, config=config, stream_mode=["updates"]
            ):
                # stream_mode list → (mode, data)
                if isinstance(chunk, tuple) and len(chunk) == 2:
                    mode, data = chunk
                else:
                    mode, data = "updates", chunk
                if mode != "updates" or not isinstance(data, dict):
                    continue

                for node_name, node_output in data.items():
                    if node_name == "__interrupt__":
                        interrupts = node_output or ()
                        for it in interrupts:
                            payload = getattr(it, "value", it)
                            emitted_interrupt = True
                            yield {
                                "event": "custom",
                                "data": json.dumps({
                                    "type": "approval_required",
                                    "thread_id": thread_id,
                                    "payload": payload,
                                }),
                            }
                        continue

                    if not isinstance(node_output, dict):
                        continue

                    for msg in node_output.get("messages", []) or []:
                        text = getattr(msg, "content", "")
                        if not text or not isinstance(text, str):
                            continue

                        # UI payloads from tool results.
                        ui = _extract_ui(msg)
                        if ui:
                            yield {
                                "event": "custom",
                                "data": json.dumps({"type": "ui", **ui}),
                            }
                            # Backward-compatible ui_actions (legacy pages/tests)
                            yield {
                                "event": "ui_actions",
                                "data": json.dumps({"actions": [ui]}),
                            }

                        # Assistant prose (skip tool-call-only messages).
                        if getattr(msg, "type", "") == "ai" and not getattr(msg, "tool_calls", None):
                            # If content is a JSON blob carrying __ui__, use clean text.
                            display = text
                            try:
                                parsed = json.loads(text)
                                if isinstance(parsed, dict):
                                    display = parsed.get("content", "")
                            except (json.JSONDecodeError, TypeError):
                                pass
                            if display:
                                yield {
                                    "event": "messages/partial",
                                    "data": json.dumps([{"content": display, "type": "ai"}]),
                                }
                                # Backward-compatible delta (legacy pages/tests)
                                yield {
                                    "event": "delta",
                                    "data": json.dumps({"content": display}),
                                }

            # Fallback: detect a pending interrupt from the checkpoint state.
            if not emitted_interrupt:
                try:
                    state = await graph.aget_state(config)
                    tasks = getattr(state, "tasks", ()) or ()
                    for task in tasks:
                        for it in getattr(task, "interrupts", ()) or ():
                            emitted_interrupt = True
                            yield {
                                "event": "custom",
                                "data": json.dumps({
                                    "type": "approval_required",
                                    "thread_id": thread_id,
                                    "payload": getattr(it, "value", None),
                                }),
                            }
                except Exception:  # noqa: BLE001
                    pass

            yield {"event": "end", "data": json.dumps({})}
        except Exception as e:  # noqa: BLE001
            logger.error(f"Chat error: {e}")
            yield {"event": "error", "data": json.dumps({"message": str(e)})}

    return EventSourceResponse(event_generator())


@router.post("/stream")
async def stream(request: Request, body: StreamRequest):
    """Alias of /chat (legacy)."""
    return await chat(request, body)


@router.get("/audit")
async def get_audit(request: Request, thread_id: str):
    """Return the audit trail for a run. Caller must own the run's tenant."""
    identity = _verify(request)

    try:
        from db.client import get_agent_run_owner
        owner = await get_agent_run_owner(thread_id)
    except Exception as e:  # noqa: BLE001
        # If we cannot verify ownership, fail closed.
        raise HTTPException(status_code=503, detail=f"Unable to verify run ownership: {e}")

    if owner is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if owner["organization_id"] and identity.organizationId and owner["organization_id"] != identity.organizationId:
        raise HTTPException(status_code=403, detail="Not authorized for this run")

    return JSONResponse({
        "thread_id": thread_id,
        "events": audit_log.get_events(thread_id),
        "executed_count": audit_log.count(thread_id, "EXECUTED"),
    })
