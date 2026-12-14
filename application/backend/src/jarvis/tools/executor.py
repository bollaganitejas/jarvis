"""Unified ToolExecutor enforcing capabilities, rate limits, taint, and HITL approvals."""

from __future__ import annotations

import json
import time
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import ToolRegistry
from jarvis.core.types import ToolCall, ToolResult
from jarvis.security.approvals import ApprovalStore
from jarvis.security.capabilities import CapabilityPolicy, RateLimiter, TaintTracker
from jarvis.tools.base import BaseTool, ToolExecutionContext
from jarvis.tools.builtins import ensure_builtin_tools


class ApprovalRequiredError(RuntimeError):
    """Raised when a sensitive tool waits on human approval (`F021`)."""

    def __init__(self, action: dict[str, Any]) -> None:
        self.action = action
        super().__init__(
            f"Approval required for tool {action.get('action_type')!r} (action_id={action.get('id')})"
        )


class ToolExecutor:
    """Single mandatory tool execution gateway validating security before running tools."""

    def __init__(
        self,
        *,
        config: JarvisConfig | None = None,
        capability_policy: CapabilityPolicy | None = None,
        rate_limiter: RateLimiter | None = None,
        taint_tracker: TaintTracker | None = None,
        approval_store: ApprovalStore | None = None,
        bus: EventBus | None = None,
        context: ToolExecutionContext | None = None,
    ) -> None:
        self._config = config or JarvisConfig()
        self._policy = capability_policy or CapabilityPolicy(bus=bus)
        self._limiter = rate_limiter or RateLimiter(
            max_calls=self._config.security.rate_limit_per_minute, bus=bus
        )
        self._taint = taint_tracker or TaintTracker()
        self._approvals = approval_store
        self._bus = bus
        self._ctx = context or ToolExecutionContext(allowed_dirs=list(self._config.tools.allowed_dirs))

    @property
    def taint_tracker(self) -> TaintTracker:
        return self._taint

    def get_openai_schemas(self, tool_names: list[str] | None = None) -> list[dict[str, Any]]:
        ensure_builtin_tools()
        disabled = set(self._config.tools.disabled_tools)
        keys = tool_names if tool_names is not None else ToolRegistry.keys()
        schemas: list[dict[str, Any]] = []
        for k in keys:
            if k in disabled or not ToolRegistry.contains(k):
                continue
            tool: BaseTool = ToolRegistry.get(k)
            schemas.append(tool.definition.to_openai_schema())
        return schemas

    def execute_call(
        self,
        call: ToolCall,
        *,
        agent_id: str | None = None,
        bypass_approval: bool = False,
        approved_checkpoint_id: str | None = None,
        context_override: ToolExecutionContext | None = None,
    ) -> ToolResult:
        ensure_builtin_tools()
        ctx = context_override or self._ctx
        eff_agent = agent_id or ctx.agent_id
        name = call.name

        if name in self._config.tools.disabled_tools:
            return ToolResult(
                name, f"Tool {name!r} is disabled in config.", success=False, tool_call_id=call.id
            )

        if not ToolRegistry.contains(name):
            return ToolResult(name, f"Unknown tool: {name!r}", success=False, tool_call_id=call.id)

        tool: BaseTool = ToolRegistry.get(name)

        # 1. Capability check
        allowed, reason = self._policy.check(name, agent_id=eff_agent)
        if not allowed:
            return ToolResult(name, reason, success=False, tool_call_id=call.id)

        # 2. Taint sink check
        taint_ok, taint_reason = self._taint.check_sink(name)
        if not taint_ok:
            return ToolResult(name, taint_reason, success=False, tool_call_id=call.id)

        # 3. Sliding-window rate limit check (protects execution & approval queue spam)
        if not self._limiter.allow(f"tool:{eff_agent}:{name}"):
            return ToolResult(
                name, f"Rate limit exceeded for tool {name!r}.", success=False, tool_call_id=call.id
            )

        args_dict: dict[str, Any]
        if isinstance(call.arguments, dict):
            args_dict = dict(call.arguments)
        else:
            try:
                args_dict = json.loads(call.arguments or "{}")
                if not isinstance(args_dict, dict):
                    args_dict = {}
            except json.JSONDecodeError:
                return ToolResult(
                    name, f"Malformed JSON arguments for {name!r}.", success=False, tool_call_id=call.id
                )

        # 4. Human-in-the-loop approval gate
        checkpoint_verified = False
        if approved_checkpoint_id and self._approvals is not None:
            approved_act = self._approvals.get_action(approved_checkpoint_id)
            if approved_act and approved_act.get("status") == "approved":
                act_payload = approved_act.get("payload") or {}
                checkpoint_verified = approved_act.get("action_type") == name or (
                    approved_act.get("action_type") == "orchestrator_step"
                    and name in (act_payload.get("tools") or [])
                )

        if (
            tool.definition.requires_approval
            and self._approvals is not None
            and not bypass_approval
            and not checkpoint_verified
        ):
            action = self._approvals.request_approval(
                action_type=name,
                description=f"Run tool {name} with args {json.dumps(args_dict)[:160]}",
                payload={"tool": name, "arguments": args_dict, "agent_id": eff_agent},
                permission_key=f"tool:{name}",
            )
            if action["status"] == "denied":
                return ToolResult(
                    name,
                    f"Execution denied by user policy for {name!r}.",
                    success=False,
                    tool_call_id=call.id,
                )
            if action["status"] == "pending":
                raise ApprovalRequiredError(action)

        # 5. Execute tool cleanly + emit events + update taint
        if self._bus is not None:
            self._bus.publish(EventType.TOOL_CALL_START, {"tool": name, "agent_id": eff_agent})

        started = time.perf_counter()
        result = tool.execute(args_dict, ctx)
        result.tool_call_id = call.id
        duration = round(time.perf_counter() - started, 4)

        if result.success and tool.definition.taints_session:
            self._taint.mark(tool.definition.taints_session)

        if self._bus is not None:
            self._bus.publish(
                EventType.TOOL_CALL_END,
                {"tool": name, "success": result.success, "duration_seconds": duration},
            )
        return result
