"""observability.db — traces (FTS5), multi-rail energy/ITL telemetry, and mining stats (F047, F052)."""

from __future__ import annotations

from pathlib import Path

from jarvis.db.sqlite import ManagedSQLiteStore

OBSERVABILITY_DB_DDL = """
CREATE TABLE IF NOT EXISTS traces (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id              TEXT NOT NULL UNIQUE,
    query                 TEXT NOT NULL DEFAULT '',
    agent                 TEXT NOT NULL DEFAULT '',
    model                 TEXT NOT NULL DEFAULT '',
    engine                TEXT NOT NULL DEFAULT '',
    result                TEXT NOT NULL DEFAULT '',
    outcome               TEXT,
    feedback              REAL,
    started_at            REAL NOT NULL DEFAULT 0.0,
    ended_at              REAL NOT NULL DEFAULT 0.0,
    total_tokens          INTEGER NOT NULL DEFAULT 0,
    total_latency_seconds REAL NOT NULL DEFAULT 0.0,
    metadata              TEXT NOT NULL DEFAULT '{}',
    messages              TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS trace_steps (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id         TEXT NOT NULL,
    step_index       INTEGER NOT NULL,
    step_type        TEXT NOT NULL,
    timestamp        REAL NOT NULL DEFAULT 0.0,
    duration_seconds REAL NOT NULL DEFAULT 0.0,
    input            TEXT NOT NULL DEFAULT '{}',
    output           TEXT NOT NULL DEFAULT '{}',
    metadata         TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (trace_id) REFERENCES traces(trace_id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
    trace_id,
    query,
    result,
    agent,
    content='traces',
    content_rowid='rowid',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS traces_fts_ai AFTER INSERT ON traces BEGIN
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;

CREATE TRIGGER IF NOT EXISTS traces_fts_ad AFTER DELETE ON traces BEGIN
    INSERT INTO traces_fts(traces_fts, rowid, trace_id, query, result, agent)
    VALUES ('delete', old.rowid, old.trace_id, old.query, old.result, old.agent);
END;

CREATE TRIGGER IF NOT EXISTS traces_fts_au AFTER UPDATE ON traces BEGIN
    INSERT INTO traces_fts(traces_fts, rowid, trace_id, query, result, agent)
    VALUES ('delete', old.rowid, old.trace_id, old.query, old.result, old.agent);
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;

CREATE TABLE IF NOT EXISTS telemetry (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp                 REAL NOT NULL,
    model_id                  TEXT NOT NULL,
    engine                    TEXT NOT NULL DEFAULT '',
    agent                     TEXT NOT NULL DEFAULT '',
    prompt_tokens             INTEGER NOT NULL DEFAULT 0,
    prompt_tokens_evaluated   INTEGER NOT NULL DEFAULT 0,
    completion_tokens         INTEGER NOT NULL DEFAULT 0,
    total_tokens              INTEGER NOT NULL DEFAULT 0,
    latency_seconds           REAL NOT NULL DEFAULT 0.0,
    ttft                      REAL NOT NULL DEFAULT 0.0,
    cost_usd                  REAL NOT NULL DEFAULT 0.0,
    energy_joules             REAL NOT NULL DEFAULT 0.0,
    power_watts               REAL NOT NULL DEFAULT 0.0,
    gpu_utilization_pct       REAL NOT NULL DEFAULT 0.0,
    gpu_memory_used_gb        REAL NOT NULL DEFAULT 0.0,
    gpu_temperature_c         REAL NOT NULL DEFAULT 0.0,
    throughput_tok_per_sec    REAL NOT NULL DEFAULT 0.0,
    prefill_latency_seconds   REAL NOT NULL DEFAULT 0.0,
    decode_latency_seconds    REAL NOT NULL DEFAULT 0.0,
    energy_method             TEXT NOT NULL DEFAULT 'none',
    energy_vendor             TEXT NOT NULL DEFAULT '',
    batch_id                  TEXT NOT NULL DEFAULT '',
    is_warmup                 INTEGER NOT NULL DEFAULT 0,
    cpu_energy_joules         REAL NOT NULL DEFAULT 0.0,
    gpu_energy_joules         REAL NOT NULL DEFAULT 0.0,
    dram_energy_joules        REAL NOT NULL DEFAULT 0.0,
    ane_energy_joules         REAL NOT NULL DEFAULT 0.0,
    soc_energy_joules         REAL NOT NULL DEFAULT 0.0,
    energy_basis              TEXT NOT NULL DEFAULT 'gpu',
    tokens_per_joule          REAL NOT NULL DEFAULT 0.0,
    energy_per_output_token_j REAL NOT NULL DEFAULT 0.0,
    throughput_per_watt       REAL NOT NULL DEFAULT 0.0,
    prefill_energy_joules     REAL NOT NULL DEFAULT 0.0,
    decode_energy_joules      REAL NOT NULL DEFAULT 0.0,
    mean_itl_ms               REAL NOT NULL DEFAULT 0.0,
    median_itl_ms             REAL NOT NULL DEFAULT 0.0,
    p90_itl_ms                REAL NOT NULL DEFAULT 0.0,
    p95_itl_ms                REAL NOT NULL DEFAULT 0.0,
    p99_itl_ms                REAL NOT NULL DEFAULT 0.0,
    std_itl_ms                REAL NOT NULL DEFAULT 0.0,
    is_streaming              INTEGER NOT NULL DEFAULT 0,
    token_counting_version    INTEGER DEFAULT 2,
    mining_session_id         TEXT,
    metadata                  TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS mining_stats (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at      REAL NOT NULL,
    provider_id      TEXT NOT NULL,
    shares_submitted INTEGER NOT NULL DEFAULT 0,
    shares_accepted  INTEGER NOT NULL DEFAULT 0,
    blocks_found     INTEGER NOT NULL DEFAULT 0,
    hashrate         REAL NOT NULL DEFAULT 0.0,
    uptime_seconds   REAL NOT NULL DEFAULT 0.0,
    last_share_at    REAL,
    last_error       TEXT,
    payout_target    TEXT NOT NULL DEFAULT 'solo',
    fees_owed        INTEGER NOT NULL DEFAULT 0
);
"""


class ObservabilityDatabase(ManagedSQLiteStore):
    """Initializes and hosts `observability.db`."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path, busy_timeout_ms=10_000)
        with self._lock:
            self._conn.executescript(OBSERVABILITY_DB_DDL)
            self._conn.commit()
