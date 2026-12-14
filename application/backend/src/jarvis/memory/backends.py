"""Multi-backend memory, RRF fusion, knowledge graph, and trusted user facts (F025, F026, F029)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import FactStoreRegistry, MemoryRegistry
from jarvis.core.types import Message, Role
from jarvis.db.knowledge_db import KnowledgeDatabase


@dataclass(slots=True)
class RetrievalResult:
    """Ranked hit returned by memory and hybrid search backends."""

    doc_id: str
    content: str
    score: float
    source: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


def _quote_fts(query: str) -> str:
    tokens = re.findall(r"\w+", query)
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens)


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fallback_embed(text: str, dims: int = 64) -> list[float]:
    """Deterministic lightweight BoW hashing embedding when no neural embedder is attached."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "little") % dims
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalResult]],
    *,
    k: int = 60,
    weights: list[float] | None = None,
) -> list[RetrievalResult]:
    """Fuse multiple ranked result lists via RRF."""
    if weights is None:
        weights = [1.0] * len(ranked_lists)

    scores: dict[str, float] = {}
    best_by_content: dict[str, RetrievalResult] = {}

    for weight, results in zip(weights, ranked_lists, strict=True):
        for rank, item in enumerate(results):
            key = item.content
            scores[key] = scores.get(key, 0.0) + (weight / (k + rank + 1))
            if key not in best_by_content:
                best_by_content[key] = item

    fused: list[RetrievalResult] = []
    for content_key, fused_score in sorted(scores.items(), key=lambda pair: pair[1], reverse=True):
        base = best_by_content[content_key]
        fused.append(
            RetrievalResult(
                doc_id=base.doc_id,
                content=base.content,
                score=round(fused_score, 6),
                source=base.source,
                metadata=base.metadata,
            )
        )
    return fused


