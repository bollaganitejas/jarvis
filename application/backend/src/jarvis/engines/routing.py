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

_CODING_RE = re.compile(
    r"(```|\bdef\s+\w+|\bclass\s+\w+|\bimport\s+\w+|traceback|stack\s+trace|sql\b|regex|refactor)",
    re.IGNORECASE,
)
_REASONING_RE = re.compile(
    r"\b(compare|analyze|analyse|architect|prove|derive|synthesize|trade-?off|evaluate|debug)\b",
    re.IGNORECASE,
)
_RESEARCH_RE = re.compile(
    r"\b(research|literature|papers|citations|multi-step|deep dive|survey)\b",
    re.IGNORECASE,
)


def analyze_query_complexity(query: str, *, history_len: int = 0) -> RoutingContext:
    """Estimate query complexity tier (`simple`/`moderate`/`complex`) and class."""
    text = query.strip()
    words = len(text.split())
    score = min(0.45, words / 180.0)

    query_class = "general"
    if _CODING_RE.search(text):
        query_class = "coding"
        score += 0.3
    elif _RESEARCH_RE.search(text):
        query_class = "research"
        score += 0.3
    if _REASONING_RE.search(text):
        if query_class == "general":
            query_class = "analysis"
        score += 0.25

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
    ) -> None:
        self._engines = engines
        self._policy = policy or HeuristicRouter()
        self._explicit_candidates = list(candidates) if candidates is not None else None

    def _candidates(self) -> list[ModelSpec]:
        if self._explicit_candidates is not None:
            return self._explicit_candidates
        specs = [
            ModelRegistry.get(mid)
            for mid in ModelRegistry.keys()
            if ModelRegistry.get(mid).engine in self._engines
        ]
        return specs

    def route(
        self,
        messages: Sequence[Message],
        *,
        model: str = "",
        prefer_local: bool = True,
    ) -> tuple[InferenceEngine, str]:
        if model and "/" in model and "cloud" in self._engines:
            return self._engines["cloud"], model
        if model and model in ModelRegistry:
            spec = ModelRegistry.get(model)
            if spec.engine in self._engines:
                return self._engines[spec.engine], spec.model_id

        last_user = next(
            (m.content for m in reversed(messages) if m.role.value == "user"),
            "",
        )
        ctx = analyze_query_complexity(last_user, history_len=len(messages))
        ctx.prefer_local = prefer_local
        chosen = self._policy.select(ctx, self._candidates())
        if chosen is not None and chosen.engine in self._engines:
            return self._engines[chosen.engine], chosen.model_id

        first_key = next(iter(self._engines))
        return self._engines[first_key], model or "qwen3.5:2b"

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
    RouterPolicyRegistry.register_value("heuristic", HeuristicRouter)
    RouterPolicyRegistry.register_value("bandit", BanditRouterPolicy)
    RouterPolicyRegistry.register_value("trace_driven", TraceDrivenRouterPolicy)
