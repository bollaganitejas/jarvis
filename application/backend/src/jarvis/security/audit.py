"""Tamper-evident SHA-256 Merkle chain security audit logger backed by audit.db (F044)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from jarvis.core.events import Event, EventBus, EventType
from jarvis.db.audit_db import AuditDatabase
from jarvis.security.types import SecurityEvent


def _compute_row_hash(
    *,
    timestamp: float,
    event_type: str,
    findings_json: str,
    content_preview: str,
    action_taken: str,
    prev_hash: str,
) -> str:
    payload = "|".join(
        [
            f"{timestamp:.6f}",
            event_type,
            findings_json,
            content_preview,
            action_taken,
            prev_hash,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditLogger:
    """Append-only SQLite audit log with verifiable Merkle hash chain."""

    def __init__(self, db: AuditDatabase, *, bus: EventBus | None = None) -> None:
        self._db = db
        if bus is not None:
            for ev_type in (
                EventType.SECURITY_SCAN,
                EventType.SECURITY_ALERT,
                EventType.SECURITY_BLOCK,
                EventType.CAPABILITY_DENIED,
                EventType.RATE_LIMITED,
                EventType.TOOL_CALL_END,
            ):
                bus.subscribe(ev_type, self._on_event)

    def log(self, event: SecurityEvent) -> str:
        findings_json = json.dumps(
            [
                {
                    "pattern_name": f.pattern_name,
                    "matched_text": f.matched_text,
                    "threat_level": f.threat_level.value,
                    "description": f.description,
                }
                for f in event.findings
            ],
            sort_keys=True,
        )
        return self._insert_row(
            timestamp=event.timestamp,
            event_type=event.event_type.value,
            findings_json=findings_json,
            content_preview=event.content_preview[:240],
            action_taken=event.action_taken,
        )

    def _insert_row(
        self,
        *,
        timestamp: float,
        event_type: str,
        findings_json: str,
        content_preview: str,
        action_taken: str,
    ) -> str:
        with self._db._lock:
            last = self._db._conn.execute(
                "SELECT row_hash FROM security_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(last["row_hash"]) if last else ""
            row_hash = _compute_row_hash(
                timestamp=timestamp,
                event_type=event_type,
                findings_json=findings_json,
                content_preview=content_preview,
                action_taken=action_taken,
                prev_hash=prev_hash,
            )
            self._db._conn.execute(
                """
                INSERT INTO security_events (
                    timestamp, event_type, findings_json, content_preview,
                    action_taken, row_hash, prev_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    event_type,
                    findings_json,
                    content_preview,
                    action_taken,
                    row_hash,
                    prev_hash,
                ),
            )
            self._db._conn.commit()
            return row_hash

    def _on_event(self, event: Event) -> None:
        action = str(event.data.get("mode") or event.event_type.value)
        findings = event.data.get("findings", [])
        self._insert_row(
            timestamp=event.timestamp,
            event_type=event.event_type.value,
            findings_json=json.dumps(findings, sort_keys=True),
            content_preview=str(event.data.get("direction") or event.data.get("tool") or ""),
            action_taken=action,
        )

    def list_events(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._db._lock:
            rows = self._db._conn.execute(
                "SELECT * FROM security_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def verify_chain(self) -> tuple[bool, int]:
        """Verify entire Merkle hash chain integrity. Returns `(valid, checked_rows)`."""
        with self._db._lock:
            rows = self._db._conn.execute("SELECT * FROM security_events ORDER BY id ASC").fetchall()
        expected_prev = ""
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return False, int(row["id"])
            recomputed = _compute_row_hash(
                timestamp=float(row["timestamp"]),
                event_type=str(row["event_type"]),
                findings_json=str(row["findings_json"]),
                content_preview=str(row["content_preview"]),
                action_taken=str(row["action_taken"]),
                prev_hash=str(row["prev_hash"]),
            )
            if row["row_hash"] != recomputed:
                return False, int(row["id"])
            expected_prev = str(row["row_hash"])
        return True, len(rows)
