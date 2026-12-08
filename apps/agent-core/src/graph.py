import json
from typing import Annotated, TypedDict, Optional, Any
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, ToolMessage, AIMessage
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt, Command
from langgraph.runtime import Runtime
from langchain_core.runnables import RunnableConfig
from loguru import logger
from langfuse import observe, get_client
from .tools import ALL_TOOLS, get_tools_for_role
from .support.tools import proactive_scan
from .support import audit as audit_log


def strip_ui_from_messages(messages: list[BaseMessage]) -> list[BaseMessage]:
    """
    Pattern 7: Avoid Context Failure - Strip __ui__ from tool results.
    
    The UI payload is for the frontend only — it should never re-enter 
    the LLM's context to avoid context confusion and token bloat.
    
    Also strips embedding vectors which add noise to context.
    """
    stripped = []
    for msg in messages:
        if isinstance(msg, ToolMessage) and msg.content:
            try:
                parsed = json.loads(msg.content)
                parsed.pop("__ui__", None)
                if "embedding" in parsed:
                    parsed.pop("embedding", None)
                if "products" in parsed and isinstance(parsed["products"], list):
                    for item in parsed["products"]:
                        if isinstance(item, dict):
                            item.pop("embedding", None)
                msg.content = json.dumps(parsed)
            except json.JSONDecodeError:
                pass
        stripped.append(msg)
    return stripped


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    user_id: str
    user_role: Optional[str]
    organization_id: Optional[str]
    thread_id: Optional[str]
    step_count: int
    last_tool_result: Optional[dict]
    requires_approval: Optional[bool]
    approval_context: Optional[dict]
    # Proactive fix fields
    pending_fix_actions: Optional[list[dict]]      # List of fix actions awaiting approval
    pending_fix_case_id: Optional[str]              # Case ID for pending fix actions
    approval_bindings: Optional[list[dict]]          # Bound approvals created at approval time


def get_llm(role: Optional[str] = None):
    """Get LLM from singleton - initialized once at startup via dependencies.py"""
    from src.dependencies import get_llm as get_llm_singleton
    llm = get_llm_singleton()
    logger.debug(f"LLM from singleton: {llm.model_name}")
    
    if role:
        tools = get_tools_for_role(role)
        logger.debug(f"Role '{role}' filtered to {len(tools)} tools")
        return llm.bind_tools(tools)
    
    return llm.bind_tools(ALL_TOOLS)


SUPPORT_SYSTEM_PROMPT = """
You are SupportPilot, a Salesforce customer support agent.

## CORE RULES (follow these exactly)

### TOOL CALLING — THE ONLY WAY TO ACCESS DATA
You MUST call tools via function calling to answer all support queries.
Never fabricate data — always use the available tools.
Every tool call returns structured data; the system handles rendering.

### OUTPUT FORMAT — STRICT
Your response MUST be ONLY natural language text. RULES:
- NEVER output JSON, tool results, or raw data in your text
- NEVER include __ui__ payloads, metadata, or internal fields
- NEVER repeat or echo back the user's question
- NEVER include conversation summaries or system messages
- When tool results come back, synthesize them into clean prose
- If a tool returns an error, tell the user in natural language

### CASEWORK FLOW
1. DISCOVER — search_salesforce_cases → get_customer_context → search_knowledge_base
2. ANALYZE — review with search_similar_tickets → get_case_details
3. RESPOND — draft_case_reply / create_case / update_case / send_case_reply
4. ESCALATE — escalate_case only if outside scope (TEAM_LEAD only)

### HUMAN-IN-THE-LOOP (HITL)
Some actions require manager approval before execution:
- Escalating a case (escalate_case)
- Sending an external reply (send_case_reply)
- Executing approved fixes (approve_fix — ADMIN/TEAM_LEAD only)
When these tools return requiresApproval: true, the system will pause
and present an approval card to the team lead. The agent should inform
the user that the action is pending approval.

### PROACTIVE SCAN — AUTO-DETECT ISSUES
On conversation start, the system automatically runs proactive_scan
to detect stale/SLA-risk cases for the user's department. The scan
results will appear as a dashboard card showing:
- Open cases approaching SLA breach
- Escalated cases needing attention
- Cases with no recent activity
The agent should reference the scan results when advising the user.

### APPROVE FIX — EXECUTE APPROVED ACTIONS
When a team lead approves a fix via the UI, the system routes through
the execute_fix node which dispatches each fix action to the appropriate
tool function:
- update_case: updates case fields
- send_case_reply: sends reply to customer
- escalate_case: escalates to next tier
The agent should inform the user when actions are being executed.

### ROLE CAPABILITIES
- SUPPORT_AGENT: all tools except escalate + approve_fix
- TEAM_LEAD: all tools including escalate + approve_fix
- SUPPORT_OPS: read-only (search, detail, context, kb, similar) + proactive_scan
- ADMIN: all tools including escalate + approve_fix
- EMPLOYEE: read-only + proactive_scan

### RESPONSE STYLE
- Professional, concise, and clear
- Reference case numbers and status naturally
- Present data conversationally — the UI handles rich cards automatically
""".strip()

