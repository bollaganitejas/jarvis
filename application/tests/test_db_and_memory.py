"""Phase 2 tests for consolidated databases, memory backends, graph, facts, and unified sessions."""

from __future__ import annotations

import time
from pathlib import Path

from jarvis.core.events import EventBus, EventType
from jarvis.core.types import Message, Role
from jarvis.db import DatabaseManager
from jarvis.memory import (
    BM25Memory,
    DenseMemory,
    Entity,
    HybridMemory,
    KnowledgeGraphMemory,
    LocalFactStore,
    Relation,
    SQLiteFTSMemory,
    UnifiedSessionStore,
    inject_memory_context,
)


def test_database_manager_creates_all_five_stores(isolated_jarvis_env: Path) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    try:
        assert (isolated_jarvis_env / "core.db").is_file()
        assert (isolated_jarvis_env / "knowledge.db").is_file()
        assert (isolated_jarvis_env / "observability.db").is_file()
        assert (isolated_jarvis_env / "audit.db").is_file()
        assert (isolated_jarvis_env / "learning.db").is_file()
    finally:
        db.close()


def test_sqlite_dense_bm25_and_hybrid_rrf_memory(isolated_jarvis_env: Path) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    try:
        sqlite_mem = SQLiteFTSMemory(db.knowledge, bus=bus)
        dense_mem = DenseMemory(db.knowledge)
        hybrid = HybridMemory(sparse=sqlite_mem, dense=dense_mem, bus=bus)

        id1 = hybrid.store(
            "Stanford OpenJarvis uses local-first inference engines", source="notes"
        )
        hybrid.store("Gardening tips for tomatoes in summer", source="notes")

        hits = hybrid.retrieve("local inference OpenJarvis", top_k=2)
        assert hits
        assert "OpenJarvis" in hits[0].content
        assert any(ev.event_type == EventType.MEMORY_STORE for ev in bus.history())
        assert hybrid.delete(id1) is True

        # Atomic source replacement
        sqlite_mem.replace_source(
            "sync_src", [("chunk alpha", {"i": 0}), ("chunk beta", {"i": 1})]
        )
        assert len(sqlite_mem.retrieve("alpha", top_k=5)) == 1

        # In-memory BM25 backend
        bm25 = BM25Memory()
        bm25.store("Python FastAPI SQLite FTS5 search engine")
        bm25.store("Bananas and apples recipe")
        assert len(bm25.retrieve("SQLite search", top_k=1)) == 1
    finally:
        db.close()


def test_knowledge_graph_and_trusted_fact_injection(isolated_jarvis_env: Path) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    try:
        kg = KnowledgeGraphMemory(db.knowledge)
        kg.add_entity(Entity(entity_id="u1", entity_type="user", name="Alice"))
        kg.add_entity(Entity(entity_id="p1", entity_type="project", name="Jarvis"))
        kg.add_relation(
            Relation(source_id="u1", target_id="p1", relation_type="builds")
        )
        nbrs = kg.neighbors("u1", relation_type="builds")
        assert len(nbrs) == 1 and nbrs[0].name == "Jarvis"

        facts = LocalFactStore(db.knowledge)
        facts.add_fact(
            "User prefers dark mode and concise answers",
            category="preference",
            trust="trusted",
        )
        msgs = inject_memory_context(
            "What does user prefer?",
            [Message(role=Role.USER, content="Hi")],
            fact_store=facts,
        )
        assert msgs[0].role == Role.SYSTEM
        assert "dark mode" in msgs[0].content
    finally:
        db.close()


def test_unified_session_checkpoints_rewind_consolidation_and_decay(
    isolated_jarvis_env: Path,
) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    try:
        sessions = UnifiedSessionStore(
            db.core, max_age_hours=24.0, consolidation_threshold=4
        )
        sess = sessions.get_or_create(
            "alice", channel="slack", channel_user_id="U100", display_name="Alice"
        )
        assert sess.channel_ids["slack"] == "U100"

        sessions.append_message(sess.session_id, "user", "msg 1", channel="slack")
        sessions.append_message(
            sess.session_id, "assistant", "reply 1", channel="slack"
        )
        cp = sessions.checkpoint(sess.session_id, "mid")
        sessions.append_message(sess.session_id, "user", "msg 2", channel="slack")

        reloaded = sessions.get(sess.session_id)
        assert reloaded is not None and len(reloaded.messages) == 3

        deleted = sessions.rewind(sess.session_id, cp.checkpoint_id)
        assert deleted == 1
        assert len(sessions.get(sess.session_id).messages) == 2  # type: ignore[union-attr]

        # Exceed consolidation threshold (4)
        sessions.append_message(sess.session_id, "user", "msg 3")
        sessions.append_message(sess.session_id, "assistant", "reply 3")
        sessions.append_message(sess.session_id, "user", "msg 4")
        consolidated = sessions.get(sess.session_id)
        assert consolidated is not None
        assert any(
            "Session history consolidated" in m.content for m in consolidated.messages
        )

        # Cross-channel link resolution returns same active session
        sessions.link_channel(sess.session_id, "telegram", "TG99")
        same = sessions.get_or_create(
            "alice", channel="telegram", channel_user_id="TG99"
        )
        assert same.session_id == sess.session_id

        # Expiry decay
        with db.core._lock:
            db.core._conn.execute(
                "UPDATE sessions SET last_activity = ? WHERE session_id = ?",
                (time.time() - 100_000.0, sess.session_id),
            )
            db.core._conn.commit()
        assert sessions.decay() == 1
    finally:
        db.close()
