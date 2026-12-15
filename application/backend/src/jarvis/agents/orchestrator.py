"""Prompt 7: Autonomous Goal Planner, Executor & Guarded Task Orchestrator.

Extends existing Jarvis orchestration (`AgentRegistry`, `BaseAgent`, `ToolExecutor`,
`ApprovalStore`, `AuditLogger`, `EventBus`, `NotificationService`, `TaskRouterPolicy`)
with sequential 8 GB RAM-safe execution, step decomposition, retry handling,
approval checkpoints, honest completion verification, global pause, and emergency stop.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from jarvis.agents.base import AgentResult
from jarvis.agents.manager import ensure_builtin_agents
from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import AgentRegistry, ToolRegistry
from jarvis.core.types import AgentContext
from jarvis.db.core_db import CoreDatabase
from jarvis.security.approvals import ApprovalStore
from jarvis.tools.builtins import ensure_builtin_tools

logger = logging.getLogger(__name__)

AUTONOMOUS_TASK_STATUSES = (
    "pending",
    "planning",
    "running",
    "waiting_for_approval",
    "completed",
    "failed",
    "cancelled",
)

_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
_CANCELLABLE_STATUSES = {"pending", "planning", "running", "waiting_for_approval"}
_SENSITIVE_ACTION_RE = re.compile(
    r"\b(write|edit|patch|modify|overwrite|delete|remove|shell|execute command|run test|"
    r"pytest|build|deploy|send message|telegram|email|schedule)\b",
    re.IGNORECASE,
)


class OrchestratorError(RuntimeError):
    """Raised when an orchestrator state transition or safety control rejects an action."""


class OrchestratorHaltedError(OrchestratorError):
    """Raised when global pause or emergency stop blocks planning/execution."""


class OrchestratorBusyError(OrchestratorError):
    """Raised when sequential concurrency capacity is occupied and wait=False."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class AutonomousTaskOrchestrator:
    """Goal-driven autonomous task orchestrator engineered for 8 GB RAM hardware safety."""

    def __init__(
        self,
        *,
        db: CoreDatabase,
        agent_factory: Callable[[str], Any],
        pipeline: Any = None,
        tool_executor: Any = None,
        approval_store: ApprovalStore | None = None,
        audit_logger: Any = None,
        notification_service: Any = None,
        bus: EventBus | None = None,
        config: Any = None,
        desktop_service: Any = None,
        max_concurrent_tasks: int = 1,
    ) -> None:
        self._db = db
        self._agent_factory = agent_factory
        self._pipeline = pipeline
        self._tool_executor = tool_executor
        self._approvals = approval_store
        self._audit = audit_logger
        self._notifications = notification_service
        self._bus = bus
        self._config = config
        self._desktop = desktop_service

        self._cond = threading.Condition()
        self._active_task_ids: set[str] = set()
        self._cancel_requested: set[str] = set()
        self._bg_threads: dict[str, threading.Thread] = {}
        self._step_verifier: Callable[[dict[str, Any], AgentResult], tuple[bool, str]] | None = None

        default_limit = max(1, min(4, int(max_concurrent_tasks)))
        self._ensure_controls_row(default_limit)

    # Controls & Safety State ------------------------------------------------
    def _ensure_controls_row(self, max_concurrent: int) -> None:
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT OR IGNORE INTO orchestrator_controls (
                    id, global_paused, emergency_stop, emergency_reason,
                    max_concurrent_tasks, updated_at
                ) VALUES (1, 0, 0, '', ?, ?)
                """,
                (max_concurrent, _utc_now()),
            )
            self._db._conn.commit()

    def get_controls(self) -> dict[str, Any]:
        with self._db._lock:
            row = self._db._conn.execute("SELECT * FROM orchestrator_controls WHERE id = 1").fetchone()
        if row is None:
            return {
                "global_paused": False,
                "emergency_stop": False,
                "emergency_reason": "",
                "max_concurrent_tasks": 1,
                "active_tasks": 0,
                "active_task_ids": [],
                "sequential_mode": True,
                "updated_at": _utc_now(),
            }
        with self._cond:
            active_ids = sorted(self._active_task_ids)
        limit = max(1, int(row["max_concurrent_tasks"]))
        return {
            "global_paused": bool(row["global_paused"]),
            "emergency_stop": bool(row["emergency_stop"]),
            "emergency_reason": str(row["emergency_reason"] or ""),
            "max_concurrent_tasks": limit,
            "active_tasks": len(active_ids),
            "active_task_ids": active_ids,
            "sequential_mode": limit == 1,
            "updated_at": str(row["updated_at"]),
        }

    def set_max_concurrent_tasks(self, limit: int) -> dict[str, Any]:
        bounded = max(1, min(4, int(limit)))
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE orchestrator_controls SET max_concurrent_tasks = ?, updated_at = ? WHERE id = 1",
                (bounded, _utc_now()),
            )
            self._db._conn.commit()
        with self._cond:
            self._cond.notify_all()
        return self.get_controls()

    def global_pause(self, reason: str = "User paused task orchestration") -> dict[str, Any]:
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE orchestrator_controls SET global_paused = 1, updated_at = ? WHERE id = 1",
                (_utc_now(),),
            )
            self._db._conn.commit()
        self._audit_event("orchestrator.global_pause", "paused", reason)
        self._publish(
            EventType.AGENT_STATUS, {"source": "orchestrator", "global_paused": True, "reason": reason}
        )
        with self._cond:
            self._cond.notify_all()
        return self.get_controls()

    def global_resume(self) -> dict[str, Any]:
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE orchestrator_controls SET global_paused = 0, updated_at = ? WHERE id = 1",
                (_utc_now(),),
            )
            self._db._conn.commit()
        self._audit_event("orchestrator.global_resume", "resumed", "Global orchestration resumed")
        self._publish(EventType.AGENT_STATUS, {"source": "orchestrator", "global_paused": False})
        with self._cond:
            self._cond.notify_all()
        return self.get_controls()

    def trigger_emergency_stop(
        self,
        reason: str = "User triggered emergency stop",
        *,
        halt_desktop: bool = True,
    ) -> dict[str, Any]:
        clean_reason = reason.strip() or "Emergency stop activated"
        now = _utc_now()
        with self._db._lock:
            self._db._conn.execute(
                """
                UPDATE orchestrator_controls
                SET emergency_stop = 1, global_paused = 1, emergency_reason = ?, updated_at = ?
                WHERE id = 1
                """,
                (clean_reason, now),
            )
            rows = self._db._conn.execute(
                "SELECT id, errors_json FROM autonomous_tasks "
                "WHERE status IN ('pending', 'planning', 'running', 'waiting_for_approval')"
            ).fetchall()
            cancelled_ids: list[str] = []
            for r in rows:
                tid = str(r["id"])
                cancelled_ids.append(tid)
                errs = self._parse_json(r["errors_json"], [])
                errs.append(
                    {
                        "step_id": "emergency_stop",
                        "attempt": 0,
                        "error": f"Emergency stop activated: {clean_reason}",
                        "timestamp": now,
                    }
                )
                self._db._conn.execute(
                    """
                    UPDATE autonomous_tasks
                    SET status = 'cancelled', completed_at = ?, updated_at = ?, errors_json = ?
                    WHERE id = ?
                    """,
                    (now, now, json.dumps(errs), tid),
                )
            self._db._conn.commit()

        with self._cond:
            self._cancel_requested.update(cancelled_ids)
            self._cond.notify_all()

        if halt_desktop and self._desktop is not None and hasattr(self._desktop, "trigger_emergency_stop"):
            try:
                self._desktop.trigger_emergency_stop(clean_reason)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Desktop emergency stop propagation warning: %s", exc)

        self._audit_event(
            "orchestrator.emergency_stop",
            "halted",
            f"reason={clean_reason} cancelled={cancelled_ids}",
        )
        self._publish(
            EventType.SECURITY_BLOCK,
            {
                "source": "orchestrator",
                "emergency_stop": True,
                "reason": clean_reason,
                "cancelled_ids": cancelled_ids,
            },
        )
        self._notify(
            "task_failed",
            "JARVIS Orchestrator Emergency Stop",
            f"All autonomous tasks halted ({len(cancelled_ids)} cancelled): {clean_reason}",
            severity="high",
        )
        controls = self.get_controls()
        controls["cancelled_tasks"] = cancelled_ids
        return controls

    def reset_emergency_stop(self, notes: str = "", *, resume_desktop: bool = True) -> dict[str, Any]:
        with self._db._lock:
            self._db._conn.execute(
                """
                UPDATE orchestrator_controls
                SET emergency_stop = 0, global_paused = 0, emergency_reason = '', updated_at = ?
                WHERE id = 1
                """,
                (_utc_now(),),
            )
            self._db._conn.commit()
        if resume_desktop and self._desktop is not None and hasattr(self._desktop, "reset_emergency_stop"):
            try:
                self._desktop.reset_emergency_stop(notes or "orchestrator_reset")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Desktop emergency stop reset warning: %s", exc)
        self._audit_event("orchestrator.emergency_reset", "reset", notes or "manual_reset")
        with self._cond:
            self._cond.notify_all()
        return self.get_controls()

    # Goal Creation & Planning -----------------------------------------------
    def create_task(
        self,
        goal: str,
        *,
        preferred_agent: str | None = None,
        preferred_model: str | None = None,
        preferred_tools: list[str] | None = None,
        max_retries: int = 1,
        require_approval: bool = False,
        auto_plan: bool = True,
    ) -> dict[str, Any]:
        clean_goal = goal.strip()
        if not clean_goal:
            raise ValueError("Task goal cannot be empty.")

        self._assert_not_emergency_stopped()
        bounded_retries = max(0, min(5, int(max_retries)))
        tid = f"task_{uuid.uuid4().hex[:12]}"
        now = _utc_now()

        selected_agent = self._select_agent(clean_goal, preferred_agent)
        selected_tools, approval_map = self._select_tools(clean_goal, selected_agent, preferred_tools)
        route_info = self._select_model(clean_goal, selected_agent, preferred_model)

        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO autonomous_tasks (
                    id, goal, plan_json, steps_json, status, selected_agent,
                    selected_model, selected_tools_json, progress_pct, current_step,
                    retries_used, max_retries, approval_id, started_at, completed_at,
                    errors_json, result, completion_summary, verification_json,
                    created_at, updated_at
                ) VALUES (
                    ?, ?, '{}', '[]', 'pending', ?, ?, ?, 0, 0, 0, ?,
                    '', NULL, NULL, '[]', '', '', '{}', ?, ?
                )
                """,
                (
                    tid,
                    clean_goal,
                    selected_agent,
                    str(route_info.get("model") or "qwen2.5:3b"),
                    json.dumps(selected_tools),
                    bounded_retries,
                    now,
                    now,
                ),
            )
            self._db._conn.commit()

        self._audit_event("orchestrator.task_created", "pending", f"task={tid} agent={selected_agent}")
        self._publish(EventType.AGENT_STATUS, {"task_id": tid, "status": "pending", "agent": selected_agent})

        if auto_plan:
            return self.plan_task(
                tid,
                preferred_agent=selected_agent,
                preferred_model=str(route_info.get("model") or ""),
                preferred_tools=selected_tools,
                approval_map=approval_map,
                require_approval=require_approval,
            )
        return self.get_task(tid) or {}

    def plan_task(
        self,
        task_id: str,
        *,
        preferred_agent: str | None = None,
        preferred_model: str | None = None,
        preferred_tools: list[str] | None = None,
        approval_map: dict[str, bool] | None = None,
        require_approval: bool = False,
    ) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        if task["status"] in _TERMINAL_STATUSES:
            raise OrchestratorError(f"Cannot re-plan task in terminal state '{task['status']}'.")
        self._assert_not_emergency_stopped()

        self._update_fields(task_id, status="planning")
        self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "planning"})

        goal = task["goal"]
        agent = self._select_agent(goal, preferred_agent or task.get("selected_agent"))
        tools, tool_approvals = self._select_tools(goal, agent, preferred_tools or task.get("selected_tools"))
        merged_approvals = {**tool_approvals, **(approval_map or {})}
        route = self._select_model(goal, agent, preferred_model or task.get("selected_model"))
        steps = self._decompose_goal(
            goal=goal,
            selected_agent=agent,
            selected_tools=tools,
            approval_map=merged_approvals,
            max_retries=int(task.get("max_retries", 1)),
            force_approval=require_approval,
        )
        controls = self.get_controls()
        plan = {
            "summary": (
                f"Decomposed into {len(steps)} sequential step(s) for agent '{agent}' "
                f"using model '{route['model']}'."
            ),
            "strategy": "sequential_verified",
            "constraints": {
                "max_concurrent_tasks": controls["max_concurrent_tasks"],
                "sequential": controls["max_concurrent_tasks"] == 1,
                "offline_safe": not bool(route.get("cloud_required")),
            },
            "route": route,
            "steps": [
                {"id": s["id"], "title": s["title"], "requires_approval": s["requires_approval"]}
                for s in steps
            ],
        }
        updated = self._update_fields(
            task_id,
            status="pending",
            selected_agent=agent,
            selected_model=str(route["model"]),
            selected_tools=tools,
            plan=plan,
            steps=steps,
            progress_pct=0,
            current_step=0,
        )
        self._publish(
            EventType.AGENT_STATUS, {"task_id": task_id, "status": "pending", "planned_steps": len(steps)}
        )
        return updated or {}

    # Execution, Retry & Approval Checkpoints --------------------------------
    def run_task(
        self, task_id: str, *, wait_for_slot: bool = True, slot_timeout: float = 15.0
    ) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        if task["status"] in _TERMINAL_STATUSES:
            raise OrchestratorError(f"Task '{task_id}' is already in terminal state '{task['status']}'.")
        if task["status"] == "waiting_for_approval":
            return task

        self._assert_not_halted()
        if not task.get("steps"):
            task = self.plan_task(task_id)

        self._acquire_execution_slot(task_id, wait=wait_for_slot, timeout=slot_timeout)
        try:
            return self._execute_task_locked(task_id)
        finally:
            self._release_execution_slot(task_id)

    def start_task_background(self, task_id: str) -> dict[str, Any]:
        """Queue and start an autonomous task in a daemon worker without blocking the caller."""
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        self._assert_not_halted()
        if not task.get("steps"):
            task = self.plan_task(task_id)

        def _worker() -> None:
            try:
                self.run_task(task_id, wait_for_slot=True, slot_timeout=120.0)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Background task %s ended with error: %s", task_id, exc)
            finally:
                with self._cond:
                    self._bg_threads.pop(task_id, None)

        th = threading.Thread(target=_worker, name=f"jarvis-task-{task_id}", daemon=True)
        with self._cond:
            self._bg_threads[task_id] = th
        th.start()
        latest = self.get_task(task_id) or task
        latest["background"] = True
        latest["acknowledged"] = True
        return latest

    def resolve_approval(
        self,
        task_id: str,
        *,
        approve: bool,
        remember: bool = False,
        notes: str = "",
        resume_execution: bool = True,
    ) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        if task["status"] != "waiting_for_approval":
            raise OrchestratorError(
                f"Task '{task_id}' is not waiting for approval (status='{task['status']}')."
            )

        action_id = str(task.get("approval_id") or "")
        if action_id and self._approvals is not None:
            resolved = self._approvals.resolve(action_id, approve=approve, remember=remember, notes=notes)
            if resolved is None:
                logger.warning(
                    "Approval action %s could not be resolved cleanly (expired or missing).", action_id
                )

        self._audit_event(
            "orchestrator.approval_resolved",
            "approved" if approve else "denied",
            f"task={task_id} approval_id={action_id} notes={notes}",
        )
        steps = list(task["steps"])
        idx = int(task["current_step"])
        now = _utc_now()

        if not approve:
            if 0 <= idx < len(steps):
                steps[idx]["status"] = "failed"
                steps[idx]["error"] = "Approval denied by user."
                steps[idx]["completed_at"] = now
            errors = list(task["errors"])
            errors.append(
                {
                    "step_id": steps[idx]["id"] if 0 <= idx < len(steps) else "approval",
                    "attempt": 0,
                    "error": "Approval checkpoint denied by user.",
                    "timestamp": now,
                }
            )
            failed = self._update_fields(
                task_id,
                status="failed",
                approval_id="",
                steps=steps,
                errors=errors,
                completed_at=now,
                verification={
                    "verified": False,
                    "checks": ["approval_checkpoint_denied"],
                    "reason": "Task halted because sensitive step approval was denied.",
                },
            )
            self._notify(
                "task_failed",
                f"Task Denied: {task['goal'][:60]}",
                "Sensitive approval checkpoint denied.",
                severity="medium",
            )
            self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "failed"})
            return failed or {}

        if 0 <= idx < len(steps):
            steps[idx]["approved"] = True
            steps[idx]["approved_checkpoint_id"] = action_id
            steps[idx]["status"] = "pending"
            steps[idx]["error"] = ""
        updated = self._update_fields(task_id, status="pending", approval_id="", steps=steps)
        if not resume_execution:
            return updated or {}
        return self.run_task(task_id)

    def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        if task["status"] not in _CANCELLABLE_STATUSES:
            raise OrchestratorError(f"Task '{task_id}' cannot be cancelled from status '{task['status']}'.")

        with self._cond:
            self._cancel_requested.add(task_id)
            self._cond.notify_all()

        now = _utc_now()
        steps = list(task["steps"])
        for step in steps:
            if step["status"] in {"pending", "running", "waiting_for_approval"}:
                step["status"] = "cancelled"
        errors = list(task["errors"])
        errors.append({"step_id": "cancel", "attempt": 0, "error": reason, "timestamp": now})

        updated = self._update_fields(
            task_id,
            status="cancelled",
            approval_id="",
            steps=steps,
            errors=errors,
            completed_at=now,
        )
        self._audit_event("orchestrator.task_cancelled", "cancelled", f"task={task_id} reason={reason}")
        self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "cancelled", "reason": reason})
        self._notify("task_failed", f"Task Cancelled: {task['goal'][:60]}", reason, severity="low")
        return updated or {}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._db._lock:
            row = self._db._conn.execute("SELECT * FROM autonomous_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_tasks(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self._db._lock:
            if status:
                rows = self._db._conn.execute(
                    "SELECT * FROM autonomous_tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status.strip().lower(), safe_limit),
                ).fetchall()
            else:
                rows = self._db._conn.execute(
                    "SELECT * FROM autonomous_tasks ORDER BY created_at DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    # Internal Execution Engine ----------------------------------------------
    def _execute_task_locked(self, task_id: str) -> dict[str, Any]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")

        now = _utc_now()
        started_at = task.get("started_at") or now
        steps = list(task["steps"])
        errors = list(task["errors"])
        retries_used = int(task.get("retries_used", 0))
        max_retries = int(task.get("max_retries", 1))
        total_steps = max(1, len(steps))

        self._update_fields(task_id, status="running", started_at=started_at)
        self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "running"})
        self._notify(
            "task_started",
            f"Task Started: {task['goal'][:60]}",
            f"Agent {task['selected_agent']} running {total_steps} step(s).",
        )

        collected_outputs: list[str] = [
            str(s["output"])
            for s in steps
            if s.get("status") == "completed" and str(s.get("output") or "").strip()
        ]

        for idx, step in enumerate(steps):
            if self._is_cancelled_or_halted(task_id):
                return self._handle_abort(task_id, steps, errors, idx)

            if step.get("status") == "completed" and step.get("verified"):
                continue

            self._update_fields(task_id, current_step=idx)

            # Check sensitive approval gate before step execution
            if step.get("requires_approval") and not step.get("approved"):
                action_id = self._create_approval_checkpoint(task, step, idx)
                step["status"] = "waiting_for_approval"
                paused = self._update_fields(
                    task_id,
                    status="waiting_for_approval",
                    approval_id=action_id,
                    current_step=idx,
                    steps=steps,
                )
                self._publish(
                    EventType.AGENT_STATUS,
                    {"task_id": task_id, "status": "waiting_for_approval", "approval_id": action_id},
                )
                self._notify(
                    "approval_required",
                    f"Approval Required: {step['title']}",
                    f"Goal '{task['goal'][:60]}' paused before step '{step['title']}'.",
                    severity="medium",
                )
                return paused or {}

            # Run step with bounded retry policy
            step_succeeded = False
            last_error = ""
            max_attempts = max(1, max_retries + 1)

            for attempt in range(1, max_attempts + 1):
                if self._is_cancelled_or_halted(task_id):
                    return self._handle_abort(task_id, steps, errors, idx)

                step["status"] = "running"
                step["attempt"] = attempt
                step["started_at"] = step.get("started_at") or _utc_now()
                self._update_fields(task_id, steps=steps, current_step=idx, retries_used=retries_used)

                try:
                    res = self._run_single_step(task, step, prior_outputs=collected_outputs)
                except Exception as exc:  # noqa: BLE001
                    last_error = f"{type(exc).__name__}: {exc}"
                    errors.append(
                        {
                            "step_id": step["id"],
                            "step_title": step["title"],
                            "attempt": attempt,
                            "error": last_error,
                            "timestamp": _utc_now(),
                        }
                    )
                    if attempt < max_attempts:
                        retries_used += 1
                        time.sleep(0.05)
                    continue

                # Mid-turn cancellation / halt check before accepting output
                if self._is_cancelled_or_halted(task_id):
                    return self._handle_abort(task_id, steps, errors, idx)

                # Dynamic ToolExecutor approval pause inside agent run
                pending = res.metadata.get("pending_approval") if isinstance(res.metadata, dict) else None
                if isinstance(pending, dict) and pending.get("id"):
                    action_id = str(pending["id"])
                    step["status"] = "waiting_for_approval"
                    paused = self._update_fields(
                        task_id,
                        status="waiting_for_approval",
                        approval_id=action_id,
                        current_step=idx,
                        steps=steps,
                        errors=errors,
                        retries_used=retries_used,
                    )
                    self._notify(
                        "approval_required",
                        f"Tool Approval Required: {step['title']}",
                        str(pending.get("description") or step["title"]),
                        severity="medium",
                    )
                    return paused or {}

                ok, verify_note = self._verify_step_output(step, res)
                if ok:
                    step["status"] = "completed"
                    step["verified"] = True
                    step["verification_note"] = verify_note
                    step["error"] = ""
                    step["output"] = str(res.content or "").strip()
                    step["completed_at"] = _utc_now()
                    collected_outputs.append(step["output"])
                    progress = round(((idx + 1) / total_steps) * 100)
                    self._update_fields(
                        task_id,
                        steps=steps,
                        current_step=idx,
                        progress_pct=min(99 if idx + 1 < total_steps else 100, progress),
                        errors=errors,
                        retries_used=retries_used,
                    )
                    step_succeeded = True
                    break

                last_error = f"Verification failed: {verify_note}"
                step["error"] = last_error
                errors.append(
                    {
                        "step_id": step["id"],
                        "step_title": step["title"],
                        "attempt": attempt,
                        "error": last_error,
                        "timestamp": _utc_now(),
                    }
                )
                if attempt < max_attempts:
                    retries_used += 1
                    time.sleep(0.05)

            if not step_succeeded:
                step["status"] = "failed"
                step["verified"] = False
                step["error"] = last_error or "Step failed after retries."
                step["completed_at"] = _utc_now()
                failed_task = self._update_fields(
                    task_id,
                    status="failed",
                    steps=steps,
                    current_step=idx,
                    errors=errors,
                    retries_used=retries_used,
                    completed_at=_utc_now(),
                    verification={
                        "verified": False,
                        "checks": [f"step_{idx + 1}_failed"],
                        "reason": step["error"],
                    },
                )
                self._audit_event(
                    "orchestrator.task_failed",
                    "failed",
                    f"task={task_id} step={step['id']} err={step['error']}",
                )
                self._publish(
                    EventType.AGENT_STATUS, {"task_id": task_id, "status": "failed", "error": step["error"]}
                )
                self._notify(
                    "task_failed", f"Task Failed: {task['goal'][:60]}", step["error"], severity="high"
                )
                return failed_task or {}

        # Strict final completion verification gate
        verified, checks, reason, final_result, summary = self._verify_task_completion(task, steps)
        finished_at = _utc_now()
        if not verified:
            errors.append(
                {"step_id": "final_verification", "attempt": 1, "error": reason, "timestamp": finished_at}
            )
            failed_final = self._update_fields(
                task_id,
                status="failed",
                steps=steps,
                errors=errors,
                retries_used=retries_used,
                completed_at=finished_at,
                verification={"verified": False, "checks": checks, "reason": reason},
            )
            self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "failed", "error": reason})
            self._notify(
                "task_failed", f"Task Verification Failed: {task['goal'][:60]}", reason, severity="high"
            )
            return failed_final or {}

        completed = self._update_fields(
            task_id,
            status="completed",
            steps=steps,
            progress_pct=100,
            current_step=max(0, total_steps - 1),
            errors=errors,
            retries_used=retries_used,
            completed_at=finished_at,
            result=final_result,
            completion_summary=summary,
            verification={"verified": True, "checks": checks, "reason": reason},
        )
        self._audit_event("orchestrator.task_completed", "completed", f"task={task_id} steps={total_steps}")
        self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "completed", "progress": 100})
        self._notify("task_finished", f"Task Completed: {task['goal'][:60]}", summary[:200], severity="info")
        return completed or {}

    def _run_single_step(
        self,
        task: dict[str, Any],
        step: dict[str, Any],
        *,
        prior_outputs: list[str],
    ) -> AgentResult:
        agent_key = str(step.get("agent") or task.get("selected_agent") or "native_react")
        agent = self._agent_factory(agent_key)
        prior_text = "\n\n".join(
            f"[Previous step output {i + 1}]: {out[:600]}" for i, out in enumerate(prior_outputs[-3:])
        )
        step_prompt = (
            f"Overall Goal: {task['goal']}\n"
            f"Current Step ({step['step_index'] + 1}): {step['title']}\n"
            f"Instructions: {step['description']}\n"
        )
        if prior_text:
            step_prompt += f"\nContext from earlier verified steps:\n{prior_text}\n"
        step_prompt += "\nReturn concrete results directly from observed evidence."

        # Re-check local/online routing right before running inference
        route = self._select_model(task["goal"], agent_key, task.get("selected_model"))
        step_tools = list(step.get("tools") or task.get("selected_tools") or [])

        ctx = AgentContext(
            session_id=str(task["id"]),
            user_id="local",
            channel="orchestrator",
            max_turns=6,
            tools=step_tools,
            metadata={
                "model": route["model"],
                "engine": route["engine"],
                "agent": agent_key,
                "task_id": task["id"],
                "step_id": step["id"],
                "approved_checkpoint_id": str(step.get("approved_checkpoint_id") or ""),
            },
        )
        return agent.run(step_prompt, context=ctx)

    # Verification Helpers ---------------------------------------------------
    def _verify_step_output(self, step: dict[str, Any], res: AgentResult) -> tuple[bool, str]:
        if self._step_verifier is not None:
            return self._step_verifier(step, res)

        content = str(res.content or "").strip()
        if not content:
            return False, "Agent returned empty output."
        lower = content.lower()
        if lower.startswith("action pending user approval"):
            return False, "Step paused awaiting approval."
        if res.tool_results and all(not tr.success for tr in res.tool_results):
            return False, "All invoked tools failed during step execution."
        return True, "Non-empty verified step output received."

    def _verify_task_completion(
        self, task: dict[str, Any], steps: list[dict[str, Any]]
    ) -> tuple[bool, list[str], str, str, str]:
        checks: list[str] = []
        if not steps:
            return False, ["no_steps"], "Task has no executed steps.", "", ""
        incomplete = [s["title"] for s in steps if s.get("status") != "completed" or not s.get("verified")]
        if incomplete:
            return (
                False,
                ["incomplete_steps"],
                f"Steps not verified complete: {', '.join(incomplete)}",
                "",
                "",
            )
        checks.append("all_steps_completed_and_verified")
        outputs = [str(s.get("output") or "").strip() for s in steps if str(s.get("output") or "").strip()]
        if not outputs:
            return False, ["empty_deliverable"], "No deliverable output produced across steps.", "", ""
        checks.append("non_empty_deliverable_verified")
        final_result = outputs[-1]
        summary = (
            f"Completed '{task['goal']}' across {len(steps)} verified step(s) "
            f"using agent '{task['selected_agent']}' and model '{task['selected_model']}'. "
            f"Final result preview: {final_result[:240]}"
        )
        checks.append("summary_generated")
        return True, checks, "All steps verified and deliverable validated.", final_result, summary

    # Selection & Decomposition Helpers --------------------------------------
    def _select_agent(self, goal: str, preferred_agent: str | None = None) -> str:
        ensure_builtin_agents()
        pref = (preferred_agent or "").strip()
        if pref and AgentRegistry.contains(pref):
            return pref

        low = goal.lower()
        if any(
            k in low
            for k in ("code", "python", "typescript", "react", "bug", "refactor", "pytest", "patch", "script")
        ):
            if AgentRegistry.contains("claude_code"):
                return "claude_code"
        if any(
            k in low
            for k in (
                "research",
                "analyze",
                "analyse",
                "summarize",
                "summarise",
                "document",
                "pdf",
                "knowledge",
                "study",
                "compare",
            )
        ):
            if AgentRegistry.contains("deep_research"):
                return "deep_research"
        if any(k in low for k in ("calculate", "compute", "math", "equation", "statistics")):
            if AgentRegistry.contains("rlm"):
                return "rlm"
        if any(k in low for k in ("digest", "morning briefing", "daily summary")):
            if AgentRegistry.contains("morning_digest"):
                return "morning_digest"
        if any(k in low for k in ("workflow", "orchestrate", "plan", "multi-step", " and then ", ";")):
            if AgentRegistry.contains("orchestrator"):
                return "orchestrator"
        return "native_react" if AgentRegistry.contains("native_react") else "simple"

    def _select_tools(
        self,
        goal: str,
        selected_agent: str,
        preferred_tools: list[str] | None = None,
    ) -> tuple[list[str], dict[str, bool]]:
        ensure_builtin_tools(include_templates=False)
        disabled = set(getattr(getattr(self._config, "tools", None), "disabled_tools", []) or [])
        available = [k for k in ToolRegistry.keys() if k not in disabled]
        avail_set = set(available)

        chosen: list[str] = []
        for t in preferred_tools or []:
            if t in avail_set and t not in chosen:
                chosen.append(t)

        low = goal.lower()
        mapping: list[tuple[tuple[str, ...], list[str]]] = [
            (
                ("file", "read", "code", "repo", "folder", "directory", "search", "find", "inspect", "log"),
                ["list_dir", "glob_files", "grep_search", "file_read"],
            ),
            (("memory", "note", "remember", "knowledge", "bookmark", "link", "summarize"), ["memory_search"]),
            (
                ("calculate", "compute", "math", "date", "time", "json"),
                ["calculator", "datetime", "json_parse"],
            ),
            (
                ("write", "edit", "patch", "modify", "create file", "fix", "refactor"),
                ["file_write", "apply_patch"],
            ),
            (("test", "pytest", "shell", "command", "run ", "build", "lint"), ["shell_exec"]),
            (("notify", "alert", "proactive", "schedule"), ["proactive_tools"]),
        ]
        for keywords, tools in mapping:
            if any(k in low for k in keywords):
                for t in tools:
                    if t in avail_set and t not in chosen:
                        chosen.append(t)

        if selected_agent == "rlm" and "repl" in avail_set and "repl" not in chosen:
            if any(k in low for k in ("python", "script", "repl", "program")):
                chosen.insert(0, "repl")

        if not chosen:
            for fallback in ("file_read", "list_dir", "memory_search", "calculator", "datetime"):
                if fallback in avail_set and fallback not in chosen:
                    chosen.append(fallback)

        approval_map: dict[str, bool] = {}
        for t in chosen:
            tool = ToolRegistry.get(t)
            approval_map[t] = bool(getattr(tool.definition, "requires_approval", False))
        return chosen, approval_map

    def _select_model(
        self, goal: str, selected_agent: str, preferred_model: str | None = None
    ) -> dict[str, Any]:
        task_type = "general"
        if selected_agent in {"claude_code", "opencode", "rlm"}:
            task_type = "coding"
        elif selected_agent in {"deep_research", "orchestrator"}:
            task_type = "complex"

        pref = (preferred_model or "").strip() or None
        if self._pipeline is not None and hasattr(self._pipeline, "preview_route"):
            route = self._pipeline.preview_route(
                query=goal,
                model=pref,
                agent=selected_agent,
                task_type=task_type,
                model_override=bool(pref),
            )
            if route.get("blocked"):
                fallback_model = getattr(
                    getattr(self._config, "intelligence", None), "fallback_model", "qwen2.5:3b"
                )
                return {
                    "model": str(fallback_model),
                    "engine": "ollama",
                    "provider": "ollama",
                    "reason": f"fallback:{route.get('reason', 'blocked')}",
                    "cloud_required": False,
                }
            eng = str(route.get("engine") or "ollama")
            return {
                "model": str(route.get("model") or "qwen2.5:3b"),
                "engine": eng,
                "provider": str(route.get("provider") or eng),
                "reason": str(route.get("reason") or "routed"),
                "cloud_required": eng == "cloud",
            }
        return {
            "model": pref or "qwen2.5:3b",
            "engine": "ollama",
            "provider": "ollama",
            "reason": "local_default",
            "cloud_required": False,
        }

    def _decompose_goal(
        self,
        *,
        goal: str,
        selected_agent: str,
        selected_tools: list[str],
        approval_map: dict[str, bool],
        max_retries: int,
        force_approval: bool = False,
    ) -> list[dict[str, Any]]:
        parts = [
            p.strip(" .")
            for p in re.split(
                (
                    r"\s*(?:;|->|\bthen\b|\band then\b|\band\b(?=\s+(?:write|save|verify|"
                    r"summarize|run|edit|create|patch|notify|analyze|analyse|check|search|find)))\s*"
                ),
                goal.strip(),
                flags=re.IGNORECASE,
            )
            if p.strip(" .")
        ]
        if not parts:
            parts = [goal.strip()]
        parts = parts[:5]

        safe_tools = [t for t in selected_tools if not approval_map.get(t, False)]
        steps: list[dict[str, Any]] = []
        for idx, clause in enumerate(parts):
            needs_sensitive = force_approval or bool(_SENSITIVE_ACTION_RE.search(clause))
            if not needs_sensitive and len(parts) == 1:
                needs_sensitive = any(approval_map.get(t, False) for t in selected_tools)

            step_tools = list(selected_tools if needs_sensitive else (safe_tools or selected_tools))
            step_needs_approval = bool(
                force_approval
                or (
                    needs_sensitive
                    and bool(
                        _SENSITIVE_ACTION_RE.search(clause)
                        or any(approval_map.get(t, False) for t in step_tools)
                    )
                )
            )

            steps.append(
                {
                    "step_index": idx,
                    "id": f"step_{idx + 1}",
                    "title": clause[:72] if len(parts) > 1 else "Execute Objective",
                    "description": clause,
                    "agent": selected_agent,
                    "tools": step_tools,
                    "requires_approval": step_needs_approval,
                    "approved": False,
                    "status": "pending",
                    "attempt": 0,
                    "max_retries": max_retries,
                    "output": "",
                    "verified": False,
                    "verification_note": "",
                    "error": "",
                    "started_at": None,
                    "completed_at": None,
                }
            )

        # Final read-only verification & completion summary synthesis step
        synth_idx = len(steps)
        steps.append(
            {
                "step_index": synth_idx,
                "id": f"step_{synth_idx + 1}",
                "title": "Verify Output & Synthesize Summary",
                "description": (
                    f"Verify all deliverables for goal '{goal}' and produce the final factual summary."
                ),
                "agent": selected_agent,
                "tools": safe_tools,
                "requires_approval": False,
                "approved": True,
                "status": "pending",
                "attempt": 0,
                "max_retries": max_retries,
                "output": "",
                "verified": False,
                "verification_note": "",
                "error": "",
                "started_at": None,
                "completed_at": None,
            }
        )
        return steps

    # Concurrency, Pause & Abort Helpers -------------------------------------
    def _assert_not_emergency_stopped(self) -> None:
        controls = self.get_controls()
        if controls["emergency_stop"]:
            raise OrchestratorHaltedError(
                f"Emergency stop is active: {controls['emergency_reason'] or 'reset required'}"
            )
        if self._desktop is not None and getattr(
            getattr(self._desktop, "policy", None), "emergency_stop", False
        ):
            raise OrchestratorHaltedError("Desktop emergency stop is active; reset before running tasks.")

    def _assert_not_halted(self) -> None:
        self._assert_not_emergency_stopped()
        controls = self.get_controls()
        if controls["global_paused"]:
            raise OrchestratorHaltedError("Global task orchestration is paused.")

    def _acquire_execution_slot(self, task_id: str, *, wait: bool, timeout: float) -> None:
        deadline = time.monotonic() + max(0.05, timeout)
        with self._cond:
            while True:
                if task_id in self._cancel_requested:
                    raise OrchestratorError(f"Task '{task_id}' was cancelled before starting.")
                controls = self.get_controls()
                if controls["emergency_stop"]:
                    raise OrchestratorHaltedError("Emergency stop activated while waiting to run.")
                if controls["global_paused"]:
                    raise OrchestratorHaltedError("Orchestrator is globally paused.")
                limit = max(1, int(controls["max_concurrent_tasks"]))
                if len(self._active_task_ids) < limit:
                    self._active_task_ids.add(task_id)
                    return
                if not wait:
                    raise OrchestratorBusyError(
                        f"Concurrency limit reached ({len(self._active_task_ids)}/{limit} active)."
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise OrchestratorBusyError(
                        f"Timed out waiting for sequential execution slot (limit={limit})."
                    )
                self._cond.wait(timeout=min(0.25, remaining))

    def _release_execution_slot(self, task_id: str) -> None:
        with self._cond:
            self._active_task_ids.discard(task_id)
            self._cancel_requested.discard(task_id)
            self._cond.notify_all()

    def _is_cancelled_or_halted(self, task_id: str) -> bool:
        with self._cond:
            if task_id in self._cancel_requested:
                return True
        controls = self.get_controls()
        return bool(controls["emergency_stop"] or controls["global_paused"])

    def _handle_abort(
        self, task_id: str, steps: list[dict[str, Any]], errors: list[dict[str, Any]], idx: int
    ) -> dict[str, Any]:
        controls = self.get_controls()
        with self._cond:
            cancelled = task_id in self._cancel_requested
        now = _utc_now()
        if cancelled or controls["emergency_stop"]:
            for i in range(idx, len(steps)):
                if steps[i]["status"] in {"pending", "running"}:
                    steps[i]["status"] = "cancelled"
            reason = (
                f"Emergency stop: {controls['emergency_reason']}"
                if controls["emergency_stop"]
                else "Cancelled during execution."
            )
            errors.append({"step_id": "abort", "attempt": 0, "error": reason, "timestamp": now})
            updated = self._update_fields(
                task_id, status="cancelled", steps=steps, errors=errors, completed_at=now
            )
            self._publish(
                EventType.AGENT_STATUS, {"task_id": task_id, "status": "cancelled", "reason": reason}
            )
            return updated or {}

        # Global pause keeps task recoverable from current step
        if 0 <= idx < len(steps) and steps[idx]["status"] == "running":
            steps[idx]["status"] = "pending"
        paused = self._update_fields(task_id, status="pending", steps=steps, current_step=idx)
        self._publish(EventType.AGENT_STATUS, {"task_id": task_id, "status": "paused", "current_step": idx})
        return paused or {}

    def _create_approval_checkpoint(self, task: dict[str, Any], step: dict[str, Any], idx: int) -> str:
        desc = f"Approve step {idx + 1} ('{step['title']}') for goal: {task['goal'][:120]}"
        if self._approvals is not None:
            action = self._approvals.request_approval(
                action_type="orchestrator_step",
                description=desc,
                payload={"task_id": task["id"], "step_id": step["id"], "tools": step["tools"]},
                permission_key=f"orchestrator:step:{task['id']}:{step['id']}",
                tier="high",
            )
            action_id = str(action["id"])
        else:
            action_id = f"apr_{uuid.uuid4().hex[:10]}"
        self._audit_event(
            "orchestrator.approval_checkpoint",
            "waiting_for_approval",
            f"task={task['id']} approval_id={action_id}",
        )
        return action_id

    # Persistence & Event Helpers --------------------------------------------
    def _update_fields(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        json_map = {
            "plan": "plan_json",
            "steps": "steps_json",
            "selected_tools": "selected_tools_json",
            "errors": "errors_json",
            "verification": "verification_json",
        }
        cols: list[str] = ["updated_at = ?"]
        vals: list[Any] = [_utc_now()]
        for key, value in fields.items():
            if key in json_map:
                cols.append(f"{json_map[key]} = ?")
                vals.append(json.dumps(value))
            else:
                cols.append(f"{key} = ?")
                vals.append(value)
        vals.append(task_id)
        with self._db._lock:
            self._db._conn.execute(
                f"UPDATE autonomous_tasks SET {', '.join(cols)} WHERE id = ?",
                vals,
            )
            self._db._conn.commit()
        return self.get_task(task_id)

    def _row_to_dict(self, row: Any) -> dict[str, Any]:
        steps = self._parse_json(row["steps_json"], [])
        return {
            "id": str(row["id"]),
            "goal": str(row["goal"]),
            "plan": self._parse_json(row["plan_json"], {}),
            "steps": steps,
            "status": str(row["status"]),
            "selected_agent": str(row["selected_agent"]),
            "selected_model": str(row["selected_model"]),
            "selected_tools": self._parse_json(row["selected_tools_json"], []),
            "progress": int(row["progress_pct"]),
            "total_steps": len(steps),
            "completed_steps": sum(1 for s in steps if s.get("status") == "completed"),
            "current_step": int(row["current_step"]),
            "retries_used": int(row["retries_used"]),
            "max_retries": int(row["max_retries"]),
            "approval_id": str(row["approval_id"] or ""),
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "errors": self._parse_json(row["errors_json"], []),
            "result": str(row["result"] or ""),
            "completion_summary": str(row["completion_summary"] or ""),
            "verification": self._parse_json(row["verification_json"], {}),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _parse_json(raw: Any, default: Any) -> Any:
        if not raw:
            return default
        try:
            return json.loads(str(raw))
        except (ValueError, TypeError):
            return default

    def _publish(self, event_type: EventType, data: dict[str, Any]) -> None:
        if self._bus is not None:
            self._bus.publish(event_type, data)

    def _notify(self, event_type: str, title: str, message: str, *, severity: str = "info") -> None:
        if self._notifications is not None:
            try:
                self._notifications.notify(event_type, title, message, severity=severity)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Notification dispatch failed: %s", exc)

    def _audit_event(self, event_type: str, action: str, detail: str) -> None:
        if self._audit is not None and hasattr(self._audit, "_insert_row"):
            try:
                self._audit._insert_row(
                    timestamp=time.time(),
                    event_type=event_type,
                    findings_json="[]",
                    content_preview=detail[:240],
                    action_taken=action,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Audit event recording failed: %s", exc)