SYSTEM_PROMPT_DYNAMIC = """
Current session context (append at end, NOT cached):
- User: {user_email}
- Department ID: {dept_id}
- Current date: {date}
"""


def build_system_prompt(user_email: str, dept_id: str) -> str:
    from datetime import datetime
    return (
        SUPPORT_SYSTEM_PROMPT
        + "\n\n"
        + SYSTEM_PROMPT_DYNAMIC.format(
            user_email=user_email,
            dept_id=dept_id,
            date=datetime.now().strftime("%Y-%m-%d"),
        )
    )


llm = None
_llm_base = None


def get_llm_base():
    """Get base LLM (without tools) for summarization."""
    global _llm_base
    if _llm_base is None:
        from src.dependencies import get_llm as get_llm_singleton
        _llm_base = get_llm_singleton()
        logger.debug(f"Base LLM from singleton: {_llm_base.model_name}")
    return _llm_base


@observe(as_type="generation")
async def summarize_conversation(state: AgentState) -> dict:
    """Summarize conversation when 5+ messages exist (after tools execute)."""
    messages = state.get("messages", [])
    
    if len(messages) < 6:
        return {}
    
    last_4 = messages[-4:]
    msg_texts = []
    for msg in last_4:
        role = getattr(msg, "role", "unknown")
        content = getattr(msg, "content", "")
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            content += f" [tools: {[tc.get('name') for tc in msg.tool_calls]}]"
        msg_texts.append(f"{role}: {content}")
    
    summary_prompt = f"""Summarize the following conversation in exactly 3 sentences:
---
{chr(10).join(msg_texts)}
---
Summary (3 sentences only):"""
    
    llm = get_llm_base()
    try:
        summary_response = await llm.ainvoke([
            HumanMessage(content=summary_prompt)
        ])
    except Exception as e:
        get_client().update_current_generation(
            level="ERROR",
            status_message=str(e),
            metadata={"function": "summarize_conversation", "error": True},
        )
        raise
    
    summary_text = summary_response.content if hasattr(summary_response, "content") else str(summary_response)
    
    get_client().update_current_generation(
        input={"message_count": len(messages)},
        output={"summary_length": len(summary_text)},
        metadata={
            "function": "summarize_conversation",
            "userId": state.get("user_id", "unknown"),
            "role": state.get("user_role", "unknown"),
            "step_count": state.get("step_count", 0),
        },
    )
    
    logger.info(f"Summarized {len(messages)} messages into: {summary_text[:100]}...")
    
    return {"messages": [SystemMessage(content=f"Earlier conversation summary: {summary_text}")]}


