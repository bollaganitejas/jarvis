"""Isolated SQLite storage (`security.db`) for authorized programs, engagements, findings & reports."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class SecurityDatabase:
    """Dedicated SQLite WAL store isolating security research records from main assistant DBs."""

    def __init__(self, db_path: Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS programs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    program_type TEXT NOT NULL,
                    authorized_by TEXT NOT NULL,
                    domains_json TEXT NOT NULL,
                    cidr_ranges_json TEXT NOT NULL,
                    repo_paths_json TEXT NOT NULL,
                    excluded_targets_json TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS engagements (
                    id TEXT PRIMARY KEY,
                    program_id TEXT NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                    domain TEXT NOT NULL,
                    target TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approved_id TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS findings (
                    id TEXT PRIMARY KEY,
                    engagement_id TEXT NOT NULL REFERENCES engagements(id) ON DELETE CASCADE,
                    program_id TEXT NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
                    domain TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    evidence TEXT NOT NULL DEFAULT '',
                    target TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    remediation TEXT NOT NULL DEFAULT '',
                    confidential INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY,
                    engagement_id TEXT NOT NULL,
                    program_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    format TEXT NOT NULL DEFAULT 'markdown',
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class SecurityResearchStore:
    """CRUD persistence layer over `security.db`."""

    def __init__(self, db: SecurityDatabase) -> None:
        self._db = db

    @staticmethod
    def _row_to_program(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "program_type": row["program_type"],
            "authorized_by": row["authorized_by"],
            "domains": json.loads(row["domains_json"] or "[]"),
            "cidr_ranges": json.loads(row["cidr_ranges_json"] or "[]"),
            "repo_paths": json.loads(row["repo_paths_json"] or "[]"),
            "excluded_targets": json.loads(row["excluded_targets_json"] or "[]"),
            "notes": row["notes"],
            "active": bool(row["active"]),
            "created_at": row["created_at"],
        }

    def create_program(
        self,
        *,
        name: str,
        program_type: str = "local_lab",
        authorized_by: str = "owner",
        domains: list[str] | None = None,
        cidr_ranges: list[str] | None = None,
        repo_paths: list[str] | None = None,
        excluded_targets: list[str] | None = None,
        notes: str = "",
        active: bool = True,
    ) -> dict[str, Any]:
        pid = f"prg_{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()
        self._db.execute(
            """
            INSERT INTO programs(
                id, name, program_type, authorized_by, domains_json, cidr_ranges_json,
                repo_paths_json, excluded_targets_json, notes, active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                name.strip(),
                program_type.strip(),
                authorized_by.strip(),
                json.dumps(list(domains or [])),
                json.dumps(list(cidr_ranges or [])),
                json.dumps(list(repo_paths or [])),
                json.dumps(list(excluded_targets or [])),
                notes,
                1 if active else 0,
                now,
            ),
        )
        return self.get_program(pid)  # type: ignore[return-value]

    def get_program(self, program_id: str) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT * FROM programs WHERE id = ?", (program_id,))
        return self._row_to_program(row) if row else None

    def list_programs(self) -> list[dict[str, Any]]:
        rows = self._db.fetchall("SELECT * FROM programs ORDER BY created_at DESC")
        return [self._row_to_program(r) for r in rows]

    def set_program_active(self, program_id: str, active: bool) -> dict[str, Any] | None:
        if self.get_program(program_id) is None:
            return None
        self._db.execute("UPDATE programs SET active = ? WHERE id = ?", (1 if active else 0, program_id))
        return self.get_program(program_id)

    def create_engagement(
        self,
        *,
        program_id: str,
        domain: str,
        target: str,
        title: str,
        approved_id: str = "",
        status: str = "running",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        eid = f"eng_{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()
        self._db.execute(
            """
            INSERT INTO engagements(
                id, program_id, domain, target, title, status, approved_id, summary, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (eid, program_id, domain, target, title, status, approved_id, json.dumps(metadata or {}), now),
        )
        return self.get_engagement(eid)  # type: ignore[return-value]

    def get_engagement(self, engagement_id: str) -> dict[str, Any] | None:
        r = self._db.fetchone("SELECT * FROM engagements WHERE id = ?", (engagement_id,))
        if r is None:
            return None
        return {
            "id": r["id"],
            "program_id": r["program_id"],
            "domain": r["domain"],
            "target": r["target"],
            "title": r["title"],
            "status": r["status"],
            "approved_id": r["approved_id"],
            "summary": r["summary"],
            "metadata": json.loads(r["metadata_json"] or "{}"),
            "created_at": r["created_at"],
            "finished_at": r["finished_at"],
        }

    def list_engagements(self, *, program_id: str | None = None) -> list[dict[str, Any]]:
        if program_id:
            rows = self._db.fetchall(
                "SELECT * FROM engagements WHERE program_id = ? ORDER BY created_at DESC",
                (program_id,),
            )
        else:
            rows = self._db.fetchall("SELECT * FROM engagements ORDER BY created_at DESC")
        return [self.get_engagement(r["id"]) for r in rows if r["id"]]  # type: ignore[misc]

    def complete_engagement(
        self, engagement_id: str, *, status: str = "completed", summary: str = ""
    ) -> None:
        now = datetime.now(UTC).isoformat()
        self._db.execute(
            "UPDATE engagements SET status = ?, summary = ?, finished_at = ? WHERE id = ?",
            (status, summary, now, engagement_id),
        )

    def add_finding(
        self,
        *,
        engagement_id: str,
        program_id: str,
        domain: str,
        severity: str,
        title: str,
        description: str,
        evidence: str = "",
        target: str = "",
        remediation: str = "",
        confidential: bool = True,
    ) -> dict[str, Any]:
        fid = f"fnd_{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()
        self._db.execute(
            """
            INSERT INTO findings(
                id, engagement_id, program_id, domain, severity, title, description,
                evidence, target, status, remediation, confidential, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)
            """,
            (
                fid,
                engagement_id,
                program_id,
                domain,
                severity.lower(),
                title,
                description,
                evidence,
                target,
                remediation,
                1 if confidential else 0,
                now,
            ),
        )
        return self.get_finding(fid)  # type: ignore[return-value]

    def get_finding(self, finding_id: str) -> dict[str, Any] | None:
        r = self._db.fetchone("SELECT * FROM findings WHERE id = ?", (finding_id,))
        if r is None:
            return None
        d = dict(r)
        d["confidential"] = bool(d["confidential"])
        return d

    def list_findings(
        self,
        *,
        program_id: str | None = None,
        engagement_id: str | None = None,
        severity: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if program_id:
            clauses.append("program_id = ?")
            params.append(program_id)
        if engagement_id:
            clauses.append("engagement_id = ?")
            params.append(engagement_id)
        if severity:
            clauses.append("severity = ?")
            params.append(severity.lower())
        rows = self._db.fetchall(
            f"SELECT * FROM findings WHERE {' AND '.join(clauses)} ORDER BY created_at DESC",
            tuple(params),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["confidential"] = bool(d["confidential"])
            out.append(d)
        return out

    def update_finding_status(self, finding_id: str, status: str) -> dict[str, Any] | None:
        if self.get_finding(finding_id) is None:
            return None
        self._db.execute("UPDATE findings SET status = ? WHERE id = ?", (status.strip().lower(), finding_id))
        return self.get_finding(finding_id)

    def save_report(
        self,
        *,
        engagement_id: str,
        program_id: str,
        title: str,
        content: str,
        fmt: str = "markdown",
    ) -> dict[str, Any]:
        rid = f"rep_{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).isoformat()
        self._db.execute(
            """
            INSERT INTO reports(id, engagement_id, program_id, title, format, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (rid, engagement_id, program_id, title, fmt, content, now),
        )
        r = self._db.fetchone("SELECT * FROM reports WHERE id = ?", (rid,))
        return dict(r) if r else {"id": rid, "title": title, "content": content}

    def list_reports(self, *, program_id: str | None = None) -> list[dict[str, Any]]:
        if program_id:
            rows = self._db.fetchall(
                "SELECT * FROM reports WHERE program_id = ? ORDER BY created_at DESC",
                (program_id,),
            )
        else:
            rows = self._db.fetchall("SELECT * FROM reports ORDER BY created_at DESC")
        return [dict(r) for r in rows]

    def summary(self) -> dict[str, Any]:
        findings = self.list_findings()
        by_sev = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
        for f in findings:
            s = f["severity"]
            by_sev[s] = by_sev.get(s, 0) + 1
        return {
            "programs": len(self.list_programs()),
            "engagements": len(self.list_engagements()),
            "findings": len(findings),
            "reports": len(self.list_reports()),
            "by_severity": by_sev,
        }
