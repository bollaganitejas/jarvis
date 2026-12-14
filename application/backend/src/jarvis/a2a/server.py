"""A2A AgentCard (`/.well-known/agent.json`) and JSON-RPC 2.0 task lifecycle endpoints (`F037`)."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from jarvis.core.container import RuntimeContainer
from jarvis.core.registry import AgentRegistry
from jarvis.core.types import AgentContext


def build_agent_card(container: RuntimeContainer) -> dict[str, Any]:
    """Build dynamic Google A2A AgentCard describing Jarvis agents and skills."""
    skills = [
        {
            "id": s.name,
            "name": s.name,
            "description": s.description,
            "tags": list(s.tags),
        }
        for s in container.skill_manager.list_skills()
    ]
    return {
        "name": container.config.a2a.agent_name,
        "description": "Local-first autonomous personal assistant, research, and workflow runtime.",
        "url": container.config.a2a.agent_url,
        "version": "0.1.0",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": True,
        },
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "agents": AgentRegistry.keys(),
        "skills": skills,
    }


def _extract_prompt(params: dict[str, Any]) -> str:
    msg = params.get("message") or {}
    parts = msg.get("parts") or []
    texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
    if texts:
        return "\n".join(texts).strip()
    return str(params.get("prompt") or msg.get("content") or "").strip()


def create_a2a_router(container: RuntimeContainer) -> APIRouter:
    """Create A2A discovery + JSON-RPC router backed by `RuntimeContainer`."""
    router = APIRouter(tags=["a2a"])
    tasks: dict[str, dict[str, Any]] = {}

    @router.get("/.well-known/agent.json")
    def get_agent_card() -> dict[str, Any]:
        return build_agent_card(container)

    @router.post("/a2a/tasks")
    async def handle_jsonrpc(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}},
            )

        rpc_id = body.get("id")
        method = str(body.get("method") or "")
        params = body.get("params") or {}

        if method == "tasks/send":
            task_id = str(params.get("id") or f"a2a_{uuid.uuid4().hex[:12]}")
            prompt = _extract_prompt(params)
            if not prompt:
                return JSONResponse(
                    status_code=400,
                    content={
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32602, "message": "Task message text is required."},
                    },
                )
            agent_key = str(params.get("agent") or container.config.agent.default)
            agent = container.agent_factory(agent_key)
            res = agent.run(
                prompt,
                context=AgentContext(session_id=task_id, metadata={"model": params.get("model")}),
            )
            record = {
                "id": task_id,
                "status": {"state": "completed", "timestamp": time.time()},
                "artifacts": [
                    {
                        "name": "response",
                        "parts": [{"type": "text", "text": res.content}],
                    }
                ],
                "metadata": {"agent": agent_key, "turns": res.turns},
            }
            tasks[task_id] = record
            return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": record})

        if method == "tasks/get":
            task_id = str(params.get("id") or "")
            rec = tasks.get(task_id)
            if rec is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32001, "message": f"Unknown task id: {task_id}"},
                    },
                )
            return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": rec})

        if method == "tasks/cancel":
            task_id = str(params.get("id") or "")
            rec = tasks.get(task_id)
            if rec is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "jsonrpc": "2.0",
                        "id": rpc_id,
                        "error": {"code": -32001, "message": f"Unknown task id: {task_id}"},
                    },
                )
            rec["status"] = {"state": "canceled", "timestamp": time.time()}
            return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": rec})

        return JSONResponse(
            status_code=404,
            content={
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
        )

    return router


def create_a2a_app(container: RuntimeContainer | None = None) -> FastAPI:
    """Create a standalone FastAPI application exposing the A2A agent card and JSON-RPC router."""
    from jarvis.services.runtime import build_runtime

    owned = container is None
    rt = container or build_runtime()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        if owned:
            rt.close()

    app = FastAPI(title="Jarvis A2A Server", version="0.1.0", lifespan=lifespan)
    app.include_router(create_a2a_router(rt))
    return app
