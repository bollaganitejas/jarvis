"""Unified InferencePipeline guaranteeing guardrails, events, budget checks, and telemetry (F042, F047)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Sequence
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_hardware, detect_live_resources, effective_ollama_num_ctx
from jarvis.core.types import HardwareInfo, Message, Role, StreamChunk, TelemetryRecord
from jarvis.engines.base import EngineConnectionError, InferenceEngine, MissingCredentialError
from jarvis.engines.catalog import SUPPORTED_CLOUD_PROVIDERS, get_engine_instance
from jarvis.engines.cloud import resolve_cloud_provider
from jarvis.engines.resource_guard import LocalInferenceGuard, is_gpu_oom_error
from jarvis.engines.routing import MultiEngine, OfflineModeError, analyze_query_complexity
from jarvis.observability.telemetry import (
    TelemetryStore,
    compute_cost_usd,
    compute_itl_stats,
    estimate_flops,
)
from jarvis.prompts.context_optimizer import normalize_response_style, optimize_messages
from jarvis.security.guardrails import GuardrailsEngine

_PARTIAL_SECRET_RE = re.compile(r"(?:AIza|sk-|ghp_|xox[abp]-|-----BEGIN)[A-Za-z0-9_=-]{0,36}$")
_DEFAULT_ROUTE_THINKING: dict[str, str] = {
    "general": "low",
    "voice": "low",
    "classification": "low",
    "knowledge_retrieval": "low",
    "agent_workers": "low",
    "pdf_analysis": "low",
    "summarization": "low",
    "coding": "low",
    "research": "medium",
    "document_analysis": "medium",
    "complex": "high",
    "debugging": "high",
    "code_review": "high",
    "planning": "high",
    "deep_research": "high",
    "security_research": "high",
}


class BudgetExceededError(RuntimeError):
    """Raised when configured monthly cloud budget has been exhausted."""


_PRIVATE_DOC_RE = re.compile(
    r"(\[retrieved|\[document|\[file:|--- document|\bprivate document\b|\bconfidential\b)",
    re.IGNORECASE,
)
_CODE_CONTENT_RE = re.compile(
    r"(```|\bdef\s+\w+\s*\(|\bclass\s+\w+\s*[:(]|\bfunction\s+\w+\s*\(|\bfrom\s+\w+\s+import\b)",
    re.IGNORECASE,
)


def classify_outbound_privacy(messages: Sequence[Message], *, task_type: str | None = None) -> list[str]:
    """Identify sensitive local categories present in outbound messages."""
    non_sys = [m for m in messages if m.role != Role.SYSTEM]
    categories: list[str] = []
    if len(non_sys) > 1:
        categories.append("history")
    combined = "\n".join(m.content or "" for m in messages)
    if _PRIVATE_DOC_RE.search(combined):
        categories.append("documents")
    if (task_type == "coding") or _CODE_CONTENT_RE.search(combined):
        categories.append("source_code")
    return categories


class InferencePipeline:
    """Single mandatory entrypoint for all LLM calls across chat, agents, research, and evals."""

    def __init__(
        self,
        *,
        config: JarvisConfig,
        bus: EventBus | None = None,
        guardrails: GuardrailsEngine | None = None,
        telemetry: TelemetryStore | None = None,
        credentials: CredentialStore | None = None,
        engines: dict[str, InferenceEngine] | None = None,
        connectivity: Any = None,
        hardware: HardwareInfo | None = None,
        local_guard: LocalInferenceGuard | None = None,
    ) -> None:
        self._config = config
        self._bus = bus
        self._guardrails = guardrails or GuardrailsEngine(
            scan_input=config.security.scan_input,
            scan_output=config.security.scan_output,
        )
        self._telemetry = telemetry
        self._credentials = credentials or CredentialStore()
        self._engines: dict[str, InferenceEngine] = dict(engines or {})
        self._connectivity = connectivity
        self._hardware = hardware or detect_hardware()
        self._local_guard = local_guard or LocalInferenceGuard(
            hardware=self._hardware,
            max_concurrent=config.engine.max_concurrent_local,
            single_model_guard=config.engine.single_large_model_guard,
            allow_cpu_fallback=config.engine.allow_cpu_fallback,
            acquire_timeout=min(30.0, max(5.0, float(config.engine.timeout_seconds) / 2.0)),
        )
        self._perf_lock = threading.RLock()
        self._perf: dict[str, Any] = {
            "model_calls": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "api_failures": 0,
            "fallbacks": 0,
            "retries": 0,
            "fast_path_hits": 0,
            "context_tokens_total": 0,
            "context_compressed_turns": 0,
            "ttft_sum_ms": 0.0,
            "ttft_samples": 0,
            "last_ttft_ms": 0.0,
            "latency_sum_ms": 0.0,
            "latency_samples": 0,
            "last_latency_ms": 0.0,
            "tps_sum": 0.0,
            "tps_samples": 0,
            "last_tps": 0.0,
        }
        self._response_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._cache_ttl_seconds = 300.0
        self._cache_max_entries = 32 if self._hardware.ram_gb <= 8.5 else 96

    def clear_caches(self) -> int:
        """Drop cached inference responses safely when releasing host RAM."""
        with self._perf_lock:
            n = len(self._response_cache)
            self._response_cache.clear()
        return n

    def close(self) -> None:
        """Close pooled engine HTTP clients and clear ephemeral response cache cleanly."""
        self.clear_caches()
        for eng in self._engines.values():
            close_fn = getattr(eng, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:  # noqa: BLE001
                    pass

    def performance_snapshot(self) -> dict[str, Any]:
        """Return live inference/cache/latency performance counters cleanly."""
        with self._perf_lock:
            hits = int(self._perf["cache_hits"])
            misses = int(self._perf["cache_misses"])
            total_lookups = hits + misses
            ttft_n = int(self._perf["ttft_samples"])
            lat_n = int(self._perf["latency_samples"])
            tps_n = int(self._perf["tps_samples"])
            calls = int(self._perf["model_calls"])
            return {
                "model_calls": calls,
                "cache_hits": hits,
                "cache_misses": misses,
                "api_failures": int(self._perf["api_failures"]),
                "fallbacks": int(self._perf["fallbacks"]),
                "retries": int(self._perf["retries"]),
                "fast_path_hits": int(self._perf["fast_path_hits"]),
                "context_tokens_total": int(self._perf["context_tokens_total"]),
                "avg_context_tokens": round(int(self._perf["context_tokens_total"]) / calls, 1)
                if calls
                else 0.0,
                "context_compressed_turns": int(self._perf["context_compressed_turns"]),
                "avg_ttft_ms": round(float(self._perf["ttft_sum_ms"]) / ttft_n, 1) if ttft_n else 0.0,
                "last_ttft_ms": round(float(self._perf["last_ttft_ms"]), 1),
                "avg_latency_ms": round(float(self._perf["latency_sum_ms"]) / lat_n, 1) if lat_n else 0.0,
                "last_latency_ms": round(float(self._perf["last_latency_ms"]), 1),
                "avg_tokens_per_sec": round(float(self._perf["tps_sum"]) / tps_n, 2) if tps_n else 0.0,
                "last_tokens_per_sec": round(float(self._perf["last_tps"]), 2),
                "cache_entries": len(self._response_cache),
                "cache_hit_rate": round(hits / total_lookups, 3) if total_lookups else 0.0,
            }

    def _record_latency_perf(
        self, *, latency_s: float, ttft_s: float, tps: float, context_tokens: int, compressed_turns: int
    ) -> None:
        lat_ms = round(max(0.0, latency_s) * 1000.0, 2)
        ttft_ms = round(max(0.0, ttft_s) * 1000.0, 2)
        with self._perf_lock:
            self._perf["latency_sum_ms"] = float(self._perf["latency_sum_ms"]) + lat_ms
            self._perf["latency_samples"] = int(self._perf["latency_samples"]) + 1
            self._perf["last_latency_ms"] = lat_ms
            if ttft_ms > 0:
                self._perf["ttft_sum_ms"] = float(self._perf["ttft_sum_ms"]) + ttft_ms
                self._perf["ttft_samples"] = int(self._perf["ttft_samples"]) + 1
                self._perf["last_ttft_ms"] = ttft_ms
            if tps > 0:
                self._perf["tps_sum"] = float(self._perf["tps_sum"]) + tps
                self._perf["tps_samples"] = int(self._perf["tps_samples"]) + 1
                self._perf["last_tps"] = round(tps, 2)
            self._perf["context_tokens_total"] = int(self._perf["context_tokens_total"]) + int(context_tokens)
            self._perf["context_compressed_turns"] = int(self._perf["context_compressed_turns"]) + int(
                compressed_turns
            )

    def _bump_perf(self, key: str, delta: int = 1) -> None:
        with self._perf_lock:
            self._perf[key] = int(self._perf.get(key, 0)) + delta

    def _missing_cloud_consent(
        self, messages: Sequence[Message], *, task_type: str | None = None
    ) -> list[str]:
        intel = self._config.intelligence
        needed = classify_outbound_privacy(messages, task_type=task_type)
        consent_map = {
            "history": bool(intel.cloud_consent_history),
            "documents": bool(intel.cloud_consent_documents),
            "source_code": bool(intel.cloud_consent_source_code),
        }
        return [cat for cat in needed if not consent_map.get(cat, False)]

    def register_engine(self, key: str, engine: InferenceEngine) -> None:
        """Register or replace an active engine instance."""
        self._engines[key] = engine

    def _get_or_create_engine(self, key: str) -> InferenceEngine:
        if key in self._engines:
            return self._engines[key]
        if key == "cloud":
            eng = get_engine_instance("cloud", credentials=self._credentials)
        elif key == "ollama":
            eng = get_engine_instance(
                "ollama",
                host=self._config.engine.host,
                timeout_seconds=self._config.engine.timeout_seconds,
                num_ctx=effective_ollama_num_ctx(self._config.engine.num_ctx, self._hardware),
                keep_alive=getattr(self._config.engine, "keep_alive", "120s"),
            )
        else:
            eng = get_engine_instance(key)
        self._engines[key] = eng
        return eng

    def _infer_route_key(
        self,
        messages: Sequence[Message],
        *,
        task_type: str | None = None,
    ) -> str:
        intel = self._config.intelligence
        if task_type and task_type in intel.task_routes:
            return task_type
        if messages:
            last_user = next((m.content for m in reversed(messages) if m.role.value == "user"), "")
            ctx = analyze_query_complexity(last_user, history_len=len(messages))
            if ctx.query_class in intel.task_routes:
                return ctx.query_class
            if ctx.query_class == "analysis" and "complex" in intel.task_routes:
                return "complex"
            if ctx.complexity_tier in intel.task_routes:
                return ctx.complexity_tier
        return "general"

    def _can_auto_route_cloud(
        self, candidate_model: str, messages: Sequence[Message], *, task_type: str | None = None
    ) -> bool:
        """Return True only when a candidate cloud model has online connectivity, key, and consent."""
        intel = self._config.intelligence
        if "/" not in candidate_model:
            return True
        if intel.offline_only:
            return False
        try:
            prov, _ = resolve_cloud_provider(candidate_model)
        except EngineConnectionError:
            return False
        if not intel.enabled_providers.get(prov, True):
            return False
        if self._connectivity is not None and not self._connectivity.check_internet():
            return False
        if not self._credentials.get_cloud_key(prov):
            return False
        if self._missing_cloud_consent(messages, task_type=task_type):
            return False
        return True

    def _select_model_for_task(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        agent: str = "simple",
        task_type: str | None = None,
        model_override: bool = False,
    ) -> tuple[str, str]:
        intel = self._config.intelligence
        if model and (model_override or model != intel.default_model):
            return model, "explicit_model"
        if intel.routing_mode == "manual" and model:
            return model, "manual_model"
        if agent and agent in intel.per_agent_models:
            return intel.per_agent_models[agent], f"agent_route:{agent}"
        if task_type and task_type in intel.task_routes:
            chosen = intel.task_routes[task_type]
            # Fast Response Mode: promote simple coding questions to Gemini 4 Hydrogen when consented & online
            if (
                intel.fast_response_mode
                and task_type == "coding"
                and chosen == "qwen2.5-coder:3b"
                and model is None
            ):
                last_user = next((m.content for m in reversed(messages) if m.role.value == "user"), "")
                ctx = analyze_query_complexity(last_user, history_len=len(messages))
                if ctx.complexity_tier in {"simple", "moderate"} and self._can_auto_route_cloud(
                    "google/gemini-4-hydrogen", messages, task_type="coding"
                ):
                    return "google/gemini-4-hydrogen", "fast_route:coding_hydrogen"
            return chosen, f"task_route:{task_type}"
        if self._config.learning.routing_policy == "task" and messages:
            route_key = self._infer_route_key(messages, task_type=task_type)
            if route_key in intel.task_routes:
                return intel.task_routes[route_key], f"auto_task:{route_key}"
        if intel.routing_mode == "auto" and messages and not model_override:
            last_user = next((m.content for m in reversed(messages) if m.role.value == "user"), "")
            ctx = analyze_query_complexity(last_user, history_len=len(messages))
            route_key = "complex" if ctx.query_class == "analysis" else ctx.query_class
            # Respect explicit local model argument when query is ordinary general chat
            if route_key == "general" and model is not None:
                return model, "explicit_local_default"
            if route_key in intel.task_routes:
                chosen = intel.task_routes[route_key]
                if (
                    intel.fast_response_mode
                    and route_key == "coding"
                    and chosen == "qwen2.5-coder:3b"
                    and ctx.complexity_tier in {"simple", "moderate"}
                    and self._can_auto_route_cloud("google/gemini-4-hydrogen", messages, task_type="coding")
                ):
                    return "google/gemini-4-hydrogen", "fast_route:coding_hydrogen"
                if "/" in chosen:
                    if intel.offline_only:
                        return intel.fallback_model, f"offline_task:{route_key}"
                    if route_key == "general" and not self._can_auto_route_cloud(
                        chosen, messages, task_type=task_type
                    ):
                        return (model or intel.default_model), "local_fast_fallback"
                return chosen, f"auto_task:{route_key}"
        return (model or intel.default_model), "default"

    def preview_route(
        self,
        *,
        query: str = "",
        messages: Sequence[Message] | None = None,
        model: str | None = None,
        engine: str | None = None,
        agent: str = "simple",
        task_type: str | None = None,
        model_override: bool = False,
    ) -> dict[str, Any]:
        """Compute exact engine, model, fallback & reason cleanly without running inference."""
        msgs = (
            list(messages)
            if messages is not None
            else ([Message(role=Role.USER, content=query)] if query else [])
        )
        chosen_model, reason = self._select_model_for_task(
            msgs, model=model, agent=agent, task_type=task_type, model_override=model_override
        )
        intel = self._config.intelligence
        key = engine or self._config.engine.default
        cloud_provider = ""
        if key == "cloud" or ("/" in chosen_model and engine in {None, "cloud"}):
            prefix = chosen_model.split("/", 1)[0].lower()
            if prefix == "ollama":
                key = "ollama"
                chosen_model = chosen_model.split("/", 1)[1]
            elif prefix in {"google", "openai", "anthropic", "gemini", "claude", "codex"} or key == "cloud":
                prov, _ = resolve_cloud_provider(chosen_model)
                if prov in SUPPORTED_CLOUD_PROVIDERS:
                    key = "cloud"
                    cloud_provider = prov
            else:
                # Raise explicitly for disallowed cloud providers such as nim/openrouter/groq/deepseek
                resolve_cloud_provider(chosen_model)

        fallback_used = False
        fallback_reason = ""
        if key == "cloud":
            if self._connectivity is not None:
                allowed, deny_reason = self._connectivity.is_cloud_allowed(cloud_provider or "google")
            elif intel.offline_only:
                allowed, deny_reason = False, "offline_only"
            elif cloud_provider and not intel.enabled_providers.get(cloud_provider, True):
                allowed, deny_reason = False, f"provider_disabled:{cloud_provider}"
            else:
                allowed, deny_reason = True, "ok"

            if allowed:
                missing_consent = self._missing_cloud_consent(msgs, task_type=task_type)
                if missing_consent:
                    allowed = False
                    deny_reason = f"privacy_consent_required:{','.join(missing_consent)}"

            if not allowed:
                fallback_used = True
                fallback_reason = deny_reason
                if intel.auto_fallback_local:
                    if (
                        model_override
                        or deny_reason.startswith("privacy_consent_required")
                        or intel.offline_only
                        or deny_reason == "internet_unavailable"
                    ):
                        key = "ollama"
                        chosen_model = intel.fallback_model
                        reason = f"fallback:{deny_reason}"
                    else:
                        # Check secondary configured/authorized cloud provider in priority order before Ollama
                        route_key = self._infer_route_key(msgs, task_type=task_type)
                        next_cloud = self._first_eligible_cloud_candidate(
                            msgs,
                            exclude_provider=cloud_provider,
                            exclude_model=chosen_model,
                            route_key=route_key,
                            task_type=task_type,
                        )
                        if next_cloud:
                            key = "cloud"
                            chosen_model = next_cloud
                            cloud_provider = resolve_cloud_provider(next_cloud)[0]
                            reason = f"fallback:{deny_reason}"
                        else:
                            key = "ollama"
                            chosen_model = intel.fallback_model
                            reason = f"fallback:{deny_reason}"
                else:
                    return {
                        "engine": "blocked",
                        "model": chosen_model,
                        "provider": cloud_provider or "cloud",
                        "reason": deny_reason,
                        "fallback_used": False,
                        "blocked": True,
                    }

        return {
            "engine": key,
            "model": chosen_model,
            "provider": cloud_provider or key,
            "reason": reason,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "blocked": False,
        }

    def resolve_engine(
        self,
        *,
        engine_key: str | None = None,
        model: str | None = None,
        messages: Sequence[Message] = (),
        agent: str = "simple",
        task_type: str | None = None,
        model_override: bool = False,
    ) -> tuple[InferenceEngine, str]:
        target_model, _ = self._select_model_for_task(
            messages, model=model, agent=agent, task_type=task_type, model_override=model_override
        )
        key = engine_key or self._config.engine.default

        if not engine_key and "/" in target_model:
            prefix = target_model.split("/", 1)[0].lower()
            if prefix == "ollama":
                key = "ollama"
                target_model = target_model.split("/", 1)[1]
            elif prefix in {"google", "openai", "anthropic", "gemini", "claude", "codex"}:
                prov, _ = resolve_cloud_provider(target_model)
                if prov in SUPPORTED_CLOUD_PROVIDERS:
                    key = "cloud"
            else:
                resolve_cloud_provider(target_model)

        # Strict offline-only, disabled-provider & privacy consent protection
        intel = self._config.intelligence
        if key == "cloud":
            prov, _ = resolve_cloud_provider(target_model)
            if self._connectivity is not None:
                allowed, deny_reason = self._connectivity.is_cloud_allowed(prov)
            elif intel.offline_only:
                allowed, deny_reason = False, "offline_only"
            elif not intel.enabled_providers.get(prov, True):
                allowed, deny_reason = False, f"provider_disabled:{prov}"
            else:
                allowed, deny_reason = True, "ok"

            if allowed:
                missing_consent = self._missing_cloud_consent(messages, task_type=task_type)
                if missing_consent:
                    allowed = False
                    deny_reason = f"privacy_consent_required:{','.join(missing_consent)}"

            if not allowed:
                if not intel.auto_fallback_local:
                    raise OfflineModeError(
                        f"Cloud request blocked ({deny_reason}) and auto_fallback_local is disabled."
                    )
                if not (
                    model_override
                    or deny_reason.startswith("privacy_consent_required")
                    or intel.offline_only
                    or deny_reason == "internet_unavailable"
                ):
                    route_key = self._infer_route_key(messages, task_type=task_type)
                    next_cloud = self._first_eligible_cloud_candidate(
                        messages,
                        exclude_provider=prov,
                        exclude_model=target_model,
                        route_key=route_key,
                        task_type=task_type,
                    )
                    if next_cloud:
                        self._emit(
                            EventType.MODEL_ROUTED,
                            {
                                "requested_model": target_model,
                                "selected_model": next_cloud,
                                "selected_engine": "cloud",
                                "fallback_used": True,
                                "reason": deny_reason,
                            },
                        )
                        return self._get_or_create_engine("cloud"), next_cloud
                self._emit(
                    EventType.MODEL_ROUTED,
                    {
                        "requested_model": target_model,
                        "selected_model": intel.fallback_model,
                        "selected_engine": "ollama",
                        "fallback_used": True,
                        "reason": deny_reason,
                    },
                )
                return self._get_or_create_engine("ollama"), intel.fallback_model

        if key in self._engines:
            eng = self._engines[key]
            if isinstance(eng, MultiEngine):
                return eng.route(messages, model=target_model, task_type=task_type or "", agent=agent)
            return eng, target_model

        return self._get_or_create_engine(key), target_model

        return self._get_or_create_engine(key), target_model

    def _check_budget(self, engine_key: str) -> None:
        budget = self._config.telemetry.monthly_budget_usd
        if engine_key != "cloud" or budget <= 0 or self._telemetry is None:
            return
        spent = self._telemetry.monthly_cloud_spend()
        if spent >= budget:
            raise BudgetExceededError(
                f"Monthly cloud budget (${budget:.2f}) exceeded (current spend: ${spent:.4f})."
            )

    def _emit(self, event_type: EventType, payload: dict[str, Any]) -> None:
        if self._bus is not None:
            self._bus.publish(event_type, payload)

    def _record_telemetry(
        self,
        *,
        model_id: str,
        engine: str,
        agent: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_seconds: float,
        ttft: float,
        is_streaming: bool,
        itl_samples_ms: list[float] | None = None,
    ) -> dict[str, Any]:
        total_tokens = prompt_tokens + completion_tokens
        cost_usd, saved_usd = compute_cost_usd(model_id, engine, prompt_tokens, completion_tokens)
        flops = estimate_flops(model_id, prompt_tokens, completion_tokens)
        itl = compute_itl_stats(itl_samples_ms or [])
        tps = (completion_tokens / latency_seconds) if latency_seconds > 0 else 0.0

        # Strictly report `none` for energy unless real probe telemetry is supplied.
        energy_j = 0.0
        power_w = 0.0
        energy_method = "none"
        if self._config.telemetry.allow_energy_estimates and latency_seconds > 0 and engine != "cloud":
            power_w = 25.0
            energy_j = round(power_w * latency_seconds, 3)
            energy_method = "tdp_estimate"

        rec = TelemetryRecord(
            model_id=model_id,
            engine=engine,
            agent=agent,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_seconds=round(latency_seconds, 4),
            ttft=round(ttft, 4),
            cost_usd=cost_usd,
            energy_joules=energy_j,
            power_watts=power_w,
            energy_method=energy_method,
            throughput_tok_per_sec=round(tps, 2),
            mean_itl_ms=itl["mean_itl_ms"],
            p95_itl_ms=itl["p95_itl_ms"],
            estimated_flops=flops,
            is_streaming=is_streaming,
            metadata={"itl_stats": itl, "estimated_savings_usd": saved_usd},
        )
        if self._telemetry is not None:
            self._telemetry.record(rec)

        return {
            "model": model_id,
            "engine": engine,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "latency_seconds": rec.latency_seconds,
            "ttft": rec.ttft,
            "throughput_tok_per_sec": rec.throughput_tok_per_sec,
            "cost_usd": cost_usd,
            "estimated_savings_usd": saved_usd,
            "energy_joules": energy_j,
            "energy_method": energy_method,
            "estimated_flops": flops,
            "itl": itl,
        }

    def _run_local_sync(
        self,
        eng: InferenceEngine,
        safe_messages: Sequence[Message],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None,
        call_kwargs: dict[str, Any],
    ) -> tuple[dict[str, Any], str, bool]:
        """Run local Ollama with bounded concurrency, single-model eviction & CPU fallback."""
        with self._local_guard.acquire_sync():
            self._local_guard.prepare_model(eng, model)
            run_kwargs = dict(call_kwargs)
            live_mem = detect_live_resources(include_gpu=False)
            run_kwargs.setdefault("keep_alive", getattr(self._config.engine, "keep_alive", "120s"))
            run_kwargs.setdefault(
                "num_ctx",
                effective_ollama_num_ctx(
                    self._config.engine.num_ctx, self._hardware, live_mem.get("ram_available_gb")
                ),
            )
            force_cpu, _ = self._local_guard.decide_compute_device()
            if force_cpu and "num_gpu" not in run_kwargs:
                run_kwargs["num_gpu"] = 0
                device = "cpu"
                cpu_fb = True
            else:
                device = "gpu" if run_kwargs.get("num_gpu", 1) != 0 else "cpu"
                cpu_fb = False

            try:
                raw = eng.generate(
                    safe_messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    **run_kwargs,
                )
                return raw, device, cpu_fb
            except EngineConnectionError as exc:
                if (
                    self._config.engine.allow_cpu_fallback
                    and run_kwargs.get("num_gpu") != 0
                    and is_gpu_oom_error(exc)
                ):
                    run_kwargs["num_gpu"] = 0
                    raw = eng.generate(
                        safe_messages,
                        model=model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        **run_kwargs,
                    )
                    return raw, "cpu", True
                raise

    @staticmethod
    def _is_ollama_model_not_found(exc: Exception) -> bool:
        msg = str(exc).lower()
        return "404" in msg and "not found" in msg

    def _resolve_installed_ollama_fallback(
        self,
        eng: InferenceEngine,
        missing_model: str,
        *,
        model_override: bool,
    ) -> tuple[str | None, list[str]]:
        installed: list[str] = []
        list_fn = getattr(eng, "list_models", None)
        if callable(list_fn):
            try:
                installed = [str(m) for m in list_fn() if str(m).strip()]
            except Exception:  # noqa: BLE001
                installed = []
        if model_override:
            return None, installed
        candidates = [m for m in installed if "embed" not in m.lower()] or installed
        pref = str(self._config.intelligence.default_model or "").strip()
        if pref and pref != missing_model:
            for m in candidates:
                if m == pref or m.startswith(f"{pref}:"):
                    return m, installed
        for m in candidates:
            if m != missing_model:
                return m, installed
        return None, installed

    def _eligible_cloud_candidates(
        self,
        messages: Sequence[Message],
        *,
        exclude_provider: str = "",
        exclude_model: str = "",
        route_key: str = "general",
        task_type: str | None = None,
    ) -> list[str]:
        """Ordered authorized cloud fallbacks across configured providers (Google -> OpenAI -> Claude)."""
        intel = self._config.intelligence
        if intel.offline_only:
            return []
        if self._connectivity is not None and not self._connectivity.check_internet():
            return []
        if self._missing_cloud_consent(messages, task_type=task_type):
            return []

        by_prio = {
            "google": "google/gemini-4-neon"
            if route_key in {"complex", "research", "deep_research", "planning", "security_research"}
            else "google/gemini-4-hydrogen",
            "openai": "openai/gpt-6.3-astra"
            if route_key in {"complex", "research", "deep_research", "planning", "security_research"}
            else ("openai/gpt-6.1-terra" if route_key == "vision" else "openai/gpt-6.2-sol"),
            "anthropic": "anthropic/claude-opus-5-5"
            if route_key in {"complex", "deep_research", "planning", "security_research"}
            else "anthropic/claude-sonnet-5-5",
        }
        ordered: list[str] = []
        for cand in intel.route_fallbacks.get(route_key, []):
            if "/" in cand and cand not in ordered:
                ordered.append(cand)
        for prov in intel.provider_priority:
            p = prov.strip().lower()
            if p in by_prio and by_prio[p] not in ordered:
                ordered.append(by_prio[p])

        out: list[str] = []
        for cand in ordered:
            if cand == exclude_model:
                continue
            try:
                prov, _ = resolve_cloud_provider(cand)
            except EngineConnectionError:
                continue
            if prov == exclude_provider:
                continue
            if not intel.enabled_providers.get(prov, prov in {"google", "openai"}):
                continue
            if not self._credentials.get_cloud_key(prov):
                continue
            out.append(cand)
        return out

    def _first_eligible_cloud_candidate(
        self,
        messages: Sequence[Message],
        *,
        exclude_provider: str = "",
        exclude_model: str = "",
        route_key: str = "general",
        task_type: str | None = None,
    ) -> str | None:
        cands = self._eligible_cloud_candidates(
            messages,
            exclude_provider=exclude_provider,
            exclude_model=exclude_model,
            route_key=route_key,
            task_type=task_type,
        )
        return cands[0] if cands else None

    def _prepare_call_params(
        self,
        route_key: str,
        max_tokens: int,
        kwargs: dict[str, Any],
        *,
        target_model: str = "",
    ) -> tuple[int, dict[str, Any], str]:
        intel = self._config.intelligence
        call_kw = dict(kwargs)
        explicit_style = call_kw.pop("response_style", None)
        eff_style = normalize_response_style(
            explicit_style or ("brief" if intel.short_response_mode else intel.response_style)
        )
        eff_max = int(max_tokens)
        if eff_style == "brief" and route_key not in {
            "complex",
            "deep_research",
            "research",
            "planning",
        }:
            eff_max = min(eff_max, 256)
        elif eff_style == "detailed":
            eff_max = max(eff_max, 1536)

        if "reasoning_effort" not in call_kw:
            effort = (
                (
                    str(call_kw.get("thinking_level") or "")
                    or intel.route_reasoning.get(route_key)
                    or intel.reasoning_effort
                )
                .strip()
                .lower()
            )
            if not effort and target_model.startswith("google/gemini-4"):
                # Automatic Gemini 4 thinking depth: LOW for Hydrogen routine work, HIGH for complex Neon
                effort = (
                    "low" if "hydrogen" in target_model else _DEFAULT_ROUTE_THINKING.get(route_key, "medium")
                )
            if effort == "minimal" and "gemini-4" in target_model:
                effort = "low"
            if effort:
                call_kw["reasoning_effort"] = effort
        return eff_max, call_kw, eff_style

    @staticmethod
    def _cache_key(model: str, messages: Sequence[Message], temperature: float, max_tokens: int) -> str:
        raw = json.dumps(
            {
                "model": model,
                "msgs": [(m.role.value, m.content) for m in messages],
                "temp": round(float(temperature), 2),
                "max": int(max_tokens),
            },
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _run_local_sync_with_404_fallback(
        self,
        eng: InferenceEngine,
        safe_messages: Sequence[Message],
        *,
        target_model: str,
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None,
        call_kwargs: dict[str, Any],
        model_override: bool,
        fallback_used: bool,
    ) -> tuple[dict[str, Any], str, bool, str, bool]:
        try:
            raw, execution_device, cpu_fallback_used = self._run_local_sync(
                eng,
                safe_messages,
                model=target_model,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                call_kwargs=call_kwargs,
            )
            return raw, execution_device, cpu_fallback_used, target_model, fallback_used
        except EngineConnectionError as exc:
            if not self._is_ollama_model_not_found(exc):
                raise
            alt_model, installed = self._resolve_installed_ollama_fallback(
                eng, target_model, model_override=model_override
            )
            if not alt_model:
                hint = ", ".join(installed) if installed else "none installed"
                raise EngineConnectionError(
                    f"Ollama model {target_model!r} is not installed. "
                    f"Run 'ollama pull {target_model}' or choose an installed model ({hint})."
                ) from exc
            self._emit(
                EventType.MODEL_ROUTED,
                {
                    "requested_model": target_model,
                    "selected_model": alt_model,
                    "selected_engine": "ollama",
                    "fallback_used": True,
                    "reason": f"local_model_not_found:{target_model}",
                },
            )
            raw, execution_device, cpu_fallback_used = self._run_local_sync(
                eng,
                safe_messages,
                model=alt_model,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                call_kwargs=call_kwargs,
            )
            return raw, execution_device, cpu_fallback_used, alt_model, True

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        engine: str | None = None,
        agent: str = "simple",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        task_type: str | None = None,
        model_override: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        pre_fallback = self.preview_route(
            messages=messages,
            model=model,
            engine=engine,
            agent=agent,
            task_type=task_type,
            model_override=model_override,
        )
        eng, target_model = self.resolve_engine(
            engine_key=engine,
            model=model,
            messages=messages,
            agent=agent,
            task_type=task_type,
            model_override=model_override,
        )
        self._check_budget(eng.engine_id)
        safe_messages = self._guardrails.prepare_messages(messages)
        route_key = self._infer_route_key(safe_messages, task_type=task_type)
        eff_max_tokens, call_kwargs, eff_style = self._prepare_call_params(
            route_key, max_tokens, kwargs, target_model=target_model
        )
        opt_ctx = optimize_messages(
            safe_messages,
            max_context_tokens=self._config.intelligence.context_max_tokens,
            response_style=eff_style,
            include_style_hint=eff_style in {"brief", "detailed"},
        )
        safe_messages = opt_ctx.messages
        use_cache = bool(call_kwargs.pop("use_cache", False)) or (
            route_key in {"classification", "knowledge_retrieval"} and temperature <= 0.2 and not tools
        )
        if use_cache and not tools:
            ck = self._cache_key(target_model, safe_messages, temperature, eff_max_tokens)
            with self._perf_lock:
                hit = self._response_cache.get(ck)
                if hit and (time.monotonic() - hit[0]) < self._cache_ttl_seconds:
                    self._response_cache.move_to_end(ck)
                    self._perf["cache_hits"] += 1
                    cached = dict(hit[1])
                    cached["cache_hit"] = True
                    return cached
                self._perf["cache_misses"] += 1
        else:
            ck = ""

        self._emit(
            EventType.INFERENCE_START,
            {"engine": eng.engine_id, "model": target_model, "agent": agent, "streaming": False},
        )
        start = time.perf_counter()
        fallback_used = bool(pre_fallback.get("fallback_used"))
        fallback_chain: list[dict[str, Any]] = []
        cpu_fallback_used = False
        execution_device = "cloud" if eng.engine_id == "cloud" else "gpu"
        self._bump_perf("model_calls", 1)

        try:
            if eng.engine_id == "ollama":
                (
                    raw,
                    execution_device,
                    cpu_fallback_used,
                    target_model,
                    fallback_used,
                ) = self._run_local_sync_with_404_fallback(
                    eng,
                    safe_messages,
                    target_model=target_model,
                    temperature=temperature,
                    max_tokens=eff_max_tokens,
                    tools=tools,
                    call_kwargs=call_kwargs,
                    model_override=model_override,
                    fallback_used=fallback_used,
                )
            else:
                raw = eng.generate(
                    safe_messages,
                    model=target_model,
                    temperature=temperature,
                    max_tokens=eff_max_tokens,
                    tools=tools,
                    **call_kwargs,
                )
        except (EngineConnectionError, MissingCredentialError) as exc:
            self._bump_perf("api_failures", 1)
            fail_type = getattr(exc, "error_type", "error")
            failed_prov = getattr(exc, "provider", "") or (
                resolve_cloud_provider(target_model)[0] if eng.engine_id == "cloud" else eng.engine_id
            )
            fallback_chain.append(
                {
                    "model": target_model,
                    "provider": failed_prov,
                    "error_type": fail_type,
                    "error": str(exc)[:180],
                }
            )
            if (
                eng.engine_id == "cloud"
                and not self._config.intelligence.offline_only
                and self._config.intelligence.auto_fallback_local
            ):
                recovered = False
                cloud_cands = self._eligible_cloud_candidates(
                    safe_messages,
                    exclude_provider=failed_prov,
                    exclude_model=target_model,
                    route_key=route_key,
                    task_type=task_type,
                )
                for cand_model in cloud_cands:
                    cand_prov = resolve_cloud_provider(cand_model)[0]
                    try:
                        self._bump_perf("model_calls", 1)
                        self._bump_perf("fallbacks", 1)
                        self._emit(
                            EventType.MODEL_ROUTED,
                            {
                                "requested_model": target_model,
                                "selected_model": cand_model,
                                "selected_engine": "cloud",
                                "fallback_used": True,
                                "reason": f"{fail_type}:{exc}",
                            },
                        )
                        raw = eng.generate(
                            safe_messages,
                            model=cand_model,
                            temperature=temperature,
                            max_tokens=eff_max_tokens,
                            tools=tools,
                            **call_kwargs,
                        )
                        target_model = cand_model
                        fallback_used = True
                        recovered = True
                        break
                    except (EngineConnectionError, MissingCredentialError) as exc2:
                        self._bump_perf("api_failures", 1)
                        fallback_chain.append(
                            {
                                "model": cand_model,
                                "provider": cand_prov,
                                "error_type": getattr(exc2, "error_type", "error"),
                                "error": str(exc2)[:180],
                            }
                        )
                if not recovered:
                    eng = self._get_or_create_engine("ollama")
                    fallback_model = self._config.intelligence.fallback_model
                    fallback_used = True
                    self._bump_perf("model_calls", 1)
                    self._bump_perf("fallbacks", 1)
                    self._emit(
                        EventType.MODEL_ROUTED,
                        {
                            "requested_model": target_model,
                            "selected_model": fallback_model,
                            "selected_engine": "ollama",
                            "fallback_used": True,
                            "reason": str(exc),
                        },
                    )
                    target_model = fallback_model
                    (
                        raw,
                        execution_device,
                        cpu_fallback_used,
                        target_model,
                        fallback_used,
                    ) = self._run_local_sync_with_404_fallback(
                        eng,
                        safe_messages,
                        target_model=target_model,
                        temperature=temperature,
                        max_tokens=eff_max_tokens,
                        tools=tools,
                        call_kwargs=call_kwargs,
                        model_override=False,
                        fallback_used=fallback_used,
                    )
            else:
                raise
        elapsed = time.perf_counter() - start

        raw_content = str(raw.get("content", "") or "")
        inspected = self._guardrails.inspect_output(raw_content) if raw_content else ""
        usage = raw.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        final_model = str(raw.get("model") or target_model)
        provider_name = resolve_cloud_provider(final_model)[0] if eng.engine_id == "cloud" else eng.engine_id

        telemetry = self._record_telemetry(
            model_id=final_model,
            engine=str(raw.get("engine") or eng.engine_id),
            agent=agent,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_seconds=elapsed,
            ttft=elapsed,
            is_streaming=False,
        )
        self._record_latency_perf(
            latency_s=elapsed,
            ttft_s=elapsed,
            tps=float(telemetry.get("throughput_tok_per_sec") or 0.0),
            context_tokens=opt_ctx.optimized_tokens,
            compressed_turns=opt_ctx.compressed_turns,
        )
        if fallback_chain:
            self._bump_perf("retries", len(fallback_chain))
        telemetry["fallback_used"] = fallback_used
        telemetry["fallback_chain"] = fallback_chain
        telemetry["cpu_fallback_used"] = cpu_fallback_used
        telemetry["execution_device"] = execution_device
        telemetry["provider"] = provider_name
        telemetry["cache_hit"] = False
        telemetry["context_tokens"] = opt_ctx.optimized_tokens
        telemetry["original_context_tokens"] = opt_ctx.original_tokens
        telemetry["compressed_turns"] = opt_ctx.compressed_turns
        telemetry["response_style"] = eff_style
        if call_kwargs.get("reasoning_effort"):
            telemetry["thinking_level"] = str(call_kwargs["reasoning_effort"])
        self._emit(EventType.INFERENCE_END, telemetry)

        result_payload = {
            **raw,
            "content": inspected,
            "engine": eng.engine_id,
            "provider": provider_name,
            "model": final_model,
            "fallback_used": fallback_used,
            "fallback_chain": fallback_chain,
            "cpu_fallback_used": cpu_fallback_used,
            "execution_device": execution_device,
            "cache_hit": False,
            "telemetry": telemetry,
        }
        if ck and inspected and not tools:
            with self._perf_lock:
                self._response_cache[ck] = (time.monotonic(), dict(result_payload))
                while len(self._response_cache) > self._cache_max_entries:
                    self._response_cache.popitem(last=False)
        return result_payload

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str | None = None,
        engine: str | None = None,
        agent: str = "simple",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        task_type: str | None = None,
        model_override: bool = False,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        pre_fallback = self.preview_route(
            messages=messages,
            model=model,
            engine=engine,
            agent=agent,
            task_type=task_type,
            model_override=model_override,
        )
        stream_fallback_used = bool(pre_fallback.get("fallback_used"))
        eng, target_model = self.resolve_engine(
            engine_key=engine,
            model=model,
            messages=messages,
            agent=agent,
            task_type=task_type,
            model_override=model_override,
        )
        self._check_budget(eng.engine_id)
        safe_messages = self._guardrails.prepare_messages(messages)
        route_key = self._infer_route_key(safe_messages, task_type=task_type)
        eff_max_tokens, call_kwargs, eff_style = self._prepare_call_params(
            route_key, max_tokens, kwargs, target_model=target_model
        )
        opt_ctx = optimize_messages(
            safe_messages,
            max_context_tokens=self._config.intelligence.context_max_tokens,
            response_style=eff_style,
            include_style_hint=eff_style in {"brief", "detailed"},
        )
        safe_messages = opt_ctx.messages

        self._emit(
            EventType.INFERENCE_START,
            {"engine": eng.engine_id, "model": target_model, "agent": agent, "streaming": True},
        )

        start = time.perf_counter()
        first_token_at: float | None = None
        last_token_at: float | None = None
        itl_samples_ms: list[float] = []
        accumulated = ""
        emitted_len = 0
        last_usage: dict[str, int] = {}

        async def _iter_local_guarded(
            local_eng: InferenceEngine, local_model: str
        ) -> AsyncIterator[StreamChunk]:
            nonlocal stream_cpu_fallback, execution_device
            async with self._local_guard.acquire_async():
                self._local_guard.prepare_model(local_eng, local_model)
                run_kwargs = dict(kwargs)
                live_mem = detect_live_resources(include_gpu=False)
                run_kwargs.setdefault("keep_alive", getattr(self._config.engine, "keep_alive", "120s"))
                run_kwargs.setdefault(
                    "num_ctx",
                    effective_ollama_num_ctx(
                        self._config.engine.num_ctx, self._hardware, live_mem.get("ram_available_gb")
                    ),
                )
                force_cpu, _ = self._local_guard.decide_compute_device()
                if force_cpu and "num_gpu" not in run_kwargs:
                    run_kwargs["num_gpu"] = 0
                    execution_device = "cpu"
                    stream_cpu_fallback = True
                try:
                    async for c in local_eng.stream_full(
                        safe_messages,
                        model=local_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        **run_kwargs,
                    ):
                        yield c
                except EngineConnectionError as oom_exc:
                    if (
                        self._config.engine.allow_cpu_fallback
                        and run_kwargs.get("num_gpu") != 0
                        and is_gpu_oom_error(oom_exc)
                    ):
                        run_kwargs["num_gpu"] = 0
                        execution_device = "cpu"
                        stream_cpu_fallback = True
                        async for c in local_eng.stream_full(
                            safe_messages,
                            model=local_model,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            tools=tools,
                            **run_kwargs,
                        ):
                            yield c
                    else:
                        raise

        stream_cpu_fallback = False
        execution_device = "cloud" if eng.engine_id == "cloud" else "gpu"

        async def _iter_local_with_404_fallback(
            local_eng: InferenceEngine, initial_model: str, *, allow_fallback: bool
        ) -> AsyncIterator[StreamChunk]:
            nonlocal target_model, stream_fallback_used
            try:
                async for c in _iter_local_guarded(local_eng, initial_model):
                    yield c
            except EngineConnectionError as exc:
                if not self._is_ollama_model_not_found(exc) or first_token_at is not None:
                    raise
                alt_model, installed = self._resolve_installed_ollama_fallback(
                    local_eng,
                    initial_model,
                    model_override=not allow_fallback,
                )
                if not alt_model:
                    hint = ", ".join(installed) if installed else "none installed"
                    raise EngineConnectionError(
                        f"Ollama model {initial_model!r} is not installed. "
                        f"Run 'ollama pull {initial_model}' or choose an installed model ({hint})."
                    ) from exc
                target_model = alt_model
                stream_fallback_used = True
                self._emit(
                    EventType.MODEL_ROUTED,
                    {
                        "requested_model": initial_model,
                        "selected_model": alt_model,
                        "selected_engine": "ollama",
                        "fallback_used": True,
                        "reason": f"local_model_not_found:{initial_model}",
                    },
                )
                async for c in _iter_local_guarded(local_eng, alt_model):
                    yield c

        async def _iter_with_fallback() -> AsyncIterator[StreamChunk]:
            nonlocal eng, target_model, stream_fallback_used, execution_device
            self._bump_perf("model_calls", 1)
            try:
                if eng.engine_id == "ollama":
                    async for c in _iter_local_with_404_fallback(
                        eng, target_model, allow_fallback=not model_override
                    ):
                        yield c
                else:
                    async for c in eng.stream_full(
                        safe_messages,
                        model=target_model,
                        temperature=temperature,
                        max_tokens=eff_max_tokens,
                        tools=tools,
                        **call_kwargs,
                    ):
                        yield c
            except (EngineConnectionError, MissingCredentialError) as exc:
                self._bump_perf("api_failures", 1)
                if (
                    eng.engine_id == "cloud"
                    and not self._config.intelligence.offline_only
                    and self._config.intelligence.auto_fallback_local
                    and first_token_at is None
                ):
                    failed_prov = getattr(exc, "provider", "") or resolve_cloud_provider(target_model)[0]
                    cloud_cands = self._eligible_cloud_candidates(
                        safe_messages,
                        exclude_provider=failed_prov,
                        exclude_model=target_model,
                        route_key=route_key,
                        task_type=task_type,
                    )
                    recovered = False
                    for cand_model in cloud_cands:
                        try:
                            self._bump_perf("model_calls", 1)
                            self._bump_perf("fallbacks", 1)
                            self._bump_perf("retries", 1)
                            target_model = cand_model
                            stream_fallback_used = True
                            self._emit(
                                EventType.MODEL_ROUTED,
                                {
                                    "selected_model": cand_model,
                                    "selected_engine": "cloud",
                                    "fallback_used": True,
                                    "reason": str(exc),
                                },
                            )
                            async for c in eng.stream_full(
                                safe_messages,
                                model=cand_model,
                                temperature=temperature,
                                max_tokens=eff_max_tokens,
                                tools=tools,
                                **call_kwargs,
                            ):
                                yield c
                            recovered = True
                            break
                        except (EngineConnectionError, MissingCredentialError):
                            self._bump_perf("api_failures", 1)
                    if not recovered:
                        eng = self._get_or_create_engine("ollama")
                        target_model = self._config.intelligence.fallback_model
                        stream_fallback_used = True
                        execution_device = "gpu"
                        self._bump_perf("model_calls", 1)
                        self._bump_perf("fallbacks", 1)
                        self._bump_perf("retries", 1)
                        self._emit(
                            EventType.MODEL_ROUTED,
                            {
                                "selected_model": target_model,
                                "selected_engine": "ollama",
                                "fallback_used": True,
                                "reason": str(exc),
                            },
                        )
                        async for c in _iter_local_with_404_fallback(eng, target_model, allow_fallback=True):
                            yield c
                else:
                    raise

        async for chunk in _iter_with_fallback():
            now = time.perf_counter()
            if chunk.content:
                if first_token_at is None:
                    first_token_at = now
                elif last_token_at is not None:
                    itl_samples_ms.append((now - last_token_at) * 1000.0)
                last_token_at = now
                accumulated += chunk.content

                if chunk.finish_reason is None:
                    partial_match = _PARTIAL_SECRET_RE.search(accumulated)
                    hold = len(partial_match.group(0)) if partial_match else 0
                    safe_window = accumulated[:-hold] if hold else accumulated
                    inspected_window = self._guardrails.inspect_output(safe_window) if safe_window else ""
                    delta = inspected_window[emitted_len:] if len(inspected_window) > emitted_len else ""
                    emitted_len += len(delta)
                    accumulated = inspected_window + (accumulated[-hold:] if hold else "")
                    chunk.content = delta

            if chunk.usage:
                last_usage = chunk.usage

            if chunk.finish_reason is not None:
                inspected_full = self._guardrails.inspect_output(accumulated) if accumulated else ""
                chunk.content = inspected_full[emitted_len:] if len(inspected_full) > emitted_len else ""
                emitted_len = len(inspected_full)

                elapsed = time.perf_counter() - start
                ttft = (first_token_at - start) if first_token_at is not None else elapsed
                prompt_tokens = int(last_usage.get("prompt_tokens") or 0)
                completion_tokens = int(last_usage.get("completion_tokens") or 0)
                if completion_tokens == 0 and inspected_full:
                    completion_tokens = max(1, len(inspected_full.split()))
                telemetry = self._record_telemetry(
                    model_id=chunk.model or target_model,
                    engine=eng.engine_id,
                    agent=agent,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_seconds=elapsed,
                    ttft=ttft,
                    is_streaming=True,
                    itl_samples_ms=itl_samples_ms,
                )
                self._record_latency_perf(
                    latency_s=elapsed,
                    ttft_s=ttft,
                    tps=float(telemetry.get("throughput_tok_per_sec") or 0.0),
                    context_tokens=opt_ctx.optimized_tokens,
                    compressed_turns=opt_ctx.compressed_turns,
                )
                telemetry["fallback_used"] = stream_fallback_used
                telemetry["cpu_fallback_used"] = stream_cpu_fallback
                telemetry["execution_device"] = execution_device
                telemetry["provider"] = (
                    resolve_cloud_provider(chunk.model or target_model)[0]
                    if eng.engine_id == "cloud"
                    else eng.engine_id
                )
                telemetry["context_tokens"] = opt_ctx.optimized_tokens
                telemetry["original_context_tokens"] = opt_ctx.original_tokens
                telemetry["compressed_turns"] = opt_ctx.compressed_turns
                telemetry["response_style"] = eff_style
                if call_kwargs.get("reasoning_effort"):
                    telemetry["thinking_level"] = str(call_kwargs["reasoning_effort"])
                chunk.metadata["telemetry"] = telemetry
                chunk.metadata["fallback_used"] = stream_fallback_used
                chunk.metadata["cpu_fallback_used"] = stream_cpu_fallback
                chunk.metadata["execution_device"] = execution_device
                chunk.metadata["provider"] = telemetry["provider"]
                self._emit(EventType.INFERENCE_END, telemetry)

            if chunk.content or chunk.tool_calls or chunk.finish_reason is not None:
                yield chunk
