"""Base agent abstraction, LoopGuard, and unified multi-turn ReAct execution loop (F017)."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.core.types import AgentContext, AgentResult, Message, Role, StepType, ToolCall, ToolResult
from jarvis.engines.pipeline import InferencePipeline
from jarvis.memory.backends import MemoryBackend, inject_memory_context
from jarvis.observability.telemetry import TraceCollector, TraceStore
from jarvis.prompts.builder import SystemPromptBuilder
from jarvis.tools.executor import ApprovalRequiredError, ToolExecutor


class LoopGuard:
    """Prevents infinite identical tool call loops inside autonomous agent runs (`F017`)."""

    def __init__(self, *, max_repeats: int = 3) -> None:
        self.max_repeats = max(2, max_repeats)
        self._counts: dict[str, int] = {}

    def check(self, tool_name: str, arguments: Any) -> bool:
        """Return False when `(tool_name, arguments)` exceeds repetition limit."""
        args_key = json.dumps(arguments, sort_keys=True) if isinstance(arguments, dict) else str(arguments)
        sig = f"{tool_name}:{args_key}"
        count = self._counts.get(sig, 0) + 1
        self._counts[sig] = count
        return count < self.max_repeats

    def reset(self) -> None:
        self._counts.clear()


class BaseAgent(ABC):
    """Unified agent contract wired to InferencePipeline, ToolExecutor, traces, and memory."""

    agent_id: str = "base"

    def __init__(
        self,
        *,
        pipeline: InferencePipeline,
        tool_executor: ToolExecutor | None = None,
        prompt_builder: SystemPromptBuilder | None = None,
        memory_store: MemoryBackend | None = None,
        trace_store: TraceStore | None = None,
        bus: EventBus | None = None,
    ) -> None:
        self.pipeline = pipeline
        self.tool_executor = tool_executor
        self.prompt_builder = prompt_builder
        self.memory_store = memory_store
        self.trace_store = trace_store
        self.bus = bus

    @abstractmethod
    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        """Execute query synchronously and return normalized `AgentResult`."""

    def _build_messages(
        self,
        query: str,
        *,
        context: AgentContext,
        extra_system: str = "",
        images: list[str] | None = None,
    ) -> list[Message]:
        sys_text = context.system_prompt or ""
        if self.prompt_builder is not None:
            mem_ctx = ""
            sys_text = self.prompt_builder.build_prompt(
                base_instruction=(sys_text + "\n" + extra_system).strip(),
                channel=context.channel,
                dynamic_context=mem_ctx,
            )
        elif extra_system:
            sys_text = f"{sys_text}\n\n{extra_system}".strip()

        msgs: list[Message] = []
        if sys_text:
            msgs.append(Message(role=Role.SYSTEM, content=sys_text))
        msgs.append(Message(role=Role.USER, content=query, images=list(images or [])))

        if self.memory_store is not None:
            msgs = inject_memory_context(query, msgs, backend=self.memory_store, top_k=5)
        return msgs

    def _run_tool_loop(
        self,
        query: str,
        *,
        context: AgentContext,
        tool_names: list[str] | None = None,
        extra_system: str = "",
        force_final_synthesis: bool = True,
        on_step: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> AgentResult:
        guard = LoopGuard(max_repeats=3)
        messages = self._build_messages(query, context=context, extra_system=extra_system)
        schemas = (
            self.tool_executor.get_openai_schemas(tool_names or context.tools or None)
            if self.tool_executor is not None
            else []
        )
        collector = TraceCollector(
            query=query,
            agent=self.agent_id,
            model=str(context.metadata.get("model") or ""),
            engine=str(context.metadata.get("engine") or ""),
        )
        tool_results: list[ToolResult] = []
        turns = 0
        final_content = ""
        pending_approval: dict[str, Any] | None = None

        last_telemetry: dict[str, Any] = {}
        max_turns = max(1, context.max_turns)
        while turns < max_turns:
            turns += 1
            with collector.step(StepType.GENERATE, input_data={"turn": turns}) as step_obj:
                res = self.pipeline.generate(
                    messages,
                    model=context.metadata.get("model"),
                    engine=context.metadata.get("engine"),
                    agent=self.agent_id,
                    temperature=context.temperature,
                    max_tokens=context.max_tokens,
                    tools=schemas or None,
                    task_type=context.metadata.get("task_route"),
                    response_style=context.metadata.get("response_style"),
                )
                last_telemetry = res.get("telemetry") or last_telemetry
                step_obj.output = {"content": str(res.get("content", ""))[:300]}
                collector.trace.model = str(res.get("model") or collector.trace.model)
                collector.trace.engine = str(res.get("engine") or collector.trace.engine)

            raw_calls = res.get("tool_calls") or []
            content = str(res.get("content") or "")
            if not raw_calls or self.tool_executor is None:
                final_content = content
                break

            parsed_calls: list[ToolCall] = []
            for idx, rc in enumerate(raw_calls):
                if isinstance(rc, ToolCall):
                    parsed_calls.append(rc)
                elif isinstance(rc, dict):
                    fn = rc.get("function") or rc
                    parsed_calls.append(
                        ToolCall(
                            id=str(rc.get("id") or f"tc_{turns}_{idx}"),
                            name=str(fn.get("name") or ""),
                            arguments=fn.get("arguments") or "{}",
                        )
                    )

            messages.append(Message(role=Role.ASSISTANT, content=content, tool_calls=parsed_calls))

            aborted_by_guard = False
            for tc in parsed_calls:
                if not guard.check(tc.name, tc.arguments):
                    aborted_by_guard = True
                    t_res = ToolResult(
                        tool_name=tc.name,
                        content=f"LoopGuard stopped repeated identical calls to {tc.name!r}.",
                        success=False,
                        tool_call_id=tc.id,
                    )
                else:
                    try:
                        with collector.step(
                            StepType.TOOL_CALL, input_data={"tool": tc.name, "args": tc.arguments}
                        ) as tstep:
                            chk_id = str(context.metadata.get("approved_checkpoint_id") or "") or None
                            t_res = self.tool_executor.execute_call(
                                tc, agent_id=self.agent_id, approved_checkpoint_id=chk_id
                            )
                            tstep.output = {"success": t_res.success, "preview": t_res.content[:200]}
                    except ApprovalRequiredError as exc:
                        pending_approval = exc.action
                        t_res = ToolResult(
                            tool_name=tc.name,
                            content=f"Waiting for user approval (action_id={exc.action.get('id')}).",
                            success=False,
                            tool_call_id=tc.id,
                        )
                tool_results.append(t_res)
                if on_step:
                    on_step(
                        "tool_result", {"tool": tc.name, "success": t_res.success, "content": t_res.content}
                    )
                messages.append(
                    Message(role=Role.TOOL, content=t_res.content, name=tc.name, tool_call_id=tc.id)
                )

            if pending_approval is not None:
                final_content = f"Action pending user approval: {pending_approval.get('description')}"
                break
            if aborted_by_guard:
                break

        # Final tool-less synthesis turn when budget exhausted without text answer
        if not final_content and force_final_synthesis:
            messages.append(
                Message(
                    role=Role.USER,
                    content="Provide your final synthesized answer using the gathered evidence.",
                )
            )
            synth = self.pipeline.generate(
                messages,
                model=context.metadata.get("model"),
                engine=context.metadata.get("engine"),
                agent=self.agent_id,
                temperature=context.temperature,
                max_tokens=context.max_tokens,
                tools=None,
                task_type=context.metadata.get("task_route"),
                response_style=context.metadata.get("response_style"),
            )
            last_telemetry = synth.get("telemetry") or last_telemetry
            final_content = str(synth.get("content") or "")
            turns += 1

        total_toks = int(last_telemetry.get("total_tokens") or 0)
        trace = collector.finish(
            result=final_content,
            outcome="pending_approval" if pending_approval else "success",
            total_tokens=total_toks,
            messages=[{"role": m.role.value, "content": m.content} for m in messages],
        )
        if self.trace_store is not None:
            self.trace_store.save_trace(trace)
        if self.bus is not None:
            self.bus.publish(
                EventType.TRACE_COMPLETE,
                {"trace_id": trace.trace_id, "agent": self.agent_id, "model": trace.model},
            )
        return AgentResult(
            content=final_content,
            tool_results=tool_results,
            turns=turns,
            metadata={
                "trace_id": trace.trace_id,
                "model": trace.model,
                "engine": trace.engine,
                "telemetry": last_telemetry,
                "pending_approval": pending_approval,
                "timestamp": time.time(),
            },
        )
