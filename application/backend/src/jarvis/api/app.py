"""FastAPI application factory assembling routers, security middlewares, A2A, and optional SPA."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from jarvis.a2a.server import create_a2a_router
from jarvis.api.middleware import AuthMiddleware, SecurityHeadersMiddleware, TimezoneMiddleware
from jarvis.api.routes_agents import create_agents_router
from jarvis.api.routes_chat import create_chat_router
from jarvis.api.routes_desktop import create_desktop_router
from jarvis.api.routes_digital_twin import create_digital_twin_router
from jarvis.api.routes_knowledge import create_knowledge_router
from jarvis.api.routes_ops import create_ops_router
from jarvis.api.routes_plugins import create_plugins_router
from jarvis.api.routes_research import create_research_router
from jarvis.api.routes_security import create_security_research_router
from jarvis.core.config import JarvisConfig
from jarvis.core.container import RuntimeContainer
from jarvis.security.auth import check_bind_safety
from jarvis.services.runtime import build_runtime


def create_app(
    container: RuntimeContainer | None = None,
    *,
    config: JarvisConfig | None = None,
    mount_static: bool = True,
) -> FastAPI:
    """Create configured FastAPI server, enforcing fail-closed bind safety and shared lifecycle."""
    owns_container = container is None
    rt = container if container is not None else build_runtime(config=config)
    cfg = rt.config

    # Enforce loopback-or-key fail-closed startup guard (`F041`)
    check_bind_safety(cfg.server.host, cfg.server.auth.api_key)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        if owns_container:
            rt.close()

    app = FastAPI(
        title="Jarvis Control Center & OpenAI-Compatible API",
        version="0.1.0",
        description="Local-first AI framework runtime, agents, RAG connectors, observability, and Web UI.",
        lifespan=lifespan,
    )
    app.state.container = rt

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.server.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Timezone", "X-Jarvis-Signature"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(TimezoneMiddleware)
    app.add_middleware(AuthMiddleware, api_key=cfg.server.auth.api_key)

    app.include_router(create_chat_router(rt))
    app.include_router(create_agents_router(rt))
    app.include_router(create_knowledge_router(rt))
    app.include_router(create_ops_router(rt))
    app.include_router(create_desktop_router(rt))
    app.include_router(create_digital_twin_router(rt))
    app.include_router(create_plugins_router(rt))
    app.include_router(create_research_router(rt))
    app.include_router(create_security_research_router(rt))

    if cfg.a2a.enabled:
        app.include_router(create_a2a_router(rt))

    static_dir = Path(__file__).resolve().parent.parent / "static"
    index_html = static_dir / "index.html"
    if mount_static and index_html.is_file():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa_assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            reserved = ("v1/", "api/", "webhooks/", "a2a/", "metrics", "health", "docs", "openapi.json")
            if full_path.startswith(reserved):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (static_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(static_dir.resolve()):
                return FileResponse(candidate)
            return FileResponse(index_html)

    return app