class MemoryBackend(ABC):
    """Abstract memory backend interface."""

    backend_id: str = "base"

    @abstractmethod
    def store(
        self,
        content: str,
        *,
        source: str = "memory",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Persist document content and return document ID."""

    @abstractmethod
    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievalResult]:
        """Retrieve ranked results matching `query`."""

    @abstractmethod
    def delete(self, doc_id: str) -> bool:
        """Delete a document by ID."""

    @abstractmethod
    def clear(self) -> None:
        """Clear stored entries."""

    @abstractmethod
    def count(self) -> int:
        """Return total entry count."""


@MemoryRegistry.register("sqlite")
class SQLiteFTSMemory(MemoryBackend):
    """Pure-Python SQLite FTS5 (`porter unicode61`) memory backend backed by `knowledge.db`."""

    backend_id = "sqlite"

    def __init__(
        self,
        db: KnowledgeDatabase,
        *,
        bus: EventBus | None = None,
        source_scope: str = "memory",
    ) -> None:
        self._db = db
        self._bus = bus
        self._source_scope = source_scope

    def store(
        self,
        content: str,
        *,
        source: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        doc_id = str(uuid.uuid4())
        effective_source = source or self._source_scope
        now = time.time()
        meta_json = json.dumps(metadata or {})
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO knowledge_chunks (
                    id, doc_id, content, source, source_id, doc_type, metadata,
                    chunk_index, content_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, 'memory', ?, 0, ?, ?)
                """,
                (
                    doc_id,
                    doc_id,
                    content,
                    effective_source,
                    doc_id,
                    meta_json,
                    _content_hash(content),
                    now,
                ),
            )
            self._db._conn.commit()
        if self._bus:
            self._bus.publish(
                EventType.MEMORY_STORE,
                {"backend": self.backend_id, "doc_id": doc_id, "source": effective_source},
            )
        return doc_id

    def replace_source(
        self,
        source: str,
        documents: list[tuple[str, dict[str, Any] | None]],
    ) -> list[str]:
        """Atomically replace all memory rows matching `source`."""
        now = time.time()
        doc_ids: list[str] = []
        with self._db._lock:
            self._db._conn.execute("BEGIN IMMEDIATE")
            try:
                self._db._conn.execute("DELETE FROM knowledge_chunks WHERE source = ?", (source,))
                for idx, (content, meta) in enumerate(documents):
                    doc_id = str(uuid.uuid4())
                    doc_ids.append(doc_id)
                    self._db._conn.execute(
                        """
                        INSERT INTO knowledge_chunks (
                            id, doc_id, content, source, source_id, doc_type,
                            metadata, chunk_index, content_hash, created_at
                        ) VALUES (?, ?, ?, ?, ?, 'memory', ?, ?, ?, ?)
                        """,
                        (
                            doc_id,
                            doc_id,
                            content,
                            source,
                            f"{source}:{idx}",
                            json.dumps(meta or {}),
                            idx,
                            _content_hash(content),
                            now,
                        ),
                    )
                self._db._conn.commit()
            except Exception:
                self._db._conn.rollback()
                raise
        return doc_ids

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievalResult]:
        fts_q = _quote_fts(query)
        if not fts_q:
            return []
        with self._db._lock:
            rows = self._db._conn.execute(
                """
                SELECT kc.doc_id, kc.content, kc.source, kc.metadata,
                       (-bm25(knowledge_fts)) AS positive_bm25
                FROM knowledge_fts f
                JOIN knowledge_chunks kc ON f.rowid = kc.rowid
                WHERE knowledge_fts MATCH ? AND kc.deleted_at IS NULL
                ORDER BY bm25(knowledge_fts) ASC
                LIMIT ?
                """,
                (fts_q, top_k),
            ).fetchall()
        results = [
            RetrievalResult(
                doc_id=row["doc_id"],
                content=row["content"],
                score=max(0.0001, float(row["positive_bm25"])),
                source=row["source"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]
        if self._bus:
            self._bus.publish(
                EventType.MEMORY_RETRIEVE,
                {"backend": self.backend_id, "query": query, "num_results": len(results)},
            )
        return results

    def list_recent(self, *, limit: int = 15) -> list[RetrievalResult]:
        """Return most recently stored non-deleted chunks cleanly."""
        with self._db._lock:
            rows = self._db._conn.execute(
                """
                SELECT doc_id, content, source, metadata
                FROM knowledge_chunks
                WHERE deleted_at IS NULL
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            RetrievalResult(
                doc_id=row["doc_id"],
                content=row["content"],
                score=1.0,
                source=row["source"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]

    def delete(self, doc_id: str) -> bool:
        with self._db._lock:
            cur = self._db._conn.execute(
                "DELETE FROM knowledge_chunks WHERE doc_id = ? OR id = ?", (doc_id, doc_id)
            )
            self._db._conn.commit()
            return cur.rowcount > 0

    def clear(self) -> None:
        with self._db._lock:
            self._db._conn.execute("DELETE FROM knowledge_chunks WHERE doc_type = 'memory'")
            self._db._conn.commit()

    def count(self) -> int:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT COUNT(*) AS cnt FROM knowledge_chunks WHERE deleted_at IS NULL"
            ).fetchone()
            return int(row["cnt"]) if row else 0


@MemoryRegistry.register("bm25")
class BM25Memory(MemoryBackend):
    """In-memory / SQLite-synced pure-Python BM25 memory backend."""

    backend_id = "bm25"

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self._k1 = k1
        self._b = b
        self._docs: dict[str, tuple[str, str, dict[str, Any]]] = {}

    def store(
        self,
        content: str,
        *,
        source: str = "memory",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        doc_id = str(uuid.uuid4())
        self._docs[doc_id] = (content, source, dict(metadata or {}))
        return doc_id

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievalResult]:
        q_terms = re.findall(r"[a-z0-9_]+", query.lower())
        if not q_terms or not self._docs:
            return []
        tokenized = {did: re.findall(r"[a-z0-9_]+", text.lower()) for did, (text, _, _) in self._docs.items()}
        avg_len = sum(len(t) for t in tokenized.values()) / max(1, len(tokenized))
        n_docs = len(tokenized)
        df: Counter[str] = Counter()
        for toks in tokenized.values():
            for term in set(toks):
                df[term] += 1

        scored: list[RetrievalResult] = []
        for did, toks in tokenized.items():
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for term in q_terms:
                if term not in tf:
                    continue
                idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
                freq = tf[term]
                denom = freq + self._k1 * (1 - self._b + self._b * (dl / max(avg_len, 1.0)))
                score += idf * (freq * (self._k1 + 1)) / max(denom, 1e-9)
            if score > 0:
                content, source, meta = self._docs[did]
                scored.append(
                    RetrievalResult(doc_id=did, content=content, score=score, source=source, metadata=meta)
                )
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]

    def delete(self, doc_id: str) -> bool:
        return self._docs.pop(doc_id, None) is not None

    def clear(self) -> None:
        self._docs.clear()

    def count(self) -> int:
        return len(self._docs)


@MemoryRegistry.register("dense")
class DenseMemory(MemoryBackend):
    """Dense vector memory storing JSON float vectors in `knowledge.db`."""

    backend_id = "dense"

    def __init__(self, db: KnowledgeDatabase, *, embed_fn: Any = None) -> None:
        self._db = db
        self._embed_fn = embed_fn or _fallback_embed

    def store(
        self,
        content: str,
        *,
        source: str = "memory",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        doc_id = str(uuid.uuid4())
        vec = self._embed_fn(content)
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO knowledge_chunks (
                    id, doc_id, content, source, source_id, doc_type, metadata,
                    chunk_index, embedding_json, embedding_model_version, content_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, 'dense_memory', ?, 0, ?, 'builtin-hash-v1', ?, ?)
                """,
                (
                    doc_id,
                    doc_id,
                    content,
                    source,
                    doc_id,
                    json.dumps(metadata or {}),
                    json.dumps(vec),
                    _content_hash(content),
                    time.time(),
                ),
            )
            self._db._conn.commit()
        return doc_id

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievalResult]:
        q_vec = self._embed_fn(query)
        if not any(q_vec):
            return []
        with self._db._lock:
            rows = self._db._conn.execute(
                """
                SELECT doc_id, content, source, metadata, embedding_json
                FROM knowledge_chunks
                WHERE deleted_at IS NULL AND embedding_json IS NOT NULL
                """
            ).fetchall()
        hits: list[RetrievalResult] = []
        for row in rows:
            vec = json.loads(row["embedding_json"])
            sim = cosine_similarity(q_vec, vec)
            if sim > 0.0:
                hits.append(
                    RetrievalResult(
                        doc_id=row["doc_id"],
                        content=row["content"],
                        score=sim,
                        source=row["source"],
                        metadata=json.loads(row["metadata"] or "{}"),
                    )
                )
        hits.sort(key=lambda r: r.score, reverse=True)
        return hits[:top_k]

    def delete(self, doc_id: str) -> bool:
        with self._db._lock:
            cur = self._db._conn.execute(
                "DELETE FROM knowledge_chunks WHERE doc_id = ? AND doc_type = 'dense_memory'",
                (doc_id,),
            )
            self._db._conn.commit()
            return cur.rowcount > 0

    def clear(self) -> None:
        with self._db._lock:
            self._db._conn.execute("DELETE FROM knowledge_chunks WHERE doc_type = 'dense_memory'")
            self._db._conn.commit()

    def count(self) -> int:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT COUNT(*) AS cnt FROM knowledge_chunks WHERE doc_type = 'dense_memory'"
            ).fetchone()
            return int(row["cnt"]) if row else 0


