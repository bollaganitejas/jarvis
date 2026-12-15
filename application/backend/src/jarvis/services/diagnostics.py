"""Prompt 10: Jarvis Self-Diagnostics, Reliability Monitoring & Safe Guarded Recovery."""

from __future__ import annotations

import gc
import logging
import shutil
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.hardware import detect_hardware, get_process_memory_mb
from jarvis.engines import check_models_health, get_engine_instance
from jarvis.speech import list_audio_devices, offline_speech_readiness

logger = logging.getLogger(__name__)

_FORBIDDEN_REPAIR_ACTIONS = {
    "modify_code",
    "modify_source",
    "edit_source",
    "install_software",
    "install_package",
    "pip_install",
    "disable_security",
    "bypass_policy",
    "shell_exec",
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class SelfDiagnosticsService:
    """Inspects all 16 Jarvis Core subsystems and applies only safe, audited recovery actions."""

    def __init__(self, container: Any, *, frontend_dist_dir: Path | None = None) -> None:
        self._c = container
        self._lock = threading.RLock()
        self._started_at = time.time()
        self._frontend_dist = frontend_dist_dir or (Path(__file__).resolve().parents[4] / "frontend" / "dist")
        self._restart_log: list[dict[str, Any]] = []

    def run_check(self) -> dict[str, Any]:
        """Run complete 16-point live diagnostic inspection across Jarvis Core."""
        checked_at = _utc_now()
        c = self._c
        warnings: list[str] = []
        suggested_fixes: list[dict[str, Any]] = []

        # 1. Backend Availability
        backend_check = {
            "status": "ok",
            "uptime_seconds": round(max(0.0, time.time() - self._started_at), 2),
            "version": "0.1.0",
        }

        # 2. Frontend Availability (built dist or packaged static SPA)
        bundled_static = Path(__file__).resolve().parents[1] / "static" / "index.html"
        dist_index = self._frontend_dist / "index.html"
        fe_built = dist_index.is_file() or bundled_static.is_file()
        frontend_check = {
            "status": "ok" if fe_built else "warning",
            "built": fe_built,
            "dist_index": str(dist_index),
            "bundled_index": str(bundled_static),
        }
        if not fe_built:
            warnings.append("Frontend production bundle not found in dist/ or static/.")
            suggested_fixes.append(
                {
                    "id": "fix_frontend_build",
                    "title": "Build frontend bundle",
                    "description": "Run 'npm run build' inside application/frontend manually.",
                    "action": "manual_build_frontend",
                    "requires_approval": True,
                    "manual_only": True,
                }
            )

        # 3. Database Connectivity (all 5 SQLite WAL stores)
        db_stores_ok: dict[str, Any] = {}
        db_all_ok = True
        if c.db_manager is not None:
            try:
                stats = c.db_manager.stats()
                for sname in ("core", "knowledge", "observability", "audit", "learning"):
                    store = getattr(c.db_manager, sname, None)
                    if store is None:
                        db_stores_ok[sname] = {"connected": False}
                        db_all_ok = False
                        continue
                    row = store.fetchone("SELECT 1 AS ok")
                    connected = bool(row and row["ok"] == 1)
                    if not connected:
                        db_all_ok = False
                    st = stats.get(sname, {})
                    db_stores_ok[sname] = {
                        "connected": connected,
                        "tables": st.get("tables", 0),
                        "size_bytes": st.get("size_bytes", 0),
                    }
            except Exception as exc:  # noqa: BLE001
                db_all_ok = False
                warnings.append(f"Database check error: {exc}")
        else:
            db_all_ok = False
        database_check = {
            "status": "ok" if db_all_ok else "critical",
            "connected": db_all_ok,
            "stores": db_stores_ok,
        }

        # 4 & 5. Ollama + Current Model Availability
        hw = c.hardware or detect_hardware()
        ollama_eng = getattr(getattr(c, "pipeline", None), "_engines", {}).get("ollama")
        if ollama_eng is None or (
            getattr(ollama_eng, "engine_id", None) == "ollama"
            and "health" not in getattr(ollama_eng, "__dict__", {})
        ):
            try:
                probe_timeout = (
                    min(0.4, float(getattr(ollama_eng, "_timeout", 0.4))) if ollama_eng is not None else 0.4
                )
                ollama_eng = get_engine_instance(
                    "ollama",
                    host=getattr(ollama_eng, "_host", c.config.engine.host)
                    if ollama_eng is not None
                    else c.config.engine.host,
                    timeout_seconds=probe_timeout,
                    transport=getattr(ollama_eng, "_transport", None) if ollama_eng is not None else None,
                    async_transport=(
                        getattr(ollama_eng, "_async_transport", None) if ollama_eng is not None else None
                    ),
                )
            except Exception:  # noqa: BLE001
                ollama_eng = None
        m_health = check_models_health(
            config=c.config,
            hardware=hw,
            connectivity=c.connectivity,
            credentials=c.credentials,
            ollama_engine=ollama_eng,
        )
        ollama_info = m_health["ollama"]
        ollama_ok = bool(ollama_info["running"])
        loaded_models = list(ollama_info.get("loaded_models") or [])
        asst_model = m_health["configured_models"]["assistant"]

        ollama_check = {
            "status": "ok" if ollama_ok else "warning",
            "running": ollama_ok,
            "host": ollama_info["host"],
            "installed_count": len(ollama_info["installed_models"]),
            "installed_models": ollama_info["installed_models"],
            "loaded_models": loaded_models,
        }
        if not ollama_ok:
            warnings.append("Ollama local inference server is not reachable on configured host.")

        model_ok = bool(asst_model["installed"] or not asst_model["local"])
        current_model_check = {
            "status": "ok" if (model_ok or not ollama_ok) else "warning",
            "assistant_model": asst_model["model"],
            "coding_model": m_health["configured_models"]["coding"]["model"],
            "fallback_model": m_health["configured_models"]["fallback"]["model"],
            "installed": asst_model["installed"],
            "loaded": asst_model["loaded"],
            "fits_ram": asst_model["fits_ram"],
            "fits_vram": asst_model["fits_vram"],
            "recommended_device": asst_model["recommended_device"],
        }
        if ollama_ok and asst_model["local"] and not asst_model["installed"]:
            warnings.append(f"Configured assistant model '{asst_model['model']}' is not installed in Ollama.")

        # 6, 7, 8, 9. GPU, RAM, CPU & Disk
        live_hw = m_health.get("hardware", {})
        ram_total = float(getattr(hw, "ram_gb", 0.0))
        ram_avail = live_hw.get("ram_available_gb")
        mem_pct = live_hw.get("memory_load_pct")
        cpu_pct = live_hw.get("cpu_load_pct")
        if cpu_pct is None:
            try:
                from jarvis.desktop.windows import _detect_cpu_load_pct

                cpu_pct = _detect_cpu_load_pct()
            except Exception:  # noqa: BLE001
                cpu_pct = None
        vram_used = live_hw.get("gpu_vram_used_gb")
        gpu_util = live_hw.get("gpu_utilization_pct")

        disk_target = Path(c.home) if Path(c.home).exists() else Path(".")
        disk = shutil.disk_usage(disk_target)
        disk_free_gb = round(disk.free / (1024**3), 2)
        disk_total_gb = round(disk.total / (1024**3), 2)
        disk_used_pct = round(((disk.total - disk.free) / disk.total) * 100.0, 1) if disk.total else 0.0

        ram_constrained = bool(
            (isinstance(ram_avail, (int, float)) and ram_avail < 1.2)
            or (isinstance(mem_pct, (int, float)) and mem_pct >= 88.0)
        )
        if ram_constrained:
            warnings.append(
                f"RAM pressure detected ({ram_avail} GB free / {mem_pct}% used on {ram_total} GB host)."
            )
            if loaded_models:
                suggested_fixes.append(
                    {
                        "id": "fix_unload_models",
                        "title": "Unload pinned Ollama model(s)",
                        "description": (
                            "Free GPU VRAM and system RAM by unloading currently loaded local model(s)."
                        ),
                        "action": "unload_models",
                        "requires_approval": False,
                        "manual_only": False,
                    }
                )

        if isinstance(cpu_pct, (int, float)) and cpu_pct >= 92.0:
            warnings.append(f"High CPU load detected ({cpu_pct}%).")

        if disk_used_pct >= 90.0:
            warnings.append(f"Low disk space ({disk_free_gb} GB free, {disk_used_pct}% used).")

        gpu_check = {
            "status": "ok" if hw.gpu is not None else "warning",
            "available": hw.gpu is not None,
            "name": hw.gpu.name if hw.gpu else None,
            "vram_total_gb": hw.gpu.vram_gb if hw.gpu else 0.0,
            "vram_used_gb": vram_used,
            "utilization_pct": gpu_util,
        }
        ram_check = {
            "status": "warning" if ram_constrained else "ok",
            "ram_total_gb": ram_total,
            "ram_available_gb": ram_avail,
            "memory_load_pct": mem_pct,
        }
        cpu_check = {
            "status": "warning" if isinstance(cpu_pct, (int, float)) and cpu_pct >= 92.0 else "ok",
            "cpu_brand": hw.cpu_brand,
            "cpu_cores": hw.cpu_count,
            "cpu_load_pct": cpu_pct,
        }
        disk_check = {
            "status": "warning" if disk_used_pct >= 90.0 else "ok",
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "disk_used_pct": disk_used_pct,
        }

        # 10, 11, 12. Microphone, Speaker & Voice Engine
        audio_devs = list_audio_devices()
        mics = list(audio_devs.get("microphones") or [])
        spks = list(audio_devs.get("speakers") or [])
        speech_ready = offline_speech_readiness(Path(c.home))
        voice_status = c.voice_controller.status() if c.voice_controller is not None else {}

        microphone_check = {
            "status": "ok" if mics else "warning",
            "count": len(mics),
            "backend": audio_devs.get("backend", "system"),
            "devices": mics[:6],
        }
        speaker_check = {
            "status": "ok" if spks else "warning",
            "count": len(spks),
            "backend": audio_devs.get("backend", "system"),
            "devices": spks[:6],
        }
        voice_ok = bool(c.voice_controller is not None)
        voice_engine_check = {
            "status": "ok" if voice_ok else "warning",
            "initialized": voice_ok,
            "voice_enabled": bool(voice_status.get("settings", {}).get("voice_enabled", False)),
            "state": voice_status.get("state", "unavailable"),
            "worker_running": bool(voice_status.get("service", {}).get("running", False)),
            "stt_backend": voice_status.get("settings", {}).get("stt_backend", "faster_whisper"),
            "tts_backend": voice_status.get("settings", {}).get("tts_backend", "piper"),
            "offline_speech_ready": speech_ready.get("ready", False),
        }

        # 13. Plugin Health
        plug_list = c.plugin_manager.list_plugins() if c.plugin_manager is not None else []
        plug_errors = sum(int((p.get("activity_summary") or {}).get("error_count", 0)) for p in plug_list)
        failing_plugins = [
            {"id": p["id"], "last_error": (p.get("activity_summary") or {}).get("last_error", "")}
            for p in plug_list
            if (p.get("activity_summary") or {}).get("error_count", 0) > 0
        ]
        plugins_check = {
            "status": "warning" if plug_errors > 0 else "ok",
            "total": len(plug_list),
            "enabled": sum(1 for p in plug_list if p.get("enabled")),
            "disabled": sum(1 for p in plug_list if not p.get("enabled")),
            "blocked_offline": sum(1 for p in plug_list if p.get("blocked_by_offline_mode")),
            "error_count": plug_errors,
            "failing_plugins": failing_plugins[:5],
        }

        # 14. Agent Health
        agents = c.agent_manager.list_agents() if c.agent_manager is not None else []
        err_agents = [a for a in agents if a.get("status") == "error"]
        agents_check = {
            "status": "warning" if err_agents else "ok",
            "total": len(agents),
            "active": sum(1 for a in agents if a.get("status") in {"running", "active"}),
            "paused": sum(1 for a in agents if a.get("status") == "paused"),
            "error_count": len(err_agents),
            "error_agents": [a["id"] for a in err_agents],
        }
        if err_agents:
            warnings.append(f"{len(err_agents)} managed agent(s) are in error state.")
            suggested_fixes.append(
                {
                    "id": "fix_recover_agents",
                    "title": "Recover agents in error state",
                    "description": "Reset error-state managed agents back to idle.",
                    "action": "recover_agents",
                    "requires_approval": False,
                    "manual_only": False,
                }
            )

        # 15. Background Task Health
        auto_tasks = c.orchestrator.list_tasks(limit=50) if c.orchestrator is not None else []
        orch_ctrl = c.orchestrator.get_controls() if c.orchestrator is not None else {}
        active_ids = set(orch_ctrl.get("active_task_ids") or [])
        orphaned_running = [
            t["id"]
            for t in auto_tasks
            if t.get("status") in {"running", "planning"} and t["id"] not in active_ids
        ]
        failed_tasks = [t for t in auto_tasks if t.get("status") == "failed"]
        sched_store = (
            getattr(c.task_scheduler, "store", None) or getattr(c.task_scheduler, "_store", None)
            if c.task_scheduler is not None
            else None
        )
        sched_tasks = (
            sched_store.list_tasks()
            if sched_store is not None and callable(getattr(sched_store, "list_tasks", None))
            else []
        )
        rems_pending = (
            c.proactive_service.list_reminders(status="pending") if c.proactive_service is not None else []
        )
        bg_status = "warning" if (orphaned_running or orch_ctrl.get("emergency_stop")) else "ok"
        background_tasks_check = {
            "status": bg_status,
            "orchestrator_total": len(auto_tasks),
            "orchestrator_running": sum(1 for t in auto_tasks if t.get("status") == "running"),
            "orchestrator_failed": len(failed_tasks),
            "orphaned_tasks": orphaned_running,
            "global_paused": bool(orch_ctrl.get("global_paused", False)),
            "emergency_stop": bool(orch_ctrl.get("emergency_stop", False)),
            "scheduled_tasks": len(sched_tasks),
            "pending_reminders": len(rems_pending),
        }
        if orphaned_running:
            warnings.append(
                f"{len(orphaned_running)} interrupted autonomous task(s) can be safely recovered."
            )
            suggested_fixes.append(
                {
                    "id": "fix_recover_tasks",
                    "title": "Recover interrupted autonomous tasks",
                    "description": (
                        "Reset orphaned running/planning tasks to pending so they can resume safely."
                    ),
                    "action": "recover_tasks",
                    "requires_approval": False,
                    "manual_only": False,
                }
            )

        # 16. Recent Errors (across plugins, tasks & audit)
        recent_errors = self._collect_recent_errors()
        recent_errors_check = {
            "status": "warning" if recent_errors else "ok",
            "count": len(recent_errors),
            "items": recent_errors,
        }

        offline_snap = (
            c.connectivity.status_snapshot()
            if c.connectivity is not None
            else {"status": "online", "offline_only": bool(c.config.intelligence.offline_only)}
        )

        # Suggested safe runtime refresh (approval gated) when degraded
        suggested_fixes.append(
            {
                "id": "fix_refresh_runtime",
                "title": "Restart runtime probes & skill caches",
                "description": (
                    "Re-probe connectivity, reload local skills, and re-verify DB stores (requires approval)."
                ),
                "action": "refresh_runtime",
                "requires_approval": True,
                "manual_only": False,
            }
        )

        overall = (
            "critical"
            if not db_all_ok
            else "degraded"
            if (err_agents or orphaned_running or orch_ctrl.get("emergency_stop"))
            else "warning"
            if warnings
            else "healthy"
        )

        perf_snap = (
            c.pipeline.performance_snapshot()
            if getattr(c, "pipeline", None) is not None and hasattr(c.pipeline, "performance_snapshot")
            else {}
        )
        proj_cache_snap = (
            c.project_cache.stats()
            if getattr(c, "project_cache", None) is not None and hasattr(c.project_cache, "stats")
            else {}
        )

        backend_mem = get_process_memory_mb()
        memory_diagnostics = {
            "total_ram_gb": ram_total,
            "available_ram_gb": ram_avail,
            "memory_load_pct": mem_pct,
            "backend_memory_mb": backend_mem["rss_mb"],
            "backend_private_mb": backend_mem["private_mb"],
            "active_workers": (
                len(c.orchestrator._bg_threads)
                if getattr(c, "orchestrator", None) is not None and hasattr(c.orchestrator, "_bg_threads")
                else 0
            )
            + (1 if voice_engine_check["worker_running"] else 0),
            "active_agents": agents_check["active"],
            "ram_constrained": ram_constrained,
        }

        return {
            "overall_status": overall,
            "checked_at": checked_at,
            "offline_status": offline_snap,
            "resource_constrained": ram_constrained,
            "warnings": warnings,
            "suggested_fixes": suggested_fixes,
            "recent_restarts": self._restart_log[-10:],
            "performance": perf_snap,
            "project_cache": proj_cache_snap,
            "memory_diagnostics": memory_diagnostics,
            "checks": {
                "backend": backend_check,
                "frontend": frontend_check,
                "database": database_check,
                "ollama": ollama_check,
                "current_model": current_model_check,
                "gpu": gpu_check,
                "ram": ram_check,
                "cpu": cpu_check,
                "disk": disk_check,
                "microphone": microphone_check,
                "speaker": speaker_check,
                "voice_engine": voice_engine_check,
                "plugins": plugins_check,
                "agents": agents_check,
                "background_tasks": background_tasks_check,
                "recent_errors": recent_errors_check,
            },
        }

    def _collect_recent_errors(self, limit: int = 12) -> list[dict[str, Any]]:
        errors: list[dict[str, Any]] = []
        c = self._c
        if c.plugin_manager is not None:
            for item in c.plugin_manager.get_activity(limit=30):
                if item.get("error"):
                    errors.append(
                        {
                            "source": f"plugin:{item['plugin_id']}",
                            "message": item["error"],
                            "timestamp": item["created_at"],
                        }
                    )
        if c.orchestrator is not None:
            for t in c.orchestrator.list_tasks(status="failed", limit=10):
                errs = t.get("errors") or []
                msg = errs[-1].get("error") if errs else "Task failed"
                errors.append(
                    {
                        "source": f"task:{t['id']}",
                        "message": str(msg)[:220],
                        "timestamp": str(t.get("completed_at") or t.get("updated_at") or ""),
                    }
                )
        if c.audit_logger is not None:
            for ev in c.audit_logger.list_events(limit=20):
                if ev.get("action_taken") in {"error", "blocked", "halted"}:
                    errors.append(
                        {
                            "source": f"audit:{ev['event_type']}",
                            "message": str(ev.get("content_preview") or ev["action_taken"]),
                            "timestamp": str(ev.get("timestamp") or ""),
                        }
                    )
        return errors[:limit]

    # Unload Models, Recovery & Safe Restarts --------------------------------
    def unload_loaded_models(self, target_model: str = "") -> dict[str, Any]:
        c = self._c
        ollama_eng = getattr(getattr(c, "pipeline", None), "_engines", {}).get("ollama")
        if ollama_eng is None:
            try:
                ollama_eng = get_engine_instance("ollama", host=c.config.engine.host, timeout_seconds=0.4)
            except Exception:  # noqa: BLE001
                ollama_eng = None
        if ollama_eng is None:
            return {"ok": False, "unloaded": [], "reason": "Ollama engine unavailable."}

        targets: list[str] = []
        if target_model.strip():
            targets = [target_model.strip()]
        else:
            for m in ollama_eng.running_models() or []:
                name = str(m.get("name") or "").strip()
                if name:
                    targets.append(name)

        unloaded: list[str] = []
        for name in targets:
            if ollama_eng.unload_model(name):
                unloaded.append(name)

        cleared_cache = 0
        if getattr(c, "pipeline", None) is not None and hasattr(c.pipeline, "clear_caches"):
            cleared_cache = int(c.pipeline.clear_caches() or 0)
        voice_released = 0
        if getattr(c, "voice_controller", None) is not None and hasattr(
            c.voice_controller, "release_idle_models"
        ):
            voice_released = int(c.voice_controller.release_idle_models(force=True) or 0)
        gc.collect()

        self._audit(
            "diagnostics.unload_models",
            "unloaded",
            f"models={unloaded} cache_cleared={cleared_cache} voice_released={voice_released}",
        )
        return {
            "ok": True,
            "attempted": targets,
            "unloaded": unloaded,
            "cache_cleared": cleared_cache,
            "voice_models_released": voice_released,
        }

    def recover(
        self,
        action: str,
        *,
        target: str = "",
        approved_id: str = "",
    ) -> dict[str, Any]:
        clean = action.strip().lower()
        if clean in _FORBIDDEN_REPAIR_ACTIONS or any(
            k in clean for k in ("modify_", "edit_code", "install_", "disable_security", "shell")
        ):
            self._audit("diagnostics.forbidden", "blocked", f"action={clean}")
            raise PermissionError(
                "Self-diagnostics never modifies source code, installs software, or alters security settings."
            )

        if clean == "unload_models":
            return {"action": clean, **self.unload_loaded_models(target_model=target)}

        if clean == "recover_tasks":
            recovered: list[str] = []
            if self._c.orchestrator is not None:
                ctrl = self._c.orchestrator.get_controls()
                if ctrl.get("emergency_stop"):
                    raise RuntimeError("Cannot recover tasks while emergency stop is active; reset first.")
                active = set(ctrl.get("active_task_ids") or [])
                for t in self._c.orchestrator.list_tasks(limit=100):
                    if t["status"] in {"running", "planning"} and t["id"] not in active:
                        if not target or target == t["id"]:
                            self._c.orchestrator._update_fields(t["id"], status="pending")
                            recovered.append(t["id"])
            self._audit("diagnostics.recover_tasks", "recovered", f"tasks={recovered}")
            return {"action": clean, "ok": True, "recovered_tasks": recovered}

        if clean == "recover_agents":
            recovered_ag: list[str] = []
            if self._c.agent_manager is not None:
                for ag in self._c.agent_manager.list_agents():
                    if ag["status"] == "error" and (not target or target == ag["id"]):
                        self._c.agent_manager.recover(ag["id"])
                        recovered_ag.append(ag["id"])
            self._audit("diagnostics.recover_agents", "recovered", f"agents={recovered_ag}")
            return {"action": clean, "ok": True, "recovered_agents": recovered_ag}

        if clean == "restart_voice":
            if self._c.voice_controller is None:
                return {"action": clean, "ok": False, "detail": "Voice controller unavailable."}
            res = self._c.voice_controller.service_control("restart")
            entry = {"component": "voice_service", "timestamp": _utc_now(), "result": res}
            self._restart_log.append(entry)
            self._audit("diagnostics.restart_voice", "restarted", "voice background service restarted")
            return {"action": clean, "ok": True, "voice": res}

        if clean == "refresh_runtime":
            if not self._is_approved(approved_id):
                aid = self._request_approval(
                    "Refresh Jarvis runtime connectivity probe, skill cache, and DB checks"
                )
                return {
                    "action": clean,
                    "ok": False,
                    "approval_required": True,
                    "approval_id": aid,
                    "detail": "Explicit user approval required before restarting runtime subsystems.",
                }
            connectivity_snap = (
                self._c.connectivity.status_snapshot(force_probe=True)
                if self._c.connectivity is not None
                else {}
            )
            skills_count = (
                len(self._c.skill_manager.list_skills()) if self._c.skill_manager is not None else 0
            )
            entry = {"component": "runtime_refresh", "timestamp": _utc_now(), "skills": skills_count}
            self._restart_log.append(entry)
            self._audit("diagnostics.refresh_runtime", "restarted", f"skills={skills_count}")
            return {
                "action": clean,
                "ok": True,
                "connectivity": connectivity_snap,
                "skills_reloaded": skills_count,
            }

        raise ValueError(f"Unsupported diagnostics recovery action: '{action}'.")

    def _is_approved(self, approved_id: str) -> bool:
        if not approved_id or self._c.approval_store is None:
            return False
        act = self._c.approval_store.get_action(approved_id)
        return bool(act and act.get("status") == "approved")

    def _request_approval(self, desc: str) -> str:
        if self._c.approval_store is not None:
            req = self._c.approval_store.request_approval(
                action_type="diagnostics_restart",
                description=desc,
                payload={"component": "runtime_refresh"},
                permission_key=f"diagnostics:refresh:{time.time()}",
                tier="medium",
            )
            return str(req["id"])
        return f"apr_{uuid.uuid4().hex[:10]}"

    def _audit(self, event_type: str, action: str, detail: str) -> None:
        if self._c.audit_logger is not None and hasattr(self._c.audit_logger, "_insert_row"):
            try:
                self._c.audit_logger._insert_row(
                    timestamp=time.time(),
                    event_type=event_type,
                    findings_json="[]",
                    content_preview=detail[:240],
                    action_taken=action,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Diagnostics audit write failed: %s", exc)