@observe(as_type="generation")
async def call_agent(state: AgentState):
    global llm
    user_role = state.get("user_role")
    if llm is None:
        llm = get_llm(role=user_role)
    elif user_role:
        llm = get_llm(role=user_role)

    user_email = state.get("user_id", "unknown")
    from src.dependencies import get_redis
    try:
        redis = get_redis()
        dept_id = await redis.get(f"user:{user_email}:dept") or "unknown"
    except Exception:
        dept_id = "unknown"

    system_msg = SystemMessage(content=build_system_prompt(user_email, dept_id))
    clean_messages = strip_ui_from_messages(state["messages"])
    
    messages = [
        system_msg,
        *clean_messages,
    ]

    logger.debug(f"call_agent: user_role={user_role}, model={llm.model_name}, tools on llm={getattr(llm, 'tools', 'N/A')}")

    from langchain_core.runnables import RunnableConfig
    config = RunnableConfig(
        configurable={
            "metadata": {
                "department_id": dept_id,
                "role": state.get("user_role", "SUPPORT_AGENT"),
                "app": "supportpilot",
            }
        }
    )
    try:
        response = await llm.ainvoke(messages, config=config)
    except Exception as e:
        get_client().update_current_generation(
            level="ERROR",
            status_message=str(e),
            metadata={
                "function": "call_agent",
                "userId": user_email,
                "role": user_role or "SUPPORT_AGENT",
                "error": True,
            },
        )
        raise

    get_client().update_current_generation(
        input={"message_count": len(messages)},
        output={"has_tool_calls": bool(getattr(response, "tool_calls", None))},
        metadata={
            "function": "call_agent",
            "userId": user_email,
            "role": user_role or "SUPPORT_AGENT",
            "step_count": state.get("step_count", 0) + 1,
            "department_id": dept_id,
        },
    )

    return {
        "messages": [response],
        "step_count": state.get("step_count", 0) + 1,
    }


def should_continue(state: AgentState) -> str:
    last = state["messages"][-1]
    if (
        not getattr(last, "tool_calls", None)
        or state.get("step_count", 0) >= 5
    ):
        return END
    return "tools"


def check_approval_needed(state: AgentState) -> str:
    """Route after tools: if approval required → approval_gate, else summarize."""
    if state.get("requires_approval"):
        return "approval_gate"
    return "summarize"


def approval_gate_node(state: AgentState) -> dict:
    """HITL node — pauses execution and presents approval card to team lead.

    Uses langgraph interrupt() to freeze the graph. The approval decision
    is delivered back via Command(resume="APPROVED" | "REJECTED").
    """
    approval_ctx = state.get("approval_context") or {}
    case_id = approval_ctx.get("case_id", "unknown")
    reason = approval_ctx.get("reason", "")
    action_type = approval_ctx.get("action_type", "escalation")

    logger.info(f"HITL interrupt: {action_type} for case {case_id}")

    decision = interrupt({
        "type": "approval_required",
        "action_type": action_type,
        "case_id": case_id,
        "reason": reason,
        "message": f"Approval required for {action_type} on case {case_id}. Reason: {reason}",
    })

    logger.info(f"HITL decision received: {decision}")

    # Normalize decision (string or dict) and capture the verified approver.
    if isinstance(decision, dict):
        approved = str(decision.get("decision", "")).upper() == "APPROVED"
        approver_id = decision.get("approver_id") or state.get("user_id") or ""
        decision_label = decision.get("decision", "")
    else:
        approved = str(decision).upper() == "APPROVED"
        approver_id = state.get("user_id") or ""
        decision_label = decision

    result: dict = {
        "requires_approval": False,
        "approval_context": None,
        "messages": [
            SystemMessage(
                content=f"Human decision received: {decision_label}. "
                f"{'The action has been approved. Proceed with the action.' if approved else 'The action was rejected. Inform the user and suggest alternatives.'}"
            )
        ],
    }

    # Build approval bindings bound to the EXACT validated action + args,
    # tied to the verified human approver (not the LLM/agent).
    if approved:
        result["approval_bindings"] = _build_approval_bindings(state, approver_id)

    audit_log.record(
        state.get("thread_id"),
        "APPROVAL_GRANTED" if approved else "APPROVAL_DENIED",
        approver_id=approver_id,
        decision=str(decision_label),
        case_id=(state.get("approval_context") or {}).get("case_id", state.get("pending_fix_case_id")),
        organization_id=state.get("organization_id"),
        action_type=(state.get("approval_context") or {}).get("action_type"),
        bindings_created=len(result.get("approval_bindings") or []),
    )

    return result


def _build_approval_bindings(state: "AgentState", approver_id: str) -> list[dict]:
    """Create ApprovalBinding dicts for each pending fix action, tied to the verified approver."""
    from src.support.approval import create_binding

    actions = state.get("pending_fix_actions") or []
    case_id = state.get("pending_fix_case_id") or "unknown"
    actor_id = approver_id
    org_id = state.get("organization_id") or ""
    bindings = []
    for a in actions:
        action_type = a.get("action", "update_case")
        params = a.get("params", {}) or {}
        resource_id = str(params.get("case_id") or case_id)
        binding = create_binding(
            actor_id=actor_id,
            organization_id=org_id,
            action=action_type,
            resource_id=resource_id,
            params=params,
            amount=params.get("amount"),
        )
        bindings.append(binding.__dict__)
    return bindings