@MemoryRegistry.register("hybrid")
class HybridMemory(MemoryBackend):
    """Fuses sparse and dense retrievers using Reciprocal Rank Fusion (k=60)."""

    backend_id = "hybrid"

    def __init__(
        self,
        *,
        sparse: MemoryBackend,
        dense: MemoryBackend,
        k: int = 60,
        sparse_weight: float = 1.0,
        dense_weight: float = 1.0,
        bus: EventBus | None = None,
    ) -> None:
        self._sparse = sparse
        self._dense = dense
        self._k = k
        self._weights = [sparse_weight, dense_weight]
        self._id_map: dict[str, str] = {}
        self._bus = bus

    def store(
        self,
        content: str,
        *,
        source: str = "memory",
        metadata: dict[str, Any] | None = None,
    ) -> str:
        sparse_id = self._sparse.store(content, source=source, metadata=metadata)
        dense_id = self._dense.store(content, source=source, metadata=metadata)
        self._id_map[sparse_id] = dense_id
        if self._bus:
            self._bus.publish(
                EventType.MEMORY_STORE,
                {"backend": self.backend_id, "doc_id": sparse_id, "source": source},
            )
        return sparse_id

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievalResult]:
        fetch_k = top_k * 3
        sparse_hits = self._sparse.retrieve(query, top_k=fetch_k)
        dense_hits = self._dense.retrieve(query, top_k=fetch_k)
        fused = reciprocal_rank_fusion([sparse_hits, dense_hits], k=self._k, weights=self._weights)[:top_k]
        if self._bus:
            self._bus.publish(
                EventType.MEMORY_RETRIEVE,
                {"backend": self.backend_id, "query": query, "num_results": len(fused)},
            )
        return fused

    def delete(self, doc_id: str) -> bool:
        s_ok = self._sparse.delete(doc_id)
        d_id = self._id_map.pop(doc_id, None)
        d_ok = self._dense.delete(d_id) if d_id else False
        return s_ok or d_ok

    def clear(self) -> None:
        self._sparse.clear()
        self._dense.clear()
        self._id_map.clear()

    def count(self) -> int:
        return self._sparse.count()


