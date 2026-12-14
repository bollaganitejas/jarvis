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
from jarvis.api.schemas import ChatCompletionRequest, ModelActionRequest
from jarvis.core.container import RuntimeContainer
from jarvis.core.registry import AgentRegistry, EngineRegistry, ModelRegistry
from jarvis.core.types import AgentContext, Message, Role
from jarvis.engines.base import EngineConnectionError, MissingCredentialError
from jarvis.engines.catalog import BUILTIN_MODELS, discover_running_engines, get_engine_instance
from jarvis.engines.pipeline import BudgetExceededError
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
        return {
            "name": "Jarvis Assistant",
            "version": "0.1.0",
            "default_model": container.config.intelligence.default_model,
            "default_engine": container.config.engine.default,
            "default_agent": container.config.agent.default,
            "security_profile": container.config.security.profile,
            "guardrail_mode": container.config.security.guardrail_mode,
            "analytics_enabled": container.analytics_service.status()["enabled"],
            "a2a_enabled": container.config.a2a.enabled,
            "hardware": {
                "platform": hw.platform,
                "cpu_brand": hw.cpu_brand,
                "cpu_cores": hw.cpu_count,
                "ram_gb": hw.ram_gb,
                "gpu_name": hw.gpu.name if hw.gpu else None,
                "vram_gb": hw.gpu.vram_gb if hw.gpu else 0.0,
            },
            "running_engines": running,
            "available_engines": EngineRegistry.keys(),
            "agents": AgentRegistry.keys(),
            "skills_count": len(container.skill_manager.list_skills()),
        }

    @router.get("/v1/models")
    def list_models() -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for mid in ModelRegistry.keys():
            spec = ModelRegistry.get(mid)
            items.append(
                {
                    "id": spec.model_id,
                    "object": "model",
                    "owned_by": spec.provider,
                    "engine": spec.engine,
                    "parameter_count_b": spec.parameter_count_b,
                    "context_length": spec.context_window,
                    "supports_tools": spec.supports_tools,
                    "supports_vision": spec.supports_vision,
                    "ram_required_gb": spec.estimated_vram_gb,
                    "tags": list(spec.tags),
                }
            )
            seen.add(spec.model_id)
        for spec in BUILTIN_MODELS:
            if spec.model_id not in seen:
                items.append(
                    {
                        "id": spec.model_id,
                        "object": "model",
                        "owned_by": spec.provider,
                        "engine": spec.engine,
                    }
                )
        return {"object": "list", "data": items}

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

    @router.post("/v1/chat/completions")
    async def chat_completions(req: ChatCompletionRequest) -> Any:
        messages = _build_messages(req.messages)
        if not messages:
            raise HTTPException(status_code=400, detail="messages array cannot be empty.")

        comp_id = f"chatcmpl-{uuid.uuid4().hex[:14]}"
        created = int(time.time())
        target_model = req.model or container.config.intelligence.default_model

        if req.session_id:
            sess = container.session_store.get_or_create(req.session_id, channel="web")
            last_user = next((m for m in reversed(messages) if m.role == Role.USER), None)
            if last_user:
                container.session_store.append_message(
                    sess.session_id, "user", last_user.content, channel="web"
                )

        if req.stream:
            # Verify synchronous pre-flight issues cleanly before opening SSE
            async def sse_gen() -> AsyncIterator[str]:
                full_parts: list[str] = []
                last_telemetry: dict[str, Any] = {}
                try:
                    async for chunk in container.pipeline.stream(
                        messages,
                        model=target_model,
                        engine=req.engine,
                        agent=req.agent,
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                    ):
                        if chunk.content:
                            full_parts.append(chunk.content)
                        if "telemetry" in chunk.metadata:
                            last_telemetry = chunk.metadata["telemetry"]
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
                        if last_telemetry and chunk.finish_reason is not None:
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
                    metadata={"model": target_model, "engine": req.engine},
                )
                ares = ag.run(user_text, context=ctx)
                content = ares.content
                model_used = str(ares.metadata.get("model") or target_model)
                telemetry = ares.metadata.get("telemetry") or {}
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
                )
                content = str(res.get("content") or "")
                model_used = str(res.get("model") or target_model)
                telemetry = res.get("telemetry") or {}
                usage = res.get("usage") or {
                    "prompt_tokens": int(telemetry.get("prompt_tokens") or 0),
                    "completion_tokens": int(telemetry.get("completion_tokens") or 0),
                    "total_tokens": int(telemetry.get("total_tokens") or 0),
                }
                tool_calls = res.get("tool_calls")
        except SecurityBlockError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MissingCredentialError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BudgetExceededError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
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

    return router