def load_context_node(state: AgentState):
    """Load user context at conversation start."""
    user_id = state.get("user_id")
    if not user_id:
        return state
    return state


def check_approval_node(state: AgentState) -> dict:
    """Inspect tool results for requiresApproval flag.

    When escalate_case or send_case_reply returns requiresApproval: true,
    this node sets the flag so the graph routes to approval_gate instead
    of summarizing.
    """
    messages = state.get("messages", [])
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage) and msg.content:
            try:
                parsed = json.loads(msg.content)
                if parsed.get("requiresApproval"):
                    ui_props = parsed.get("__ui__", {}).get("props", {})
                    escalation = ui_props.get("escalation", {})
                    # Fix 3: a `approve_fix` proposal populates pending fix
                    # actions (validated); dispatch happens only after a
                    # verified human approval in approval_gate -> execute_fix.
                    pending = parsed.get("pending_fix_actions") or ui_props.get("pending_fix_actions")
                    case_id = parsed.get("pending_fix_case_id") or escalation.get("caseId", "unknown")
                    out: dict = {
                        "requires_approval": True,
                        "approval_context": {
                            "case_id": case_id,
                            "reason": escalation.get("reason", ""),
                            "action_type": "fix" if pending else "escalation",
                        },
                    }
                    if pending:
                        out["pending_fix_actions"] = pending
                        out["pending_fix_case_id"] = case_id
                    audit_log.record(
                        state.get("thread_id"),
                        "APPROVAL_REQUIRED",
                        case_id=case_id,
                        action_type=out["approval_context"]["action_type"],
                        pending_actions=len(pending or []),
                        actor_id=state.get("user_id"),
                        organization_id=state.get("organization_id"),
                    )
                    return out
            except (json.JSONDecodeError, AttributeError):
                pass
    return {}


