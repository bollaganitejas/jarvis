"""Unified InferencePipeline guaranteeing guardrails, events, budget checks, and telemetry (F042, F047)."""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_hardware
from jarvis.core.types import HardwareInfo, Message, Role, StreamChunk, TelemetryRecord
from jarvis.engines.base import EngineConnectionError, InferenceEngine, MissingCredentialError
from jarvis.engines.catalog import get_engine_instance
from jarvis.engines.cloud import resolve_cloud_provider
from jarvis.engines.resource_guard import LocalInferenceGuard, is_gpu_oom_error
from jarvis.engines.routing import MultiEngine, OfflineModeError, analyze_query_complexity
from jarvis.observability.telemetry import (
    TelemetryStore,
    compute_cost_usd,
    compute_itl_stats,
    estimate_flops,
)
from jarvis.security.guardrails import GuardrailsEngine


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
                num_ctx=self._config.engine.num_ctx,
            )
        else:
            eng = get_engine_instance(key)
        self._engines[key] = eng
        return eng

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
        if agent and agent in intel.per_agent_models:
            return intel.per_agent_models[agent], f"agent_route:{agent}"
        if task_type and task_type in intel.task_routes:
            return intel.task_routes[task_type], f"task_route:{task_type}"
        if self._config.learning.routing_policy == "task" and messages:
            last_user = next((m.content for m in reversed(messages) if m.role.value == "user"), "")
            ctx = analyze_query_complexity(last_user, history_len=len(messages))
            route_key = (
                ctx.query_class
                if ctx.query_class in intel.task_routes
                else (
                    "complex"
                    if ctx.query_class == "analysis" and "complex" in intel.task_routes
                    else ctx.complexity_tier
                )
            )
            if route_key in intel.task_routes:
                return intel.task_routes[route_key], f"auto_task:{route_key}"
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
            prov, _ = resolve_cloud_provider(chosen_model)
            if prov in {"openai", "anthropic", "google", "openrouter", "deepseek", "minimax", "nim"}:
                key = "cloud"
                cloud_provider = prov

        fallback_used = False
        fallback_reason = ""
        if key == "cloud":
            if self._connectivity is not None:
                allowed, deny_reason = self._connectivity.is_cloud_allowed(cloud_provider or "openai")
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
            prov, _ = resolve_cloud_provider(target_model)
            if prov in {"openai", "anthropic", "google", "openrouter", "deepseek", "minimax", "nim"}:
                key = "cloud"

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

        self._emit(
            EventType.INFERENCE_START,
            {"engine": eng.engine_id, "model": target_model, "agent": agent, "streaming": False},
        )
        start = time.perf_counter()
        fallback_used = bool(pre_fallback.get("fallback_used"))
        cpu_fallback_used = False
        execution_device = "cloud" if eng.engine_id == "cloud" else "gpu"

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
                    max_tokens=max_tokens,
                    tools=tools,
                    call_kwargs=kwargs,
                    model_override=model_override,
                    fallback_used=fallback_used,
                )
            else:
                raw = eng.generate(
                    safe_messages,
                    model=target_model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    **kwargs,
                )
        except (EngineConnectionError, MissingCredentialError) as exc:
            # Never perform hidden fallback from local Ollama to cloud! Only cloud -> local allowed.
            if (
                eng.engine_id == "cloud"
                and not self._config.intelligence.offline_only
                and self._config.intelligence.auto_fallback_local
            ):
                eng = self._get_or_create_engine("ollama")
                fallback_model = self._config.intelligence.fallback_model
                fallback_used = True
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
                    max_tokens=max_tokens,
                    tools=tools,
                    call_kwargs=kwargs,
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
        telemetry["fallback_used"] = fallback_used
        telemetry["cpu_fallback_used"] = cpu_fallback_used
        telemetry["execution_device"] = execution_device
        telemetry["provider"] = provider_name
        self._emit(EventType.INFERENCE_END, telemetry)

        return {
            **raw,
            "content": inspected,
            "engine": eng.engine_id,
            "provider": provider_name,
            "model": final_model,
            "fallback_used": fallback_used,
            "cpu_fallback_used": cpu_fallback_used,
            "execution_device": execution_device,
            "telemetry": telemetry,
        }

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
        holdback_chars = 64
        last_usage: dict[str, int] = {}

        async def _iter_local_guarded(
            local_eng: InferenceEngine, local_model: str
        ) -> AsyncIterator[StreamChunk]:
            nonlocal stream_cpu_fallback, execution_device
            async with self._local_guard.acquire_async():
                self._local_guard.prepare_model(local_eng, local_model)
                run_kwargs = dict(kwargs)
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
                        max_tokens=max_tokens,
                        tools=tools,
                        **kwargs,
                    ):
                        yield c
            except (EngineConnectionError, MissingCredentialError) as exc:
                if (
                    eng.engine_id == "cloud"
                    and not self._config.intelligence.offline_only
                    and self._config.intelligence.auto_fallback_local
                    and first_token_at is None
                ):
                    eng = self._get_or_create_engine("ollama")
                    target_model = self._config.intelligence.fallback_model
                    stream_fallback_used = True
                    execution_device = "gpu"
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

                if chunk.finish_reason is None and len(accumulated) > holdback_chars:
                    safe_window = accumulated[:-holdback_chars]
                    inspected_window = self._guardrails.inspect_output(safe_window)
                    delta = inspected_window[emitted_len:] if len(inspected_window) > emitted_len else ""
                    emitted_len += len(delta)
                    accumulated = inspected_window + accumulated[-holdback_chars:]
                    chunk.content = delta
                elif chunk.finish_reason is None:
                    chunk.content = ""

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
                telemetry["fallback_used"] = stream_fallback_used
                telemetry["cpu_fallback_used"] = stream_cpu_fallback
                telemetry["execution_device"] = execution_device
                telemetry["provider"] = (
                    resolve_cloud_provider(chunk.model or target_model)[0]
                    if eng.engine_id == "cloud"
                    else eng.engine_id
                )
                chunk.metadata["telemetry"] = telemetry
                chunk.metadata["fallback_used"] = stream_fallback_used
                chunk.metadata["cpu_fallback_used"] = stream_cpu_fallback
                chunk.metadata["execution_device"] = execution_device
                chunk.metadata["provider"] = telemetry["provider"]
                self._emit(EventType.INFERENCE_END, telemetry)

            if chunk.content or chunk.tool_calls or chunk.finish_reason is not None:
                yield chunk
