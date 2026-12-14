"""Connector sync coordinator preserving watermarks safely on partial runs (F027)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.memory.ingestion import IngestionPipeline

logger = logging.getLogger(__name__)


class SyncEngine:
    """Runs incremental connector sync batches with crash-safe cursor checkpointing."""

    def __init__(
        self,
        db: KnowledgeDatabase,
        pipeline: IngestionPipeline,
        *,
        bus: EventBus | None = None,
    ) -> None:
        self._db = db
        self._pipeline = pipeline
        self._bus = bus

    def get_status(self, connector_id: str | None = None) -> list[dict[str, Any]]:
        if connector_id:
            row = self._db.fetchone(
                "SELECT * FROM sync_state WHERE connector_id = ?",
                (connector_id,),
            )
            return [dict(row)] if row else []
        rows = self._db.fetchall("SELECT * FROM sync_state ORDER BY connector_id ASC")
        return [dict(r) for r in rows]

    def reset_cursor(self, connector_id: str) -> bool:
        cur = self._db.execute(
            "UPDATE sync_state SET cursor = NULL, error = NULL, status = 'idle' WHERE connector_id = ?",
            (connector_id,),
        )
        return cur.rowcount > 0

    def _upsert_state(
        self,
        connector_id: str,
        *,
        items_delta: int = 0,
        cursor: str | None = None,
        last_sync: str | None = None,
        error: str | None = None,
        status: str = "idle",
    ) -> None:
        self._db.execute(
            """
            INSERT INTO sync_state(connector_id, items_synced, cursor, last_sync, error, status)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(connector_id) DO UPDATE SET
                items_synced = sync_state.items_synced + excluded.items_synced,
                cursor       = COALESCE(excluded.cursor, sync_state.cursor),
                last_sync    = COALESCE(excluded.last_sync, sync_state.last_sync),
                error        = excluded.error,
                status       = excluded.status
            """,
            (connector_id, items_delta, cursor, last_sync, error, status),
        )

    def sync_connector(
        self,
        connector: Any,
        *,
        config: dict[str, Any] | None = None,
        full: bool = False,
    ) -> dict[str, Any]:
        cid = connector.connector_id
        current = self.get_status(cid)
        cursor = None if full or not current else current[0].get("cursor")
        self._upsert_state(cid, status="syncing", error=None)

        ingested = 0
        unchanged = 0
        errors = 0
        new_cursor: str | None = None
        started = time.perf_counter()

        try:
            batch_result = connector.fetch_documents(cursor=cursor, config=config or {})
            docs = batch_result.documents
            new_cursor = batch_result.next_cursor

            for doc in docs:
                try:
                    res = self._pipeline.ingest_document(doc)
                    if res["status"] == "ingested":
                        ingested += 1
                    elif res["status"] == "unchanged":
                        unchanged += 1
                except Exception as exc:  # noqa: BLE001
                    errors += 1
                    logger.warning("Connector %s doc %s ingestion failed: %s", cid, doc.source_id, exc)

            finished_iso = datetime.now(UTC).isoformat()
            self._upsert_state(
                cid,
                items_delta=ingested,
                cursor=new_cursor,
                last_sync=finished_iso,
                error=None if errors == 0 else f"{errors} document(s) failed",
                status="error" if errors > 0 and ingested == 0 else "synced",
            )
            summary = {
                "connector_id": cid,
                "status": "synced",
                "ingested": ingested,
                "unchanged": unchanged,
                "errors": errors,
                "cursor": new_cursor,
                "duration_seconds": round(time.perf_counter() - started, 3),
            }
            if self._bus is not None:
                self._bus.publish(EventType.CONNECTOR_SYNC, summary)
            return summary

        except Exception as exc:  # noqa: BLE001
            # Preserve existing last_sync / cursor via COALESCE
            self._upsert_state(
                cid,
                items_delta=ingested,
                cursor=new_cursor,
                last_sync=None,
                error=str(exc),
                status="error",
            )
            return {
                "connector_id": cid,
                "status": "error",
                "ingested": ingested,
                "error": str(exc),
            }
