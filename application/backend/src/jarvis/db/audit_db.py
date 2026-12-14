"""audit.db and learning.db — Merkle security events (F044) & optimization/learning trials (F048, F049)."""

from __future__ import annotations

from pathlib import Path

from jarvis.db.sqlite import ManagedSQLiteStore

AUDIT_DB_DDL = """
CREATE TABLE IF NOT EXISTS security_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       REAL NOT NULL,
    event_type      TEXT NOT NULL,
    findings_json   TEXT NOT NULL DEFAULT '[]',
    content_preview TEXT NOT NULL DEFAULT '',
    action_taken    TEXT NOT NULL DEFAULT '',
    row_hash        TEXT NOT NULL DEFAULT '',
    prev_hash       TEXT NOT NULL DEFAULT ''
);
"""

LEARNING_DB_DDL = """
CREATE TABLE IF NOT EXISTS optimization_runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT NOT NULL UNIQUE,
    search_space        TEXT NOT NULL DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'running',
    optimizer_model     TEXT NOT NULL DEFAULT '',
    benchmark           TEXT NOT NULL DEFAULT '',
    best_trial_id       TEXT,
    best_recipe_path    TEXT,
    pareto_frontier_ids TEXT NOT NULL DEFAULT '[]',
    benchmarks          TEXT NOT NULL DEFAULT '[]',
    created_at          REAL NOT NULL DEFAULT 0.0,
    updated_at          REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS trial_results (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    trial_id             TEXT NOT NULL,
    run_id               TEXT NOT NULL,
    config               TEXT NOT NULL DEFAULT '{}',
    reasoning            TEXT NOT NULL DEFAULT '',
    accuracy             REAL NOT NULL DEFAULT 0.0,
    mean_latency_seconds REAL NOT NULL DEFAULT 0.0,
    total_cost_usd       REAL NOT NULL DEFAULT 0.0,
    total_energy_joules  REAL NOT NULL DEFAULT 0.0,
    total_tokens         INTEGER NOT NULL DEFAULT 0,
    samples_evaluated    INTEGER NOT NULL DEFAULT 0,
    analysis             TEXT NOT NULL DEFAULT '',
    failure_modes        TEXT NOT NULL DEFAULT '[]',
    sample_scores        TEXT NOT NULL DEFAULT '[]',
    structured_feedback  TEXT NOT NULL DEFAULT '{}',
    per_benchmark        TEXT NOT NULL DEFAULT '[]',
    created_at           REAL NOT NULL DEFAULT 0.0,
    FOREIGN KEY (run_id) REFERENCES optimization_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS routing_feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    query_class  TEXT NOT NULL,
    model_id     TEXT NOT NULL,
    pulls        INTEGER NOT NULL DEFAULT 0,
    reward_sum   REAL NOT NULL DEFAULT 0.0,
    updated_at   REAL NOT NULL DEFAULT 0.0,
    UNIQUE(query_class, model_id)
);

CREATE TABLE IF NOT EXISTS learning_history (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp               REAL NOT NULL,
    accuracy                REAL NOT NULL DEFAULT 0.0,
    latency_ms              REAL NOT NULL DEFAULT 0.0,
    cost                    REAL NOT NULL DEFAULT 0.0,
    icl_example_count       INTEGER NOT NULL DEFAULT 0,
    discovered_skills_count INTEGER NOT NULL DEFAULT 0,
    total_traces            INTEGER NOT NULL DEFAULT 0
);
"""


class AuditDatabase(ManagedSQLiteStore):
    """Initializes `audit.db` with 0o600 permissions and 30s busy timeout."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path, busy_timeout_ms=30_000, private_permissions=True)
        with self._lock:
            self._conn.executescript(AUDIT_DB_DDL)
            self._conn.commit()


class LearningDatabase(ManagedSQLiteStore):
    """Initializes `learning.db` for optimization runs, bandit state, and learning curves."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path, busy_timeout_ms=10_000)
        with self._lock:
            self._conn.executescript(LEARNING_DB_DDL)
            self._conn.commit()