@dataclass(slots=True)
class Entity:
    entity_id: str
    entity_type: str
    name: str
    properties: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


@dataclass(slots=True)
class Relation:
    source_id: str
    target_id: str
    relation_type: str
    weight: float = 1.0
    properties: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


@MemoryRegistry.register("knowledge_graph")
class KnowledgeGraphMemory:
    """Entity-relation knowledge graph stored inside `knowledge.db` (F025)."""

    backend_id = "knowledge_graph"

    def __init__(self, db: KnowledgeDatabase) -> None:
        self._db = db

    def add_entity(self, entity: Entity) -> None:
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT OR REPLACE INTO entities (entity_id, entity_type, name, properties, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    entity.entity_id,
                    entity.entity_type,
                    entity.name,
                    json.dumps(entity.properties),
                    entity.created_at,
                ),
            )
            self._db._conn.commit()

    def get_entity(self, entity_id: str) -> Entity | None:
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT * FROM entities WHERE entity_id = ?", (entity_id,)
            ).fetchone()
        if not row:
            return None
        return Entity(
            entity_id=row["entity_id"],
            entity_type=row["entity_type"],
            name=row["name"],
            properties=json.loads(row["properties"] or "{}"),
            created_at=float(row["created_at"]),
        )

    def add_relation(self, relation: Relation) -> None:
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO relations (source_id, target_id, relation_type, weight, properties, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    relation.source_id,
                    relation.target_id,
                    relation.relation_type,
                    relation.weight,
                    json.dumps(relation.properties),
                    relation.created_at,
                ),
            )
            self._db._conn.commit()

    def neighbors(
        self,
        entity_id: str,
        *,
        relation_type: str | None = None,
        direction: str = "both",
        limit: int = 50,
    ) -> list[Entity]:
        target_ids: list[str] = []
        with self._db._lock:
            if direction in ("out", "both"):
                sql = "SELECT target_id FROM relations WHERE source_id = ?"
                params: list[Any] = [entity_id]
                if relation_type:
                    sql += " AND relation_type = ?"
                    params.append(relation_type)
                for row in self._db._conn.execute(sql + " LIMIT ?", [*params, limit]).fetchall():
                    target_ids.append(row["target_id"])
            if direction in ("in", "both"):
                sql = "SELECT source_id FROM relations WHERE target_id = ?"
                params = [entity_id]
                if relation_type:
                    sql += " AND relation_type = ?"
                    params.append(relation_type)
                for row in self._db._conn.execute(sql + " LIMIT ?", [*params, limit]).fetchall():
                    target_ids.append(row["source_id"])

        seen: set[str] = set()
        results: list[Entity] = []
        for eid in target_ids:
            if eid in seen or eid == entity_id:
                continue
            seen.add(eid)
            entity = self.get_entity(eid)
            if entity:
                results.append(entity)
        return results[:limit]

    def search(self, query: str, *, top_k: int = 10) -> list[Entity]:
        pattern = f"%{query}%"
        with self._db._lock:
            rows = self._db._conn.execute(
                """
                SELECT * FROM entities
                WHERE name LIKE ? OR entity_type LIKE ? OR properties LIKE ?
                LIMIT ?
                """,
                (pattern, pattern, pattern, top_k),
            ).fetchall()
        return [
            Entity(
                entity_id=r["entity_id"],
                entity_type=r["entity_type"],
                name=r["name"],
                properties=json.loads(r["properties"] or "{}"),
                created_at=float(r["created_at"]),
            )
            for r in rows
        ]


