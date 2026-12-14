"""Six hybrid local+cloud collaborative agent paradigms routed cleanly through InferencePipeline (F022)."""

from __future__ import annotations

import json
from typing import Any

from jarvis.agents.base import BaseAgent
from jarvis.core.registry import AgentRegistry
from jarvis.core.types import AgentContext, AgentResult, Message, Role


class _HybridCoordinatorBase(BaseAgent):
    """Shared local+cloud execution helper eliminating code duplication across the 6 hybrid paradigms."""

    paradigm: str = "hybrid"

    def _call_role(
        self,
        prompt: str,
        *,
        system: str,
        model: str | None,
        engine: str | None,
        temperature: float = 0.4,
    ) -> dict[str, Any]:
        return self.pipeline.generate(
            [Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content=prompt)],
            model=model,
            engine=engine,
            agent=self.agent_id,
            temperature=temperature,
        )


@AgentRegistry.register("minions")
class MinionsAgent(_HybridCoordinatorBase):
    """Supervisor (cloud) + parallel Worker (local) decomposition protocol (`F022`)."""

    agent_id = "minions"
    paradigm = "minions"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext()
        local_model = str(ctx.metadata.get("local_model") or "qwen3.5:2b")
        cloud_model = str(ctx.metadata.get("cloud_model") or local_model)
        cloud_eng = ctx.metadata.get("cloud_engine")

        plan_raw = self._call_role(
            f"Decompose into 2-3 atomic evidence-gathering subtasks JSON list: {query}",
            system="Respond with a JSON array of short task strings.",
            model=cloud_model,
            engine=cloud_eng,
        )
        try:
            subtasks = json.loads(str(plan_raw.get("content") or "[]"))
            if not isinstance(subtasks, list) or not subtasks:
                subtasks = [query]
        except json.JSONDecodeError:
            subtasks = [query]

        worker_notes = []
        for idx, sub in enumerate(subtasks[:4], start=1):
            w = self._call_role(
                str(sub),
                system="You are a concise local Minions worker. Extract direct facts.",
                model=local_model,
                engine=ctx.metadata.get("local_engine") or "ollama",
            )
            worker_notes.append(f"[Worker {idx}] {w.get('content', '')}")

        final = self._call_role(
            f"Original query: {query}\n\nWorker reports:\n" + "\n".join(worker_notes),
            system="Synthesize the verified final answer.",
            model=cloud_model,
            engine=cloud_eng,
        )
        return AgentResult(
            content=str(final.get("content") or ""),
            turns=2 + len(worker_notes),
            metadata={"paradigm": self.paradigm, "subtasks": len(worker_notes)},
        )


@AgentRegistry.register("conductor")
class ConductorAgent(_HybridCoordinatorBase):
    """Static-DAG plan decomposition dispatching local vs cloud workers (`F022`)."""

    agent_id = "conductor"
    paradigm = "conductor"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext()
        local_model = str(ctx.metadata.get("local_model") or "qwen3.5:2b")
        cloud_model = str(ctx.metadata.get("cloud_model") or local_model)
        out = self._call_role(
            f"Plan and execute step-by-step response for: {query}",
            system="You are a Conductor DAG orchestrator balancing speed and accuracy.",
            model=cloud_model if ctx.metadata.get("prefer_cloud") else local_model,
            engine=ctx.metadata.get("cloud_engine") if ctx.metadata.get("prefer_cloud") else None,
        )
        return AgentResult(content=str(out.get("content") or ""), turns=1, metadata={"paradigm": "conductor"})


@AgentRegistry.register("archon")
class ArchonAgent(_HybridCoordinatorBase):
    """Inference-time ensemble generator + critic/fusion agent (`F022`)."""

    agent_id = "archon"
    paradigm = "archon"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext()
        models = list(ctx.metadata.get("ensemble_models") or ["qwen3.5:2b", "qwen3.5:4b"])
        candidates = [
            str(
                self._call_role(query, system="Generate candidate answer.", model=m, engine=None).get(
                    "content"
                )
                or ""
            )
            for m in models
        ]
        fusion_prompt = f"Query: {query}\n\n" + "\n\n".join(
            f"Candidate {i + 1}: {c}" for i, c in enumerate(candidates)
        )
        fused = self._call_role(
            fusion_prompt,
            system="You are an Archon fuser. Combine the strongest verified points.",
            model=models[-1],
            engine=None,
        )
        return AgentResult(
            content=str(fused.get("content") or ""),
            turns=len(candidates) + 1,
            metadata={"paradigm": "archon", "candidates": len(candidates)},
        )


@AgentRegistry.register("advisors")
class AdvisorsAgent(_HybridCoordinatorBase):
    """Advisor guidance coupled with local actor execution (`F022`)."""

    agent_id = "advisors"
    paradigm = "advisors"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext()
        advice = self._call_role(
            f"Give brief strategic hints for answering: {query}",
            system="Output 3 concise bullet hints without writing the full answer.",
            model=ctx.metadata.get("advisor_model"),
            engine=ctx.metadata.get("advisor_engine"),
        )
        actor = self._call_role(
            f"Question: {query}\nAdvisor hints:\n{advice.get('content', '')}",
            system="Answer directly incorporating the advisor hints.",
            model=ctx.metadata.get("actor_model"),
            engine=None,
        )
        return AgentResult(
            content=str(actor.get("content") or ""), turns=2, metadata={"paradigm": "advisors"}
        )


@AgentRegistry.register("skillorchestra")
class SkillOrchestraAgent(_HybridCoordinatorBase):
    """Skill-profiled multi-stage router (`search` / `code` / `answer`) over local+cloud pools (`F022`)."""

    agent_id = "skillorchestra"
    paradigm = "skillorchestra"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext()
        stages = ("search", "reason", "answer")
        accumulated = query
        for stage in stages:
            stage_res = self._call_role(
                accumulated,
                system=f"SkillOrchestra stage={stage}: refine response accurately.",
                model=ctx.metadata.get(f"{stage}_model") or ctx.metadata.get("model"),
                engine=None,
            )
            accumulated = f"{query}\n\n[{stage} output]\n{stage_res.get('content', '')}"
        return AgentResult(
            content=accumulated.split("[answer output]\n")[-1],
            turns=3,
            metadata={"paradigm": "skillorchestra", "stages": list(stages)},
        )


@AgentRegistry.register("toolorchestra")
class ToolOrchestraAgent(_HybridCoordinatorBase):
    """Tool-augmented local+cloud orchestrator with structured tool dispatch (`F022`)."""

    agent_id = "toolorchestra"
    paradigm = "toolorchestra"

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=6)
        return self._run_tool_loop(
            query,
            context=ctx,
            extra_system="You are ToolOrchestra: dispatch minimal high-signal tool calls before answering.",
        )
