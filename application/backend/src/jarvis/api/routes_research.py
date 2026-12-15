"""Dedicated JARVIS Research Department endpoints under `/v1/research/*` (isolated from Security)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response

from jarvis.api.schemas import (
    ResearchProjectCreateRequest,
    ResearchProjectNotesRequest,
    ResearchProjectRunRequest,
)
from jarvis.core.container import RuntimeContainer


def create_research_router(container: RuntimeContainer) -> APIRouter:
    """Mount Research Department project planning, citation, comparison, and report routes."""
    router = APIRouter(tags=["research_department"])

    def _svc():
        svc = getattr(container, "research_service", None)
        if svc is None:
            raise HTTPException(status_code=503, detail="Research Department service unavailable.")
        return svc

    @router.get("/v1/research/projects")
    def list_research_projects(limit: int = 50) -> dict[str, Any]:
        return {"projects": _svc().list_projects(limit=limit)}

    @router.post("/v1/research/projects", status_code=201)
    def create_research_project(req: ResearchProjectCreateRequest) -> dict[str, Any]:
        try:
            return _svc().create_project(
                req.topic,
                title=req.title,
                notes=req.notes,
                web_urls=req.web_urls,
                local_paths=req.local_paths,
                use_web=req.use_web,
                run_now=req.run_now,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/v1/research/projects/{project_id}")
    def get_research_project(project_id: str) -> dict[str, Any]:
        proj = _svc().get_project(project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="Research project not found.")
        return proj

    @router.patch("/v1/research/projects/{project_id}")
    def update_research_project_notes(project_id: str, req: ResearchProjectNotesRequest) -> dict[str, Any]:
        try:
            return _svc().update_notes(project_id, title=req.title, notes=req.notes)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.delete("/v1/research/projects/{project_id}")
    def delete_research_project(project_id: str) -> dict[str, Any]:
        if not _svc().delete_project(project_id):
            raise HTTPException(status_code=404, detail="Research project not found.")
        return {"deleted": True, "id": project_id}

    @router.post("/v1/research/projects/{project_id}/run")
    def run_research_project(project_id: str, req: ResearchProjectRunRequest | None = None) -> dict[str, Any]:
        try:
            return _svc().run_project(
                project_id,
                web_urls=req.web_urls if req else None,
                local_paths=req.local_paths if req else None,
                use_web=req.use_web if req else True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/v1/research/projects/{project_id}/export")
    def export_research_project(project_id: str, fmt: str = "markdown") -> Response:
        try:
            payload, filename, media_type = _svc().export_project(project_id, fmt=fmt)
            return Response(
                content=payload,
                media_type=media_type,
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/research/projects/{project_id}/save-knowledge")
    def save_research_to_knowledge(project_id: str) -> dict[str, Any]:
        try:
            return _svc().save_to_knowledge(project_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router
