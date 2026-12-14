"""Adaptive model routing: complexity analyzer, Heuristic, UCB Bandit, TraceDriven, and MultiEngine (F005)."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Any

from jarvis.core.registry import EngineRegistry, ModelRegistry, RouterPolicyRegistry
from jarvis.core.types import Message, ModelSpec, RoutingContext, StreamChunk
from jarvis.db import LearningDatabase, ObservabilityDatabase
from jarvis.engines.base import EngineConnectionError, InferenceEngine


class OfflineModeError(EngineConnectionError):
    """Raised when a cloud request is attempted while offline-only mode forbids fallback."""


_SECURITY_RE = re.compile(
    r"\b(vuln\w*|cve-\d+|owasp|sqli|xss|csrf|ssrf|rce|pentest|smart\s+contract|solidity|reentrancy|firmware|iot|iam\s+policy|audit\s+code|exploit)\b",
    re.IGNORECASE,
)
_CODE_REVIEW_RE = re.compile(r"\b(code\s+review|review\s+this|pull\s+request|pr\s+review)\b", re.IGNORECASE)
_DEBUG_RE = re.compile(r"\b(debug\w*|traceback|stack\s+trace|exception|diagnose\s+crash)\b", re.IGNORECASE)
_VISION_RE = re.compile(r"\b(screenshot|image|diagram|visual|ui\s+bug|screen\s+capture)\b", re.IGNORECASE)
_PDF_RE = re.compile(r"\b(\.pdf|pdf\b)\b", re.IGNORECASE)
_DOC_ANALYSIS_RE = re.compile(
    r"\b(document\s+analysis|summarize\s+doc|contract|specification|policy\s+doc)\b", re.IGNORECASE
)
_PLAN_RE = re.compile(r"\b(plan|roadmap|decompose|milestone|strategy|step-by-step)\b", re.IGNORECASE)
_DEEP_RESEARCH_RE = re.compile(
    r"\b(deep\s+research|comprehensive\s+report|literature\s+review|multi-hop)\b", re.IGNORECASE
)
_KNOWLEDGE_RE = re.compile(
    r"\b(knowledge\s+base|remember|bookmark|my\s+notes|saved\s+link|rag)\b", re.IGNORECASE
)
_CLASSIFY_RE = re.compile(
    r"\b(classify|categorize|label|triage|sentiment|intent|tag\s+this|yes\s+or\s+no|extract)\b",
    re.IGNORECASE,
)
_CODING_RE = re.compile(
    r"(```|\bdef\s+\w+|\bclass\s+\w+|\bimport\s+\w+|sql\b|regex|refactor|python|typescript|rust|function)",
    re.IGNORECASE,
)
_REASONING_RE = re.compile(
    r"\b(compare|analyze|analyse|architect|prove|derive|synthesize|trade-?off|evaluate)\b",
    re.IGNORECASE,
)
_RESEARCH_RE = re.compile(
    r"\b(research|literature|papers|citations|multi-step|deep dive|survey)\b",
    re.IGNORECASE,
)


def analyze_query_complexity(query: str, *, history_len: int = 0) -> RoutingContext:
    """Estimate query complexity tier (`simple`/`moderate`/`complex`) and one of 16 route classes."""
    text = query.strip()
    words = len(text.split())
    score = min(0.45, words / 180.0)

    query_class = "general"
    if _SECURITY_RE.search(text):
        query_class = "security_research"
        score += 0.35
    elif _VISION_RE.search(text):
        query_class = "vision"
        score += 0.25
    elif _DEBUG_RE.search(text):
        query_class = "debugging"
        score += 0.35
    elif _CODE_REVIEW_RE.search(text):
        query_class = "code_review"
        score += 0.35
    elif _DEEP_RESEARCH_RE.search(text):
        query_class = "deep_research"
        score += 0.45
    elif _PDF_RE.search(text):
        query_class = "pdf_analysis"
        score += 0.25
    elif _DOC_ANALYSIS_RE.search(text):
        query_class = "document_analysis"
        score += 0.3
    elif _CODING_RE.search(text):
        query_class = "coding"
        score += 0.3
    elif _PLAN_RE.search(text):
        query_class = "planning"
        score += 0.35
    elif _RESEARCH_RE.search(text):
        query_class = "research"
        score += 0.3
    elif _KNOWLEDGE_RE.search(text):
        query_class = "knowledge_retrieval"
        score += 0.15
    elif _CLASSIFY_RE.search(text) and words <= 40:
        query_class = "classification"
    reasoning_hits = _REASONING_RE.findall(text)
    if reasoning_hits:
        if query_class == "general":
            query_class = "analysis"
        score += 0.55 if (len(reasoning_hits) >= 2 or words >= 10) else 0.25

    if history_len >= 6:
        score += 0.15
    score = min(1.0, round(score, 3))

    if score >= 0.55:
        tier = "complex"
    elif score >= 0.22:
        tier = "moderate"
    else:
        tier = "simple"

    return RoutingContext(
        query=query,
        complexity_score=score,
        complexity_tier=tier,
        query_class=query_class,
        prefer_local=True,
    )


class RouterPolicy(ABC):
    """Base contract for routing policies."""

    policy_id: str = "base"

    @abstractmethod
    def select(self, ctx: RoutingContext, candidates: Sequence[ModelSpec]) -> ModelSpec | None:
        """Choose the best `ModelSpec` for the supplied routing context."""

    def record_outcome(
        self,
        model_id: str,
        reward: float,
        ctx: RoutingContext | None = None,
    ) -> None:
        """Record online reward feedback (`0.0`–`1.0`) for a chosen model."""
        _ = (model_id, reward, ctx)


@RouterPolicyRegistry.register("task")
class TaskRouterPolicy(RouterPolicy):
    """Configurable local-first task & complexity router with offline-safe fallback (C, J.1)."""

    policy_id = "task"

    def __init__(
        self,
        *,
        task_routes: dict[str, str] | None = None,
        per_agent_models: dict[str, str] | None = None,
        fallback_model: str = "qwen2.5:3b",
        offline_only: bool = False,
        online: bool = True,
        enabled_providers: dict[str, bool] | None = None,
    ) -> None:
        self._task_routes = dict(task_routes or {})
        self._per_agent = dict(per_agent_models or {})
        self._fallback_model = fallback_model
        self._offline_only = offline_only
        self._online = online
        self._enabled_providers = dict(enabled_providers or {})

    def _provider_usable(self, spec: ModelSpec) -> bool:
        if spec.engine != "cloud":
            return self._enabled_providers.get(spec.engine, True)
        if self._offline_only or not self._online:
            return False
        return self._enabled_providers.get(spec.provider.lower(), True)

    def select(self, ctx: RoutingContext, candidates: Sequence[ModelSpec]) -> ModelSpec | None:
        if not candidates:
            return None
        usable = [c for c in candidates if self._provider_usable(c)]
        if not usable:
            usable = [c for c in candidates if c.engine != "cloud"] or list(candidates)

        by_id = {c.model_id: c for c in usable}
        agent_key = str(ctx.metadata.get("agent") or "").strip()
        if agent_key and agent_key in self._per_agent:
            target = self._per_agent[agent_key]
            if target in by_id:
                return by_id[target]

        task_key = str(ctx.metadata.get("task_type") or "").strip()
        lookup_order = [
            k
            for k in (
                task_key,
                ctx.query_class,
                "complex" if ctx.query_class == "analysis" else "",
                ctx.complexity_tier,
                "general",
            )
            if k
        ]
        for key in lookup_order:
            desired = self._task_routes.get(key)
            if desired and desired in by_id:
                return by_id[desired]

        if self._fallback_model in by_id:
            return by_id[self._fallback_model]

        locals_ = sorted([c for c in usable if c.engine != "cloud"], key=lambda c: c.parameter_count_b)
        if ctx.complexity_tier == "complex" and not (self._offline_only or not self._online):
            return usable[-1]
        return locals_[0] if locals_ else usable[0]


@RouterPolicyRegistry.register("heuristic")
class HeuristicRouter(RouterPolicy):
    """Routes simple/moderate queries to compact local models and complex queries to larger/cloud models."""

    policy_id = "heuristic"

    def select(self, ctx: RoutingContext, candidates: Sequence[ModelSpec]) -> ModelSpec | None:
        if not candidates:
            return None
        locals_ = sorted(
            [c for c in candidates if c.engine != "cloud"],
            key=lambda c: c.parameter_count_b,
        )
        clouds = [c for c in candidates if c.engine == "cloud"]

        if ctx.complexity_tier == "simple":
            return locals_[0] if locals_ else candidates[0]
        if ctx.complexity_tier == "moderate":
            if locals_:
                mid = locals_[min(len(locals_) - 1, max(0, len(locals_) // 2))]
                return mid
            return clouds[0] if clouds else candidates[0]

        # Complex tier: prefer strongest local >= 9B if prefer_local, otherwise cloud if allowed & budgeted
        large_locals = [c for c in locals_ if c.parameter_count_b >= 9.0]
        if ctx.prefer_local and large_locals:
            return large_locals[-1]
        if clouds and (ctx.budget_remaining_usd is None or ctx.budget_remaining_usd > 0):
            return clouds[0]
        return locals_[-1] if locals_ else candidates[0]


@RouterPolicyRegistry.register("bandit")
class BanditRouterPolicy(RouterPolicy):
    """UCB1 contextual bandit router persisting arm feedback in `learning.db`."""

    policy_id = "bandit"

    def __init__(self, learning_db: LearningDatabase | None = None, *, c: float = 1.414) -> None:
        self._db = learning_db
        self._c = c
        self._mem_stats: dict[str, tuple[int, float]] = {}

    def _get_arm(self, model_id: str, query_class: str) -> tuple[int, float]:
        if self._db is not None:
            row = self._db.fetchone(
                "SELECT pulls, reward_sum FROM routing_feedback WHERE query_class = ? AND model_id = ?",
                (query_class, model_id),
            )
            if row is not None:
                return int(row["pulls"]), float(row["reward_sum"])
        return self._mem_stats.get(f"{model_id}:{query_class}", (0, 0.0))

    def select(self, ctx: RoutingContext, candidates: Sequence[ModelSpec]) -> ModelSpec | None:
        if not candidates:
            return None
        arms = [(c, *self._get_arm(c.model_id, ctx.query_class)) for c in candidates]
        untried = [c for c, trials, _ in arms if trials == 0]
        if untried:
            return untried[0]

        total_trials = sum(trials for _, trials, _ in arms)
        best_spec = candidates[0]
        best_ucb = -1.0
        for spec, trials, reward_sum in arms:
            mean_reward = reward_sum / trials
            ucb = mean_reward + self._c * math.sqrt(math.log(max(1, total_trials)) / trials)
            if ctx.prefer_local and spec.engine != "cloud":
                ucb += 0.05
            if ucb > best_ucb:
                best_ucb = ucb
                best_spec = spec
        return best_spec

    def record_outcome(
        self,
        model_id: str,
        reward: float,
        ctx: RoutingContext | None = None,
    ) -> None:
        q_class = ctx.query_class if ctx is not None else "general"
        clamped = max(0.0, min(1.0, float(reward)))
        key = f"{model_id}:{q_class}"
        prev_t, prev_r = self._mem_stats.get(key, (0, 0.0))
        self._mem_stats[key] = (prev_t + 1, prev_r + clamped)
        if self._db is not None:
            import time

            self._db.execute(
                """
                INSERT INTO routing_feedback(query_class, model_id, pulls, reward_sum, updated_at)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(query_class, model_id) DO UPDATE SET
                    pulls = pulls + 1,
                    reward_sum = reward_sum + excluded.reward_sum,
                    updated_at = excluded.updated_at
                """,
                (q_class, model_id, clamped, time.time()),
            )


@RouterPolicyRegistry.register("trace_driven")
class TraceDrivenRouterPolicy(RouterPolicy):
    """Ranks models using empirical trace feedback & success ratios from `observability.db`."""

    policy_id = "trace_driven"

    def __init__(
        self,
        observability_db: ObservabilityDatabase | None = None,
        fallback: RouterPolicy | None = None,
    ) -> None:
        self._obs = observability_db
        self._fallback = fallback or HeuristicRouter()

    def select(self, ctx: RoutingContext, candidates: Sequence[ModelSpec]) -> ModelSpec | None:
        if not candidates or self._obs is None:
            return self._fallback.select(ctx, candidates)

        scores: dict[str, float] = {}
        for spec in candidates:
            row = self._obs.fetchone(
                """
                SELECT COUNT(*) AS n,
                       AVG(COALESCE(feedback, CASE WHEN outcome='success' THEN 0.8 ELSE 0.2 END)) AS q,
                       AVG(total_latency_seconds) AS lat
                FROM traces
                WHERE model = ?
                """,
                (spec.model_id,),
            )
            if row and int(row["n"]) >= 2:
                q = float(row["q"] or 0.5)
                lat_penalty = min(0.25, float(row["lat"] or 0.0) * 0.02)
                local_bonus = 0.05 if (ctx.prefer_local and spec.engine != "cloud") else 0.0
                scores[spec.model_id] = q - lat_penalty + local_bonus

        if not scores:
            return self._fallback.select(ctx, candidates)

        return max(candidates, key=lambda c: scores.get(c.model_id, 0.4))


@EngineRegistry.register("multi")
class MultiEngine(InferenceEngine):
    """Composes multiple engines with a `RouterPolicy` and automatic connection fallback."""

    engine_id = "multi"

    def __init__(
        self,
        engines: dict[str, InferenceEngine],
        *,
        policy: RouterPolicy | None = None,
        candidates: Sequence[ModelSpec] | None = None,
        connectivity: Any = None,
    ) -> None:
        self._engines = engines
        self._policy = policy or HeuristicRouter()
        self._explicit_candidates = list(candidates) if candidates is not None else None
        self._connectivity = connectivity

    def _candidates(self) -> list[ModelSpec]:
        if self._explicit_candidates is not None:
            specs = self._explicit_candidates
        else:
            specs = [
                ModelRegistry.get(mid)
                for mid in ModelRegistry.keys()
                if ModelRegistry.get(mid).engine in self._engines
            ]
        if self._connectivity is not None:
            specs = [
                s for s in specs if s.engine != "cloud" or self._connectivity.is_cloud_allowed(s.provider)[0]
            ]
        return specs

    def route(
        self,
        messages: Sequence[Message],
        *,
        model: str = "",
        prefer_local: bool = True,
        task_type: str = "",
        agent: str = "",
    ) -> tuple[InferenceEngine, str]:
        cloud_blocked = self._connectivity is not None and self._connectivity.offline_only
        if model and "/" in model and "cloud" in self._engines and not cloud_blocked:
            return self._engines["cloud"], model
        if model and model in ModelRegistry:
            spec = ModelRegistry.get(model)
            if spec.engine in self._engines and not (cloud_blocked and spec.engine == "cloud"):
                return self._engines[spec.engine], spec.model_id

        last_user = next(
            (m.content for m in reversed(messages) if m.role.value == "user"),
            "",
        )
        ctx = analyze_query_complexity(last_user, history_len=len(messages))
        ctx.prefer_local = prefer_local
        if task_type:
            ctx.metadata["task_type"] = task_type
        if agent:
            ctx.metadata["agent"] = agent
        chosen = self._policy.select(ctx, self._candidates())
        if chosen is not None and chosen.engine in self._engines:
            return self._engines[chosen.engine], chosen.model_id

        for key, eng in self._engines.items():
            if not (cloud_blocked and key == "cloud"):
                return eng, (model if model and "/" not in model else "qwen3.5:2b")
        first_key = next(iter(self._engines))
        return self._engines[first_key], "qwen3.5:2b"

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str = "",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        primary_eng, chosen_model = self.route(messages, model=model)
        try:
            res = primary_eng.generate(
                messages,
                model=chosen_model,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                **kwargs,
            )
            res.setdefault("engine", primary_eng.engine_id)
            res.setdefault("model", chosen_model)
            return res
        except EngineConnectionError:
            for key, fallback_eng in self._engines.items():
                if fallback_eng is primary_eng:
                    continue
                try:
                    fb_model = next(
                        (c.model_id for c in self._candidates() if c.engine == key),
                        chosen_model,
                    )
                    res = fallback_eng.generate(
                        messages,
                        model=fb_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        **kwargs,
                    )
                    res.setdefault("engine", fallback_eng.engine_id)
                    res.setdefault("model", fb_model)
                    return res
                except Exception:  # noqa: BLE001
                    continue
            raise

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str = "",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        eng, chosen_model = self.route(messages, model=model)
        async for chunk in eng.stream_full(
            messages,
            model=chosen_model,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            **kwargs,
        ):
            if not chunk.model:
                chunk.model = chosen_model
            yield chunk

    def list_models(self) -> list[str]:
        out: list[str] = []
        for eng in self._engines.values():
            out.extend(eng.list_models())
        return list(dict.fromkeys(out))

    def health(self) -> bool:
        return any(eng.health() for eng in self._engines.values())


def ensure_builtin_policies() -> None:
    """Ensure built-in routing policies are registered in `RouterPolicyRegistry`."""
    RouterPolicyRegistry.register_value("task", TaskRouterPolicy)
    RouterPolicyRegistry.register_value("heuristic", HeuristicRouter)
    RouterPolicyRegistry.register_value("bandit", BanditRouterPolicy)
    RouterPolicyRegistry.register_value("trace_driven", TraceDrivenRouterPolicy)


_GREETING_FAST_RE = re.compile(
    r"^(?:hi|hello|hey|good\s+(?:morning|afternoon|evening)|thanks|thank\s+you)(?:\s+jarvis)?[\s!.?]*$",
    re.IGNORECASE,
)
_OPEN_APP_FAST_RE = re.compile(
    r"^(?:please\s+)?(?:open|launch|start)\s+(vs\s*code|vscode|notepad|calculator|calc|terminal|powershell|explorer|paint|cmd)[\s!.?]*$",
    re.IGNORECASE,
)
_SYS_INFO_FAST_RE = re.compile(
    r"^(?:please\s+)?(?:check\s+(?:my\s+)?(?:cpu|ram|memory|gpu|vram|disk|system\s+info|system\s+health)|"
    r"how\s+much\s+(?:ram|memory|vram|disk)\s+is\s+(?:free|available)|computer\s+performance)[\s!.?]*$",
    re.IGNORECASE,
)
_NOTES_SEARCH_FAST_RE = re.compile(
    r"^(?:please\s+)?(?:search|find)\s+(?:my\s+)?notes(?:\s+(?:for|about|on))?\s+(.+?)[\s!.?]*$",
    re.IGNORECASE,
)


def classify_fast_local_command(text: str) -> dict[str, str] | None:
    """Detect simple deterministic commands eligible for immediate zero-LLM local execution."""
    clean = " ".join((text or "").strip().split())
    if not clean or len(clean) > 120:
        return None
    if _GREETING_FAST_RE.match(clean):
        return {"kind": "greeting", "text": clean}
    m_app = _OPEN_APP_FAST_RE.match(clean)
    if m_app:
        raw_app = m_app.group(1).lower().replace(" ", "")
        canonical = (
            "vscode" if raw_app in {"vscode", "vs code"} else ("calculator" if raw_app == "calc" else raw_app)
        )
        return {"kind": "open_app", "app": canonical}
    if _SYS_INFO_FAST_RE.match(clean):
        return {"kind": "system_metrics"}
    m_notes = _NOTES_SEARCH_FAST_RE.match(clean)
    if m_notes:
        return {"kind": "notes_search", "query": m_notes.group(1).strip()}
    return None
