"""core.db — unified sessions, checkpoints, managed agents, schedules, approvals, and digests."""

from __future__ import annotations

from pathlib import Path

from jarvis.db.sqlite import ManagedSQLiteStore

CORE_DB_DDL = """
-- F030 Unified Cross-Channel Sessions (eliminates upstream 3-schema sessions.db split)
CREATE TABLE IF NOT EXISTS sessions (
    session_id    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    display_name  TEXT NOT NULL DEFAULT '',
    preferred_notification_channel TEXT,
    pending_response TEXT,
    created_at    REAL NOT NULL,
    last_activity REAL NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS channel_links (
    session_id      TEXT NOT NULL,
    channel         TEXT NOT NULL,
    channel_user_id TEXT NOT NULL,
    PRIMARY KEY (channel, channel_user_id),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    role          TEXT NOT NULL,
    content       TEXT NOT NULL,
    channel       TEXT NOT NULL DEFAULT '',
    timestamp     REAL NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL,
    label         TEXT NOT NULL,
    message_count INTEGER NOT NULL,
    created_at    REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_activity ON sessions(last_activity);
CREATE INDEX IF NOT EXISTS idx_session_messages_sid ON session_messages(session_id);
CREATE INDEX IF NOT EXISTS idx_session_checkpoints_sid ON session_checkpoints(session_id);

-- F019 Persistent Managed Agents
CREATE TABLE IF NOT EXISTS managed_agents (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    agent_type     TEXT NOT NULL DEFAULT 'monitor_operative',
    config_json    TEXT NOT NULL DEFAULT '{}',
    status         TEXT NOT NULL DEFAULT 'idle',
    summary_memory TEXT NOT NULL DEFAULT '',
    last_run_at    REAL,
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_tasks (
    id            TEXT PRIMARY KEY,
    agent_id      TEXT NOT NULL,
    description   TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending',
    progress_json TEXT NOT NULL DEFAULT '{}',
    findings_json TEXT NOT NULL DEFAULT '[]',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    FOREIGN KEY (agent_id) REFERENCES managed_agents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS channel_bindings (
    id           TEXT PRIMARY KEY,
    agent_id     TEXT NOT NULL,
    channel_type TEXT NOT NULL,
    config_json  TEXT NOT NULL DEFAULT '{}',
    session_id   TEXT,
    routing_mode TEXT NOT NULL DEFAULT 'dedicated',
    FOREIGN KEY (agent_id) REFERENCES managed_agents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_checkpoints (
    id                 TEXT PRIMARY KEY,
    agent_id           TEXT NOT NULL,
    tick_id            TEXT NOT NULL,
    conversation_state TEXT NOT NULL DEFAULT '{}',
    tool_state         TEXT NOT NULL DEFAULT '{}',
    created_at         REAL NOT NULL,
    FOREIGN KEY (agent_id) REFERENCES managed_agents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_messages (
    id         TEXT PRIMARY KEY,
    agent_id   TEXT NOT NULL,
    direction  TEXT NOT NULL,
    content    TEXT NOT NULL,
    mode       TEXT NOT NULL DEFAULT 'queued',
    status     TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    FOREIGN KEY (agent_id) REFERENCES managed_agents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_learning_log (
    id          TEXT PRIMARY KEY,
    agent_id    TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    data_json   TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL
);

-- F035 Scheduled Tasks
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id             TEXT PRIMARY KEY,
    prompt         TEXT NOT NULL,
    schedule_type  TEXT NOT NULL,
    schedule_value TEXT NOT NULL,
    context_mode   TEXT NOT NULL DEFAULT 'isolated',
    status         TEXT NOT NULL DEFAULT 'active',
    next_run       TEXT,
    last_run       TEXT,
    agent          TEXT NOT NULL DEFAULT 'simple',
    tools          TEXT NOT NULL DEFAULT '',
    metadata_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS task_run_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    success     INTEGER NOT NULL DEFAULT 0,
    result      TEXT NOT NULL DEFAULT '',
    error       TEXT NOT NULL DEFAULT ''
);

-- F021 Human-in-the-Loop Approvals
CREATE TABLE IF NOT EXISTS pending_actions (
    id                TEXT PRIMARY KEY,
    action_type       TEXT NOT NULL,
    description       TEXT NOT NULL,
    payload           TEXT NOT NULL,
    permission_key    TEXT NOT NULL,
    tier              TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending',
    created_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    notification_sent INTEGER NOT NULL DEFAULT 0,
    decision_at       TEXT
);

CREATE TABLE IF NOT EXISTS permission_memory (
    permission_key TEXT PRIMARY KEY,
    decision       TEXT NOT NULL,
    times_approved INTEGER NOT NULL DEFAULT 0,
    times_denied   INTEGER NOT NULL DEFAULT 0,
    last_updated   TEXT NOT NULL,
    notes          TEXT NOT NULL DEFAULT ''
);

-- F023 Morning Digests
CREATE TABLE IF NOT EXISTS digests (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    text               TEXT NOT NULL,
    audio_path         TEXT NOT NULL DEFAULT '',
    sections_json      TEXT NOT NULL DEFAULT '{}',
    sources_used_json  TEXT NOT NULL DEFAULT '[]',
    generated_at       TEXT NOT NULL,
    model_used         TEXT NOT NULL DEFAULT '',
    voice_used         TEXT NOT NULL DEFAULT '',
    quality_score      REAL NOT NULL DEFAULT 0.0,
    evaluator_feedback TEXT NOT NULL DEFAULT ''
);

-- Prompt 7 Autonomous Task Orchestrator
CREATE TABLE IF NOT EXISTS autonomous_tasks (
    id                  TEXT PRIMARY KEY,
    goal                TEXT NOT NULL,
    plan_json           TEXT NOT NULL DEFAULT '{}',
    steps_json          TEXT NOT NULL DEFAULT '[]',
    status              TEXT NOT NULL DEFAULT 'pending',
    selected_agent      TEXT NOT NULL DEFAULT 'native_react',
    selected_model      TEXT NOT NULL DEFAULT '',
    selected_tools_json TEXT NOT NULL DEFAULT '[]',
    progress_pct        INTEGER NOT NULL DEFAULT 0,
    current_step        INTEGER NOT NULL DEFAULT 0,
    retries_used        INTEGER NOT NULL DEFAULT 0,
    max_retries         INTEGER NOT NULL DEFAULT 1,
    approval_id         TEXT NOT NULL DEFAULT '',
    started_at          TEXT,
    completed_at        TEXT,
    errors_json         TEXT NOT NULL DEFAULT '[]',
    result              TEXT NOT NULL DEFAULT '',
    completion_summary  TEXT NOT NULL DEFAULT '',
    verification_json   TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_autonomous_tasks_status ON autonomous_tasks(status, created_at);

CREATE TABLE IF NOT EXISTS orchestrator_controls (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    global_paused         INTEGER NOT NULL DEFAULT 0,
    emergency_stop        INTEGER NOT NULL DEFAULT 0,
    emergency_reason      TEXT NOT NULL DEFAULT '',
    max_concurrent_tasks  INTEGER NOT NULL DEFAULT 1,
    updated_at            TEXT NOT NULL
);

-- Prompt 9 Proactive Reminders & Teachable Personal Skills
CREATE TABLE IF NOT EXISTS proactive_reminders (
    id                TEXT PRIMARY KEY,
    kind              TEXT NOT NULL DEFAULT 'task',
    title             TEXT NOT NULL,
    message           TEXT NOT NULL DEFAULT '',
    project           TEXT NOT NULL DEFAULT '',
    due_at            TEXT NOT NULL,
    priority          TEXT NOT NULL DEFAULT 'normal',
    repeat_interval_s INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'pending',
    last_triggered_at TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proactive_reminders_due ON proactive_reminders(status, due_at);

CREATE TABLE IF NOT EXISTS personal_skills (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    description       TEXT NOT NULL DEFAULT '',
    trigger_phrase    TEXT NOT NULL DEFAULT '',
    steps_json        TEXT NOT NULL DEFAULT '[]',
    enabled           INTEGER NOT NULL DEFAULT 1,
    requires_approval INTEGER NOT NULL DEFAULT 0,
    last_run_at       TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
"""


class CoreDatabase(ManagedSQLiteStore):
    """Initializes and hosts the unified `core.db` relational store."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path, busy_timeout_ms=10_000)
        with self._lock:
            self._conn.executescript(CORE_DB_DDL)
            self._conn.commit()
