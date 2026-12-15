"""Semantic chunking, multi-format document extraction, and deduplicated ingestion (F027, F028)."""

from __future__ import annotations

import hashlib
import html
import json
import mimetypes
import re
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from jarvis.core.events import EventBus, EventType
from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.memory.backends import _fallback_embed


@dataclass(slots=True)
class RawDocument:
    """Normalized document emitted by connectors, uploads, or memory adapters."""

    source: str
    source_id: str
    content: str
    doc_type: str = "document"
    title: str = ""
    author: str = ""
    participants: list[str] = field(default_factory=list)
    timestamp: str = ""
    thread_id: str = ""
    channel: str = ""
    url: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SemanticChunker:
    """Splits text along headings and paragraphs while preserving local context."""

    def __init__(self, *, max_tokens: int = 512, overlap_chars: int = 80) -> None:
        self.max_chars = max(200, max_tokens * 4)
        self.overlap_chars = max(0, min(overlap_chars, self.max_chars // 4))

    def chunk(self, text: str, *, title: str = "") -> list[str]:
        cleaned = text.strip()
        if not cleaned:
            return []
        if len(cleaned) <= self.max_chars:
            return [cleaned]

        paragraphs = re.split(r"\n{2,}", cleaned)
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0
        active_heading = title.strip()

        def flush() -> None:
            nonlocal current, current_len
            if not current:
                return
            joined = "\n\n".join(current).strip()
            if joined:
                chunks.append(joined)
            current = []
            current_len = 0

        for para in paragraphs:
            p = para.strip()
            if not p:
                continue
            if p.startswith("#"):
                active_heading = p.lstrip("# ").splitlines()[0].strip()

            if len(p) > self.max_chars:
                flush()
                # Sentence/window fallback for oversized paragraphs
                start = 0
                step = max(100, self.max_chars - self.overlap_chars)
                while start < len(p):
                    slice_text = p[start : start + self.max_chars].strip()
                    if active_heading and active_heading not in slice_text[:80]:
                        slice_text = f"[{active_heading}]\n{slice_text}"
                    if slice_text:
                        chunks.append(slice_text)
                    start += step
                continue

            if current_len + len(p) + 2 > self.max_chars:
                flush()
                if active_heading:
                    current.append(f"[{active_heading}]")
                    current_len += len(active_heading) + 4
            current.append(p)
            current_len += len(p) + 2

        flush()
        return chunks


_CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".rs",
        ".go",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".cs",
        ".sql",
        ".toml",
        ".yaml",
        ".yml",
        ".sh",
        ".ps1",
    }
)


def extract_text_from_file(
    path: Path,
    *,
    max_pages: int = 150,
    max_chars: int = 250_000,
) -> tuple[str, str]:
    """Extract readable text and `doc_type` with safe page & character bounds for 8 GB hosts."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        pages: list[str] = []
        total_len = 0
        for page in reader.pages[:max_pages]:
            txt = page.extract_text() or ""
            if txt.strip():
                pages.append(txt)
                total_len += len(txt)
                if total_len >= max_chars:
                    break
        return ("\n\n".join(pages))[:max_chars], "pdf"

    if suffix == ".docx":
        try:
            with zipfile.ZipFile(path) as zf:
                if "word/document.xml" not in zf.namelist():
                    return "", "docx"
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paragraphs: list[str] = []
            for p_elem in root.iter():
                if p_elem.tag.endswith("}p") or p_elem.tag == "p":
                    texts = [
                        t_elem.text
                        for t_elem in p_elem.iter()
                        if (t_elem.tag.endswith("}t") or t_elem.tag == "t") and t_elem.text
                    ]
                    if texts:
                        paragraphs.append("".join(texts))
            return "\n\n".join(paragraphs).strip(), "docx"
        except (zipfile.BadZipFile, ET.ParseError, OSError):
            return "", "docx"

    raw = path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    if suffix in {".html", ".htm"}:
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        return html.unescape(re.sub(r"\s+", " ", stripped)).strip(), "webpage"
    if suffix in {".md", ".markdown"}:
        return raw, "markdown"
    if suffix == ".json":
        try:
            parsed = json.loads(raw)
            return json.dumps(parsed, indent=2, ensure_ascii=False), "json"
        except json.JSONDecodeError:
            return raw, "document"
    if suffix in {".csv", ".tsv"}:
        return raw, "table"
    if suffix in _CODE_EXTENSIONS:
        return raw, "code"
    return raw, "document"


class AttachmentStore:
    """SHA-256 deduplicated attachment archive stored in `$JARVIS_HOME/attachments`."""

    def __init__(self, db: KnowledgeDatabase, attachments_dir: Path) -> None:
        self._db = db
        self._dir = Path(attachments_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def save(
        self,
        filename: str,
        data: bytes,
        *,
        mime_type: str = "",
        source_doc_id: str = "",
    ) -> dict[str, Any]:
        digest = bytes_sha256(data)
        existing = self._db.fetchone("SELECT * FROM attachments WHERE sha256 = ?", (digest,))
        if existing is not None:
            return dict(existing)

        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name) or "attachment.bin"
        bucket = self._dir / digest[:2]
        bucket.mkdir(parents=True, exist_ok=True)
        dest = bucket / f"{digest}_{safe_name}"
        dest.write_bytes(data)

        resolved_mime = mime_type or (mimetypes.guess_type(filename)[0] or "application/octet-stream")
        now = time.time()
        self._db.execute(
            """
            INSERT INTO attachments(
                sha256, filename, mime_type, size_bytes, storage_path, source_doc_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (digest, safe_name, resolved_mime, len(data), str(dest), source_doc_id, now),
        )
        return {
            "sha256": digest,
            "filename": safe_name,
            "mime_type": resolved_mime,
            "size_bytes": len(data),
            "storage_path": str(dest),
            "source_doc_id": source_doc_id,
            "created_at": now,
        }

    def list_attachments(self, *, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM attachments ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]


