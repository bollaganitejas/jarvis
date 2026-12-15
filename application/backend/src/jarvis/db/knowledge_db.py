"""knowledge.db — unified memory documents, connector chunks, FTS5, embeddings, sync, facts, and graph."""

from __future__ import annotations

from pathlib import Path

from jarvis.db.sqlite import ManagedSQLiteStore

KNOWLEDGE_DB_DDL = """
-- F025, F027, F028, F029 Unified Memory & Connector Chunks
CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id                      TEXT PRIMARY KEY,
    doc_id                  TEXT NOT NULL,
    content                 TEXT NOT NULL,
    source                  TEXT NOT NULL DEFAULT 'memory',
    source_id               TEXT NOT NULL DEFAULT '',
    doc_type                TEXT NOT NULL DEFAULT 'document',
    title                   TEXT NOT NULL DEFAULT '',
    author                  TEXT NOT NULL DEFAULT '',
    participants            TEXT NOT NULL DEFAULT '[]',
    timestamp               TEXT NOT NULL DEFAULT '',
    thread_id               TEXT NOT NULL DEFAULT '',
    channel                 TEXT NOT NULL DEFAULT '',
    url                     TEXT NOT NULL DEFAULT '',
    metadata                TEXT NOT NULL DEFAULT '{}',
    chunk_index             INTEGER NOT NULL DEFAULT 0,
    embedding_json          TEXT,
    embedding_model_version TEXT NOT NULL DEFAULT '',
    content_hash            TEXT NOT NULL DEFAULT '',
    deleted_at              REAL,
    last_synced             REAL NOT NULL DEFAULT 0,
    created_at              REAL NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    content,
    title,
    author,
    source,
    content='knowledge_chunks',
    content_rowid='rowid',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_chunks BEGIN
    INSERT INTO knowledge_fts(rowid, content, title, author, source)
    VALUES (new.rowid, new.content, new.title, new.author, new.source);
END;

CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge_chunks BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, content, title, author, source)
    VALUES ('delete', old.rowid, old.content, old.title, old.author, old.source);
END;

CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge_chunks BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, content, title, author, source)
    VALUES ('delete', old.rowid, old.content, old.title, old.author, old.source);
    INSERT INTO knowledge_fts(rowid, content, title, author, source)
    VALUES (new.rowid, new.content, new.title, new.author, new.source);
END;

CREATE INDEX IF NOT EXISTS idx_kc_source ON knowledge_chunks(source);
CREATE INDEX IF NOT EXISTS idx_kc_doc_type ON knowledge_chunks(doc_type);
CREATE INDEX IF NOT EXISTS idx_kc_author ON knowledge_chunks(author);
CREATE INDEX IF NOT EXISTS idx_kc_timestamp ON knowledge_chunks(timestamp);
CREATE INDEX IF NOT EXISTS idx_kc_thread_id ON knowledge_chunks(thread_id);
CREATE INDEX IF NOT EXISTS idx_kc_doc_id ON knowledge_chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_kc_source_id ON knowledge_chunks(source_id);
CREATE INDEX IF NOT EXISTS idx_kc_content_hash ON knowledge_chunks(content_hash);
CREATE UNIQUE INDEX IF NOT EXISTS idx_kc_natural_key
    ON knowledge_chunks(source, source_id, chunk_index)
    WHERE source_id != '';

-- F027 SyncEngine checkpoints (watermark preserved via COALESCE)
CREATE TABLE IF NOT EXISTS sync_state (
    connector_id TEXT PRIMARY KEY,
    items_synced INTEGER NOT NULL DEFAULT 0,
    cursor       TEXT,
    last_sync    TEXT,
    error        TEXT,
    status       TEXT NOT NULL DEFAULT 'idle'
);

-- F028 Deduplicated binary attachments
CREATE TABLE IF NOT EXISTS attachments (
    sha256        TEXT PRIMARY KEY,
    filename      TEXT NOT NULL,
    mime_type     TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    storage_path  TEXT NOT NULL,
    source_doc_id TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL
);

-- F026 Auto-Extracted Trusted User Facts
CREATE TABLE IF NOT EXISTS user_facts (
    id         TEXT PRIMARY KEY,
    fact       TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT 'general',
    trust      TEXT NOT NULL DEFAULT 'auto',
    source     TEXT NOT NULL DEFAULT 'conversation',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- F025 Entity-Relation Knowledge Graph
CREATE TABLE IF NOT EXISTS entities (
    entity_id   TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    name        TEXT NOT NULL,
    properties  TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS relations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id     TEXT NOT NULL,
    target_id     TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    weight        REAL NOT NULL DEFAULT 1.0,
    properties    TEXT NOT NULL DEFAULT '{}',
    created_at    REAL NOT NULL,
    FOREIGN KEY (source_id) REFERENCES entities(entity_id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES entities(entity_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(entity_type);
CREATE INDEX IF NOT EXISTS idx_relations_src ON relations(source_id);
CREATE INDEX IF NOT EXISTS idx_relations_tgt ON relations(target_id);
CREATE INDEX IF NOT EXISTS idx_relations_type ON relations(relation_type);
CREATE INDEX IF NOT EXISTS idx_kc_url ON knowledge_chunks(url);

-- Prompt 5 Personal Assistant Memories
CREATE TABLE IF NOT EXISTS memories (
    id           TEXT PRIMARY KEY,
    category     TEXT NOT NULL DEFAULT 'note',
    title        TEXT NOT NULL DEFAULT '',
    content      TEXT NOT NULL,
    project      TEXT NOT NULL DEFAULT '',
    tags_json    TEXT NOT NULL DEFAULT '[]',
    approved     INTEGER NOT NULL DEFAULT 1,
    source       TEXT NOT NULL DEFAULT 'user',
    chunk_doc_id TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mem_category ON memories(category);
CREATE INDEX IF NOT EXISTS idx_mem_project ON memories(project);

-- Prompt 5 Hyperlink & Bookmark Intelligence
CREATE TABLE IF NOT EXISTS bookmarks (
    id                   TEXT PRIMARY KEY,
    original_url         TEXT NOT NULL UNIQUE,
    normalized_url       TEXT NOT NULL,
    canonical_url        TEXT NOT NULL DEFAULT '',
    domain               TEXT NOT NULL DEFAULT '',
    title                TEXT NOT NULL DEFAULT '',
    description          TEXT NOT NULL DEFAULT '',
    tags_json            TEXT NOT NULL DEFAULT '[]',
    collection           TEXT NOT NULL DEFAULT 'general',
    project              TEXT NOT NULL DEFAULT '',
    user_notes           TEXT NOT NULL DEFAULT '',
    headings_json        TEXT NOT NULL DEFAULT '[]',
    published_at         TEXT NOT NULL DEFAULT '',
    extracted_text       TEXT NOT NULL DEFAULT '',
    status               TEXT NOT NULL DEFAULT 'saved_only',
    last_error           TEXT NOT NULL DEFAULT '',
    content_hash         TEXT NOT NULL DEFAULT '',
    chunk_doc_id         TEXT NOT NULL DEFAULT '',
    saved_at             TEXT NOT NULL,
    last_metadata_update TEXT NOT NULL DEFAULT '',
    last_visited_at      TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_bm_domain ON bookmarks(domain);
CREATE INDEX IF NOT EXISTS idx_bm_collection ON bookmarks(collection);
CREATE INDEX IF NOT EXISTS idx_bm_project ON bookmarks(project);
CREATE INDEX IF NOT EXISTS idx_bm_norm ON bookmarks(normalized_url);

-- Explicit user-approved local folder indexing registry
CREATE TABLE IF NOT EXISTS indexed_directories (
    id              TEXT PRIMARY KEY,
    path            TEXT NOT NULL UNIQUE,
    project         TEXT NOT NULL DEFAULT '',
    approved        INTEGER NOT NULL DEFAULT 0,
    file_count      INTEGER NOT NULL DEFAULT 0,
    last_indexed_at TEXT NOT NULL DEFAULT '',
    last_status     TEXT NOT NULL DEFAULT 'pending'
);

-- Prompt 13 (Research Department): Saved research projects, plans, citations & reports
CREATE TABLE IF NOT EXISTS research_projects (
    id                    TEXT PRIMARY KEY,
    topic                 TEXT NOT NULL,
    title                 TEXT NOT NULL,
    status                TEXT NOT NULL DEFAULT 'planned',
    mode                  TEXT NOT NULL DEFAULT 'offline',
    plan_json             TEXT NOT NULL DEFAULT '[]',
    sources_json          TEXT NOT NULL DEFAULT '[]',
    facts_json            TEXT NOT NULL DEFAULT '[]',
    uncertain_claims_json TEXT NOT NULL DEFAULT '[]',
    comparison_json       TEXT NOT NULL DEFAULT '[]',
    report_markdown       TEXT NOT NULL DEFAULT '',
    summary_text          TEXT NOT NULL DEFAULT '',
    notes                 TEXT NOT NULL DEFAULT '',
    model_used            TEXT NOT NULL DEFAULT '',
    error                 TEXT NOT NULL DEFAULT '',
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rp_updated ON research_projects(updated_at DESC);
"""


class KnowledgeDatabase(ManagedSQLiteStore):
    """Initializes and hosts the unified `knowledge.db` retrieval store."""

    def __init__(self, db_path: str | Path) -> None:
        super().__init__(db_path, busy_timeout_ms=10_000)
        with self._lock:
            self._conn.executescript(KNOWLEDGE_DB_DDL)
            self._conn.commit()
