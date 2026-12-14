"""Unified cross-channel persistent sessions, checkpoints, consolidation, and decay (F030)."""

from __future__ import annotations

import json
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from jarvis.db.core_db import CoreDatabase


@dataclass(slots=True)
class SessionMessage:
    id: int
    role: str
    content: str
    channel: str = ""
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SessionCheckpoint:
    checkpoint_id: str
    session_id: str
    label: str
    message_count: int
    created_at: float


@dataclass(slots=True)
class Session:
    session_id: str
    user_id: str
    display_name: str = ""
    preferred_notification_channel: str | None = None
    pending_response: str | None = None
    channel_ids: dict[str, str] = field(default_factory=dict)
    messages: list[SessionMessage] = field(default_factory=list)
    created_at: float = 0.0
    last_activity: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


class UnifiedSessionStore:
    """Single canonical SessionStore eliminating upstream 3-schema divergence."""

    def __init__(
        self,
        db: CoreDatabase,
        *,
        max_age_hours: float = 24.0,
        consolidation_threshold: int = 100,
    ) -> None:
        self._db = db
        self._max_age_hours = max_age_hours
        self._consolidation_threshold = consolidation_threshold

    def get_or_create(
        self,
        user_id: str,
        *,
        channel: str = "",
        channel_user_id: str = "",
        display_name: str = "",
    ) -> Session:
        now = time.time()
        with self._db._lock:
            existing_sid: str | None = None
            if channel and channel_user_id:
                link = self._db._conn.execute(
                    "SELECT session_id FROM channel_links WHERE channel = ? AND channel_user_id = ?",
                    (channel, channel_user_id),
                ).fetchone()
                if link:
                    existing_sid = link["session_id"]

            row = None
            if existing_sid:
                row = self._db._conn.execute(
                    "SELECT * FROM sessions WHERE session_id = ?", (existing_sid,)
                ).fetchone()
            if row is None:
                row = self._db._conn.execute(
                    "SELECT * FROM sessions WHERE user_id = ? ORDER BY last_activity DESC LIMIT 1",
                    (user_id,),
                ).fetchone()

            if row is not None:
                age_hours = (now - float(row["last_activity"])) / 3600.0
                if age_hours <= self._max_age_hours:
                    if channel and channel_user_id:
                        self._db._conn.execute(
                            """
                            INSERT OR REPLACE INTO channel_links (session_id, channel, channel_user_id)
                            VALUES (?, ?, ?)
                            """,
                            (row["session_id"], channel, channel_user_id),
                        )
                        self._db._conn.commit()
                    return self._hydrate(row)

            session_id = str(uuid.uuid4())
            self._db._conn.execute(
                """
                INSERT INTO sessions (
                    session_id, user_id, display_name, created_at, last_activity, metadata_json
                ) VALUES (?, ?, ?, ?, ?, '{}')
                """,
                (session_id, user_id, display_name, now, now),
            )
            if channel and channel_user_id:
                self._db._conn.execute(
                    """
                    INSERT OR REPLACE INTO channel_links (session_id, channel, channel_user_id)
                    VALUES (?, ?, ?)
                    """,
                    (session_id, channel, channel_user_id),
                )
            self._db._conn.commit()
            row = self._db._conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return self._hydrate(row)

    def get(self, session_id: str) -> Session | None:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return self._hydrate(row) if row else None

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        channel: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> int:
        now = time.time()
        with self._db._lock:
            cur = self._db._conn.execute(
                """
                INSERT INTO session_messages (session_id, role, content, channel, timestamp, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, channel, now, json.dumps(metadata or {})),
            )
            self._db._conn.execute(
                "UPDATE sessions SET last_activity = ? WHERE session_id = ?",
                (now, session_id),
            )
            self._db._conn.commit()
            msg_id = int(cur.lastrowid or 0)
        self.maybe_consolidate(session_id)
        return msg_id

    def link_channel(self, session_id: str, channel: str, channel_user_id: str) -> None:
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT OR REPLACE INTO channel_links (session_id, channel, channel_user_id)
                VALUES (?, ?, ?)
                """,
                (session_id, channel, channel_user_id),
            )
            self._db._conn.commit()

    def set_pending_response(self, session_id: str, remainder: str | None) -> None:
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE sessions SET pending_response = ?, last_activity = ? WHERE session_id = ?",
                (remainder, time.time(), session_id),
            )
            self._db._conn.commit()

    def set_notification_preference(self, session_id: str, channel_type: str) -> None:
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE sessions SET preferred_notification_channel = ? WHERE session_id = ?",
                (channel_type, session_id),
            )
            self._db._conn.commit()

    def checkpoint(self, session_id: str, label: str = "manual") -> SessionCheckpoint:
        now = time.time()
        cp_id = str(uuid.uuid4())
        with self._db._lock:
            cnt = int(
                self._db._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM session_messages WHERE session_id = ?",
                    (session_id,),
                ).fetchone()["cnt"]
            )
            self._db._conn.execute(
                """
                INSERT INTO session_checkpoints (checkpoint_id, session_id, label, message_count, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cp_id, session_id, label, cnt, now),
            )
            self._db._conn.commit()
        return SessionCheckpoint(
            checkpoint_id=cp_id,
            session_id=session_id,
            label=label,
            message_count=cnt,
            created_at=now,
        )

    def rewind(self, session_id: str, checkpoint_id: str) -> int:
        """Remove messages appended after `checkpoint_id` and prune later checkpoints."""
        with self._db._lock:
            cp = self._db._conn.execute(
                "SELECT * FROM session_checkpoints WHERE checkpoint_id = ? AND session_id = ?",
                (checkpoint_id, session_id),
            ).fetchone()
            if cp is None:
                raise KeyError(f"Checkpoint {checkpoint_id!r} not found for session {session_id!r}")
            keep_count = int(cp["message_count"])
            rows = self._db._conn.execute(
                "SELECT id FROM session_messages WHERE session_id = ? ORDER BY timestamp ASC, id ASC",
                (session_id,),
            ).fetchall()
            to_delete = [(r["id"],) for r in rows[keep_count:]]
            if to_delete:
                self._db._conn.executemany("DELETE FROM session_messages WHERE id = ?", to_delete)
            self._db._conn.execute(
                "DELETE FROM session_checkpoints WHERE session_id = ? AND created_at > ?",
                (session_id, float(cp["created_at"])),
            )
            self._db._conn.commit()
            return len(to_delete)

    def maybe_consolidate(self, session_id: str, threshold: int | None = None) -> bool:
        limit = threshold if threshold is not None else self._consolidation_threshold
        with self._db._lock:
            rows = self._db._conn.execute(
                "SELECT id, role, content, timestamp FROM session_messages "
                "WHERE session_id = ? ORDER BY timestamp ASC, id ASC",
                (session_id,),
            ).fetchall()
            if len(rows) <= limit or len(rows) < 2:
                return False
            split = len(rows) // 2
            old = rows[:split]
            summary_lines = [f"[{r['role']}] {r['content'][:120]}" for r in old[:10]]
            summary = "Session history consolidated:\n" + "\n".join(summary_lines)
            summary_ts = min(
                float(old[0]["timestamp"]),
                math.nextafter(float(rows[split]["timestamp"]), -math.inf),
            )
            self._db._conn.executemany("DELETE FROM session_messages WHERE id = ?", ((r["id"],) for r in old))
            self._db._conn.execute(
                """
                INSERT INTO session_messages (session_id, role, content, channel, timestamp, metadata_json)
                VALUES (?, 'system', ?, '', ?, '{"consolidated": true}')
                """,
                (session_id, summary, summary_ts),
            )
            self._db._conn.commit()
            return True

    def decay(self, max_age_hours: float | None = None) -> int:
        age = max_age_hours if max_age_hours is not None else self._max_age_hours
        cutoff = time.time() - (age * 3600.0)
        with self._db._lock:
            cur = self._db._conn.execute("DELETE FROM sessions WHERE last_activity < ?", (cutoff,))
            self._db._conn.commit()
            return cur.rowcount

    def list_sessions(self, *, active_only: bool = True, limit: int = 50) -> list[Session]:
        with self._db._lock:
            if active_only:
                cutoff = time.time() - (self._max_age_hours * 3600.0)
                rows = self._db._conn.execute(
                    "SELECT * FROM sessions WHERE last_activity >= ? ORDER BY last_activity DESC LIMIT ?",
                    (cutoff, limit),
                ).fetchall()
            else:
                rows = self._db._conn.execute(
                    "SELECT * FROM sessions ORDER BY last_activity DESC LIMIT ?", (limit,)
                ).fetchall()
            return [self._hydrate(r) for r in rows]

    def _hydrate(self, row: Any) -> Session:
        sid = row["session_id"]
        links = self._db._conn.execute(
            "SELECT channel, channel_user_id FROM channel_links WHERE session_id = ?", (sid,)
        ).fetchall()
        msgs = self._db._conn.execute(
            "SELECT * FROM session_messages WHERE session_id = ? ORDER BY timestamp ASC, id ASC",
            (sid,),
        ).fetchall()
        return Session(
            session_id=sid,
            user_id=row["user_id"],
            display_name=row["display_name"],
            preferred_notification_channel=row["preferred_notification_channel"],
            pending_response=row["pending_response"],
            channel_ids={ln["channel"]: ln["channel_user_id"] for ln in links},
            messages=[
                SessionMessage(
                    id=int(m["id"]),
                    role=m["role"],
                    content=m["content"],
                    channel=m["channel"],
                    timestamp=float(m["timestamp"]),
                    metadata=json.loads(m["metadata_json"] or "{}"),
                )
                for m in msgs
            ],
            created_at=float(row["created_at"]),
            last_activity=float(row["last_activity"]),
            metadata=json.loads(row["metadata_json"] or "{}"),
        )