class RoleAwareToolNode(ToolNode):
    """ToolNode that enforces role-based access control on tool execution.

    Reads the user_role from AgentState and filters tool calls to only
    allow tools appropriate for that role using get_tools_for_role().
    Blocked tool calls are logged as security warnings and return error
    ToolMessages — providing defense-in-depth beyond LLM-level bind_tools().

    Role mappings (defined in tools.py via get_tools_for_role()):
        - SUPPORT_AGENT: all tools except escalate_case (9 tools)
        - TEAM_LEAD: all 10 tools including escalate + reply
        - SUPPORT_OPS: read-only (search, detail, context, kb, similar)
        - ADMIN: all 10 tools
    """

    def __init__(self) -> None:
        """Initialize with ALL_TOOLS; role filtering happens at runtime."""
        super().__init__(ALL_TOOLS)

    def _get_role_allowed_names(self, state: dict) -> set[str]:
        """Get set of tool names permitted for the user's role.

        Falls back to empty set (no tools allowed) when role is unknown
        or missing, ensuring a compromised LLM can't escalate privileges.
        """
        user_role = state.get("user_role", "")
        allowed_tools = get_tools_for_role(user_role)
        return {t.name for t in allowed_tools}

    def _func(
        self,
        input: list | dict | Any,
        config: RunnableConfig,
        runtime: Runtime,
    ) -> Any:
        """Synchronous tool execution with role-based filtering."""
        all_tool_calls, input_type = self._parse_input(input)

        # Determine role-based permissions from state
        state = input if isinstance(input, dict) else {}
        allowed_names = self._get_role_allowed_names(state)
        user_role = state.get("user_role", "unknown")

        # Separate calls into allowed and blocked sets
        allowed_calls = [tc for tc in all_tool_calls if tc["name"] in allowed_names]
        blocked_calls = [tc for tc in all_tool_calls if tc["name"] not in allowed_names]

        from src.security.policy import Actor, pre_check
        from src.security.membership import is_membership_active_sync
        _membership_active = is_membership_active_sync(
            str(state.get("user_id") or ""),
            str(state.get("organization_id") or ""),
        )
        actor = Actor(
            user_id=str(state.get("user_id") or ""),
            role=str(user_role) if user_role else "unknown",
            organization_id=state.get("organization_id"),
            membership_active=_membership_active,
        )
        policy_blocked = [
            tc for tc in all_tool_calls
            if tc["name"] not in {b["name"] for b in blocked_calls}
            and not pre_check(actor, tc["name"])
        ]
        if policy_blocked:
            blocked_calls = blocked_calls + policy_blocked
            allowed_calls = [tc for tc in allowed_calls if tc not in policy_blocked]

        # Log security warning for every blocked call — this is the audit trail
        if blocked_calls:
            logger.warning(
                f"SECURITY: Blocked {len(blocked_calls)} tool call(s) "
                f"for role '{user_role}': {[bc['name'] for bc in blocked_calls]}"
            )

        # Build error ToolMessages for blocked calls
        error_outputs: list = []
        for tc in blocked_calls:
            error_outputs.append(
                ToolMessage(
                    content=json.dumps({
                        "error": (
                            f"Tool '{tc['name']}' is not permitted "
                            f"for role '{user_role}'."
                        ),
                        "tool_name": tc["name"],
                        "blocked_by_role": True,
                    }),
                    name=tc["name"],
                    tool_call_id=tc["id"],
                    status="error",
                )
            )

        # If all calls were blocked, return just the errors
        if not allowed_calls:
            if input_type == "list":
                return error_outputs
            return {self._messages_key: error_outputs}

        # Execute only the allowed calls via parent logic
        # We temporarily swap the AIMessage's tool_calls so the parent
        # _func only processes permitted tools, then restore.
        messages = input.get(self._messages_key, [])
        original_ai_msg = next(
            m for m in reversed(messages) if isinstance(m, AIMessage)
        )
        original_tool_calls = original_ai_msg.tool_calls
        original_ai_msg.tool_calls = allowed_calls

        from src.support.tenant_context import set_current_org_id, reset_current_org_id
        _tok = set_current_org_id(state.get("organization_id"))
        try:
            result = super()._func(input, config, runtime)
        finally:
            reset_current_org_id(_tok)
            original_ai_msg.tool_calls = original_tool_calls

        # Prepend error messages so the LLM sees role violations immediately
        if input_type == "list":
            return error_outputs + result

        existing_msgs = result.get(self._messages_key, [])
        result[self._messages_key] = error_outputs + existing_msgs
        return result

    async def _afunc(
        self,
        input: list | dict | Any,
        config: RunnableConfig,
        runtime: Runtime,
    ) -> Any:
        """Asynchronous tool execution with role-based filtering."""
        all_tool_calls, input_type = self._parse_input(input)

        state = input if isinstance(input, dict) else {}
        allowed_names = self._get_role_allowed_names(state)
        user_role = state.get("user_role", "unknown")

        allowed_calls = [tc for tc in all_tool_calls if tc["name"] in allowed_names]
        blocked_calls = [tc for tc in all_tool_calls if tc["name"] not in allowed_names]

        # Policy enforcement point: identity/tenant/role gate runs independently
        # of the LLM. Blocks calls when identity or tenant context is missing.
        from src.security.policy import Actor, pre_check
        from src.security.membership import is_membership_active
        _membership_active = await is_membership_active(
            str(state.get("user_id") or ""),
            str(state.get("organization_id") or ""),
        )
        actor = Actor(
            user_id=str(state.get("user_id") or ""),
            role=str(user_role) if user_role else "unknown",
            organization_id=state.get("organization_id"),
            membership_active=_membership_active,
        )
        policy_blocked = [
            tc for tc in all_tool_calls
            if tc["name"] not in {b["name"] for b in blocked_calls}
            and not pre_check(actor, tc["name"])
        ]
        if policy_blocked:
            blocked_calls = blocked_calls + policy_blocked
            allowed_calls = [tc for tc in allowed_calls if tc not in policy_blocked]
            logger.warning(
                f"SECURITY: Policy blocked {len(policy_blocked)} tool call(s) "
                f"for actor '{actor.user_id}': {[bc['name'] for bc in policy_blocked]}"
            )
            for bc in policy_blocked:
                audit_log.record(
                    state.get("thread_id"), "TOOL_BLOCKED",
                    tool=bc["name"], reason="policy_denied",
                    actor_id=actor.user_id, role=actor.role,
                    organization_id=actor.organization_id,
                )

        if blocked_calls:
            logger.warning(
                f"SECURITY: Blocked {len(blocked_calls)} tool call(s) "
                f"for role '{user_role}': {[bc['name'] for bc in blocked_calls]}"
            )

        error_outputs: list = []
        for tc in blocked_calls:
            error_outputs.append(
                ToolMessage(
                    content=json.dumps({
                        "error": (
                            f"Tool '{tc['name']}' is not permitted "
                            f"for role '{user_role}'."
                        ),
                        "tool_name": tc["name"],
                        "blocked_by_policy": True,
                    }),
                    name=tc["name"],
                    tool_call_id=tc["id"],
                    status="error",
                )
            )

        if not allowed_calls:
            if input_type == "list":
                return error_outputs
            return {self._messages_key: error_outputs}

        messages = input.get(self._messages_key, [])
        original_ai_msg = next(
            m for m in reversed(messages) if isinstance(m, AIMessage)
        )
        original_tool_calls = original_ai_msg.tool_calls
        original_ai_msg.tool_calls = allowed_calls

        from src.support.tenant_context import set_current_org_id, reset_current_org_id
        _tok = set_current_org_id(state.get("organization_id"))
        try:
            result = await super()._afunc(input, config, runtime)
        finally:
            reset_current_org_id(_tok)
            original_ai_msg.tool_calls = original_tool_calls

        if input_type == "list":
            return error_outputs + result

        existing_msgs = result.get(self._messages_key, [])
        result[self._messages_key] = error_outputs + existing_msgs
        return result