@FactStoreRegistry.register("local_facts")
class LocalFactStore:
    """Trusted personal fact persistence backed by `knowledge.db.user_facts` (F026)."""

    def __init__(self, db: KnowledgeDatabase) -> None:
        self._db = db

    def add_fact(
        self,
        fact: str,
        *,
        category: str = "general",
        trust: str = "auto",
        source: str = "conversation",
    ) -> str:
        if trust not in {"auto", "trusted", "untrusted"}:
            raise ValueError(f"Invalid trust tier: {trust!r}")
        fact_id = str(uuid.uuid4())
        now = time.time()
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO user_facts (id, fact, category, trust, source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (fact_id, fact.strip(), category, trust, source, now, now),
            )
            self._db._conn.commit()
        return fact_id

    def list_facts(self, *, trust: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._db._lock:
            if trust:
                rows = self._db._conn.execute(
                    "SELECT * FROM user_facts WHERE trust = ? ORDER BY updated_at DESC LIMIT ?",
                    (trust, limit),
                ).fetchall()
            else:
                rows = self._db._conn.execute(
                    "SELECT * FROM user_facts ORDER BY updated_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def search_facts(self, query: str, *, limit: int = 10) -> list[dict[str, Any]]:
        tokens = [t.lower() for t in re.findall(r"\w+", query)]
        all_facts = self.list_facts(limit=200)
        if not tokens:
            return all_facts[:limit]
        matched = [
            f
            for f in all_facts
            if any(tok in f["fact"].lower() or tok in f["category"].lower() for tok in tokens)
        ]
        return matched[:limit]

    def delete_fact(self, fact_id: str) -> bool:
        with self._db._lock:
            cur = self._db._conn.execute("DELETE FROM user_facts WHERE id = ?", (fact_id,))
            self._db._conn.commit()
            return cur.rowcount > 0


def inject_memory_context(
    query: str,
    messages: list[Message],
    *,
    backend: MemoryBackend | None = None,
    fact_store: LocalFactStore | None = None,
    top_k: int = 5,
    min_score: float = 0.01,
    max_context_chars: int = 4000,
) -> list[Message]:
    """Prepend relevant memories and user facts before model execution (F026, F029)."""
    snippets: list[str] = []
    if fact_store is not None:
        facts = fact_store.search_facts(query, limit=top_k)
        for item in facts:
            snippets.append(f"[Fact:{item['trust']}] {item['fact']}")
    if backend is not None:
        hits = backend.retrieve(query, top_k=top_k)
        for hit in hits:
            if hit.score >= min_score:
                snippets.append(f"[Memory:{hit.source}] {hit.content}")

    if not snippets:
        return list(messages)

    context_block = "## Relevant Memory Context\n" + "\n".join(snippets)
    if len(context_block) > max_context_chars:
        context_block = context_block[: max_context_chars - 3] + "..."

    out = list(messages)
    if out and out[0].role == Role.SYSTEM:
        out[0] = Message(
            role=Role.SYSTEM,
            content=f"{out[0].content}\n\n{context_block}",
        )
    else:
        out.insert(0, Message(role=Role.SYSTEM, content=context_block))
    return out
