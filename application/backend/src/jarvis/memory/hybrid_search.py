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
        where_clauses = ["deleted_at IS NULL"]
        params: list[Any] = []

        if sources:
            placeholders = ",".join("?" for _ in sources)
            where_clauses.append(f"source IN ({placeholders})")
            params.extend(sources)
        if doc_types:
            placeholders = ",".join("?" for _ in doc_types)
            where_clauses.append(f"doc_type IN ({placeholders})")
            params.extend(doc_types)
        if person:
            where_clauses.append("(author LIKE ? OR participants LIKE ?)")
            like = f"%{person}%"
            params.extend([like, like])
        if time_start:
            where_clauses.append("timestamp >= ?")
            params.append(time_start)
        if time_end:
            where_clauses.append("timestamp <= ?")
            params.append(time_end)

        where_sql = " AND ".join(where_clauses)

        # Chronological schedule path for calendar/events without relying purely on keyword overlap
        if chronological:
            rows = self._db.fetchall(
                f"SELECT * FROM knowledge_chunks WHERE {where_sql} ORDER BY timestamp ASC LIMIT ?",
                tuple([*params, limit]),
            )
            return [self._row_to_hit(r, score=1.0) for r in rows]

        candidate_rows = self._db.fetchall(
            f"SELECT * FROM knowledge_chunks WHERE {where_sql}",
            tuple(params),
        )
        if not candidate_rows:
            return []

        by_id = {r["id"]: r for r in candidate_rows}

        # 1. FTS5 BM25 leg (filtered against allowed candidate IDs)
        tokens = re.findall(r"\w+", query)
        bm25_results: list[RetrievalResult] = []
        if tokens:
            fts_query = " OR ".join(f'"{t}"' for t in tokens)
            fts_rows = self._db.fetchall(
                """
                SELECT k.* FROM knowledge_fts f
                JOIN knowledge_chunks k ON k.rowid = f.rowid
                WHERE knowledge_fts MATCH ? AND k.deleted_at IS NULL
                ORDER BY rank LIMIT ?
                """,
                (fts_query, max(limit * 4, 25)),
            )
            for idx, r in enumerate(fts_rows):
                if r["id"] in by_id:
                    bm25_results.append(
                        RetrievalResult(
                            doc_id=r["id"],
                            content=r["content"],
                            score=1.0 / (1.0 + idx),
                            source=r["source"],
                        )
                    )

        # 2. Vector cosine similarity leg
        q_vec = (self._embed_fn(query) if self._embed_fn else None) or _fallback_embed(query)
        dense_scored: list[tuple[float, Any]] = []
        for r in candidate_rows:
            try:
                c_vec = (
                    json.loads(r["embedding_json"]) if r["embedding_json"] else _fallback_embed(r["content"])
                )
            except json.JSONDecodeError:
                c_vec = _fallback_embed(r["content"])
            sim = cosine_similarity(q_vec, c_vec)
            dense_scored.append((sim, r))
        dense_scored.sort(key=lambda item: item[0], reverse=True)
        dense_results = [
            RetrievalResult(doc_id=r["id"], content=r["content"], score=sim, source=r["source"])
            for sim, r in dense_scored[: max(limit * 4, 25)]
            if sim > 0.05
        ]

        fused = reciprocal_rank_fusion([bm25_results, dense_results])[:limit]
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