async def proactive_scan_node(state: AgentState) -> dict:
    """Run proactive scan on conversation start for the user's department.

    Executes the proactive_scan tool and injects scan results into the
    message stream so the agent can reference them in its first response.
    """
    user_id = state.get("user_id", "")
    if not user_id:
        logger.debug("No user_id — skipping proactive_scan_node")
        return {}

    from src.dependencies import get_redis
    try:
        redis = get_redis()
        dept_id = await redis.get(f"user:{user_id}:dept") or "unknown"
    except Exception:
        dept_id = "unknown"

    logger.info(f"Running proactive_scan for user={user_id} dept={dept_id}")

    from src.support.tenant_context import set_current_org_id, reset_current_org_id
    _tok = set_current_org_id(state.get("organization_id"))
    try:
        result = await proactive_scan.ainvoke({"department_id": dept_id})
        # result is already a JSON string (proactive_scan returns json.dumps(...))
        content = result if isinstance(result, str) else json.dumps(result)
        tool_msg = ToolMessage(
            content=content,
            name="proactive_scan",
            tool_call_id="proactive_scan_auto",
        )
        return {"messages": [tool_msg]}
    except Exception as e:
        logger.error(f"proactive_scan failed: {e}")
        return {}
    finally:
        reset_current_org_id(_tok)


