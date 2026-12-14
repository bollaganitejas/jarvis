"""Prompt 9: Proactive Assistant (Reminders, Health/Failure Alerts, Summaries) & Personal Skills."""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jarvis.core.events import Event, EventBus, EventType
from jarvis.core.hardware import detect_hardware, detect_live_resources
from jarvis.db.core_db import CoreDatabase
from jarvis.security.approvals import ApprovalStore

logger = logging.getLogger(__name__)

_REMINDER_KINDS = {"task", "project", "scheduled"}
_TEACH_RE = re.compile(
    r"^when\s+i\s+say\s+([^,]+?)\s*,\s*(.+)$",
    re.IGNORECASE,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def parse_teach_skill_instruction(instruction: str) -> dict[str, Any]:
    """Parse natural workflow teaching instructions into editable personal skill steps."""
    raw = instruction.strip().rstrip(".")
    m = _TEACH_RE.match(raw)
    if not m:
        raise ValueError(
            "Teach skills using format: 'When I say <trigger phrase>, <step 1>, <step 2> and <step 3>'."
        )
    trigger = " ".join(m.group(1).strip().lower().split())
    body = m.group(2).strip()
    clauses = [
        c.strip(" .")
        for c in re.split(r"\s*(?:,|;|->|\band\s+then\b|\bthen\b|\band\b)\s*", body, flags=re.IGNORECASE)
        if c.strip(" .")
    ]
    steps: list[dict[str, Any]] = []
    any_sensitive = False

    for clause in clauses:
        low = clause.lower()
        if any(w in low for w in ("open vs code", "open vscode", "open visual studio", "launch vs code")):
            steps.append(
                {
                    "type": "open_app",
                    "app": "vscode",
                    "label": clause,
                    "requires_approval": True,
                }
            )
            any_sensitive = True
        elif any(w in low for w in ("open notepad", "open calculator", "open explorer")):
            app = "notepad" if "notepad" in low else ("calculator" if "calculator" in low else "explorer")
            steps.append(
                {
                    "type": "open_app",
                    "app": app,
                    "label": clause,
                    "requires_approval": True,
                }
            )
            any_sensitive = True
        elif low.startswith(("open my ", "open folder ", "open directory ", "open project ")):
            target = re.sub(
                r"^open\s+(?:my\s+|folder\s+|directory\s+|project\s+)+",
                "",
                clause,
                flags=re.IGNORECASE,
            ).strip()
            steps.append(
                {
                    "type": "open_path",
                    "path": target or ".",
                    "label": clause,
                    "requires_approval": True,
                }
            )
            any_sensitive = True
        elif any(
            w in low
            for w in (
                "check the backend",
                "check backend",
                "check system",
                "system health",
                "check ram",
                "check cpu",
            )
        ):
            steps.append(
                {
                    "type": "check_system",
                    "label": clause,
                    "requires_approval": False,
                }
            )
        elif any(w in low for w in ("run test", "run project tests", "pytest")):
            steps.append(
                {
                    "type": "run_workflow",
                    "workflow_id": "project_tests",
                    "label": clause,
                    "requires_approval": True,
                }
            )
            any_sensitive = True
        elif "note" in low or "summar" in low:
            steps.append(
                {
                    "type": "summarize_notes",
                    "label": clause,
                    "requires_approval": False,
                }
            )
        elif "knowledge" in low or "search" in low:
            steps.append(
                {
                    "type": "search_knowledge",
                    "query": re.sub(r"^(?:search|check)\s+", "", clause, flags=re.IGNORECASE).strip(),
                    "label": clause,
                    "requires_approval": False,
                }
            )
        else:
            steps.append(
                {
                    "type": "notify",
                    "message": clause,
                    "label": clause,
                    "requires_approval": False,
                }
            )

    safe_name = re.sub(r"[^a-z0-9_]+", "_", trigger).strip("_")[:48] or "personal_skill"
    return {
        "name": safe_name,
        "description": f"Personal workflow for '{trigger}'",
        "trigger_phrase": trigger,
        "steps": steps,
        "requires_approval": any_sensitive,
    }


class ProactiveAssistantService:
    """Unified proactive monitor, reminders, daily summaries, failure watcher & personal skills."""

    def __init__(
        self,
        *,
        db: CoreDatabase,
        notification_service: Any,
        approval_store: ApprovalStore | None = None,
        audit_logger: Any = None,
        bus: EventBus | None = None,
        hardware: Any = None,
        desktop_service: Any = None,
        plugin_manager: Any = None,
        task_scheduler: Any = None,
        orchestrator: Any = None,
        knowledge_service: Any = None,
        home: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db = db
        self._notifications = notification_service
        self._approvals = approval_store
        self._audit = audit_logger
        self._bus = bus
        self._hardware = hardware
        self._desktop = desktop_service
        self._plugins = plugin_manager
        self._scheduler = task_scheduler
        self._orchestrator = orchestrator
        self._knowledge = knowledge_service
        self._home = Path(home) if home is not None else Path(".")

        if self._bus is not None:
            self._bus.subscribe(EventType.INFERENCE_END, self._on_inference_end)
        if self._plugins is not None:
            self._plugins._failure_hook = self._on_plugin_failure

    def _on_inference_end(self, ev: Event) -> None:
        data = dict(ev.data or {})
        err = str(data.get("error") or "").strip()
        if err and self._notifications is not None:
            model = str(data.get("model") or "unknown")
            self._notifications.notify(
                "model_failure",
                f"Model Failure: {model}",
                f"Inference engine reported error: {err[:180]}",
                severity="high",
                priority="high",
                dedup_key=f"model_fail:{model}:{err[:40]}",
            )

    def _on_plugin_failure(self, plugin_id: str, error_msg: str) -> None:
        if self._notifications is not None:
            self._notifications.notify(
                "plugin_failure",
                f"Plugin Failure: {plugin_id}",
                f"Plugin '{plugin_id}' failed cleanly: {error_msg[:180]}",
                severity="warning",
                priority="high",
                dedup_key=f"plugin_fail:{plugin_id}:{error_msg[:40]}",
            )

    # Reminders & Scheduled Alerts -------------------------------------------
    def create_reminder(
        self,
        *,
        title: str,
        message: str = "",
        kind: str = "task",
        project: str = "",
        due_at: str = "",
        priority: str = "normal",
        repeat_interval_s: int = 0,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Reminder title cannot be empty.")
        clean_kind = kind.strip().lower()
        if clean_kind not in _REMINDER_KINDS:
            clean_kind = "task"
        due = due_at.strip() or _utc_now().isoformat()
        rid = f"rem_{uuid.uuid4().hex[:10]}"
        now = _utc_now().isoformat()
        self._db.execute(
            """
            INSERT INTO proactive_reminders(
                id, kind, title, message, project, due_at, priority,
                repeat_interval_s, status, last_triggered_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)
            """,
            (
                rid,
                clean_kind,
                clean_title,
                message.strip() or clean_title,
                project.strip(),
                due,
                priority.strip().lower() or "normal",
                max(0, int(repeat_interval_s)),
                now,
                now,
            ),
        )
        return self.get_reminder(rid) or {}

    def get_reminder(self, reminder_id: str) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT * FROM proactive_reminders WHERE id = ?", (reminder_id,))
        return dict(row) if row else None

    def list_reminders(self, *, status: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        if kind:
            clauses.append("kind = ?")
            params.append(kind.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.fetchall(
            f"SELECT * FROM proactive_reminders {where} ORDER BY due_at ASC",
            tuple(params),
        )
        return [dict(r) for r in rows]

    def dismiss_reminder(self, reminder_id: str) -> dict[str, Any] | None:
        existing = self.get_reminder(reminder_id)
        if existing is None:
            return None
        self._db.execute(
            "UPDATE proactive_reminders SET status = 'dismissed', updated_at = ? WHERE id = ?",
            (_utc_now().isoformat(), reminder_id),
        )
        return self.get_reminder(reminder_id)

    def delete_reminder(self, reminder_id: str) -> bool:
        return self._db.execute("DELETE FROM proactive_reminders WHERE id = ?", (reminder_id,)).rowcount > 0

    def check_due_reminders(self, *, now_iso: str | None = None) -> list[dict[str, Any]]:
        ref = now_iso or _utc_now().isoformat()
        rows = self._db.fetchall(
            "SELECT * FROM proactive_reminders WHERE status = 'pending' AND due_at <= ? ORDER BY due_at ASC",
            (ref,),
        )
        triggered: list[dict[str, Any]] = []
        for r in rows:
            rem = dict(r)
            ev_type = (
                "project_reminder"
                if rem["kind"] == "project"
                else ("scheduled_task" if rem["kind"] == "scheduled" else "task_reminder")
            )
            title = rem["title"]
            msg = rem["message"]
            if rem["project"]:
                msg = f"[{rem['project']}] {msg}"
            notif = self._notifications.notify(
                ev_type,
                title,
                msg,
                severity="warning" if rem["priority"] in {"high", "critical"} else "info",
                priority=rem["priority"],
                dedup_key=f"rem:{rem['id']}:{rem['due_at']}",
                metadata={"reminder_id": rem["id"], "kind": rem["kind"], "project": rem["project"]},
            )
            now_dt = _utc_now()
            repeat_s = int(rem.get("repeat_interval_s") or 0)
            if repeat_s > 0:
                next_due = (now_dt + timedelta(seconds=repeat_s)).isoformat()
                self._db.execute(
                    "UPDATE proactive_reminders SET due_at = ?, last_triggered_at = ?, "
                    "updated_at = ? WHERE id = ?",
                    (next_due, ref, now_dt.isoformat(), rem["id"]),
                )
            else:
                self._db.execute(
                    "UPDATE proactive_reminders SET status = 'triggered', last_triggered_at = ?, "
                    "updated_at = ? WHERE id = ?",
                    (ref, now_dt.isoformat(), rem["id"]),
                )
            triggered.append({"reminder": self.get_reminder(rem["id"]), "notification": notif})
        return triggered

    # System Health & Daily Summary ------------------------------------------
    def check_system_health(
        self,
        *,
        ram_min_free_gb: float = 1.0,
        mem_warn_pct: float = 90.0,
        disk_warn_pct: float = 92.0,
        live_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        hw = self._hardware or detect_hardware()
        live = (
            live_override
            if live_override is not None
            else detect_live_resources(include_gpu=hw.gpu is not None)
        )
        disk_path = self._home if self._home.exists() else Path(".")
        disk = shutil.disk_usage(disk_path)
        disk_pct = round(((disk.total - disk.free) / disk.total) * 100.0, 1) if disk.total else 0.0

        alerts: list[str] = []
        ram_avail = live.get("ram_available_gb")
        mem_pct = live.get("memory_load_pct")
        if isinstance(ram_avail, (int, float)) and ram_avail < ram_min_free_gb:
            alerts.append(f"Low free RAM ({ram_avail} GB < {ram_min_free_gb} GB)")
        if isinstance(mem_pct, (int, float)) and mem_pct >= mem_warn_pct:
            alerts.append(f"High memory usage ({mem_pct}%)")
        if disk_pct >= disk_warn_pct:
            alerts.append(f"High disk usage ({disk_pct}%)")

        notification: dict[str, Any] | None = None
        if alerts:
            notification = self._notifications.notify(
                "system_health",
                "System Health Alert",
                "; ".join(alerts),
                severity="warning",
                priority="high",
                dedup_key=f"sys_health:{'|'.join(alerts)}",
                metadata={
                    "ram_available_gb": ram_avail,
                    "memory_load_pct": mem_pct,
                    "disk_used_pct": disk_pct,
                },
            )
        return {
            "healthy": not alerts,
            "alerts": alerts,
            "ram_available_gb": ram_avail,
            "memory_load_pct": mem_pct,
            "disk_used_pct": disk_pct,
            "notification": notification,
        }

    def generate_daily_summary(self, *, announce: bool | None = None) -> dict[str, Any]:
        sched_store = (
            getattr(self._scheduler, "store", None) or getattr(self._scheduler, "_store", None)
            if self._scheduler is not None
            else None
        )
        sched_count = (
            len(sched_store.list_tasks())
            if sched_store is not None and callable(getattr(sched_store, "list_tasks", None))
            else 0
        )
        pending_rems = len(self.list_reminders(status="pending"))
        auto_tasks = self._orchestrator.list_tasks(limit=20) if self._orchestrator is not None else []
        completed_today = sum(1 for t in auto_tasks if t.get("status") == "completed")
        failed_today = sum(1 for t in auto_tasks if t.get("status") == "failed")
        health = self.check_system_health()
        summary = (
            f"Daily Jarvis Summary: {sched_count} scheduled task(s), {pending_rems} pending reminder(s), "
            f"{completed_today} completed / {failed_today} failed autonomous task(s). "
            f"Host status: {'Healthy' if health['healthy'] else 'Attention needed'}."
        )
        notif = self._notifications.notify(
            "daily_summary",
            "Jarvis Daily Summary",
            summary,
            severity="info",
            priority="normal",
            dedup_key=f"daily_summary:{_utc_now().date().isoformat()}",
            announce=announce,
        )
        return {"summary": summary, "health": health, "notification": notif}

    # Personal Teachable Workflow Skills -------------------------------------
    def create_personal_skill(
        self,
        *,
        name: str = "",
        description: str = "",
        trigger_phrase: str = "",
        steps: list[dict[str, Any]] | None = None,
        instruction: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        if instruction.strip():
            parsed = parse_teach_skill_instruction(instruction)
            eff_name = name.strip() or parsed["name"]
            eff_desc = description.strip() or parsed["description"]
            eff_trigger = trigger_phrase.strip().lower() or parsed["trigger_phrase"]
            eff_steps = steps if steps is not None else parsed["steps"]
        else:
            eff_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
            eff_trigger = " ".join(trigger_phrase.strip().lower().split())
            eff_desc = description.strip() or eff_name
            eff_steps = list(steps or [])

        if not eff_name or not eff_trigger or not eff_steps:
            raise ValueError(
                "Personal skill requires 'trigger_phrase' (or 'instruction') and at least one step."
            )

        requires_approval = any(
            bool(s.get("requires_approval"))
            or s.get("type") in {"open_app", "open_path", "run_workflow", "file_write"}
            for s in eff_steps
        )
        sid = f"pskill_{uuid.uuid4().hex[:10]}"
        now = _utc_now().isoformat()
        self._db.execute(
            """
            INSERT INTO personal_skills(
                id, name, description, trigger_phrase, steps_json, enabled,
                requires_approval, last_run_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                sid,
                eff_name,
                eff_desc,
                eff_trigger,
                json.dumps(eff_steps),
                1 if enabled else 0,
                1 if requires_approval else 0,
                now,
                now,
            ),
        )
        return self.get_personal_skill(sid) or {}

    def _skill_row_to_dict(self, row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "description": str(row["description"]),
            "trigger_phrase": str(row["trigger_phrase"]),
            "steps": json.loads(row["steps_json"] or "[]"),
            "enabled": bool(row["enabled"]),
            "requires_approval": bool(row["requires_approval"]),
            "last_run_at": row["last_run_at"],
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def list_personal_skills(self) -> list[dict[str, Any]]:
        rows = self._db.fetchall("SELECT * FROM personal_skills ORDER BY created_at DESC")
        return [self._skill_row_to_dict(r) for r in rows]

    def get_personal_skill(self, skill_id: str) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT * FROM personal_skills WHERE id = ?", (skill_id,))
        return self._skill_row_to_dict(row) if row else None

    def update_personal_skill(
        self,
        skill_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        trigger_phrase: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_personal_skill(skill_id)
        if existing is None:
            return None
        new_steps = list(steps) if steps is not None else existing["steps"]
        req_app = any(
            bool(s.get("requires_approval"))
            or s.get("type") in {"open_app", "open_path", "run_workflow", "file_write"}
            for s in new_steps
        )
        self._db.execute(
            """
            UPDATE personal_skills
            SET name = ?, description = ?, trigger_phrase = ?, steps_json = ?,
                enabled = ?, requires_approval = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                (name.strip() if name is not None else existing["name"]),
                (description.strip() if description is not None else existing["description"]),
                (
                    " ".join(trigger_phrase.strip().lower().split())
                    if trigger_phrase is not None
                    else existing["trigger_phrase"]
                ),
                json.dumps(new_steps),
                1 if (existing["enabled"] if enabled is None else enabled) else 0,
                1 if req_app else 0,
                _utc_now().isoformat(),
                skill_id,
            ),
        )
        return self.get_personal_skill(skill_id)

    def delete_personal_skill(self, skill_id: str) -> bool:
        return self._db.execute("DELETE FROM personal_skills WHERE id = ?", (skill_id,)).rowcount > 0

    def match_enabled_skill(self, transcript: str) -> dict[str, Any] | None:
        low = " ".join(transcript.lower().strip().rstrip(".!?").split())
        best: dict[str, Any] | None = None
        for sk in self.list_personal_skills():
            trig = sk["trigger_phrase"]
            if not trig:
                continue
            if trig in low:
                if best is None or len(trig) > len(best["trigger_phrase"]):
                    best = sk
        return best

    def run_personal_skill(self, skill_id: str, *, approved_id: str = "") -> dict[str, Any]:
        skill = self.get_personal_skill(skill_id)
        if skill is None:
            raise KeyError(f"Personal skill '{skill_id}' not found.")
        if not skill["enabled"]:
            raise RuntimeError(f"Personal skill '{skill['name']}' is disabled.")

        sensitive_steps = [
            s
            for s in skill["steps"]
            if s.get("requires_approval")
            or s.get("type") in {"open_app", "open_path", "run_workflow", "file_write"}
        ]
        if sensitive_steps:
            pre_approved = False
            if approved_id and self._approvals is not None:
                act = self._approvals.get_action(approved_id)
                pre_approved = bool(act and act.get("status") == "approved")
            if not pre_approved:
                if self._approvals is not None:
                    req = self._approvals.request_approval(
                        action_type="personal_skill",
                        description=(
                            f"Run personal skill '{skill['name']}' ({len(sensitive_steps)} sensitive step(s))"
                        ),
                        payload={"skill_id": skill_id, "steps": sensitive_steps},
                        permission_key=f"personal_skill:{skill_id}:{_utc_now().timestamp()}",
                        tier="high",
                    )
                    aid = str(req["id"])
                else:
                    aid = f"apr_{uuid.uuid4().hex[:10]}"
                return {
                    "ok": False,
                    "approval_required": True,
                    "approval_id": aid,
                    "skill_id": skill_id,
                    "detail": (
                        "Explicit approval required before executing sensitive steps "
                        f"in skill '{skill['name']}'."
                    ),
                }

        results: list[dict[str, Any]] = []
        for idx, step in enumerate(skill["steps"]):
            stype = str(step.get("type") or "notify").lower()
            try:
                out = self._execute_skill_step(step, stype)
                results.append({"step": idx + 1, "type": stype, "ok": True, "output": out})
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"
                results.append({"step": idx + 1, "type": stype, "ok": False, "error": err})
                if self._notifications is not None:
                    self._notifications.notify(
                        "task_failed",
                        f"Skill Failed: {skill['name']}",
                        f"Step {idx + 1} ({stype}) failed: {err}",
                        severity="high",
                    )
                return {"ok": False, "skill": skill, "results": results, "error": err}

        now = _utc_now().isoformat()
        self._db.execute(
            "UPDATE personal_skills SET last_run_at = ?, updated_at = ? WHERE id = ?", (now, now, skill_id)
        )
        if self._notifications is not None:
            self._notifications.notify(
                "task_finished",
                f"Skill Completed: {skill['name']}",
                f"Executed {len(results)} step(s) for '{skill['trigger_phrase']}'.",
                severity="info",
            )
        return {"ok": True, "skill": self.get_personal_skill(skill_id), "results": results}

    def _execute_skill_step(self, step: dict[str, Any], stype: str) -> Any:
        if stype == "open_app" and self._desktop is not None:
            return self._desktop.open_app(
                str(step.get("app") or "vscode"), dry_run=bool(step.get("dry_run", False))
            )
        if stype == "open_path" and self._desktop is not None:
            raw_path = str(step.get("path") or ".")
            if "jarvis" in raw_path.lower() and self._desktop.policy.authorized_dirs:
                raw_path = self._desktop.policy.authorized_dirs[0]
            return self._desktop.open_path(raw_path)
        if stype == "check_system":
            if self._plugins is not None:
                return self._plugins.execute("system_info", {}, agent_id="personal_skill")["result"]
            return self.check_system_health()
        if stype == "run_workflow" and self._desktop is not None:
            return self._desktop.run_workflow(str(step.get("workflow_id") or "project_tests"), approved=True)
        if stype == "summarize_notes" and self._plugins is not None:
            return self._plugins.execute(
                "local_notes_memory", {"action": "list_notes"}, agent_id="personal_skill"
            )["result"]
        if stype == "search_knowledge" and self._knowledge is not None:
            return self._knowledge.search(str(step.get("query") or ""), limit=5)
        if stype == "run_plugin" and self._plugins is not None:
            return self._plugins.execute(
                str(step.get("plugin_id") or ""),
                dict(step.get("arguments") or {}),
                agent_id="personal_skill",
            )
        return {"noted": str(step.get("message") or step.get("label") or stype)}
