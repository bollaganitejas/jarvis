"""Read-only JARVIS Digital Twin endpoints (strictly GET, zero system/process mutations)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from jarvis.core.container import RuntimeContainer


def create_digital_twin_router(container: RuntimeContainer) -> APIRouter:
    """Mount strictly read-only Digital Twin telemetry and architecture map routes."""
    router = APIRouter(tags=["digital_twin"])

    @router.get("/v1/digital-twin/snapshot")
    def get_digital_twin_snapshot(refresh_gpu: bool = False) -> dict[str, Any]:
        if getattr(container, "digital_twin", None) is None:
            raise HTTPException(status_code=503, detail="Digital Twin service unavailable.")
        return container.digital_twin.snapshot(record_history=True, refresh_gpu=refresh_gpu)

    @router.get("/v1/digital-twin/history")
    def get_digital_twin_history(limit: int = 60) -> dict[str, Any]:
        if getattr(container, "digital_twin", None) is None:
            raise HTTPException(status_code=503, detail="Digital Twin service unavailable.")
        return {"read_only": True, "history": container.digital_twin.history(limit=limit)}

    return router
