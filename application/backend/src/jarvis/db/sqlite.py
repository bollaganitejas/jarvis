"""Thread-safe SQLite WAL connection helper with FTS5 and security utilities."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def check_fts5_available(conn: sqlite3.Connection) -> bool:
    """Verify the SQLite engine supports FTS5."""
    try:
        opts = conn.execute("PRAGMA compile_options").fetchall()
        return any("FTS5" in row[0].upper() for row in opts)
    except sqlite3.Error:
        return False


class ManagedSQLiteStore:
    """Base SQLite store enforcing thread locking, WAL mode, FKs, and busy timeouts."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        busy_timeout_ms: int = 10_000,
        private_permissions: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self._db_path = ":memory:" if str(db_path) == ":memory:" else str(Path(db_path))

        if self._db_path != ":memory:":
            target = Path(self._db_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            if private_permissions and not target.exists():
                target.touch()
                if os.name != "nt":
                    os.chmod(target, 0o600)

        self._conn = sqlite3.connect(
            self._db_path,
            check_same_thread=False,
            timeout=busy_timeout_ms / 1000.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        if private_permissions and self._db_path != ":memory:" and os.name != "nt":
            os.chmod(self._db_path, 0o600)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute a block inside the store lock and commit/rollback cleanly."""
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        """Execute a single mutating statement under lock and commit."""
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        """Execute a read query under lock returning the first row or None."""
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Execute a read query under lock returning all matching rows."""
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            if self._db_path != ":memory:":
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
            self._conn.close()
