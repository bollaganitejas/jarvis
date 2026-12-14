"""Chat completions, SSE streaming, models catalog, savings, system info, and WebSocket chat routes."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from jarvis.api.middleware import authenticate_websocket
from jarvis.api.schemas import (
    ChatCompletionRequest,
    DiagnosticsRecoveryRequest,
    DiagnosticsUnloadRequest,
    ModelActionRequest,
    ProviderCredentialRequest,
    ProviderTestRequest,
    ProviderToggleRequest,
    RoutePreviewRequest,
    RouterUpdateRequest,
    RuntimeModeRequest,
)
from jarvis.core.container import RuntimeContainer
from jarvis.core.hardware import detect_live_resources
from jarvis.core.registry import AgentRegistry, EngineRegistry, ModelRegistry
from jarvis.core.types import AgentContext, Message, Role
from jarvis.engines.base import EngineConnectionError, MissingCredentialError
from jarvis.engines.catalog import (
    BUILTIN_MODELS,
    SUPPORTED_CLOUD_PROVIDERS,
    SUPPORTED_PROVIDERS,
    check_models_health,
    discover_running_engines,
    get_engine_instance,
)
from jarvis.engines.pipeline import BudgetExceededError
from jarvis.engines.provider_discovery import (
    PROVIDER_HEALTH,
    PROVIDER_METADATA,
    check_provider_connection,
    discover_provider_models,
    provider_usage_breakdown,
)
from jarvis.engines.routing import OfflineModeError, classify_fast_local_command
from jarvis.security.guardrails import SecurityBlockError


def _build_messages(raw_messages: list[Any]) -> list[Message]:
    out: list[Message] = []
    for m in raw_messages:
        try:
            role = Role(str(m.role).lower())
        except ValueError:
            role = Role.USER
        out.append(Message(role=role, content=m.content, images=list(m.images or [])))
    return out


def create_chat_router(container: RuntimeContainer) -> APIRouter:
    """Mount chat completions, SSE streaming, models, savings, info & WS chat routes."""
    router = APIRouter(tags=["chat"])

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.1.0",
            "registered_engines": EngineRegistry.keys(),
        }

    @router.get("/v1/info")
    def system_info() -> dict[str, Any]:
        running = discover_running_engines(timeout=0.25)
        hw = container.hardware
        live_hw = detect_live_resources(include_gpu=bool(hw.gpu and hw.gpu.vendor == "nvidia"))
        runtime_status = (
            container.connectivity.status_snapshot()
            if container.connectivity is not None
            else {"status": "online", "offline_only": container.config.intelligence.offline_only}
        )
        return {
            "name": "Jarvis Assistant",
            "version": "0.1.0",
            "default_model": container.config.intelligence.default_model,
            "default_engine": container.config.engine.default,
            "default_provider": container.config.intelligence.provider,
            "active_coding_model": container.config.intelligence.task_routes.get(
                "coding", "qwen2.5-coder:3b"
            ),
            "default_agent": container.config.agent.default,
            "security_profile": container.config.security.profile,
            "guardrail_mode": container.config.security.guardrail_mode,
            "analytics_enabled": container.analytics_service.status()["enabled"],
            "a2a_enabled": container.config.a2a.enabled,
            "runtime_status": runtime_status,
            "offline_only": bool(runtime_status.get("offline_only", False)),
            "hardware": {
                "platform": hw.platform,
                "cpu_brand": hw.cpu_brand,
                "cpu_cores": hw.cpu_count,
                "ram_gb": hw.ram_gb,
                "ram_available_gb": live_hw.get("ram_available_gb"),
                "memory_load_pct": live_hw.get("memory_load_pct"),
                "gpu_name": hw.gpu.name if hw.gpu else None,
                "vram_gb": hw.gpu.vram_gb if hw.gpu else 0.0,
                "gpu_vram_used_gb": live_hw.get("gpu_vram_used_gb"),
                "gpu_utilization_pct": live_hw.get("gpu_utilization_pct"),
            },
            "running_engines": running,
            "available_engines": EngineRegistry.keys(),
            "agents": AgentRegistry.keys(),
            "skills_count": len(container.skill_manager.list_skills()),
        }

    @router.get("/v1/runtime/status")
    def runtime_status(refresh: bool = False) -> dict[str, Any]:
        if container.connectivity is None:
            return {"status": "online", "offline_only": False}
        return container.connectivity.status_snapshot(force_probe=refresh)

    @router.post("/v1/runtime/mode")
    def update_runtime_mode(req: RuntimeModeRequest) -> dict[str, Any]:
        if container.connectivity is None:
            raise HTTPException(status_code=503, detail="Connectivity service unavailable.")
        return container.connectivity.update_mode_settings(
            offline_only=req.offline_only,
            auto_fallback_local=req.auto_fallback_local,
            fallback_model=req.fallback_model,
            cloud_consent=req.cloud_consent,
        )

    @router.post("/v1/runtime/router")
    def update_runtime_router(req: RouterUpdateRequest) -> dict[str, Any]:
        if container.connectivity is None:
            raise HTTPException(status_code=503, detail="Connectivity service unavailable.")
        return container.connectivity.update_routing(
            task_routes=req.task_routes,
            per_agent_models=req.per_agent_models,
            route_fallbacks=req.route_fallbacks,
            route_reasoning=req.route_reasoning,
            provider_priority=req.provider_priority,
            routing_mode=req.routing_mode,
            short_response_mode=req.short_response_mode,
            response_style=req.response_style,
            fast_response_mode=req.fast_response_mode,
            context_max_tokens=req.context_max_tokens,
            reasoning_effort=req.reasoning_effort,
        )

    @router.get("/v1/performance")
    def runtime_performance() -> dict[str, Any]:
        return {
            "pipeline": container.pipeline.performance_snapshot()
            if hasattr(container.pipeline, "performance_snapshot")
            else {},
            "usage": provider_usage_breakdown(container.telemetry_store),
            "project_cache": container.project_cache.stats()
            if getattr(container, "project_cache", None) is not None
            else {},
        }

    @router.post("/v1/runtime/route-preview")
    def preview_runtime_route(req: RoutePreviewRequest) -> dict[str, Any]:
        return container.pipeline.preview_route(
            query=req.prompt,
            model=req.model,
            engine=req.engine,
            agent=req.agent or "simple",
            task_type=req.task_type,
            model_override=req.model_override,
        )

    @router.get("/v1/providers")
    def list_providers() -> dict[str, Any]:
        snap = container.connectivity.status_snapshot() if container.connectivity else {}
        key_status = container.credentials.cloud_key_status()
        enabled_map = dict(snap.get("enabled_providers") or container.config.intelligence.enabled_providers)
        offline_only = bool(snap.get("offline_only", False))
        usage = provider_usage_breakdown(container.telemetry_store)

        providers: list[dict[str, Any]] = []
        for pid in SUPPORTED_PROVIDERS:
            meta = PROVIDER_METADATA.get(pid, {})
            local_only = pid == "ollama"
            has_cred = True if local_only else bool(key_status.get(pid, False))
            enabled = enabled_map.get(pid, pid != "anthropic")
            health_snap = PROVIDER_HEALTH.snapshot(
                pid,
                has_credential=has_cred,
                enabled=bool(enabled),
                offline_only=offline_only and not local_only,
            )
            providers.append(
                {
                    "id": pid,
                    "name": meta.get("name", pid.capitalize()),
                    "local_only": local_only,
                    "enabled": bool(enabled),
                    "has_credential": has_cred,
                    "offline_blocked": False if local_only else offline_only,
                    "auth_method": meta.get("auth_method", "official_api_key"),
                    "auth_note": meta.get("auth_note", ""),
                    "priority": meta.get("priority", 99),
                    **health_snap,
                    "usage": usage["by_provider"].get(pid, {"calls": 0, "tokens": 0, "cost_usd": 0.0}),
                }
            )
        perf = (
            container.pipeline.performance_snapshot()
            if hasattr(container.pipeline, "performance_snapshot")
            else {}
        )
        return {
            "providers": providers,
            "runtime_status": snap,
            "usage_summary": usage,
            "performance": perf,
        }

    @router.get("/v1/providers/usage")
    def providers_usage() -> dict[str, Any]:
        return provider_usage_breakdown(container.telemetry_store)

    @router.post("/v1/providers/{provider_id}/toggle")
    def toggle_provider(provider_id: str, req: ProviderToggleRequest) -> dict[str, Any]:
        if container.connectivity is None:
            raise HTTPException(status_code=503, detail="Connectivity service unavailable.")
        try:
            updated = container.connectivity.set_provider_enabled(provider_id, req.enabled)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "provider_id": provider_id.lower(),
            "enabled": bool(req.enabled),
            "enabled_providers": updated,
        }

    @router.post("/v1/providers/{provider_id}/credentials")
    def set_provider_credentials(provider_id: str, req: ProviderCredentialRequest) -> dict[str, Any]:
        pid = provider_id.strip().lower()
        if pid not in SUPPORTED_CLOUD_PROVIDERS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Provider '{provider_id}' does not accept cloud API keys "
                    f"(supported: {', '.join(SUPPORTED_CLOUD_PROVIDERS)})."
                ),
            )
        if not req.api_key.strip():
            raise HTTPException(status_code=400, detail="Official API key cannot be empty.")
        container.credentials.set_cloud_key(pid, req.api_key.strip())
        return {"provider_id": pid, "configured": True}

    @router.post("/v1/providers/{provider_id}/test")
    def test_provider(provider_id: str, req: ProviderTestRequest | None = None) -> dict[str, Any]:
        return check_provider_connection(
            provider_id,
            credentials=container.credentials,
            connectivity=container.connectivity,
            ollama_host=container.config.engine.host,
            test_model=req.test_model if req is not None else None,
        )

    @router.post("/v1/providers/{provider_id}/discover")
    def discover_models_for_provider(provider_id: str) -> dict[str, Any]:
        pid = provider_id.strip().lower()
        if pid not in SUPPORTED_PROVIDERS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported provider '{provider_id}'. "
                    f"Supported providers: {', '.join(SUPPORTED_PROVIDERS)}."
                ),
            )
        if pid != "ollama" and container.connectivity is not None and container.connectivity.offline_only:
            raise HTTPException(
                status_code=503,
                detail=f"Cloud model discovery for '{pid}' is blocked in offline-only mode.",
            )
        try:
            models = discover_provider_models(
                pid,
                credentials=container.credentials,
                ollama_host=container.config.engine.host,
            )
            return {"provider_id": pid, "models": models, "count": len(models)}
        except MissingCredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (EngineConnectionError, ValueError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/v1/models")
    def list_models() -> dict[str, Any]:
        key_status = container.credentials.cloud_key_status()
        items_by_id: dict[str, dict[str, Any]] = {}

        def _spec_to_item(spec: Any) -> dict[str, Any]:
            local_ok = False
            has_cred = spec.engine != "cloud" or bool(key_status.get(spec.provider, False))
            return {
                "id": spec.model_id,
                "display_name": spec.display_name or spec.model_id,
                "object": "model",
                "owned_by": spec.provider,
                "engine": spec.engine,
                "parameter_count_b": spec.parameter_count_b,
                "context_length": spec.context_window,
                "supports_tools": spec.supports_tools,
                "supports_vision": spec.supports_vision,
                "supports_reasoning_effort": bool(getattr(spec, "supports_reasoning_effort", False)),
                "reasoning_efforts": list(getattr(spec, "reasoning_efforts", ()) or []),
                "legacy": bool(getattr(spec, "legacy", False)),
                "recommended_roles": list(getattr(spec, "recommended_roles", ()) or []),
                "status_note": str(getattr(spec, "status_note", "") or ""),
                "ram_required_gb": spec.estimated_vram_gb,
                "offline_capable": spec.engine != "cloud",
                "installed_local": local_ok,
                "has_credential": has_cred,
                "availability_status": PROVIDER_HEALTH.model_status(
                    spec.model_id,
                    spec.provider,
                    has_credential=has_cred,
                    local_installed=local_ok,
                ),
                "tags": list(spec.tags),
            }

        for mid in ModelRegistry.keys():
            spec = ModelRegistry.get(mid)
            if spec.provider not in SUPPORTED_PROVIDERS:
                continue
            items_by_id[spec.model_id] = _spec_to_item(spec)
        for spec in BUILTIN_MODELS:
            if spec.provider in SUPPORTED_PROVIDERS and spec.model_id not in items_by_id:
                items_by_id[spec.model_id] = _spec_to_item(spec)
        try:
            ollama = container.pipeline._engines.get("ollama") or get_engine_instance(
                "ollama", host=container.config.engine.host, timeout_seconds=0.8
            )
            for raw_m in ollama.list_models():
                m_id = str(getattr(raw_m, "model_id", raw_m))
                if m_id in items_by_id:
                    items_by_id[m_id]["installed_local"] = True
                    items_by_id[m_id]["availability_status"] = "installed_local"
                else:
                    items_by_id[m_id] = {
                        "id": m_id,
                        "display_name": m_id,
                        "object": "model",
                        "owned_by": "ollama",
                        "engine": "ollama",
                        "offline_capable": True,
                        "installed_local": True,
                        "has_credential": True,
                        "availability_status": "installed_local",
                        "legacy": False,
                        "tags": ["local", "ollama"],
                    }
        except Exception:  # noqa: BLE001
            pass
        return {"object": "list", "data": list(items_by_id.values())}

    @router.get("/v1/models/health")
    def models_health() -> dict[str, Any]:
        return check_models_health(
            config=container.config,
            hardware=container.hardware,
            connectivity=container.connectivity,
            credentials=container.credentials,
            ollama_engine=container.pipeline._engines.get("ollama"),
        )

    @router.post("/v1/models/pull")
    def pull_model(req: ModelActionRequest) -> dict[str, Any]:
        try:
            eng = get_engine_instance(req.engine, host=container.config.engine.host)
            return eng.pull_model(req.model)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.delete("/v1/models/{model_id:path}")
    def delete_model(model_id: str, engine: str = "ollama") -> dict[str, Any]:
        try:
            eng = get_engine_instance(engine, host=container.config.engine.host)
            return eng.delete_model(model_id)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/v1/savings")
    def get_savings() -> dict[str, Any]:
        return container.telemetry_store.savings_summary(
            monthly_budget_usd=container.config.telemetry.monthly_budget_usd
        )

    def _try_direct_fast_path(user_text: str) -> tuple[str, str] | None:
        """Resolve ultra-simple greetings and local tools immediately with zero LLM overhead."""
        cmd = classify_fast_local_command(user_text)
        if not cmd:
            return None
        kind = cmd["kind"]
        if kind == "greeting":
            return (
                "Hello! Jarvis systems are online and ready. How may I assist you?",
                "local_fast_greeting",
            )
        if kind == "system_metrics" and container.desktop_service is not None:
            met = container.desktop_service.system_metrics()
            ram_avail = met.get("ram_available_gb", "?")
            ram_tot = met.get("ram_total_gb", "?")
            cpu_pct = met.get("cpu_percent", "?")
            gpu_name = met.get("gpu_name") or "CPU"
            vram_used = met.get("gpu_vram_used_gb")
            vram_tot = met.get("gpu_vram_total_gb")
            gpu_str = f"{gpu_name} ({vram_used}/{vram_tot} GB VRAM)" if vram_used is not None else gpu_name
            return (
                f"System status: CPU {cpu_pct}%, RAM {ram_avail}/{ram_tot} GB available, Compute {gpu_str}.",
                "direct_tool:system_info",
            )
        if kind == "open_app" and container.desktop_service is not None:
            try:
                opened = container.desktop_service.open_app(cmd["app"])
                return (
                    f"Opened {opened.get('app_id', cmd['app'])} locally.",
                    f"direct_tool:open_app:{cmd['app']}",
                )
            except Exception:  # noqa: BLE001
                return None
        if kind == "notes_search" and container.knowledge_service is not None:
            hits = container.knowledge_service.search(cmd["query"], kind="memory", limit=5)
            items = hits.get("results") or []
            if not items:
                return (
                    f"No local notes matched '{cmd['query']}'.",
                    "direct_tool:knowledge_search",
                )
            summary_lines = [f"- {str(it.get('title') or it.get('content', ''))[:100]}" for it in items[:4]]
            return (
                "Matching local notes:\n" + "\n".join(summary_lines),
                "direct_tool:knowledge_search",
            )
        return None

    @router.post("/v1/chat/completions")
    async def chat_completions(req: ChatCompletionRequest) -> Any:
        messages = _build_messages(req.messages)
        if not messages:
            raise HTTPException(status_code=400, detail="messages array cannot be empty.")

        comp_id = f"chatcmpl-{uuid.uuid4().hex[:14]}"
        created = int(time.time())
        target_model = req.model
        user_text = next((m.content for m in reversed(messages) if m.role == Role.USER), "")

        if req.session_id:
            sess = container.session_store.get_or_create(req.session_id, channel="web")
            if user_text:
                container.session_store.append_message(sess.session_id, "user", user_text, channel="web")

        if req.background and container.orchestrator is not None:
            task = container.orchestrator.create_task(
                user_text or "Background Jarvis task",
                preferred_agent=req.agent if req.agent != "simple" else None,
                preferred_model=target_model,
                auto_plan=True,
            )
            bg_task = container.orchestrator.start_task_background(task["id"])
            ack = (
                f"Background task queued (ID: {bg_task['id']}, status: {bg_task['status']}). "
                "You will be notified upon completion; check Tasks for live progress."
            )
            return {
                "id": comp_id,
                "object": "chat.completion",
                "created": created,
                "model": str(
                    bg_task.get("selected_model")
                    or target_model
                    or container.config.intelligence.default_model
                ),
                "background": True,
                "task_id": bg_task["id"],
                "task": bg_task,
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": ack}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": len(ack.split()),
                    "total_tokens": len(ack.split()),
                },
                "telemetry": {
                    "model": bg_task.get("selected_model"),
                    "background": True,
                    "task_id": bg_task["id"],
                },
            }

        # Direct zero-LLM local fast path only in auto-mode simple commands
        fast_hit: tuple[str, str] | None = None
        if (
            req.model is None
            and not req.model_override
            and not req.task_type
            and req.agent == "simple"
            and not req.tools
            and container.config.intelligence.fast_response_mode
        ):
            fast_hit = _try_direct_fast_path(user_text)

        if fast_hit is not None:
            t_fast0 = time.perf_counter()
            fast_content, fast_source = fast_hit
            if hasattr(container.pipeline, "_bump_perf"):
                container.pipeline._bump_perf("fast_path_hits", 1)
            fast_ms = round((time.perf_counter() - t_fast0) * 1000, 2)
            fast_tel = {
                "model": fast_source,
                "engine": "local_fast",
                "provider": "local",
                "fast_path": True,
                "total_tokens": len(fast_content.split()),
                "latency_seconds": round(fast_ms / 1000.0, 4),
                "ttft": round(fast_ms / 1000.0, 4),
                "throughput_tok_per_sec": 0.0,
                "execution_device": "local",
            }
            if req.session_id:
                container.session_store.append_message(
                    req.session_id, "assistant", fast_content, channel="web"
                )
            if req.stream:

                async def fast_sse() -> AsyncIterator[str]:
                    pkt = {
                        "id": comp_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": fast_source,
                        "choices": [
                            {"index": 0, "delta": {"content": fast_content}, "finish_reason": "stop"}
                        ],
                        "telemetry": fast_tel,
                    }
                    yield f"data: {json.dumps(pkt)}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(fast_sse(), media_type="text/event-stream")
            return {
                "id": comp_id,
                "object": "chat.completion",
                "created": created,
                "model": fast_source,
                "fallback_used": False,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": fast_content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": len(fast_content.split()),
                    "total_tokens": len(fast_content.split()),
                },
                "telemetry": fast_tel,
            }

        if req.stream:
            # Verify synchronous pre-flight issues cleanly before opening SSE
            async def sse_gen() -> AsyncIterator[str]:
                full_parts: list[str] = []
                last_telemetry: dict[str, Any] = {}
                fallback_used = False
                try:
                    async for chunk in container.pipeline.stream(
                        messages,
                        model=target_model,
                        engine=req.engine,
                        agent=req.agent,
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                        task_type=req.task_type,
                        model_override=req.model_override,
                        response_style=req.response_style,
                    ):
                        if chunk.content:
                            full_parts.append(chunk.content)
                        if "telemetry" in chunk.metadata:
                            last_telemetry = chunk.metadata["telemetry"]
                        if "fallback_used" in chunk.metadata:
                            fallback_used = bool(chunk.metadata["fallback_used"])
                        payload = {
                            "id": comp_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": chunk.model or target_model,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": ({"content": chunk.content} if chunk.content else {}),
                                    "finish_reason": chunk.finish_reason,
                                }
                            ],
                        }
                        if chunk.tool_calls:
                            payload["choices"][0]["delta"]["tool_calls"] = chunk.tool_calls
                        if chunk.finish_reason is not None:
                            payload["fallback_used"] = fallback_used
                            if last_telemetry:
                                payload["telemetry"] = last_telemetry
                        yield f"data: {json.dumps(payload)}\n\n"
                    if req.session_id and full_parts:
                        container.session_store.append_message(
                            req.session_id, "assistant", "".join(full_parts), channel="web"
                        )
                    yield "data: [DONE]\n\n"
                except (
                    SecurityBlockError,
                    MissingCredentialError,
                    BudgetExceededError,
                    EngineConnectionError,
                    OfflineModeError,
                ) as exc:
                    err = {"error": {"message": str(exc), "type": type(exc).__name__}}
                    yield f"data: {json.dumps(err)}\n\n"
                    yield "data: [DONE]\n\n"

            return StreamingResponse(sse_gen(), media_type="text/event-stream")

        try:
            if req.agent and req.agent != "simple":
                user_text = next((m.content for m in reversed(messages) if m.role == Role.USER), "")
                ag = container.agent_factory(req.agent)
                ctx = AgentContext(
                    session_id=req.session_id or "",
                    tools=list(req.tools or []),
                    temperature=req.temperature,
                    max_tokens=req.max_tokens,
                    metadata={
                        "model": target_model,
                        "engine": req.engine,
                        "response_style": req.response_style,
                    },
                )
                ares = ag.run(user_text, context=ctx)
                content = ares.content
                model_used = str(ares.metadata.get("model") or target_model or "")
                telemetry = ares.metadata.get("telemetry") or {}
                fallback_used = bool(ares.metadata.get("fallback_used", False))
                usage = {
                    "prompt_tokens": int(telemetry.get("prompt_tokens") or 0),
                    "completion_tokens": int(telemetry.get("completion_tokens") or 0),
                    "total_tokens": int(telemetry.get("total_tokens") or 0),
                }
                tool_calls = None
            else:
                res = container.pipeline.generate(
                    messages,
                    model=target_model,
                    engine=req.engine,
                    agent=req.agent,
                    temperature=req.temperature,
                    max_tokens=req.max_tokens,
                    task_type=req.task_type,
                    model_override=req.model_override,
                    response_style=req.response_style,
                )
                content = str(res.get("content") or "")
                model_used = str(res.get("model") or target_model or "")
                telemetry = res.get("telemetry") or {}
                usage = res.get("usage") or {
                    "prompt_tokens": int(telemetry.get("prompt_tokens") or 0),
                    "completion_tokens": int(telemetry.get("completion_tokens") or 0),
                    "total_tokens": int(telemetry.get("total_tokens") or 0),
                }
                tool_calls = res.get("tool_calls")
                fallback_used = bool(res.get("fallback_used", telemetry.get("fallback_used", False)))
        except SecurityBlockError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MissingCredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BudgetExceededError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except OfflineModeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except EngineConnectionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        if req.session_id:
            sess = container.session_store.get_or_create(req.session_id, channel="web")
            container.session_store.append_message(sess.session_id, "assistant", content, channel="web")

        return {
            "id": comp_id,
            "object": "chat.completion",
            "created": created,
            "model": model_used,
            "fallback_used": fallback_used,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": content,
                        **({"tool_calls": tool_calls} if tool_calls else {}),
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
            "telemetry": telemetry,
        }

    @router.websocket("/v1/chat/stream")
    async def ws_chat_stream(websocket: WebSocket) -> None:
        subproto = await authenticate_websocket(websocket, container.config.server.auth.api_key)
        if subproto is None:
            return
        await websocket.accept(subprotocol=subproto or None)
        try:
            while True:
                payload = await websocket.receive_json()
                raw_msgs = payload.get("messages") or [
                    {"role": "user", "content": str(payload.get("prompt") or "")}
                ]
                msgs = [
                    Message(role=Role(str(m.get("role") or "user")), content=str(m.get("content") or ""))
                    for m in raw_msgs
                ]
                target_model = payload.get("model") or container.config.intelligence.default_model
                async for chunk in container.pipeline.stream(
                    msgs,
                    model=target_model,
                    engine=payload.get("engine"),
                    agent=str(payload.get("agent") or "simple"),
                    task_type=payload.get("task_type"),
                    model_override=bool(payload.get("model_override", False)),
                ):
                    if chunk.content:
                        await websocket.send_json({"type": "token", "content": chunk.content})
                    if chunk.finish_reason is not None:
                        await websocket.send_json(
                            {
                                "type": "done",
                                "finish_reason": chunk.finish_reason,
                                "telemetry": chunk.metadata.get("telemetry", {}),
                            }
                        )
        except WebSocketDisconnect:
            return
        except Exception as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=1011)

    @router.get("/v1/diagnostics")
    def run_self_diagnostics() -> dict[str, Any]:
        if container.diagnostics_service is None:
            raise HTTPException(status_code=503, detail="Diagnostics service unavailable.")
        return container.diagnostics_service.run_check()

    @router.post("/v1/diagnostics/unload-models")
    def unload_models(req: DiagnosticsUnloadRequest | None = None) -> dict[str, Any]:
        if container.diagnostics_service is None:
            raise HTTPException(status_code=503, detail="Diagnostics service unavailable.")
        return container.diagnostics_service.unload_loaded_models(
            target_model=req.model if req is not None else ""
        )

    @router.post("/v1/diagnostics/recover")
    def recover_system(req: DiagnosticsRecoveryRequest) -> Any:
        if container.diagnostics_service is None:
            raise HTTPException(status_code=503, detail="Diagnostics service unavailable.")
        try:
            res = container.diagnostics_service.recover(
                req.action,
                target=req.target,
                approved_id=req.approved_id,
            )
            if res.get("approval_required"):
                from fastapi.responses import JSONResponse

                return JSONResponse(status_code=202, content=res)
            return res
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
