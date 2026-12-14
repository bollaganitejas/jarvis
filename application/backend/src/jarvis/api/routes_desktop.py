"""Permission-controlled Windows 11 desktop integration REST routes (`/v1/desktop/*`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from jarvis.api.schemas import (
    DesktopAppOpenRequest,
    DesktopClipboardRequest,
    DesktopEmergencyStopRequest,
    DesktopPathRequest,
    DesktopPolicyUpdateRequest,
    DesktopProcessStopRequest,
    DesktopScreenshotRequest,
    DesktopWebsiteOpenRequest,
    DesktopWindowControlRequest,
    DesktopWorkflowRunRequest,
)
from jarvis.core.container import RuntimeContainer
from jarvis.desktop import (
    DesktopApprovalRequiredError,
    DesktopEmergencyStopError,
    DesktopPermissionError,
)


def create_desktop_router(container: RuntimeContainer) -> APIRouter:
    """Mount permission-controlled `/v1/desktop/*` endpoints."""
    router = APIRouter(tags=["desktop"])

    def _ds() -> Any:
        if container.desktop_service is None:
            raise HTTPException(status_code=503, detail="Desktop service unavailable.")
        return container.desktop_service

    def _call(fn: Any) -> Any:
        try:
            return fn()
        except DesktopEmergencyStopError as exc:
            raise HTTPException(status_code=423, detail=str(exc)) from exc
        except DesktopApprovalRequiredError as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "approval_required": True,
                    "approval_id": exc.approval["id"],
                    "approval": exc.approval,
                    "detail": str(exc),
                },
            )
        except DesktopPermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/v1/desktop/status")
    def desktop_status() -> dict[str, Any]:
        return _ds().status()

    @router.post("/v1/desktop/policy")
    def update_desktop_policy(req: DesktopPolicyUpdateRequest) -> Any:
        add_site = (
            (req.add_website_alias, req.add_website_url)
            if req.add_website_alias and req.add_website_url
            else None
        )
        add_app = (req.add_app_id, req.add_app_command) if req.add_app_id and req.add_app_command else None
        return _call(
            lambda: _ds().update_policy(
                authorized_dirs=req.authorized_dirs,
                allow_clipboard=req.allow_clipboard,
                allow_screenshots=req.allow_screenshots,
                add_website=add_site,
                add_app=add_app,
            )
        )

    @router.post("/v1/desktop/emergency-stop")
    def trigger_desktop_emergency_stop(req: DesktopEmergencyStopRequest) -> dict[str, Any]:
        return _ds().trigger_emergency_stop(req.reason)

    @router.post("/v1/desktop/emergency-stop/reset")
    def reset_desktop_emergency_stop(notes: str = "") -> dict[str, Any]:
        return _ds().reset_emergency_stop(notes)

    @router.get("/v1/desktop/metrics")
    def desktop_metrics() -> dict[str, Any]:
        return _ds().system_metrics()

    @router.post("/v1/desktop/apps/open")
    def open_desktop_app(req: DesktopAppOpenRequest) -> Any:
        return _call(lambda: _ds().open_app(req.app, dry_run=req.dry_run))

    @router.post("/v1/desktop/files/open")
    def open_desktop_path(req: DesktopPathRequest) -> Any:
        return _call(lambda: _ds().open_path(req.path))

    @router.get("/v1/desktop/files/search")
    def search_desktop_files(
        q: str = "",
        extension: str = "",
        directory: str = "",
        limit: int = 25,
        sort_by: str = "mtime",
    ) -> Any:
        return _call(
            lambda: {
                "matches": _ds().search_directories(
                    q,
                    extension=extension,
                    directory=directory,
                    limit=limit,
                    sort_by=sort_by,
                )
            }
        )

    @router.post("/v1/desktop/files/read")
    def read_desktop_document(req: DesktopPathRequest) -> Any:
        return _call(lambda: _ds().read_permitted_document(req.path, max_chars=req.max_chars))

    @router.post("/v1/desktop/clipboard")
    def desktop_clipboard(req: DesktopClipboardRequest) -> Any:
        return _call(
            lambda: _ds().manage_clipboard(
                req.action,
                text=req.text,
                approved=req.approved,
                approval_id=req.approval_id,
            )
        )

    @router.post("/v1/desktop/screenshot")
    def desktop_screenshot(req: DesktopScreenshotRequest) -> Any:
        return _call(
            lambda: _ds().capture_screenshot(
                filename=req.filename,
                approved=req.approved,
                approval_id=req.approval_id,
            )
        )

    @router.get("/v1/desktop/processes")
    def list_desktop_processes(
        filter_name: str = "",
        only_selected: bool = True,
        limit: int = 50,
    ) -> Any:
        return _call(
            lambda: {
                "processes": _ds().list_processes(
                    filter_name=filter_name,
                    only_selected=only_selected,
                    limit=limit,
                )
            }
        )

    @router.post("/v1/desktop/processes/stop")
    def stop_desktop_process(req: DesktopProcessStopRequest) -> Any:
        return _call(
            lambda: _ds().terminate_process(
                req.pid,
                approved=req.approved,
                approval_id=req.approval_id,
            )
        )

    @router.get("/v1/desktop/windows")
    def list_desktop_windows() -> Any:
        return _call(lambda: {"windows": _ds().list_windows()})

    @router.post("/v1/desktop/windows/control")
    def control_desktop_window(req: DesktopWindowControlRequest) -> Any:
        return _call(
            lambda: _ds().control_window(
                req.window,
                action=req.action,
                approved=req.approved,
                approval_id=req.approval_id,
            )
        )

    @router.post("/v1/desktop/websites/open")
    def open_desktop_website(req: DesktopWebsiteOpenRequest) -> Any:
        return _call(lambda: _ds().open_website(req.site))

    @router.get("/v1/desktop/workflows")
    def list_desktop_workflows() -> dict[str, Any]:
        return {"workflows": _ds().list_workflows()}

    @router.post("/v1/desktop/workflows/run")
    def run_desktop_workflow(req: DesktopWorkflowRunRequest) -> Any:
        return _call(
            lambda: _ds().run_workflow(
                req.workflow_id,
                project_path=req.project_path,
                approved=req.approved,
                approval_id=req.approval_id,
            )
        )

    @router.get("/v1/desktop/notifications")
    def read_desktop_notifications(app_filter: str = "", limit: int = 20) -> Any:
        return _call(lambda: _ds().read_system_notifications(app_filter=app_filter, limit=limit))

    return router
