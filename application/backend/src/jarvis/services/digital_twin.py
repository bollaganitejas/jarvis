"""Prompt 12: Read-Only JARVIS Digital Twin Telemetry, Architecture Map & Resource History."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.hardware import (
    detect_hardware,
    detect_live_resources,
    detect_physical_cores,
    get_process_memory_mb,
)
from jarvis.desktop.windows import _detect_cpu_load_pct, _list_disk_volumes
from jarvis.engines import check_models_health, get_engine_instance

_JARVIS_PROCESS_MARKERS = (
    "python",
    "ollama",
    "node",
    "uvicorn",
    "vite",
    "code",
    "jarvis",
    "piper",
    "whisper",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class DigitalTwinService:
    """Strictly read-only Digital Twin aggregating live PC hardware, services, agents & task flow."""

    read_only: bool = True

    def __init__(
        self,
        container: Any,
        *,
        history_limit: int = 30,
        frontend_dist_dir: Path | None = None,
    ) -> None:
        self._c = container
        self._started_at = time.time()
        self._lock = threading.RLock()
        self._history: deque[dict[str, Any]] = deque(maxlen=max(10, int(history_limit)))
        self._frontend_dist = frontend_dist_dir or (Path(__file__).resolve().parents[4] / "frontend" / "dist")

    def _safe_processes(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Collect real processes read-only without mutating or failing on emergency stop."""
        ds = getattr(self._c, "desktop_service", None)
        list_fn = getattr(ds, "_process_list_fn", None)
        if not callable(list_fn):
            return [], []
        try:
            raw = list_fn() or []
        except Exception:  # noqa: BLE001
            return [], []

        normalized: list[dict[str, Any]] = []
        for row in raw:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "")
            if not name:
                continue
            mem_kb = int(row.get("memory_kb") or 0)
            mem_mb = round(mem_kb / 1024.0, 1) if mem_kb > 0 else 0.0
            entry = {
                "pid": int(row.get("pid") or 0),
                "name": name,
                "session": str(row.get("session") or ""),
                "memory_kb": mem_kb,
                "memory_mb": mem_mb,
            }
            normalized.append(entry)

        relevant = [p for p in normalized if any(m in p["name"].lower() for m in _JARVIS_PROCESS_MARKERS)]
        relevant.sort(key=lambda x: (-x["memory_kb"], x["name"].lower()))
        top_ram = sorted(normalized, key=lambda x: (-x["memory_kb"], x["name"].lower()))
        return relevant[:25], top_ram[:15]

    def snapshot(self, *, record_history: bool = True, refresh_gpu: bool = False) -> dict[str, Any]:
        """Return a strictly read-only live Digital Twin snapshot across all 18 monitored areas."""
        c = self._c
        captured_at = _utc_now()

        # 1-6 Hardware: CPU, cores/threads, RAM, GPU utilization, VRAM & temperature
        hw = c.hardware or detect_hardware()
        live = detect_live_resources(
            include_gpu=bool(hw.gpu and hw.gpu.vendor == "nvidia"),
            refresh=refresh_gpu,
        )
        cpu_load = _detect_cpu_load_pct()
        cpu_threads = int(live.get("cpu_threads") or hw.cpu_count or 1)
        cpu_cores = live.get("cpu_physical_cores") or detect_physical_cores()

        ram_total = float(hw.ram_gb)
        ram_avail = live.get("ram_available_gb")
        ram_used = (
            round(max(0.0, ram_total - float(ram_avail)), 2) if isinstance(ram_avail, (int, float)) else None
        )
        mem_load_pct = live.get("memory_load_pct")

        gpu_info: dict[str, Any]
        if hw.gpu is not None:
            gpu_info = {
                "available": True,
                "vendor": hw.gpu.vendor,
                "name": hw.gpu.name,
                "vram_total_gb": float(hw.gpu.vram_gb),
                "vram_used_gb": live.get("gpu_vram_used_gb"),
                "utilization_pct": live.get("gpu_utilization_pct"),
                "temperature_c": live.get("gpu_temp_c"),
            }
        else:
            gpu_info = {
                "available": False,
                "vendor": None,
                "name": None,
                "vram_total_gb": 0.0,
                "vram_used_gb": None,
                "utilization_pct": None,
                "temperature_c": None,
            }

        # 7. Disk volumes
        disks = _list_disk_volumes()

        # 8. Network connectivity
        net = (
            c.connectivity.status_snapshot()
            if c.connectivity is not None
            else {"status": "online", "offline_only": bool(c.config.intelligence.offline_only)}
        )

        # 9. Active processes (Jarvis-relevant + Top RAM)
        relevant_procs, top_ram_procs = self._safe_processes()

        # 10 & 11. Ollama status & Loaded AI models
        ollama_eng = getattr(getattr(c, "pipeline", None), "_engines", {}).get("ollama")
        if ollama_eng is None:
            try:
                ollama_eng = get_engine_instance("ollama", host=c.config.engine.host, timeout_seconds=0.35)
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
        loaded_models = list(ollama_info.get("loaded_models") or [])
        loaded_names = [str(m.get("name") or "") if isinstance(m, dict) else str(m) for m in loaded_models]
        perf = (
            c.pipeline.performance_snapshot()
            if getattr(c, "pipeline", None) is not None and hasattr(c.pipeline, "performance_snapshot")
            else {}
        )

        # 12, 13, 14. Backend, Frontend & Database Health
        bundled_idx = Path(__file__).resolve().parents[1] / "static" / "index.html"
        fe_built = (self._frontend_dist / "index.html").is_file() or bundled_idx.is_file()
        db_stores: dict[str, Any] = {}
        db_ok = False
        if c.db_manager is not None:
            try:
                db_stores = c.db_manager.stats()
                db_ok = True
            except Exception:  # noqa: BLE001
                db_ok = False

        # 15. Voice Engine Health
        voice_snap = (
            c.voice_controller.status()
            if getattr(c, "voice_controller", None) is not None
            else {"state": "offline", "settings": {}}
        )
        v_settings = voice_snap.get("settings") or {}
        voice_state_raw = str(voice_snap.get("state") or "idle")

        # 16. Plugin Health & Dependency Map
        plugin_items = c.plugin_manager.list_plugins() if c.plugin_manager is not None else []
        plugin_enabled = [p for p in plugin_items if p.get("enabled")]
        plugin_errors = [p for p in plugin_items if int(p.get("error_count") or 0) > 0]
        plugin_deps = [
            {
                "id": p["id"],
                "name": p["name"],
                "category": p.get("category", "general"),
                "enabled": bool(p.get("enabled")),
                "offline_capable": bool(p.get("offline_capable", True)),
                "requires_internet": bool(p.get("requires_internet", False)),
                "blocked_offline": bool(net.get("offline_only")) and bool(p.get("requires_internet")),
                "permissions": list(p.get("permissions") or []),
                "error_count": int(p.get("error_count") or 0),
                "state": (
                    "failed"
                    if int(p.get("error_count") or 0) > 0
                    else "offline"
                    if (bool(net.get("offline_only")) and bool(p.get("requires_internet")))
                    else "healthy"
                    if p.get("enabled")
                    else "idle"
                ),
            }
            for p in plugin_items
        ]

        # 17. Agent Activity (Managed + Specialists + Collaboration runs)
        managed_agents = c.agent_manager.list_agents() if c.agent_manager is not None else []
        specialists = (
            c.specialist_coordinator.list_specialists() if c.specialist_coordinator is not None else []
        )
        collab_runs = c.specialist_coordinator.list_runs()[:8] if c.specialist_coordinator is not None else []
        active_managed = [a for a in managed_agents if a.get("status") in {"running", "active"}]
        error_managed = [a for a in managed_agents if a.get("status") == "error"]
        active_specs = [s for s in specialists if s.get("execution_status") == "running"]

        # 18. Background Tasks, Approvals & Notifications
        auto_tasks = c.orchestrator.list_tasks(limit=25) if c.orchestrator is not None else []
        running_tasks = [t for t in auto_tasks if t.get("status") == "running"]
        waiting_tasks = [t for t in auto_tasks if t.get("status") == "waiting_for_approval"]
        failed_tasks = [t for t in auto_tasks if t.get("status") == "failed"]
        pending_approvals = (
            c.approval_store.list_pending() if getattr(c, "approval_store", None) is not None else []
        )
        unread_notifs = (
            c.notification_service.list_notifications(unread_only=True, limit=20)
            if getattr(c, "notification_service", None) is not None
            else []
        )
        sched_store = (
            getattr(c.task_scheduler, "store", None) or getattr(c.task_scheduler, "_store", None)
            if getattr(c, "task_scheduler", None) is not None
            else None
        )
        sched_tasks = (
            sched_store.list_tasks()
            if sched_store is not None and callable(getattr(sched_store, "list_tasks", None))
            else []
        )

        # Build Interactive System Map
        # (`User Input -> Voice Engine -> AI Router -> Agent -> Tool/Plugin -> Result -> Notification`)
        ram_warn = bool(
            (isinstance(ram_avail, (int, float)) and float(ram_avail) < 1.2)
            or (isinstance(mem_load_pct, (int, float)) and int(mem_load_pct) >= 88)
        )
        net_status = str(net.get("status") or "online")
        router_state = (
            "offline"
            if net_status == "offline_only"
            else "warning"
            if (int(perf.get("api_failures") or 0) > 0 and not ollama_info.get("running"))
            else "active"
            if running_tasks
            else "healthy"
        )
        voice_node_state = (
            "offline"
            if voice_state_raw == "disabled" or not v_settings.get("voice_enabled", True)
            else "active"
            if voice_state_raw in {"listening", "processing", "speaking", "follow_up"}
            else "healthy"
        )
        agent_node_state = (
            "failed"
            if error_managed
            else "waiting"
            if (waiting_tasks or pending_approvals)
            else "active"
            if (active_managed or active_specs or running_tasks)
            else "idle"
        )
        plugin_node_state = (
            "warning"
            if plugin_errors
            else "active"
            if running_tasks
            else "healthy"
            if plugin_enabled
            else "idle"
        )
        result_state = (
            "failed" if failed_tasks and not running_tasks else "waiting" if waiting_tasks else "healthy"
        )
        notif_state = "waiting" if pending_approvals else ("active" if unread_notifs else "idle")

        nodes = [
            {
                "id": "user_input",
                "label": "User Input",
                "state": "active" if (running_tasks or voice_node_state == "active") else "healthy",
                "detail": "Command Centre, Spotlight & Voice triggers",
                "metric": f"{net_status.replace('_', ' ')}",
            },
            {
                "id": "voice_engine",
                "label": "Voice Engine",
                "state": voice_node_state,
                "detail": (
                    f"{v_settings.get('stt_backend', 'faster_whisper')} / "
                    f"{v_settings.get('tts_backend', 'piper')}"
                ),
                "metric": voice_state_raw,
            },
            {
                "id": "ai_router",
                "label": "AI Router",
                "state": router_state,
                "detail": (
                    f"Mode: {net.get('routing_mode', 'auto')} · "
                    f"Default: {net.get('default_model', c.config.intelligence.default_model)}"
                ),
                "metric": f"{perf.get('avg_latency_ms', 0)} ms avg",
            },
            {
                "id": "agent",
                "label": "Agent Engine",
                "state": agent_node_state,
                "detail": (
                    f"{len(active_managed) + len(active_specs)} running · {len(specialists)} specialists"
                ),
                "metric": f"{len(running_tasks)} task(s)",
            },
            {
                "id": "tool_plugin",
                "label": "Tools & Plugins",
                "state": plugin_node_state,
                "detail": f"{len(plugin_enabled)}/{len(plugin_items)} plugins enabled",
                "metric": f"{len(plugin_errors)} err",
            },
            {
                "id": "result",
                "label": "Verified Result",
                "state": result_state,
                "detail": (
                    f"DB {'WAL OK' if db_ok else 'Offline'} · "
                    f"RAM {ram_avail if ram_avail is not None else '?'} GB free"
                ),
                "metric": f"{len(auto_tasks)} logged",
            },
            {
                "id": "notification",
                "label": "Notification Hub",
                "state": notif_state,
                "detail": f"{len(unread_notifs)} unread · {len(pending_approvals)} approval(s)",
                "metric": "HITL guarded" if pending_approvals else "Clear",
            },
        ]
        edges = [
            {"from": "user_input", "to": "voice_engine", "state": voice_node_state},
            {"from": "voice_engine", "to": "ai_router", "state": router_state},
            {"from": "user_input", "to": "ai_router", "state": router_state},
            {"from": "ai_router", "to": "agent", "state": agent_node_state},
            {"from": "agent", "to": "tool_plugin", "state": plugin_node_state},
            {"from": "tool_plugin", "to": "result", "state": result_state},
            {"from": "result", "to": "notification", "state": notif_state},
        ]

        sample = {
            "timestamp": captured_at,
            "cpu_load_pct": cpu_load,
            "memory_load_pct": mem_load_pct,
            "ram_used_gb": ram_used,
            "ram_available_gb": ram_avail,
            "gpu_utilization_pct": gpu_info["utilization_pct"],
            "gpu_vram_used_gb": gpu_info["vram_used_gb"],
            "gpu_temp_c": gpu_info["temperature_c"],
            "active_tasks": len(running_tasks),
            "active_agents": len(active_managed) + len(active_specs),
            "avg_latency_ms": float(perf.get("avg_latency_ms") or 0.0),
        }
        with self._lock:
            if record_history:
                self._history.append(sample)
            hist_list = list(self._history)

        # Lightweight per-process & worker memory diagnostics (reuses cached process list, zero extra probes)
        backend_mem = get_process_memory_mb()
        all_seen = {p["pid"]: p for p in [*relevant_procs, *top_ram_procs]}.values()
        ollama_proc_mb = round(
            sum(p["memory_mb"] for p in all_seen if "ollama" in p["name"].lower()),
            1,
        )
        frontend_proc_mb = round(
            sum(
                p["memory_mb"]
                for p in all_seen
                if any(tok in p["name"].lower() for tok in ("node", "vite", "chrome", "msedge", "webview"))
            ),
            1,
        )
        low_thresh = float(getattr(getattr(c.config, "engine", None), "low_ram_threshold_gb", 1.1) or 1.1)
        memory_diagnostics = {
            "total_ram_gb": ram_total,
            "available_ram_gb": ram_avail,
            "memory_load_pct": mem_load_pct,
            "backend_memory_mb": backend_mem["rss_mb"],
            "frontend_memory_mb": frontend_proc_mb,
            "ollama_memory_mb": ollama_proc_mb,
            "active_workers": len(running_tasks)
            + (1 if bool(voice_snap.get("worker", {}).get("running")) else 0),
            "active_agents": len(active_managed) + len(active_specs),
            "ram_constrained": ram_warn,
            "low_ram_threshold_gb": low_thresh,
        }

        return {
            "read_only": True,
            "captured_at": captured_at,
            "ram_warning": ram_warn,
            "hardware": {
                "platform": hw.platform,
                "cpu": {
                    "brand": hw.cpu_brand,
                    "cores": cpu_cores,
                    "threads": cpu_threads,
                    "load_pct": cpu_load,
                },
                "ram": {
                    "total_gb": ram_total,
                    "used_gb": ram_used,
                    "available_gb": ram_avail,
                    "load_pct": mem_load_pct,
                },
                "gpu": gpu_info,
                "disks": disks,
            },
            "network": net,
            "processes": {
                "relevant_count": len(relevant_procs),
                "relevant": relevant_procs,
                "top_ram": top_ram_procs,
            },
            "ollama": {
                "running": bool(ollama_info.get("running")),
                "status": "healthy" if ollama_info.get("running") else "offline",
                "host": ollama_info.get("host"),
                "installed_count": len(ollama_info.get("installed_models") or []),
                "installed_models": list(ollama_info.get("installed_models") or []),
                "loaded_models": loaded_names,
            },
            "models": {
                "default_model": net.get("default_model", c.config.intelligence.default_model),
                "loaded_models": loaded_names,
                "task_routes": dict(c.config.intelligence.task_routes),
                "performance": perf,
            },
            "services": {
                "backend": {
                    "state": "healthy",
                    "uptime_seconds": round(max(0.0, time.time() - self._started_at), 1),
                },
                "frontend": {
                    "state": "healthy" if fe_built else "warning",
                    "built": fe_built,
                },
                "database": {
                    "state": "healthy" if db_ok else "failed",
                    "connected": db_ok,
                    "stores": db_stores,
                },
                "voice": {
                    "state": voice_node_state,
                    "engine_state": voice_state_raw,
                    "voice": v_settings.get("voice", "en_GB-alan-medium"),
                    "stt_backend": v_settings.get("stt_backend", "faster_whisper"),
                    "tts_backend": v_settings.get("tts_backend", "piper"),
                    "voice_enabled": bool(v_settings.get("voice_enabled", True)),
                },
                "plugins": {
                    "state": plugin_node_state,
                    "total": len(plugin_items),
                    "enabled": len(plugin_enabled),
                    "offline_count": sum(1 for p in plugin_items if p.get("offline_capable")),
                    "online_count": sum(1 for p in plugin_items if p.get("requires_internet")),
                    "error_count": len(plugin_errors),
                },
            },
            "agents": {
                "managed_total": len(managed_agents),
                "managed_active": len(active_managed),
                "specialists_total": len(specialists),
                "specialists_active": len(active_specs),
                "error_count": len(error_managed),
                "managed": [
                    {
                        "id": a["id"],
                        "name": a["name"],
                        "status": a.get("status", "idle"),
                        "model": a.get("model", ""),
                        "agent_type": a.get("agent_type", ""),
                    }
                    for a in managed_agents[:12]
                ],
                "specialists": [
                    {
                        "id": s["id"],
                        "name": s["name"],
                        "category": s.get("category", "core"),
                        "execution_status": s.get("execution_status", "idle"),
                        "preferred_model": s.get("preferred_model", ""),
                    }
                    for s in specialists
                ],
                "recent_collaborations": collab_runs,
            },
            "tasks": {
                "autonomous_total": len(auto_tasks),
                "running": len(running_tasks),
                "waiting_for_approval": len(waiting_tasks),
                "failed": len(failed_tasks),
                "scheduled_total": len(sched_tasks),
                "pending_approvals": len(pending_approvals),
                "unread_notifications": len(unread_notifs),
                "items": [
                    {
                        "id": t["id"],
                        "goal": t["goal"],
                        "status": t["status"],
                        "progress": int(t.get("progress") or 0),
                        "selected_agent": t.get("selected_agent", ""),
                        "selected_model": t.get("selected_model", ""),
                        "updated_at": t.get("updated_at", ""),
                    }
                    for t in auto_tasks[:10]
                ],
            },
            "architecture_map": {
                "nodes": nodes,
                "edges": edges,
                "plugin_dependencies": plugin_deps,
            },
            "history": hist_list,
            "memory_diagnostics": memory_diagnostics,
        }

    def history(self, *, limit: int = 60) -> list[dict[str, Any]]:
        """Return historical telemetry samples recorded from real snapshots cleanly."""
        with self._lock:
            items = list(self._history)
        return items[-max(1, min(limit, 240)) :]

    def explain_for_voice(self, focus: str = "overview") -> dict[str, Any]:
        """Generate factual spoken explanations for Digital Twin voice queries (no fake metrics)."""
        snap = self.snapshot(record_history=True)
        hw = snap["hardware"]
        ram = hw["ram"]
        cpu = hw["cpu"]
        gpu = hw["gpu"]
        net = snap["network"]
        svc = snap["services"]
        agents = snap["agents"]
        tasks = snap["tasks"]

        f_clean = focus.strip().lower()
        if f_clean == "ram":
            top = snap["processes"]["top_ram"][:4]
            proc_desc = (
                ", ".join(f"{p['name']} ({p['memory_mb']} MB)" for p in top if p["memory_mb"] > 0)
                or "memory details unavailable for protected processes"
            )
            loaded = ", ".join(snap["ollama"]["loaded_models"]) or "no Ollama model loaded in VRAM"
            ram_free_str = ram["available_gb"] if ram["available_gb"] is not None else "?"
            text = (
                f"System RAM is {ram['load_pct'] or '?'}% utilized, with "
                f"{ram_free_str} of {ram['total_gb']} gigabytes free. "
                f"Top processes consuming memory: {proc_desc}. Active local model state: {loaded}."
            )
            return {"focus": "ram", "text": text, "snapshot": snap}

        if f_clean == "agents":
            running_names = [
                a["name"] for a in agents["managed"] if a.get("status") in {"running", "active"}
            ] + [s["name"] for s in agents["specialists"] if s.get("execution_status") == "running"]
            names_desc = (
                ", ".join(running_names[:6]) if running_names else "no agents actively executing right now"
            )
            text = (
                f"Jarvis has {agents['managed_total']} managed agent(s) and "
                f"{agents['specialists_total']} specialist roles registered. "
                f"Currently active: {names_desc}, with {tasks['running']} running background task(s) "
                f"and {tasks['waiting_for_approval']} waiting for approval."
            )
            return {"focus": "agents", "text": text, "snapshot": snap}

        gpu_desc = (
            f"{gpu['name']} using {gpu['vram_used_gb'] if gpu['vram_used_gb'] is not None else '?'} "
            f"of {gpu['vram_total_gb']} GB VRAM"
            + (f" at {gpu['temperature_c']} degrees Celsius" if gpu.get("temperature_c") is not None else "")
            if gpu.get("available")
            else "CPU compute active"
        )
        cpu_load_str = cpu["load_pct"] if cpu["load_pct"] is not None else "?"
        ram_avail_str = ram["available_gb"] if ram["available_gb"] is not None else "?"
        text = (
            "Digital Twin telemetry active in read-only mode. "
            f"Mode is {str(net.get('status', 'online')).replace('_', ' ')}. "
            f"CPU has {cpu['cores'] or cpu['threads']} physical/logical cores at {cpu_load_str}% load. "
            f"RAM has {ram_avail_str} of {ram['total_gb']} GB available. "
            f"GPU: {gpu_desc}. Backend, database ({svc['database']['state']}), "
            f"voice ({svc['voice']['engine_state']}), and {svc['plugins']['enabled']} plugins "
            f"are live with {tasks['running']} active task(s)."
        )
        return {"focus": "overview", "text": text, "snapshot": snap}
