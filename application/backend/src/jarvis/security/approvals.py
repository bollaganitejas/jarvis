"""Human-in-the-loop approval store and permission memory (F021)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.db.core_db import CoreDatabase


class ApprovalStore:
    """Queues sensitive agent actions requiring user approval before execution."""

    def __init__(self, db: CoreDatabase, *, bus: EventBus | None = None) -> None:
        self._db = db
        self._bus = bus

    def request_approval(
        self,
        *,
        action_type: str,
        description: str,
        payload: dict[str, Any],
        permission_key: str,
        tier: str = "high",
        ttl_minutes: int = 60,
    ) -> dict[str, Any]:
        now = datetime.now(tz=UTC)
        expires = now + timedelta(minutes=ttl_minutes)
        action_id = str(uuid.uuid4())
        remembered = self.check_memory(permission_key)
        initial_status = (
            "approved" if remembered == "approve" else ("denied" if remembered == "deny" else "pending")
        )
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO pending_actions (
                    id, action_type, description, payload, permission_key, tier,
                    status, created_at, expires_at, notification_sent, decision_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    action_id,
                    action_type,
                    description,
                    json.dumps(payload),
                    permission_key,
                    tier,
                    initial_status,
                    now.isoformat(),
                    expires.isoformat(),
                    now.isoformat() if initial_status != "pending" else None,
                ),
            )
            self._db._conn.commit()
        if initial_status == "pending" and self._bus:
            self._bus.publish(
                EventType.APPROVAL_REQUIRED,
                {
                    "action_id": action_id,
                    "action_type": action_type,
                    "description": description,
                    "permission_key": permission_key,
                    "tier": tier,
                },
            )
        return self.get_action(action_id) or {"id": action_id, "status": initial_status}

    def list_pending(self) -> list[dict[str, Any]]:
        now_iso = datetime.now(tz=UTC).isoformat()
        with self._db._lock:
            rows = self._db._conn.execute(
                "SELECT * FROM pending_actions WHERE status = 'pending' "
                "AND expires_at > ? ORDER BY created_at DESC",
                (now_iso,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_action(self, action_id: str) -> dict[str, Any] | None:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def resolve(
        self,
        action_id: str,
        *,
        approve: bool,
        remember: bool = False,
        notes: str = "",
    ) -> dict[str, Any] | None:
        now_iso = datetime.now(tz=UTC).isoformat()
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
            ).fetchone()
            if row is None:
                return None
            if str(row["expires_at"]) <= now_iso and row["status"] == "pending":
                self._db._conn.execute(
                    "UPDATE pending_actions SET status = 'expired' WHERE id = ?", (action_id,)
                )
                self._db._conn.commit()
                return None

            new_status = "approved" if approve else "denied"
            self._db._conn.execute(
                "UPDATE pending_actions SET status = ?, decision_at = ? WHERE id = ?",
                (new_status, now_iso, action_id),
            )
            if remember:
                pkey = str(row["permission_key"])
                existing = self._db._conn.execute(
                    "SELECT * FROM permission_memory WHERE permission_key = ?", (pkey,)
                ).fetchone()
                app_cnt = int(existing["times_approved"]) if existing else 0
                den_cnt = int(existing["times_denied"]) if existing else 0
                if approve:
                    app_cnt += 1
                else:
                    den_cnt += 1
                self._db._conn.execute(
                    """
                    INSERT OR REPLACE INTO permission_memory (
                        permission_key, decision, times_approved, times_denied, last_updated, notes
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pkey,
                        "approve" if approve else "deny",
                        app_cnt,
                        den_cnt,
                        now_iso,
                        notes,
                    ),
                )
            self._db._conn.commit()
        if self._bus:
            self._bus.publish(
                EventType.APPROVAL_RESOLVED,
                {"action_id": action_id, "approved": approve, "remember": remember},
            )
        return self.get_action(action_id)

    def check_memory(self, permission_key: str) -> str | None:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT decision FROM permission_memory WHERE permission_key = ?",
                (permission_key,),
            ).fetchone()
        return str(row["decision"]) if row else None

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        try:
            d["payload"] = json.loads(d["payload"])
        except (TypeError, json.JSONDecodeError):
            pass
        return d
