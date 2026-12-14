"""Plugin Marketplace, installation, configuration, enable/disable, and guarded execution routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from jarvis.api.schemas import PluginConfigRequest, PluginExecuteRequest, PluginInstallRequest
from jarvis.core.container import RuntimeContainer
from jarvis.engines.routing import OfflineModeError
from jarvis.plugins import (
    PluginApprovalRequiredError,
    PluginDisabledError,
    PluginPermissionError,
    PluginValidationError,
)


def create_plugins_router(container: RuntimeContainer) -> APIRouter:
    """Mount `/v1/plugins*` marketplace, lifecycle, config & policy-checked execution routes."""
    router = APIRouter(tags=["plugins"])

    @router.get("/v1/plugins")
    def list_plugins(offline_only: bool | None = None, category: str | None = None) -> dict[str, Any]:
        if container.plugin_manager is None:
            return {"plugins": [], "count": 0}
        items = container.plugin_manager.list_plugins(offline_only=offline_only, category=category)
        return {"plugins": items, "count": len(items)}

    @router.get("/v1/plugins/activity/recent")
    def list_recent_plugin_activity(limit: int = 30) -> dict[str, Any]:
        if container.plugin_manager is None:
            return {"activity": []}
        return {"activity": container.plugin_manager.get_activity(limit=limit)}

    @router.get("/v1/plugins/{plugin_id}/activity")
    def get_plugin_activity(plugin_id: str, limit: int = 25) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        if container.plugin_manager.get_plugin(plugin_id) is None:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found.")
        return {
            "plugin_id": plugin_id,
            "activity": container.plugin_manager.get_activity(plugin_id=plugin_id, limit=limit),
        }

    @router.get("/v1/plugins/{plugin_id}")
    def get_plugin(plugin_id: str) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        item = container.plugin_manager.get_plugin(plugin_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found.")
        return item

    @router.post("/v1/plugins/install", status_code=201)
    def install_plugin(req: PluginInstallRequest) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            return container.plugin_manager.install_custom_plugin(req.manifest, enabled=req.enabled)
        except PluginPermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except PluginValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/v1/plugins/{plugin_id}")
    def uninstall_plugin(plugin_id: str) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            removed = container.plugin_manager.uninstall_plugin(plugin_id)
        except PluginValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found.")
        return {"deleted": True, "plugin_id": plugin_id}

    @router.post("/v1/plugins/{plugin_id}/enable")
    def enable_plugin(plugin_id: str) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            return container.plugin_manager.set_enabled(plugin_id, True)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/v1/plugins/{plugin_id}/disable")
    def disable_plugin(plugin_id: str) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            return container.plugin_manager.set_enabled(plugin_id, False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/v1/plugins/{plugin_id}/config")
    def configure_plugin(plugin_id: str, req: PluginConfigRequest) -> dict[str, Any]:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            return container.plugin_manager.configure(plugin_id, req.config)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PluginValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/plugins/{plugin_id}/execute")
    def execute_plugin(plugin_id: str, req: PluginExecuteRequest) -> Any:
        if container.plugin_manager is None:
            raise HTTPException(status_code=503, detail="Plugin manager unavailable.")
        try:
            return container.plugin_manager.execute(
                plugin_id,
                req.arguments,
                agent_id=req.agent_id,
                approved_id=req.approved_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PluginDisabledError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except PluginPermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except OfflineModeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (PluginValidationError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PluginApprovalRequiredError as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "ok": False,
                    "approval_required": True,
                    "approval_id": exc.action.get("id"),
                    "action": exc.action,
                    "detail": str(exc),
                },
            )

    return router
