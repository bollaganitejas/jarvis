"""Cron & interval scheduler supporting full ranges/steps/lists in `core.db` (F035)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from jarvis.db.core_db import CoreDatabase


def _expand_cron_field(token: str, *, min_val: int, max_val: int) -> set[int]:
    """Parse one cron field supporting `*`, `*/step`, `start-end[/step]`, and comma lists."""
    allowed: set[int] = set()
    for part in token.split(","):
        p = part.strip()
        if not p:
            raise ValueError(f"Empty cron token in {token!r}")
        step = 1
        if "/" in p:
            rng_part, step_str = p.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Cron step must be positive: {token!r}")
        else:
            rng_part = p

        if rng_part == "*":
            lo, hi = min_val, max_val
        elif "-" in rng_part:
            lo_s, hi_s = rng_part.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            val = int(rng_part)
            lo, hi = val, val

        if lo < min_val or hi > max_val or lo > hi:
            raise ValueError(f"Cron field out of range [{min_val}..{max_val}]: {token!r}")
        allowed.update(range(lo, hi + 1, step))
    return allowed


def parse_cron_next(expr: str, *, after: datetime | None = None) -> datetime:
    """Compute the next UTC occurrence matching 5-field cron `(min hour dom month dow)`."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"Invalid 5-field cron expression: {expr!r}")
    minutes = _expand_cron_field(parts[0], min_val=0, max_val=59)
    hours = _expand_cron_field(parts[1], min_val=0, max_val=23)
    doms = _expand_cron_field(parts[2], min_val=1, max_val=31)
    months = _expand_cron_field(parts[3], min_val=1, max_val=12)
    dows = _expand_cron_field(parts[4], min_val=0, max_val=7)
    if 7 in dows:
        dows.add(0)

    ref = (after or datetime.now(tz=UTC)).astimezone(UTC).replace(second=0, microsecond=0)
    candidate = ref + timedelta(minutes=1)
    for _ in range(366 * 24 * 60):
        cron_dow = (candidate.weekday() + 1) % 7
        if (
            candidate.month in months
            and candidate.day in doms
            and cron_dow in dows
            and candidate.hour in hours
            and candidate.minute in minutes
        ):
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError(f"Cron expression did not match within 366 days: {expr!r}")


def parse_interval_seconds(value: str) -> int:
    """Parse interval literals such as `'60'`, `'30s'`, `'5m'`, `'2h'`, or `'every 10m'`."""
    clean = value.strip().lower().removeprefix("every").strip()
    if clean.isdigit():
        return max(1, int(clean))
    if clean.endswith("s") and clean[:-1].isdigit():
        return max(1, int(clean[:-1]))
    if clean.endswith("m") and clean[:-1].isdigit():
        return max(1, int(clean[:-1]) * 60)
    if clean.endswith("h") and clean[:-1].isdigit():
        return max(1, int(clean[:-1]) * 3600)
    raise ValueError(f"Unsupported interval expression: {value!r}")


