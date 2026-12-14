"""Built-in agents: Simple, ReAct, Orchestrator, RLM, DeepResearch, Research, Proactive & Digest."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from jarvis.agents.base import BaseAgent
from jarvis.agents.digest_evaluator import DigestEvaluator
from jarvis.core.registry import AgentRegistry
from jarvis.core.types import AgentContext, AgentResult, Message, Role, ToolCall
from jarvis.db.core_db import CoreDatabase
from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.memory.hybrid_search import HybridSearch
from jarvis.sandbox.runner import SandboxRunner


@AgentRegistry.register("simple")
class SimpleAgent(BaseAgent):
    """Single-turn fast response agent routed cleanly through `InferencePipeline`."""

    agent_id = "simple"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=1)
        messages = self._build_messages(
            query,
            context=ctx,
            images=list(ctx.metadata.get("images") or []),
        )
        res = self.pipeline.generate(
            messages,
            model=ctx.metadata.get("model"),
            engine=ctx.metadata.get("engine"),
            agent=self.agent_id,
            temperature=ctx.temperature,
            max_tokens=ctx.max_tokens,
        )
        return AgentResult(
            content=str(res.get("content") or ""),
            turns=1,
            metadata={
                "model": res.get("model"),
                "engine": res.get("engine"),
                "telemetry": res.get("telemetry"),
            },
        )


@AgentRegistry.register("native_react")
class NativeReActAgent(BaseAgent):
    """Multi-turn Thought/Action/Observation agent wired to ToolExecutor + LoopGuard."""

    agent_id = "native_react"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=8)
        return self._run_tool_loop(
            query,
            context=ctx,
            extra_system=("Use tools step-by-step only when helpful, then give a concise final answer."),
        )


@AgentRegistry.register("orchestrator")
class OrchestratorAgent(BaseAgent):
    """Task-planning orchestrator executing structured sub-steps over tools and synthesis."""

    agent_id = "orchestrator"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=10)
        return self._run_tool_loop(
            query,
            context=ctx,
            extra_system=(
                "Break complex requests into sub-tasks, verify evidence with tools, "
                "and return a unified synthesis."
            ),
        )


@AgentRegistry.register("rlm")
class RLMAgent(BaseAgent):
    """Recursive Language Model agent equipped with an isolated Python REPL (`repl`) sandbox (`F017`)."""

    agent_id = "rlm"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=8)
        if self.tool_executor is not None:
            return self._run_tool_loop(
                query,
                context=ctx,
                tool_names=list(dict.fromkeys(["repl", "calculator", *ctx.tools])),
                extra_system="Use `repl` to programmatically inspect large inputs or compute exact results.",
            )
        # Direct sandboxed fallback script computation if expression provided directly
        sbx = SandboxRunner(mode="subprocess", default_timeout=5.0)
        res = sbx.run_python(f"print({query!r})")
        return AgentResult(content=res.stdout.strip(), turns=1, metadata={"mode": "repl_fallback"})


@AgentRegistry.register("deep_research")
class DeepResearchAgent(BaseAgent):
    """Multi-hop personal corpus research agent executing over any `InferencePipeline` engine (`F010`)."""

    agent_id = "deep_research"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=8)
        return self._run_tool_loop(
            query,
            context=ctx,
            tool_names=list(dict.fromkeys(["knowledge_search", "memory_search", "web_search", *ctx.tools])),
            extra_system=(
                "Conduct multi-step investigation across ingested personal knowledge before answering. "
                "Cite findings using inline [1], [2] markers and summarize uncertainty when gaps remain."
            ),
            force_final_synthesis=True,
        )


class ResearchLoopAgent:
    """Interactive SSE `search` + `clarify` research workflow enforcing search-before-clarify (`F010`)."""

    def __init__(
        self,
        *,
        pipeline: Any,
        hybrid_search: HybridSearch,
        max_iterations: int = 8,
    ) -> None:
        self._pipeline = pipeline
        self._search = hybrid_search
        self._max_iterations = max(2, max_iterations)

    def stream_research(
        self,
        query: str,
        *,
        model: str | None = None,
        clarification_answer: str = "",
    ) -> Iterator[dict[str, Any]]:
        """Yield normalized `ResearchEvent` dicts (`search_call`, `search_result`, `final_answer`, `done`)."""
        effective_query = f"{query} ({clarification_answer})" if clarification_answer else query
        searches_done = 0
        collected_hits: list[dict[str, Any]] = []

        tools_schema = [
            {
                "type": "function",
                "function": {
                    "name": "search",
                    "description": "Search ingested personal knowledge & documents.",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}, "person": {"type": "string"}},
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "clarify",
                    "description": "Ask user one clarifying question ONLY AFTER searching at least once.",
                    "parameters": {
                        "type": "object",
                        "properties": {"question": {"type": "string"}},
                        "required": ["question"],
                    },
                },
            },
        ]

        messages: list[Message] = [
            Message(
                role=Role.SYSTEM,
                content=(
                    "Use `search` to retrieve evidence before clarifying or answering. "
                    "Cite hit indices `[1]`, `[2]` in your final answer."
                ),
            ),
            Message(role=Role.USER, content=effective_query),
        ]

        for _step in range(self._max_iterations):
            res = self._pipeline.generate(
                messages,
                model=model,
                agent="research_loop",
                tools=tools_schema,
            )
            tool_calls = res.get("tool_calls") or []
            content = str(res.get("content") or "")
            if not tool_calls:
                # Guarantee at least one local search run before finalizing if model skipped tools
                if searches_done == 0:
                    yield {"type": "search_call", "query": effective_query}
                    hits = self._search.search(effective_query, limit=5, include_thread_context=True)
                    searches_done += 1
                    collected_hits.extend(hits)
                    yield {"type": "search_result", "hits": hits, "count": len(hits)}
                yield {"type": "final_answer", "content": content, "citations": collected_hits}
                yield {"type": "done", "searches": searches_done}
                return

            parsed = [
                ToolCall(
                    id=str(tc.get("id") or f"res_{_step}"),
                    name=str((tc.get("function") or tc).get("name") or ""),
                    arguments=(tc.get("function") or tc).get("arguments") or "{}",
                )
                for tc in tool_calls
                if isinstance(tc, dict)
            ]
            messages.append(Message(role=Role.ASSISTANT, content=content, tool_calls=parsed))

            for tc in parsed:
                args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else dict(tc.arguments)
                if tc.name == "clarify":
                    # Enforce search-before-clarify invariant
                    if searches_done == 0:
                        msg = "Constraint: call `search` at least once before calling `clarify`."
                        messages.append(
                            Message(role=Role.TOOL, content=msg, name="clarify", tool_call_id=tc.id)
                        )
                        continue
                    q = str(args.get("question") or "Could you clarify the scope?")
                    yield {"type": "clarify_call", "question": q}
                    yield {"type": "done", "searches": searches_done, "awaiting_clarification": True}
                    return

                sub_q = str(args.get("query") or effective_query)
                person = args.get("person")
                yield {"type": "search_call", "query": sub_q}
                hits = self._search.search(sub_q, limit=5, person=person, include_thread_context=True)
                searches_done += 1
                collected_hits.extend(hits)
                yield {"type": "search_result", "hits": hits, "count": len(hits)}
                messages.append(
                    Message(
                        role=Role.TOOL,
                        content=json.dumps(hits[:5], ensure_ascii=False)[:3000],
                        name="search",
                        tool_call_id=tc.id,
                    )
                )

        # Budget exhausted -> forced tool-less final synthesis
        messages.append(
            Message(role=Role.USER, content="Search budget exhausted. Synthesize final cited answer now.")
        )
        synth = self._pipeline.generate(messages, model=model, agent="research_loop", tools=None)
        yield {
            "type": "final_answer",
            "content": str(synth.get("content") or ""),
            "citations": collected_hits,
        }
        yield {"type": "done", "searches": searches_done}


@AgentRegistry.register("proactive")
class ProactiveAgent(BaseAgent):
    """Autonomous background observer routing sensitive proposals through `ApprovalStore` (`F021`)."""

    agent_id = "proactive"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=6)
        return self._run_tool_loop(
            query,
            context=ctx,
            tool_names=list(
                dict.fromkeys(["knowledge_search", "memory_search", "proactive_tools", *ctx.tools])
            ),
            extra_system=(
                "Assess context and propose proactive actions; sensitive tools pause for approval."
            ),
        )


SECTION_SOURCE_MAP: dict[str, tuple[str, ...]] = {
    "messages": ("gmail", "gmail_imap", "imap", "slack", "imessage", "github_notifications", "github"),
    "calendar": ("gcalendar", "apple_calendar"),
    "health": ("oura", "apple_health", "strava"),
    "world": ("hackernews", "news_rss", "rss", "arxiv", "weather"),
}


@AgentRegistry.register("morning_digest")
class MorningDigestAgent(BaseAgent):
    """Builds evidence-grounded morning briefings with working `DigestEvaluator` (`F023`)."""

    agent_id = "morning_digest"

    def __init__(
        self,
        *,
        core_db: CoreDatabase,
        knowledge_db: KnowledgeDatabase,
        evaluator: DigestEvaluator | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._core_db = core_db
        self._knowledge_db = knowledge_db
        self._evaluator = evaluator or DigestEvaluator()

    def generate_digest(
        self,
        *,
        sections: list[str] | None = None,
        timezone_name: str = "UTC",
        audio_path: str = "",
        voice_used: str = "",
    ) -> dict[str, Any]:
        chosen = sections or ["messages", "calendar", "health", "world"]
        allowed_sources = tuple(src for sec in chosen for src in SECTION_SOURCE_MAP.get(sec, (sec,)))
        evidence_blocks: list[str] = []
        sources_used: list[str] = []

        if allowed_sources:
            ph = ",".join("?" for _ in allowed_sources)
            rows = self._knowledge_db.fetchall(
                f"""
                SELECT source, title, content, timestamp FROM knowledge_chunks
                WHERE deleted_at IS NULL AND source IN ({ph})
                ORDER BY last_synced DESC, created_at DESC LIMIT 25
                """,
                allowed_sources,
            )
            for r in rows:
                sources_used.append(str(r["source"]))
                evidence_blocks.append(f"[{r['source']}] {r['title']}: {r['content'][:320]}")

        sources_used = sorted(set(sources_used))
        if not evidence_blocks:
            narrative = "Good morning. No connected inbox, calendar, health, or news items are synced yet."
        else:
            prompt = (
                "Write a concise (< 180 words) plain-text spoken morning briefing from the evidence "
                "below. Do not use markdown syntax, bolding, links, or invent facts.\n\n"
                + "\n".join(evidence_blocks)
            )
            res = self.pipeline.generate(
                [Message(role=Role.USER, content=prompt)],
                agent=self.agent_id,
                temperature=0.3,
                max_tokens=400,
            )
            narrative = str(res.get("content") or "").strip()

        ev = self._evaluator.evaluate(narrative, source_evidence=evidence_blocks)
        try:
            tz = ZoneInfo(timezone_name)
        except Exception:  # noqa: BLE001
            tz = UTC
        now = datetime.now(tz=tz)
        cur = self._core_db.execute(
            """
            INSERT INTO digests(
                text, audio_path, sections_json, sources_used_json, generated_at,
                model_used, voice_used, quality_score, evaluator_feedback
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                narrative,
                audio_path,
                json.dumps(chosen),
                json.dumps(sources_used),
                now.isoformat(),
                self.pipeline._config.intelligence.default_model,
                voice_used,
                ev.quality_score,
                ev.feedback,
            ),
        )
        return {
            "id": int(cur.lastrowid or 0),
            "date_key": now.strftime("%Y-%m-%d"),
            "text": narrative,
            "sections": chosen,
            "sources_used": sources_used,
            "quality_score": ev.quality_score,
            "evaluator_feedback": ev.feedback,
            "passed": ev.passed,
        }

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        res = self.generate_digest()
        return AgentResult(content=res["text"], turns=1, metadata=res)


class _ExternalCLIAgentBase(BaseAgent):
    binary_name: str = ""

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        exe = shutil.which(self.binary_name)
        if not exe:
            return AgentResult(
                content=(
                    f"External coding bridge {self.binary_name!r} is not installed on PATH. "
                    f"Install `{self.binary_name}` to execute remote coding tasks."
                ),
                turns=1,
                metadata={"error": True, "missing_binary": self.binary_name},
            )
        proc = subprocess.run(
            [exe, "-p", query],
            capture_output=True,
            text=True,
            timeout=60.0,
        )
        return AgentResult(
            content=(proc.stdout or proc.stderr).strip(),
            turns=1,
            metadata={"exit_code": proc.returncode, "timestamp": time.time()},
        )


@AgentRegistry.register("claude_code")
class ClaudeCodeAgent(_ExternalCLIAgentBase):
    """External bridge to Claude Code CLI / SDK (`F018`)."""

    agent_id = "claude_code"
    binary_name = "claude"


@AgentRegistry.register("opencode")
class OpenCodeAgent(_ExternalCLIAgentBase):
    """External bridge to OpenCode CLI (`F018`)."""

    agent_id = "opencode"
    binary_name = "opencode"