class IngestionPipeline:
    """Chunks, hashes, embeds, and upserts documents and files into `knowledge.db`."""

    def __init__(
        self,
        db: KnowledgeDatabase,
        attachments_dir: Path,
        *,
        chunker: SemanticChunker | None = None,
        embed_fn: Callable[[str], list[float] | None] | None = None,
        embedding_version: str = "bow-64-v1",
        bus: EventBus | None = None,
    ) -> None:
        self._db = db
        self.attachments = AttachmentStore(db, attachments_dir)
        self._chunker = chunker or SemanticChunker()
        self._embed_fn = embed_fn
        self._embedding_version = embedding_version
        self._bus = bus

    def _compute_embedding(self, text: str) -> str:
        vec = self._embed_fn(text) if self._embed_fn is not None else None
        if not vec:
            vec = _fallback_embed(text)
        return json.dumps(vec)

    def ingest_document(self, doc: RawDocument) -> dict[str, Any]:
        doc_hash = content_sha256(f"{doc.title}\n{doc.content}")
        existing_rows = self._db.fetchall(
            """
            SELECT id, content_hash, deleted_at FROM knowledge_chunks
            WHERE source = ? AND source_id = ?
            ORDER BY chunk_index ASC
            """,
            (doc.source, doc.source_id),
        )
        if (
            existing_rows
            and existing_rows[0]["deleted_at"] is None
            and existing_rows[0]["content_hash"] == doc_hash
        ):
            stable_doc_id = f"{doc.source}:{doc.source_id}" if doc.source_id else ""
            return {"status": "unchanged", "chunks_written": 0, "doc_id": stable_doc_id}

        chunks = self._chunker.chunk(doc.content, title=doc.title)
        if not chunks:
            return {"status": "empty", "chunks_written": 0, "doc_id": doc.source_id}

        now = time.time()
        stable_doc_id = f"{doc.source}:{doc.source_id}" if doc.source_id else str(uuid.uuid4())
        participants_json = json.dumps(doc.participants)
        metadata_json = json.dumps(doc.metadata)

        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM knowledge_chunks WHERE source = ? AND source_id = ?",
                (doc.source, doc.source_id),
            )
            for idx, chunk_text in enumerate(chunks):
                chunk_id = f"{stable_doc_id}#{idx}"
                emb_json = self._compute_embedding(chunk_text)
                conn.execute(
                    """
                    INSERT INTO knowledge_chunks(
                        id, doc_id, content, source, source_id, doc_type, title, author,
                        participants, timestamp, thread_id, channel, url, metadata,
                        chunk_index, embedding_json, embedding_model_version,
                        content_hash, deleted_at, last_synced, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                    """,
                    (
                        chunk_id,
                        stable_doc_id,
                        chunk_text,
                        doc.source,
                        doc.source_id,
                        doc.doc_type,
                        doc.title,
                        doc.author,
                        participants_json,
                        doc.timestamp,
                        doc.thread_id,
                        doc.channel,
                        doc.url,
                        metadata_json,
                        idx,
                        emb_json,
                        self._embedding_version,
                        doc_hash,
                        now,
                        now,
                    ),
                )

        saved_attachments = [
            self.attachments.save(fn, data, mime_type=mime, source_doc_id=stable_doc_id)
            for fn, mime, data in doc.attachments
        ]

        if self._bus is not None:
            self._bus.publish(
                EventType.MEMORY_STORE,
                {"source": doc.source, "doc_id": stable_doc_id, "chunks": len(chunks)},
            )
        return {
            "status": "ingested",
            "doc_id": stable_doc_id,
            "chunks_written": len(chunks),
            "attachments": len(saved_attachments),
        }

    def ingest_file(
        self,
        path: str | Path,
        *,
        source: str = "upload",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        file_path = Path(path)
        text, doc_type = extract_text_from_file(file_path)
        raw_bytes = file_path.read_bytes()
        doc = RawDocument(
            source=source,
            source_id=str(file_path.resolve()),
            content=text,
            doc_type=doc_type,
            title=file_path.name,
            metadata={"path": str(file_path), **(metadata or {})},
            attachments=[(file_path.name, "", raw_bytes)],
        )
        return self.ingest_document(doc)

    def ingest_bytes(
        self,
        filename: str,
        data: bytes,
        *,
        mime_type: str = "",
        source: str = "upload",
        source_id: str | None = None,
    ) -> dict[str, Any]:
        digest = bytes_sha256(data)
        att = self.attachments.save(
            filename,
            data,
            mime_type=mime_type,
            source_doc_id=f"{source}:{source_id or digest}",
        )
        text, doc_type = extract_text_from_file(Path(att["storage_path"]))
        doc = RawDocument(
            source=source,
            source_id=source_id or f"{filename}:{digest[:12]}",
            content=text,
            doc_type=doc_type,
            title=filename,
            metadata={"attachment_sha256": digest, "filename": filename},
        )
        return self.ingest_document(doc)

    def mark_deleted(self, source: str, source_id: str) -> int:
        cur = self._db.execute(
            "UPDATE knowledge_chunks SET deleted_at = ? WHERE source = ? AND source_id = ?",
            (time.time(), source, source_id),
        )
        return cur.rowcount