class SchedulerStore:
    """SQLite persistence layer over `core.db.scheduled_tasks` and `task_run_logs`."""

    def __init__(self, db: CoreDatabase) -> None:
        self._db = db

    def create(
        self,
        *,
        name: str,
        prompt: str,
        schedule_type: str,
        schedule_value: str,
        agent: str = "native_react",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ref = now or datetime.now(tz=UTC)
        tid = f"sch_{uuid.uuid4().hex[:10]}"
        if schedule_type == "cron":
            nxt = parse_cron_next(schedule_value, after=ref).isoformat()
        elif schedule_type == "interval":
            secs = parse_interval_seconds(schedule_value)
            nxt = (ref + timedelta(seconds=secs)).isoformat()
        else:
            nxt = ref.isoformat()

        meta = {"name": name, "created_at": ref.isoformat()}
        self._db.execute(
            """
            INSERT INTO scheduled_tasks(
                id, prompt, schedule_type, schedule_value, context_mode,
                status, next_run, last_run, agent, tools, metadata_json
            )
            VALUES (?, ?, ?, ?, 'isolated', 'active', ?, NULL, ?, '', ?)
            """,
            (tid, prompt, schedule_type, schedule_value, nxt, agent, json.dumps(meta)),
        )
        return self.get(tid) or {"id": tid}

    def get(self, task_id: str) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT * FROM scheduled_tasks WHERE id = ?", (task_id,))
        return self._row_to_task(row) if row else None

    def list_tasks(self) -> list[dict[str, Any]]:
        rows = self._db.fetchall("SELECT * FROM scheduled_tasks ORDER BY rowid DESC")
        return [self._row_to_task(r) for r in rows]

    def set_status(self, task_id: str, status: str) -> bool:
        return (
            self._db.execute("UPDATE scheduled_tasks SET status = ? WHERE id = ?", (status, task_id)).rowcount
            > 0
        )

    def delete(self, task_id: str) -> bool:
        return self._db.execute("DELETE FROM scheduled_tasks WHERE id = ?", (task_id,)).rowcount > 0

    def log_run(
        self,
        task_id: str,
        *,
        started_at: str,
        finished_at: str,
        success: bool,
        result: str = "",
        error: str = "",
    ) -> None:
        self._db.execute(
            """
            INSERT INTO task_run_logs(task_id, started_at, finished_at, success, result, error)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (task_id, started_at, finished_at, 1 if success else 0, result[:4000], error[:1000]),
        )

    def list_logs(self, task_id: str | None = None, *, limit: int = 50) -> list[dict[str, Any]]:
        if task_id:
            rows = self._db.fetchall(
                "SELECT * FROM task_run_logs WHERE task_id = ? ORDER BY id DESC LIMIT ?",
                (task_id, limit),
            )
        else:
            rows = self._db.fetchall("SELECT * FROM task_run_logs ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    @staticmethod
    def _row_to_task(row: Any) -> dict[str, Any]:
        d = dict(row)
        meta = json.loads(d.get("metadata_json") or "{}")
        d["name"] = meta.get("name", d["id"])
        return d


class TaskScheduler:
    """Evaluates due tasks against wall-clock time and dispatches agent prompts cleanly."""

    def __init__(
        self,
        store: SchedulerStore,
        *,
        executor_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        self.store = store
        self._executor_fn = executor_fn

    def create_task(
        self, *, name: str, prompt: str, schedule: str, agent: str = "native_react"
    ) -> dict[str, Any]:
        s = schedule.strip()
        stype = "cron" if len(s.split()) == 5 else "interval"
        return self.store.create(name=name, prompt=prompt, schedule_type=stype, schedule_value=s, agent=agent)

    def run_due_tasks(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now or datetime.now(tz=UTC)
        ref_iso = ref.isoformat()
        results: list[dict[str, Any]] = []
        for t in self.store.list_tasks():
            if t["status"] != "active":
                continue
            nxt = t.get("next_run")
            if nxt and nxt > ref_iso:
                continue

            started_iso = datetime.now(tz=UTC).isoformat()
            success = True
            output = ""
            error = ""
            try:
                if self._executor_fn is None:
                    raise RuntimeError("No task executor callback configured.")
                output = self._executor_fn(t["agent"], t["prompt"])
            except Exception as exc:  # noqa: BLE001
                success = False
                error = str(exc)

            finished_iso = datetime.now(tz=UTC).isoformat()
            self.store.log_run(
                t["id"],
                started_at=started_iso,
                finished_at=finished_iso,
                success=success,
                result=output,
                error=error,
            )

            next_iso: str | None = None
            new_status = t["status"]
            if t["schedule_type"] == "cron":
                next_iso = parse_cron_next(t["schedule_value"], after=ref).isoformat()
            elif t["schedule_type"] == "interval":
                secs = parse_interval_seconds(t["schedule_value"])
                next_iso = (ref + timedelta(seconds=secs)).isoformat()
            else:
                new_status = "completed"

            self.store._db.execute(
                "UPDATE scheduled_tasks SET last_run = ?, next_run = ?, status = ? WHERE id = ?",
                (ref_iso, next_iso, new_status, t["id"]),
            )
            results.append({"task_id": t["id"], "success": success, "output": output, "error": error})
        return results
