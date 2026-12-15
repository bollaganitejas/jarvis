"""Hybrid RAG search across ingested knowledge chunks with FTS5 and vector recall (F029)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.memory.backends import (
    RetrievalResult,
    _fallback_embed,
    cosine_similarity,
    reciprocal_rank_fusion,
)


class HybridSearch:
    """Queries `knowledge_chunks` using FTS5 BM25 + dense vector similarity fused with RRF."""

    def __init__(
        self,
        db: KnowledgeDatabase,
        *,
        embed_fn: Callable[[str], list[float] | None] | None = None,
    ) -> None:
        self._db = db
        self._embed_fn = embed_fn

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        sources: list[str] | None = None,
        doc_types: list[str] | None = None,
        person: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        include_thread_context: bool = False,
        chronological: bool = False,
    ) -> list[dict[str, Any]]:
        where_clauses = ["k.deleted_at IS NULL"]
        params: list[Any] = []

        if sources:
            placeholders = ",".join("?" for _ in sources)
            where_clauses.append(f"k.source IN ({placeholders})")
            params.extend(sources)
        if doc_types:
            placeholders = ",".join("?" for _ in doc_types)
            where_clauses.append(f"k.doc_type IN ({placeholders})")
            params.extend(doc_types)
        if person:
            where_clauses.append("(k.author LIKE ? OR k.participants LIKE ?)")
            like = f"%{person}%"
            params.extend([like, like])
        if time_start:
            where_clauses.append("k.timestamp >= ?")
            params.append(time_start)
        if time_end:
            where_clauses.append("k.timestamp <= ?")
            params.append(time_end)

        where_sql = " AND ".join(where_clauses)

        # Chronological schedule path for calendar/events without relying purely on keyword overlap
        if chronological:
            rows = self._db.fetchall(
                f"SELECT k.* FROM knowledge_chunks k WHERE {where_sql} ORDER BY k.timestamp ASC LIMIT ?",
                tuple([*params, limit]),
            )
            return [self._row_to_hit(r, score=1.0) for r in rows]

        # 1. FTS5 BM25 leg (bounded directly in SQL without loading entire table into RAM)
        tokens = re.findall(r"\w+", query)
        bm25_results: list[RetrievalResult] = []
        leg_cap = max(limit * 4, 25)
        if tokens:
            fts_query = " OR ".join(f'"{t}"' for t in tokens)
            fts_rows = self._db.fetchall(
                f"""
                SELECT k.id, k.content, k.source FROM knowledge_fts f
                JOIN knowledge_chunks k ON k.rowid = f.rowid
                WHERE knowledge_fts MATCH ? AND {where_sql}
                ORDER BY rank LIMIT ?
                """,
                tuple([fts_query, *params, leg_cap]),
            )
            for idx, r in enumerate(fts_rows):
                bm25_results.append(
                    RetrievalResult(
                        doc_id=r["id"],
                        content=r["content"],
                        score=1.0 / (1.0 + idx),
                        source=r["source"],
                    )
                )

        # 2. Vector cosine similarity leg (streamed in small batches over bounded latest candidates)
        q_vec = (self._embed_fn(query) if self._embed_fn else None) or _fallback_embed(query)
        max_candidates = max(limit * 20, 250)
        dense_scored: list[tuple[float, str, str, str]] = []
        with self._db._lock:
            cur = self._db._conn.execute(
                f"""
                SELECT k.id, k.source, k.content, k.embedding_json
                FROM knowledge_chunks k
                WHERE {where_sql}
                ORDER BY k.created_at DESC
                LIMIT ?
                """,
                tuple([*params, max_candidates]),
            )
            while True:
                batch = cur.fetchmany(64)
                if not batch:
                    break
                for r in batch:
                    try:
                        c_vec = (
                            json.loads(r["embedding_json"])
                            if r["embedding_json"]
                            else _fallback_embed(r["content"])
                        )
                    except json.JSONDecodeError:
                        c_vec = _fallback_embed(r["content"])
                    sim = cosine_similarity(q_vec, c_vec)
                    if sim > 0.05:
                        dense_scored.append((sim, r["id"], r["source"], r["content"]))
                if len(dense_scored) > leg_cap * 3:
                    dense_scored.sort(key=lambda item: item[0], reverse=True)
                    dense_scored = dense_scored[:leg_cap]

        if not bm25_results and not dense_scored:
            return []

        dense_scored.sort(key=lambda item: item[0], reverse=True)
        dense_results = [
            RetrievalResult(doc_id=doc_id, content=content, score=sim, source=source)
            for sim, doc_id, source, content in dense_scored[:leg_cap]
        ]

        fused = reciprocal_rank_fusion([bm25_results, dense_results])[:limit]
        if not fused:
            return []
        top_ids = [res.doc_id for res in fused]
        id_placeholders = ",".join("?" for _ in top_ids)
        full_rows = self._db.fetchall(
            f"SELECT * FROM knowledge_chunks WHERE id IN ({id_placeholders})",
            tuple(top_ids),
        )
        by_id = {r["id"]: r for r in full_rows}

        hits: list[dict[str, Any]] = []
        for res in fused:
            row = by_id.get(res.doc_id)
            if row is None:
                continue
            hit = self._row_to_hit(row, score=res.score)
            if include_thread_context and row["thread_id"]:
                siblings = self._db.fetchall(
                    """
                    SELECT id, author, timestamp, content FROM knowledge_chunks
                    WHERE thread_id = ? AND deleted_at IS NULL AND id != ?
                    ORDER BY timestamp ASC LIMIT 5
                    """,
                    (row["thread_id"], row["id"]),
                )
                hit["thread_context"] = [dict(s) for s in siblings]
            hits.append(hit)
        return hits

    @staticmethod
    def _row_to_hit(row: Any, *, score: float) -> dict[str, Any]:
        return {
            "id": row["id"],
            "doc_id": row["doc_id"],
            "content": row["content"],
            "score": round(score, 6),
            "source": row["source"],
            "source_id": row["source_id"],
            "doc_type": row["doc_type"],
            "title": row["title"],
            "author": row["author"],
            "participants": json.loads(row["participants"] or "[]"),
            "timestamp": row["timestamp"],
            "thread_id": row["thread_id"],
            "url": row["url"],
            "metadata": json.loads(row["metadata"] or "{}"),
        }