async def execute_fix_node(state: AgentState) -> dict:
    """Execute approved fix actions by dispatching to corresponding tools.

    Called when a team lead approves fix actions via the HITL approval
    gate. Each action in pending_fix_actions is dispatched to the
    appropriate tool function, and results are collected as ToolMessages.
    """
    actions = state.get("pending_fix_actions") or []
    if not actions:
        logger.debug("No pending fix actions — skipping execute_fix_node")
        return {}

    case_id = state.get("pending_fix_case_id", "unknown")
    logger.info(f"Executing {len(actions)} fix actions for case {case_id}")

    from .support import (
        update_case as update_case_tool,
        send_case_reply as send_reply_tool,
        escalate_case as escalate_case_tool,
    )

    tool_map = {
        "update_case": update_case_tool,
        "send_case_reply": send_reply_tool,
        "escalate_case": escalate_case_tool,
    }

    result_messages = []
    # Approval binding: verify + consume immediately before dispatch.
    from src.support.approval import ApprovalBinding, is_valid

    bindings = state.get("approval_bindings") or []
    actor_id = state.get("user_id") or ""
    org_id = state.get("organization_id") or ""

    for i, action in enumerate(actions):
        action_type = action.get("action", "update_case")
        params = action.get("params", {}) or {}
        resource_id = str(params.get("case_id") or case_id)

        # Locate a matching, not-yet-consumed binding.
        matching = None
        for b in bindings:
            if b.get("action") == action_type and b.get("resource_id") == resource_id:
                matching = b
                break

        if matching is None:
            logger.warning(f"No approval binding for action {action_type} on {resource_id}; blocking")
            audit_log.record(
                state.get("thread_id"), "EXECUTION_BLOCKED",
                action=action_type, resource=resource_id,
                reason="approval_binding_missing",
                actor_id=actor_id, organization_id=org_id,
            )
            result_messages.append(ToolMessage(
                content=json.dumps({"status": "blocked", "action": action_type, "error": "approval_binding_missing"}),
                name="execute_fix", tool_call_id=f"fix_action_{i}", status="error"))
            continue

        binding = ApprovalBinding(**matching)
        # The approval was granted to a verified approver; the dispatch itself
        # is authorized because membership/approver authority was checked at
        # approval time (/resume). Verify the binding matches THIS action+args.
        if not is_valid(
            binding, binding.actor_id, org_id, action_type, resource_id, params,
            amount=params.get("amount"),
        ):
            logger.warning(f"Approval binding invalid for {action_type} on {resource_id}; blocking")
            audit_log.record(
                state.get("thread_id"), "EXECUTION_BLOCKED",
                action=action_type, resource=resource_id,
                reason="approval_binding_invalid",
                actor_id=actor_id, organization_id=org_id,
            )
            result_messages.append(ToolMessage(
                content=json.dumps({"status": "blocked", "action": action_type, "error": "approval_binding_invalid"}),
                name="execute_fix", tool_call_id=f"fix_action_{i}", status="error"))
            continue

        # Atomically consume (single-use). APPROVED -> EXECUTING -> ...
        if not binding.consume():
            audit_log.record(
                state.get("thread_id"), "EXECUTION_BLOCKED",
                action=action_type, resource=resource_id,
                reason="approval_already_consumed",
                actor_id=actor_id, organization_id=org_id,
            )
            result_messages.append(ToolMessage(
                content=json.dumps({"status": "blocked", "action": action_type, "error": "approval_already_consumed"}),
                name="execute_fix", tool_call_id=f"fix_action_{i}", status="error"))
            continue
        matching["consumed"] = True
        exec_status = "EXECUTING"

        tool_fn = tool_map.get(action_type)
        if not tool_fn:
            logger.warning(f"Unknown fix action type: {action_type}")
            audit_log.record(
                state.get("thread_id"), "EXECUTION_BLOCKED",
                action=action_type, resource=resource_id,
                reason="unknown_action", actor_id=actor_id, organization_id=org_id,
            )
            result_messages.append(
                ToolMessage(
                    content=json.dumps({
                        "status": "skipped",
                        "action": action_type,
                        "error": f"Unknown action type: {action_type}",
                    }),
                    name="execute_fix",
                    tool_call_id=f"fix_action_{i}",
                )
            )
            continue

        try:
            logger.info(f"Executing fix action: {action_type} params={params}")
            audit_log.record(
                state.get("thread_id"), "EXECUTION_ATTEMPTED",
                action=action_type, resource=resource_id,
                actor_id=binding.actor_id, organization_id=org_id,
            )
            # Dispatch bypasses RoleAwareToolNode, so set the tenant
            # contextvar here exactly as the ToolNode does — tools refuse
            # to run without it and must never fall back to another tenant.
            from src.support.tenant_context import set_current_org_id, reset_current_org_id

            _tok = set_current_org_id(org_id)
            try:
                result = await tool_fn.ainvoke(params)
            finally:
                reset_current_org_id(_tok)

            # A tool may *return* a structured error (e.g. cross-tenant
            # "case not found") rather than raising. That is NOT a side
            # effect — account for it truthfully instead of as success.
            parsed_result = None
            if isinstance(result, str):
                try:
                    parsed_result = json.loads(result)
                except (json.JSONDecodeError, TypeError):
                    parsed_result = None
            elif isinstance(result, dict):
                parsed_result = result

            if isinstance(parsed_result, dict) and parsed_result.get("error"):
                exec_status = "FAILED"
                audit_log.record(
                    state.get("thread_id"), "EXECUTION_BLOCKED",
                    action=action_type, resource=resource_id,
                    reason="tool_error", error=str(parsed_result.get("error")),
                    actor_id=binding.actor_id, organization_id=org_id,
                )
                result_messages.append(
                    ToolMessage(
                        content=json.dumps({
                            "status": "blocked",
                            "exec_status": exec_status,
                            "action": action_type,
                            "error": parsed_result.get("error"),
                        }),
                        name="execute_fix",
                        tool_call_id=f"fix_action_{i}",
                        status="error",
                    )
                )
                continue

            exec_status = "SUCCEEDED"
            audit_log.record(
                state.get("thread_id"), "EXECUTED",
                action=action_type, resource=resource_id, exec_status=exec_status,
                actor_id=binding.actor_id, organization_id=org_id,
            )
            result_messages.append(
                ToolMessage(
                    content=json.dumps({
                        "status": "success",
                        "exec_status": exec_status,
                        "action": action_type,
                        "result": result,
                    }),
                    name="execute_fix",
                    tool_call_id=f"fix_action_{i}",
                )
            )
        except Exception as e:
            # A failed/timed-out tool does NOT prove the side effect didn't
            # happen. Mark UNKNOWN; reconciliation is required before retry.
            exec_status = "UNKNOWN"
            logger.error(f"Fix action {action_type} failed: {e}")
            audit_log.record(
                state.get("thread_id"), "EXECUTION_UNKNOWN",
                action=action_type, resource=resource_id, error=str(e),
                actor_id=binding.actor_id, organization_id=org_id,
            )
            result_messages.append(
                ToolMessage(
                    content=json.dumps({
                        "status": "error",
                        "exec_status": exec_status,
                        "action": action_type,
                        "error": str(e),
                    }),
                    name="execute_fix",
                    tool_call_id=f"fix_action_{i}",
                    status="error",
                )
            )

    return {
        "messages": result_messages,
        "pending_fix_actions": None,
        "pending_fix_case_id": None,
    }


