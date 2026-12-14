"""Unified InferencePipeline guaranteeing guardrails, events, budget checks, and telemetry (F042, F047)."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.types import Message, StreamChunk, TelemetryRecord
from jarvis.engines.base import InferenceEngine
from jarvis.engines.catalog import get_engine_instance
from jarvis.engines.cloud import resolve_cloud_provider
from jarvis.engines.routing import MultiEngine
from jarvis.observability.telemetry import (
    TelemetryStore,
    compute_cost_usd,
    compute_itl_stats,
    estimate_flops,
)
from jarvis.security.guardrails import GuardrailsEngine


class BudgetExceededError(RuntimeError):
    """Raised when configured monthly cloud budget has been exhausted."""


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

    def register_engine(self, key: str, engine: InferenceEngine) -> None:
        """Register or replace an active engine instance."""
        self._engines[key] = engine

    def resolve_engine(
        self,
        *,
        engine_key: str | None = None,
        model: str | None = None,
    ) -> tuple[InferenceEngine, str]:
        target_model = model or self._config.intelligence.default_model
        key = engine_key or self._config.engine.default

        if not engine_key and "/" in target_model:
            prov, _ = resolve_cloud_provider(target_model)
            if prov in {"openai", "anthropic", "google", "openrouter", "deepseek", "minimax", "nim"}:
                key = "cloud"

        if key in self._engines:
            eng = self._engines[key]
            if isinstance(eng, MultiEngine):
                return eng.route([], model=target_model)
            return eng, target_model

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
        return eng, target_model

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
        **kwargs: Any,
    ) -> dict[str, Any]:
        eng, target_model = self.resolve_engine(engine_key=engine, model=model)
        self._check_budget(eng.engine_id)
        safe_messages = self._guardrails.prepare_messages(messages)

        self._emit(
            EventType.INFERENCE_START,
            {"engine": eng.engine_id, "model": target_model, "agent": agent, "streaming": False},
        )
        start = time.perf_counter()
        raw = eng.generate(
            safe_messages,
            model=target_model,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            **kwargs,
        )
        elapsed = time.perf_counter() - start

        raw_content = str(raw.get("content", "") or "")
        inspected = self._guardrails.inspect_output(raw_content) if raw_content else ""
        usage = raw.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)

        telemetry = self._record_telemetry(
            model_id=str(raw.get("model") or target_model),
            engine=str(raw.get("engine") or eng.engine_id),
            agent=agent,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_seconds=elapsed,
            ttft=elapsed,
            is_streaming=False,
        )
        self._emit(EventType.INFERENCE_END, telemetry)

        return {
            **raw,
            "content": inspected,
            "engine": eng.engine_id,
            "model": str(raw.get("model") or target_model),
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
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        eng, target_model = self.resolve_engine(engine_key=engine, model=model)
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

        async for chunk in eng.stream_full(
            safe_messages,
            model=target_model,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            **kwargs,
        ):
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
                chunk.metadata["telemetry"] = telemetry
                self._emit(EventType.INFERENCE_END, telemetry)

            if chunk.content or chunk.tool_calls or chunk.finish_reason is not None:
                yield chunk
