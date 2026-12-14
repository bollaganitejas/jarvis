"""Database manager aggregating core.db, knowledge.db, observability.db, audit.db, and learning.db."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.db.audit_db import AUDIT_DB_DDL, LEARNING_DB_DDL, AuditDatabase, LearningDatabase
from jarvis.db.core_db import CORE_DB_DDL, CoreDatabase
from jarvis.db.knowledge_db import KNOWLEDGE_DB_DDL, KnowledgeDatabase
from jarvis.db.observability_db import OBSERVABILITY_DB_DDL, ObservabilityDatabase


class DatabaseManager:
    """Owns lifecycle of all consolidated SQLite WAL databases under `$JARVIS_HOME`."""

    def __init__(self, home_dir: str | Path, *, in_memory: bool = False) -> None:
        self.home_dir = Path(home_dir)
        self.core = CoreDatabase(":memory:" if in_memory else self.home_dir / "core.db")
        self.knowledge = KnowledgeDatabase(":memory:" if in_memory else self.home_dir / "knowledge.db")
        self.observability = ObservabilityDatabase(
            ":memory:" if in_memory else self.home_dir / "observability.db"
        )
        self.audit = AuditDatabase(":memory:" if in_memory else self.home_dir / "audit.db")
        self.learning = LearningDatabase(":memory:" if in_memory else self.home_dir / "learning.db")

    def stats(self) -> dict[str, dict[str, Any]]:
        """Return size and table counts for each of the 5 managed SQLite stores."""
        out: dict[str, dict[str, Any]] = {}
        stores = {
            "core": self.core,
            "knowledge": self.knowledge,
            "observability": self.observability,
            "audit": self.audit,
            "learning": self.learning,
        }
        for name, store in stores.items():
            db_path = store._db_path
            p = Path(db_path) if db_path != ":memory:" else None
            tables = len(store.fetchall("SELECT name FROM sqlite_master WHERE type='table'"))
            out[name] = {
                "path": db_path,
                "size_bytes": p.stat().st_size if p is not None and p.is_file() else 0,
                "tables": tables,
            }
        return out

    def close(self) -> None:
        for store in (self.core, self.knowledge, self.observability, self.audit, self.learning):
            store.close()


__all__ = [
    "AUDIT_DB_DDL",
    "CORE_DB_DDL",
    "AuditDatabase",
    "CoreDatabase",
    "DatabaseManager",
    "KNOWLEDGE_DB_DDL",
    "KnowledgeDatabase",
    "LEARNING_DB_DDL",
    "LearningDatabase",
    "OBSERVABILITY_DB_DDL",
    "ObservabilityDatabase",
]