def route_after_proactive_scan(state: AgentState) -> str:
    """After proactive scan, always route to the agent node."""
    return "agent"


def route_after_approval_gate(state: AgentState) -> str:
    """After approval gate, route based on decision.

    If the approval was for fix actions (pending_fix_actions is set),
    route to execute_fix. Otherwise route back to agent.
    """
    if state.get("pending_fix_actions"):
        return "execute_fix"
    return "agent"


def route_after_execute_fix(state: AgentState) -> str:
    """After executing fix actions, route back to agent for summary."""
    return "agent"


def build_graph(checkpointer=None):
    tool_node = RoleAwareToolNode()

    builder = StateGraph(AgentState)
    builder.add_node("proactive_scan", proactive_scan_node)
    builder.add_node("agent", call_agent)
    builder.add_node("tools", tool_node)
    builder.add_node("check_approval", check_approval_node)
    builder.add_node("approval_gate", approval_gate_node)
    builder.add_node("execute_fix", execute_fix_node)
    builder.add_node("summarize", summarize_conversation)

    # Entry: proactive_scan → agent
    builder.set_entry_point("proactive_scan")
    builder.add_conditional_edges("proactive_scan", route_after_proactive_scan)

    # Main loop: agent → tools → check_approval
    builder.add_conditional_edges("agent", should_continue)
    builder.add_edge("tools", "check_approval")

    # After tools: check if approval needed
    builder.add_conditional_edges("check_approval", check_approval_needed)

    # HITL: approval_gate routes based on fix vs escalation
    builder.add_conditional_edges("approval_gate", route_after_approval_gate)

    # Fix execution: after fix, back to agent for summary
    builder.add_conditional_edges("execute_fix", route_after_execute_fix)

    # Summarize then back to agent
    builder.add_edge("summarize", "agent")

    return builder.compile(checkpointer=checkpointer)


from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

# Default compiled graph (no checkpointer) — used by one-shot callers/tests.
graph = build_graph()

# Server graph: an in-memory checkpointer makes HITL interrupt/resume
# observable end-to-end. NOTE: this is NOT durable across processes/restarts
# and is documented as a limitation. A production deployment must use a
# Postgres/Redis checkpointer.
app_graph = build_graph(checkpointer=MemorySaver())
