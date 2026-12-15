"""Unified Personal Memory, Approved Local Knowledge Library, Hyperlink & Relationship Engine (Prompt 5)."""

from __future__ import annotations

import gc
import html
import ipaddress
import json
import os
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

from jarvis.core.events import EventBus
from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.engines.routing import OfflineModeError
from jarvis.memory.backends import (
    Entity,
    KnowledgeGraphMemory,
    LocalFactStore,
    Relation,
    SQLiteFTSMemory,
)
from jarvis.memory.hybrid_search import HybridSearch
from jarvis.memory.ingestion import (
    IngestionPipeline,
    RawDocument,
    content_sha256,
    extract_text_from_file,
)
from jarvis.security import (
    ApprovalStore,
    AuditLogger,
    SecretScanner,
    SecurityEvent,
    SecurityEventType,
    SSRFError,
    check_ssrf,
    safe_http_request,
)

MEMORY_CATEGORIES = frozenset(
    {
        "conversation_context",
        "preference",
        "project",
        "note",
        "fact",
        "task_history",
        "instruction",
        "project_knowledge",
        "bookmark",
        "research",
    }
)

_SKIP_DIR_NAMES = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"})
_SUPPORTED_LIBRARY_EXTS = frozenset(
    {
        ".pdf",
        ".docx",
        ".txt",
        ".md",
        ".markdown",
        ".html",
        ".htm",
        ".json",
        ".csv",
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
        ".cs",
        ".sql",
        ".toml",
        ".yaml",
        ".yml",
        ".sh",
        ".ps1",
    }
)
_BLOCKED_URL_HOSTS = frozenset(
    {"localhost", "localhost.localdomain", "metadata.google.internal", "169.254.169.254"}
)


def validate_url_static(url: str) -> str:
    """Validate URL scheme/host/IP statically (works offline AND blocks unsafe internal targets)."""
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise SSRFError(f"Unsupported or unsafe URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise SSRFError("URL must contain a valid hostname.")
    if host in _BLOCKED_URL_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        raise SSRFError(f"Blocked internal/local network hostname: {host}")

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        if host.isdigit():
            ip_obj = ipaddress.ip_address(int(host))
        elif host.startswith("0x"):
            ip_obj = ipaddress.ip_address(int(host, 16))
        else:
            ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
            ip_obj = ip_obj.ipv4_mapped
        if (
            ip_obj.is_loopback
            or ip_obj.is_private
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise SSRFError(f"Blocked internal or non-routable IP address: {ip_obj}")
    return clean


_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})


def normalize_url_for_dedup(url: str) -> str:
    """Compute canonical deduplication key while NEVER mutating the stored original URL."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    kept_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_PARAMS)
    ]
    kept_qs.sort()
    return urlunparse((scheme, netloc, path, "", urlencode(kept_qs), ""))


def _extract_meta(raw_html: str, *names: str) -> str:
    for name in names:
        pat1 = re.compile(
            rf'<meta[^>]+(?:name|property)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']*)["\']',
            re.IGNORECASE,
        )
        m1 = pat1.search(raw_html)
        if m1 and m1.group(1).strip():
            return html.unescape(m1.group(1).strip())
        pat2 = re.compile(
            rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:name|property)=["\']{re.escape(name)}["\']',
            re.IGNORECASE,
        )
        m2 = pat2.search(raw_html)
        if m2 and m2.group(1).strip():
            return html.unescape(m2.group(1).strip())
    return ""


def extract_webpage_data(raw_html: str) -> dict[str, Any]:
    """Extract title, description, canonical URL, headings, publication date & clean body text."""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(re.sub(r"\s+", " ", title_match.group(1)).strip()) if title_match else ""
    if not title:
        title = _extract_meta(raw_html, "og:title", "twitter:title")

    description = _extract_meta(raw_html, "description", "og:description", "twitter:description")
    published_at = _extract_meta(raw_html, "article:published_time", "publish-date", "date", "dc.date")
    if not published_at:
        tm = re.search(r'<time[^>]+datetime=["\']([^"\']+)["\']', raw_html, re.IGNORECASE)
        if tm:
            published_at = tm.group(1).strip()

    canonical_match = re.search(
        r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)["\']',
        raw_html,
        re.IGNORECASE,
    )
    if not canonical_match:
        canonical_match = re.search(
            r'<link[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\']canonical["\']',
            raw_html,
            re.IGNORECASE,
        )
    canonical_url = html.unescape(canonical_match.group(1).strip()) if canonical_match else ""

    robots_meta = _extract_meta(raw_html, "robots").lower()
    headings = [
        html.unescape(re.sub(r"<[^>]+>", "", h).strip())
        for h in re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", raw_html, re.IGNORECASE | re.DOTALL)
    ]
    headings = [re.sub(r"\s+", " ", h).strip() for h in headings if h.strip()][:25]

    cleaned = re.sub(
        r"<(script|style|noscript|nav|footer|svg)[^>]*>.*?</\1>",
        " ",
        raw_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    main_text = html.unescape(re.sub(r"\s+", " ", cleaned)).strip()

    low_body = main_text.lower()
    restricted = (
        "noarchive" in robots_meta
        or ("captcha" in low_body and len(main_text) < 600)
        or ("verify you are human" in low_body and len(main_text) < 600)
        or ("sign in to continue" in low_body and len(main_text) < 400)
    )
    return {
        "title": title,
        "description": description,
        "canonical_url": canonical_url,
        "published_at": published_at,
        "headings": headings,
        "main_text": main_text[:60000],
        "restricted": restricted,
    }


def _assert_no_secrets(text: str, *, field_name: str = "content") -> None:
    if not text.strip():
        return
    scan = SecretScanner().scan(text)
    if scan.findings:
        raise ValueError(
            f"Refused saving secrets or credentials in {field_name} "
            f"({scan.findings[0].pattern_name}). Store secrets in the encrypted credential vault instead."
        )


def _is_broad_system_root(path: Path) -> bool:
    resolved = path.resolve()
    parts = [p.lower() for p in resolved.parts if p not in {"\\", "/"}]
    if len(parts) <= 1:
        return True
    if (
        os.name == "nt"
        and len(parts) == 2
        and parts[1] in {"windows", "program files", "program files (x86)", "users"}
    ):
        return True
    return str(resolved) == str(Path.home().resolve())


class KnowledgeIntelligenceService:
    """Unified Personal Memory, Local Knowledge Library, Hyperlink & Graph Engine."""

    def __init__(
        self,
        *,
        db: KnowledgeDatabase,
        memory_store: SQLiteFTSMemory,
        fact_store: LocalFactStore,
        graph_store: KnowledgeGraphMemory,
        ingestion: IngestionPipeline,
        hybrid_search: HybridSearch,
        approval_store: ApprovalStore | None = None,
        audit_logger: AuditLogger | None = None,
        connectivity: Any = None,
        pipeline: Any = None,
        bus: EventBus | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._db = db
        self._memory = memory_store
        self._facts = fact_store
        self._graph = graph_store
        self._ingestion = ingestion
        self._search = hybrid_search
        self._approvals = approval_store
        self._audit = audit_logger
        self._connectivity = connectivity
        self._pipeline = pipeline
        self._bus = bus
        self._http_transport = http_transport
        self._index_lock = threading.BoundedSemaphore(1)
        self._scanner = SecretScanner()

    def _audit_action(self, action: str, summary: str) -> None:
        if self._audit is not None:
            self._audit.log(
                SecurityEvent(
                    event_type=SecurityEventType.TOOL_EXECUTION,
                    content_preview=f"knowledge.{action}: {summary}"[:240],
                    action_taken=action,
                )
            )

    def _is_online(self) -> bool:
        if self._connectivity is None:
            return True
        if self._connectivity.offline_only:
            return False
        return bool(self._connectivity.check_internet())

    def _link_graph(
        self,
        *,
        node_id: str,
        node_type: str,
        label: str,
        project: str = "",
        domain: str = "",
        collection: str = "",
        tags: list[str] | tuple[str, ...] = (),
        related_ids: list[str] | tuple[str, ...] = (),
        properties: dict[str, Any] | None = None,
    ) -> None:
        self._graph.add_entity(
            Entity(
                entity_id=node_id,
                entity_type=node_type,
                name=label[:160],
                properties=properties or {},
            )
        )
        if project.strip():
            pid = f"project:{project.strip().lower()}"
            self._graph.add_entity(Entity(entity_id=pid, entity_type="project", name=project.strip()))
            self._graph.add_relation(
                Relation(source_id=node_id, target_id=pid, relation_type="belongs_to_project")
            )
        if domain.strip():
            did = f"domain:{domain.strip().lower()}"
            self._graph.add_entity(Entity(entity_id=did, entity_type="domain", name=domain.strip().lower()))
            self._graph.add_relation(Relation(source_id=node_id, target_id=did, relation_type="hosted_on"))
        if collection.strip():
            cid = f"collection:{collection.strip().lower()}"
            self._graph.add_entity(Entity(entity_id=cid, entity_type="collection", name=collection.strip()))
            self._graph.add_relation(
                Relation(source_id=node_id, target_id=cid, relation_type="in_collection")
            )
        for tag in tags:
            t_clean = str(tag).strip().lower()
            if not t_clean:
                continue
            tid = f"tag:{t_clean}"
            self._graph.add_entity(Entity(entity_id=tid, entity_type="tag", name=t_clean))
            self._graph.add_relation(Relation(source_id=node_id, target_id=tid, relation_type="tagged_with"))
        for rel_id in related_ids:
            clean_rel = str(rel_id).strip()
            if clean_rel and clean_rel != node_id:
                self._graph.add_relation(
                    Relation(source_id=node_id, target_id=clean_rel, relation_type="related_to")
                )

    def _delete_graph_node(self, node_id: str) -> None:
        with self._db._lock:
            self._db._conn.execute(
                "DELETE FROM relations WHERE source_id = ? OR target_id = ?", (node_id, node_id)
            )
            self._db._conn.execute("DELETE FROM entities WHERE entity_id = ?", (node_id,))
            self._db._conn.commit()

    def _delete_chunks_by_doc(self, doc_id: str) -> int:
        if not doc_id:
            return 0
        with self._db._lock:
            cur = self._db._conn.execute("DELETE FROM knowledge_chunks WHERE doc_id = ?", (doc_id,))
            # Clean orphaned attachments tied exclusively to this document
            orphans = self._db._conn.execute(
                "SELECT sha256, storage_path FROM attachments WHERE source_doc_id = ?",
                (doc_id,),
            ).fetchall()
            for row in orphans:
                still_used = self._db._conn.execute(
                    "SELECT 1 FROM knowledge_chunks WHERE doc_id != ? AND metadata LIKE ?",
                    (doc_id, f"%{row['sha256']}%"),
                ).fetchone()
                if still_used is None:
                    self._db._conn.execute("DELETE FROM attachments WHERE sha256 = ?", (row["sha256"],))
                    try:
                        Path(row["storage_path"]).unlink(missing_ok=True)
                    except OSError:
                        pass
            self._db._conn.commit()
            return int(cur.rowcount or 0)

    # 1. Personal Memory CRUD & Approval Protection ------------------------
    def create_memory(
        self,
        *,
        content: str,
        category: str = "note",
        title: str = "",
        project: str = "",
        tags: list[str] | tuple[str, ...] = (),
        require_approval: bool = False,
        source: str = "user",
    ) -> dict[str, Any]:
        cat = category.strip().lower() or "note"
        if cat not in MEMORY_CATEGORIES:
            raise ValueError(f"Invalid memory category: {cat!r}")
        text = content.strip()
        if not text:
            raise ValueError("Memory content cannot be empty.")
        _assert_no_secrets(f"{title}\n{text}", field_name="memory")

        mem_id = f"mem_{uuid.uuid4().hex[:12]}"
        now = time.time()
        clean_tags = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
        approved_flag = 0 if require_approval else 1

        chunk_doc_id = ""
        if approved_flag:
            ing = self._ingestion.ingest_document(
                RawDocument(
                    source=f"memory:{cat}",
                    source_id=mem_id,
                    content=text,
                    doc_type=cat,
                    title=title or f"{cat.title()} Memory",
                    timestamp=datetime.now(UTC).isoformat(),
                    metadata={"category": cat, "project": project, "tags": clean_tags},
                )
            )
            chunk_doc_id = str(ing.get("doc_id") or "")
            self._link_graph(
                node_id=f"memory:{mem_id}",
                node_type=cat,
                label=title or text[:80],
                project=project,
                tags=clean_tags,
            )

        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO memories(
                    id, category, title, content, project, tags_json,
                    approved, source, chunk_doc_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mem_id,
                    cat,
                    title.strip(),
                    text,
                    project.strip(),
                    json.dumps(clean_tags),
                    approved_flag,
                    source,
                    chunk_doc_id,
                    now,
                    now,
                ),
            )
            self._db._conn.commit()

        approval_id = ""
        if require_approval and self._approvals is not None:
            req = self._approvals.request_approval(
                action_type="memory:save_personal",
                description=f"Approve saving personal {cat}: {(title or text)[:100]}",
                payload={"memory_id": mem_id, "category": cat},
                permission_key=f"memory:approve:{mem_id}",
            )
            approval_id = str(req["id"])

        self._audit_action("memory_create", f"{mem_id} ({cat}) approved={bool(approved_flag)}")
        return {
            "id": mem_id,
            "category": cat,
            "title": title.strip(),
            "content": text,
            "project": project.strip(),
            "tags": clean_tags,
            "approved": bool(approved_flag),
            "approval_required": bool(require_approval),
            "approval_id": approval_id,
            "chunk_doc_id": chunk_doc_id,
            "created_at": now,
            "updated_at": now,
        }

    def approve_memory(self, memory_id: str, *, approval_id: str = "") -> dict[str, Any]:
        row = self._db.fetchone("SELECT * FROM memories WHERE id = ?", (memory_id,))
        if row is None:
            raise KeyError(f"Memory '{memory_id}' not found.")
        if approval_id and self._approvals is not None:
            self._approvals.resolve(approval_id, approve=True, notes="Approved personal memory")
        tags = json.loads(row["tags_json"] or "[]")
        ing = self._ingestion.ingest_document(
            RawDocument(
                source=f"memory:{row['category']}",
                source_id=memory_id,
                content=row["content"],
                doc_type=row["category"],
                title=row["title"] or f"{row['category']} Memory",
                timestamp=datetime.now(UTC).isoformat(),
                metadata={"category": row["category"], "project": row["project"], "tags": tags},
            )
        )
        doc_id = str(ing.get("doc_id") or "")
        now = time.time()
        with self._db._lock:
            self._db._conn.execute(
                "UPDATE memories SET approved = 1, chunk_doc_id = ?, updated_at = ? WHERE id = ?",
                (doc_id, now, memory_id),
            )
            self._db._conn.commit()
        self._link_graph(
            node_id=f"memory:{memory_id}",
            node_type=row["category"],
            label=row["title"] or row["content"][:80],
            project=row["project"],
            tags=tags,
        )
        self._audit_action("memory_approve", memory_id)
        return self.get_memory(memory_id)

    def get_memory(self, memory_id: str) -> dict[str, Any]:
        row = self._db.fetchone("SELECT * FROM memories WHERE id = ?", (memory_id,))
        if row is None:
            raise KeyError(f"Memory '{memory_id}' not found.")
        d = dict(row)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["approved"] = bool(d["approved"])
        return d

    def list_memories(
        self,
        *,
        category: str | None = None,
        project: str | None = None,
        include_pending: bool = True,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(category.strip().lower())
        if project:
            clauses.append("LOWER(project) = ?")
            params.append(project.strip().lower())
        if not include_pending:
            clauses.append("approved = 1")
        rows = self._db.fetchall(
            f"SELECT * FROM memories WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT ?",
            tuple([*params, limit]),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            d["approved"] = bool(d["approved"])
            out.append(d)
        return out

    def update_memory(
        self,
        memory_id: str,
        *,
        content: str | None = None,
        title: str | None = None,
        category: str | None = None,
        project: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        existing = self.get_memory(memory_id)
        new_content = content.strip() if content is not None else existing["content"]
        new_title = title.strip() if title is not None else existing["title"]
        new_cat = category.strip().lower() if category is not None else existing["category"]
        if new_cat not in MEMORY_CATEGORIES:
            raise ValueError(f"Invalid memory category: {new_cat!r}")
        new_project = project.strip() if project is not None else existing["project"]
        new_tags = (
            sorted({str(t).strip().lower() for t in tags if str(t).strip()})
            if tags is not None
            else existing["tags"]
        )
        _assert_no_secrets(f"{new_title}\n{new_content}", field_name="memory")

        now = time.time()
        chunk_doc_id = existing["chunk_doc_id"]
        if existing["approved"]:
            if chunk_doc_id:
                self._delete_chunks_by_doc(chunk_doc_id)
            ing = self._ingestion.ingest_document(
                RawDocument(
                    source=f"memory:{new_cat}",
                    source_id=memory_id,
                    content=new_content,
                    doc_type=new_cat,
                    title=new_title or f"{new_cat.title()} Memory",
                    timestamp=datetime.now(UTC).isoformat(),
                    metadata={"category": new_cat, "project": new_project, "tags": new_tags},
                )
            )
            chunk_doc_id = str(ing.get("doc_id") or "")
            self._delete_graph_node(f"memory:{memory_id}")
            self._link_graph(
                node_id=f"memory:{memory_id}",
                node_type=new_cat,
                label=new_title or new_content[:80],
                project=new_project,
                tags=new_tags,
            )

        with self._db._lock:
            self._db._conn.execute(
                """
                UPDATE memories
                SET category = ?, title = ?, content = ?, project = ?,
                    tags_json = ?, chunk_doc_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_cat,
                    new_title,
                    new_content,
                    new_project,
                    json.dumps(new_tags),
                    chunk_doc_id,
                    now,
                    memory_id,
                ),
            )
            self._db._conn.commit()
        self._audit_action("memory_update", memory_id)
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: str) -> bool:
        row = self._db.fetchone("SELECT chunk_doc_id FROM memories WHERE id = ?", (memory_id,))
        if row is None:
            return False
        if row["chunk_doc_id"]:
            self._delete_chunks_by_doc(row["chunk_doc_id"])
        self._delete_graph_node(f"memory:{memory_id}")
        with self._db._lock:
            cur = self._db._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._db._conn.commit()
            deleted = (cur.rowcount or 0) > 0
        if deleted:
            self._audit_action("memory_delete", memory_id)
        return deleted

    # 2. Local Knowledge Library & Approved Directory Indexing -------------
    def list_directories(self) -> list[dict[str, Any]]:
        rows = self._db.fetchall("SELECT * FROM indexed_directories ORDER BY last_indexed_at DESC, path ASC")
        out = []
        for r in rows:
            d = dict(r)
            d["approved"] = bool(d["approved"])
            out.append(d)
        return out

    def approve_and_index_directory(
        self,
        dir_path: str | Path,
        *,
        project: str = "",
        approved: bool = False,
        max_files: int = 250,
    ) -> dict[str, Any]:
        root = Path(dir_path).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Directory not found: {root}")
        if _is_broad_system_root(root):
            raise PermissionError(
                f"Refused indexing broad root or home directory '{root}'. Select a specific project folder."
            )

        existing = self._db.fetchone("SELECT * FROM indexed_directories WHERE path = ?", (str(root),))
        is_approved = bool(approved or (existing and existing["approved"]))
        if not is_approved:
            raise PermissionError(f"Explicit user permission is required before indexing directory '{root}'.")

        dir_id = str(existing["id"]) if existing else f"dir_{uuid.uuid4().hex[:10]}"
        indexed_count = 0
        unchanged_count = 0
        skipped_count = 0

        with self._index_lock:
            files = []
            for item in sorted(root.rglob("*")):
                if len(files) >= max_files:
                    break
                if not item.is_file():
                    continue
                if any(part in _SKIP_DIR_NAMES for part in item.relative_to(root).parts):
                    continue
                if item.suffix.lower() not in _SUPPORTED_LIBRARY_EXTS:
                    continue
                if item.stat().st_size > 2 * 1024 * 1024:
                    skipped_count += 1
                    continue
                files.append(item)

            for idx_f, fpath in enumerate(files, start=1):
                try:
                    text, doc_type = extract_text_from_file(fpath)
                except Exception:  # noqa: BLE001
                    skipped_count += 1
                    continue
                if not text.strip():
                    skipped_count += 1
                    continue
                res = self._ingestion.ingest_document(
                    RawDocument(
                        source=f"folder:{root.name}",
                        source_id=str(fpath),
                        content=text,
                        doc_type=doc_type,
                        title=fpath.name,
                        timestamp=datetime.fromtimestamp(fpath.stat().st_mtime, tz=UTC).isoformat(),
                        metadata={
                            "directory_id": dir_id,
                            "folder": str(root),
                            "relative_path": str(fpath.relative_to(root)),
                            "project": project.strip(),
                        },
                    )
                )
                if res.get("status") == "unchanged":
                    unchanged_count += 1
                elif res.get("chunks_written", 0) > 0:
                    indexed_count += 1
                    self._link_graph(
                        node_id=f"doc:{res['doc_id']}",
                        node_type=doc_type,
                        label=fpath.name,
                        project=project,
                        tags=[doc_type],
                    )
                if idx_f % 20 == 0:
                    gc.collect()

        now_iso = datetime.now(UTC).isoformat()
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO indexed_directories(
                    id, path, project, approved, file_count, last_indexed_at, last_status
                )
                VALUES (?, ?, ?, 1, ?, ?, 'indexed')
                ON CONFLICT(path) DO UPDATE SET
                    project = excluded.project,
                    approved = 1,
                    file_count = excluded.file_count,
                    last_indexed_at = excluded.last_indexed_at,
                    last_status = 'indexed'
                """,
                (dir_id, str(root), project.strip(), len(files), now_iso),
            )
            self._db._conn.commit()
        self._audit_action("directory_index", f"{root} indexed={indexed_count} unchanged={unchanged_count}")
        return {
            "id": dir_id,
            "path": str(root),
            "project": project.strip(),
            "approved": True,
            "files_scanned": len(files),
            "indexed": indexed_count,
            "unchanged": unchanged_count,
            "skipped": skipped_count,
            "last_indexed_at": now_iso,
        }

    def list_documents(self, *, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            """
            SELECT doc_id, MIN(title) AS title, MIN(doc_type) AS doc_type, MIN(source) AS source,
                   MIN(url) AS url, MIN(metadata) AS metadata, COUNT(*) AS chunk_count,
                   MAX(last_synced) AS updated_at, MIN(created_at) AS created_at
            FROM knowledge_chunks
            WHERE deleted_at IS NULL
            GROUP BY doc_id
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["metadata"] = json.loads(d.get("metadata") or "{}")
            out.append(d)
        return out

    def delete_document(self, doc_id: str) -> dict[str, Any]:
        removed_chunks = self._delete_chunks_by_doc(doc_id)
        self._delete_graph_node(f"doc:{doc_id}")
        if removed_chunks:
            self._audit_action("document_delete", doc_id)
        return {"doc_id": doc_id, "deleted": removed_chunks > 0, "chunks_removed": removed_chunks}

    # 3 & 4. Hyperlink, Bookmark & Web Page Content Indexing ---------------
    @staticmethod
    def _row_to_bookmark(row: Any) -> dict[str, Any]:
        d = dict(row)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["headings"] = json.loads(d.pop("headings_json", "[]") or "[]")
        return d

    def _index_bookmark_chunk(self, bm: dict[str, Any]) -> str:
        tags_str = " ".join(bm.get("tags") or [])
        body_parts = [
            bm.get("title") or bm["original_url"],
            f"URL: {bm['original_url']}",
            f"Domain: {bm.get('domain', '')}",
            f"Collection: {bm.get('collection', 'general')}",
        ]
        if bm.get("project"):
            body_parts.append(f"Project: {bm['project']}")
        if tags_str:
            body_parts.append(f"Tags: {tags_str}")
        if bm.get("description"):
            body_parts.append(bm["description"])
        if bm.get("user_notes"):
            body_parts.append(f"Notes: {bm['user_notes']}")
        if bm.get("extracted_text"):
            body_parts.append(bm["extracted_text"])

        ing = self._ingestion.ingest_document(
            RawDocument(
                source=f"bookmark:{bm.get('collection') or 'general'}",
                source_id=bm["id"],
                content="\n\n".join(p for p in body_parts if p.strip()),
                doc_type="bookmark",
                title=bm.get("title") or bm["original_url"],
                url=bm["original_url"],
                timestamp=bm.get("saved_at") or datetime.now(UTC).isoformat(),
                metadata={
                    "bookmark_id": bm["id"],
                    "domain": bm.get("domain", ""),
                    "collection": bm.get("collection", "general"),
                    "project": bm.get("project", ""),
                    "tags": bm.get("tags", []),
                    "canonical_url": bm.get("canonical_url", ""),
                    "status": bm.get("status", "saved_only"),
                },
            )
        )
        return str(ing.get("doc_id") or bm.get("chunk_doc_id") or "")

    def save_bookmark(
        self,
        url: str,
        *,
        title: str = "",
        description: str = "",
        tags: list[str] | tuple[str, ...] = (),
        collection: str = "general",
        project: str = "",
        user_notes: str = "",
        fetch: bool = False,
        related_doc_ids: list[str] | tuple[str, ...] = (),
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        original = validate_url_static(url)
        _assert_no_secrets(f"{title}\n{description}\n{user_notes}", field_name="bookmark notes")

        norm = normalize_url_for_dedup(original)
        existing = self._db.fetchone(
            "SELECT * FROM bookmarks WHERE normalized_url = ? OR original_url = ?",
            (norm, original),
        )
        if existing is not None:
            return {"duplicate": True, "created": False, "bookmark": self._row_to_bookmark(existing)}

        domain = (urlparse(original).hostname or "").lower()
        clean_tags = sorted({str(t).strip().lower() for t in tags if str(t).strip()})
        bm_id = f"lnk_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(UTC).isoformat()

        record = {
            "id": bm_id,
            "original_url": original,
            "normalized_url": norm,
            "canonical_url": "",
            "domain": domain,
            "title": title.strip() or domain or original,
            "description": description.strip(),
            "tags": clean_tags,
            "collection": collection.strip() or "general",
            "project": project.strip(),
            "user_notes": user_notes.strip(),
            "headings": [],
            "published_at": "",
            "extracted_text": "",
            "status": "saved_only",
            "last_error": "",
            "content_hash": "",
            "chunk_doc_id": "",
            "saved_at": now_iso,
            "last_metadata_update": "",
            "last_visited_at": "",
        }
        with self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO bookmarks(
                    id, original_url, normalized_url, canonical_url, domain, title, description,
                    tags_json, collection, project, user_notes, headings_json, published_at,
                    extracted_text, status, last_error, content_hash, chunk_doc_id,
                    saved_at, last_metadata_update, last_visited_at
                ) VALUES (?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, '[]', '', '', 'saved_only', '', '', '', ?, '', '')
                """,
                (
                    bm_id,
                    original,
                    norm,
                    domain,
                    record["title"],
                    record["description"],
                    json.dumps(clean_tags),
                    record["collection"],
                    record["project"],
                    record["user_notes"],
                    now_iso,
                ),
            )
            self._db._conn.commit()

        doc_id = self._index_bookmark_chunk(record)
        with self._db._lock:
            self._db._conn.execute("UPDATE bookmarks SET chunk_doc_id = ? WHERE id = ?", (doc_id, bm_id))
            self._db._conn.commit()

        self._link_graph(
            node_id=f"bookmark:{bm_id}",
            node_type="bookmark",
            label=record["title"],
            project=record["project"],
            domain=domain,
            collection=record["collection"],
            tags=clean_tags,
            related_ids=related_doc_ids,
            properties={"original_url": original},
        )
        self._audit_action("bookmark_save", f"{bm_id} {domain}")

        offline_skipped = False
        if fetch:
            if not self._is_online() and transport is None:
                offline_skipped = True
            else:
                refreshed = self.refresh_bookmark(bm_id, transport=transport)
                return {
                    "duplicate": False,
                    "created": True,
                    "offline_skipped": False,
                    "bookmark": refreshed,
                }
        return {
            "duplicate": False,
            "created": True,
            "offline_skipped": offline_skipped,
            "bookmark": self.get_bookmark(bm_id),
        }

    def refresh_bookmark(
        self,
        bookmark_id: str,
        *,
        transport: httpx.BaseTransport | None = None,
        mark_outdated: bool = False,
    ) -> dict[str, Any]:
        bm = self.get_bookmark(bookmark_id)
        if mark_outdated:
            with self._db._lock:
                self._db._conn.execute(
                    "UPDATE bookmarks SET status = 'outdated' WHERE id = ?", (bookmark_id,)
                )
                self._db._conn.commit()
            return self.get_bookmark(bookmark_id)

        if self._connectivity is not None and self._connectivity.offline_only:
            raise OfflineModeError("Offline mode is active: cannot fetch remote webpage content cleanly.")
        if transport is None and not self._is_online():
            raise OfflineModeError("Internet connection is unavailable for refreshing web content.")

        original_url = bm["original_url"]
        now_iso = datetime.now(UTC).isoformat()
        try:
            validate_url_static(original_url)
            if transport is None:
                if err := check_ssrf(original_url):
                    raise SSRFError(err)
            resp = safe_http_request(
                "GET",
                original_url,
                timeout=12.0,
                headers={
                    "User-Agent": "JarvisLocalKnowledgeBot/1.0 (+local-first)",
                    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
                },
                transport=transport or self._http_transport,
                max_redirects=4,
            )
            if resp.status_code in {401, 403, 407, 429, 451} or resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code} (protected or unavailable content)")

            ctype = (resp.headers.get("content-type") or "").lower()
            raw_text = resp.text
            if "html" in ctype or "<html" in raw_text.lower() or "<title" in raw_text.lower():
                ext = extract_webpage_data(raw_text)
                if ext["restricted"]:
                    raise RuntimeError("Access control, robots noarchive, login, or CAPTCHA detected.")
                new_title = ext["title"] or bm["title"]
                new_desc = ext["description"] or bm["description"]
                raw_canon = ext["canonical_url"]
                new_canonical = urljoin(original_url, raw_canon) if raw_canon else ""
                new_headings = ext["headings"]
                new_pub = ext["published_at"]
                new_body = ext["main_text"]
                new_status = "content_indexed" if len(new_body) >= 40 else "metadata_retrieved"
            else:
                new_title = bm["title"]
                new_desc = bm["description"]
                new_canonical = ""
                new_headings = []
                new_pub = ""
                new_body = raw_text[:60000]
                new_status = "content_indexed" if new_body.strip() else "metadata_retrieved"

            new_hash = content_sha256(f"{new_title}\n{new_desc}\n{new_body}")
            with self._db._lock:
                self._db._conn.execute(
                    """
                    UPDATE bookmarks
                    SET title = ?, description = ?, canonical_url = ?, headings_json = ?,
                        published_at = ?, extracted_text = ?, status = ?, last_error = '',
                        content_hash = ?, last_metadata_update = ?
                    WHERE id = ?
                    """,
                    (
                        new_title,
                        new_desc,
                        new_canonical,
                        json.dumps(new_headings),
                        new_pub,
                        new_body,
                        new_status,
                        new_hash,
                        now_iso,
                        bookmark_id,
                    ),
                )
                self._db._conn.commit()
            updated = self.get_bookmark(bookmark_id)
            doc_id = self._index_bookmark_chunk(updated)
            if doc_id != updated.get("chunk_doc_id"):
                with self._db._lock:
                    self._db._conn.execute(
                        "UPDATE bookmarks SET chunk_doc_id = ? WHERE id = ?", (doc_id, bookmark_id)
                    )
                    self._db._conn.commit()
            self._audit_action("bookmark_refresh", f"{bookmark_id} status={new_status}")
            return self.get_bookmark(bookmark_id)
        except Exception as exc:  # noqa: BLE001
            with self._db._lock:
                self._db._conn.execute(
                    "UPDATE bookmarks SET status = 'retrieval_failed', "
                    "last_error = ?, last_metadata_update = ? WHERE id = ?",
                    (str(exc)[:300], now_iso, bookmark_id),
                )
                self._db._conn.commit()
            if isinstance(exc, SSRFError):
                raise
            return self.get_bookmark(bookmark_id)

    def get_bookmark(self, bookmark_id: str) -> dict[str, Any]:
        row = self._db.fetchone("SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,))
        if row is None:
            raise KeyError(f"Bookmark '{bookmark_id}' not found.")
        return self._row_to_bookmark(row)

    def list_bookmarks(
        self,
        *,
        domain: str | None = None,
        collection: str | None = None,
        tag: str | None = None,
        project: str | None = None,
        status: str | None = None,
        sort_by: str = "saved_at",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if domain:
            clauses.append("LOWER(domain) LIKE ?")
            params.append(f"%{domain.strip().lower()}%")
        if collection:
            clauses.append("LOWER(collection) = ?")
            params.append(collection.strip().lower())
        if project:
            clauses.append("LOWER(project) = ?")
            params.append(project.strip().lower())
        if status:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        if tag:
            clauses.append("LOWER(tags_json) LIKE ?")
            params.append(f'%"{tag.strip().lower()}"%')

        order = "last_metadata_update DESC, saved_at DESC" if sort_by == "updated" else "saved_at DESC"
        rows = self._db.fetchall(
            f"SELECT * FROM bookmarks WHERE {' AND '.join(clauses)} ORDER BY {order} LIMIT ?",
            tuple([*params, limit]),
        )
        return [self._row_to_bookmark(r) for r in rows]

    def update_bookmark(
        self,
        bookmark_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        collection: str | None = None,
        project: str | None = None,
        user_notes: str | None = None,
        mark_visited: bool = False,
    ) -> dict[str, Any]:
        bm = self.get_bookmark(bookmark_id)
        new_title = title.strip() if title is not None else bm["title"]
        new_desc = description.strip() if description is not None else bm["description"]
        new_notes = user_notes.strip() if user_notes is not None else bm["user_notes"]
        _assert_no_secrets(f"{new_title}\n{new_desc}\n{new_notes}", field_name="bookmark")

        new_tags = (
            sorted({str(t).strip().lower() for t in tags if str(t).strip()})
            if tags is not None
            else bm["tags"]
        )
        new_coll = collection.strip() if collection is not None else bm["collection"]
        new_proj = project.strip() if project is not None else bm["project"]
        visited_at = datetime.now(UTC).isoformat() if mark_visited else bm["last_visited_at"]

        with self._db._lock:
            self._db._conn.execute(
                """
                UPDATE bookmarks
                SET title = ?, description = ?, tags_json = ?, collection = ?,
                    project = ?, user_notes = ?, last_visited_at = ?
                WHERE id = ?
                """,
                (
                    new_title,
                    new_desc,
                    json.dumps(new_tags),
                    new_coll,
                    new_proj,
                    new_notes,
                    visited_at,
                    bookmark_id,
                ),
            )
            self._db._conn.commit()
        updated = self.get_bookmark(bookmark_id)
        self._index_bookmark_chunk(updated)
        self._delete_graph_node(f"bookmark:{bookmark_id}")
        self._link_graph(
            node_id=f"bookmark:{bookmark_id}",
            node_type="bookmark",
            label=updated["title"],
            project=updated["project"],
            domain=updated["domain"],
            collection=updated["collection"],
            tags=updated["tags"],
            properties={"original_url": updated["original_url"]},
        )
        return updated

    def delete_bookmark(self, bookmark_id: str) -> bool:
        row = self._db.fetchone(
            "SELECT chunk_doc_id, original_url FROM bookmarks WHERE id = ?",
            (bookmark_id,),
        )
        if row is None:
            return False
        if row["chunk_doc_id"]:
            self._delete_chunks_by_doc(row["chunk_doc_id"])
        self._delete_graph_node(f"bookmark:{bookmark_id}")
        with self._db._lock:
            cur = self._db._conn.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
            self._db._conn.commit()
            ok = (cur.rowcount or 0) > 0
        if ok:
            self._audit_action("bookmark_delete", f"{bookmark_id} {row['original_url']}")
        return ok

    def import_bookmarks(
        self,
        raw_content: str,
        *,
        collection: str = "imported",
        project: str = "",
        authorized: bool = False,
    ) -> dict[str, Any]:
        if not authorized:
            raise PermissionError("Explicit user authorization is required to import browser bookmarks.")
        items: list[dict[str, Any]] = []
        clean = raw_content.strip()
        if clean.startswith("[") or clean.startswith("{"):
            parsed = json.loads(clean)
            raw_list = parsed.get("bookmarks", parsed) if isinstance(parsed, dict) else parsed
            for entry in raw_list if isinstance(raw_list, list) else []:
                if isinstance(entry, dict) and entry.get("url"):
                    items.append(entry)
        else:
            pat_anchor = re.compile(
                r'<A\s+[^>]*HREF=["\']([^"\']+)["\'][^>]*>(.*?)</A>',
                re.IGNORECASE | re.DOTALL,
            )
            for m in pat_anchor.finditer(clean):
                clean_title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
                items.append({"url": html.unescape(m.group(1)), "title": html.unescape(clean_title)})

        added = 0
        duplicates = 0
        rejected = 0
        for item in items:
            try:
                res = self.save_bookmark(
                    str(item["url"]),
                    title=str(item.get("title") or ""),
                    tags=list(item.get("tags") or []),
                    collection=str(item.get("collection") or collection),
                    project=str(item.get("project") or project),
                    user_notes=str(item.get("user_notes") or ""),
                    fetch=False,
                )
                if res.get("duplicate"):
                    duplicates += 1
                else:
                    added += 1
            except (SSRFError, ValueError):
                rejected += 1
        return {"imported": added, "duplicates": duplicates, "rejected_unsafe": rejected}

    def export_bookmarks(
        self,
        *,
        fmt: str = "json",
        collection: str | None = None,
        project: str | None = None,
    ) -> str:
        bms = self.list_bookmarks(collection=collection, project=project, limit=1000)
        if fmt.lower() == "html":
            lines = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>", "<Title>Jarvis Bookmarks</Title>", "<DL><p>"]
            for b in bms:
                href = html.escape(b["original_url"], quote=True)
                title = html.escape(b["title"] or b["original_url"])
                lines.append(f'  <DT><A HREF="{href}">{title}</A>')
            lines.append("</DL><p>")
            return "\n".join(lines)
        return json.dumps({"bookmarks": bms, "count": len(bms)}, indent=2)

    # 5 & 6. Unified Search, Relationships & Overview ----------------------
    def search(
        self,
        query: str = "",
        *,
        mode: str = "hybrid",
        domain: str | None = None,
        collection: str | None = None,
        tag: str | None = None,
        project: str | None = None,
        doc_type: str | None = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        doc_types = [doc_type] if doc_type else None
        hits = self._search.search(
            query or " ",
            limit=max(limit * 2, 20),
            doc_types=doc_types,
            chronological=(not bool(query.strip())),
        )
        filtered_hits: list[dict[str, Any]] = []
        q_terms = [t for t in re.findall(r"[a-z0-9_]+", query.strip().lower()) if len(t) >= 2]
        for h in hits:
            meta = h.get("metadata") or {}
            if mode == "fulltext" and q_terms:
                hay = f"{h.get('title', '')} {h.get('content', '')} {h.get('url', '')}".lower()
                if not any(t in hay for t in q_terms):
                    continue
            if domain and domain.strip().lower() not in str(meta.get("domain") or h.get("url") or "").lower():
                continue
            if collection and collection.strip().lower() != str(meta.get("collection") or "").lower():
                continue
            if project and project.strip().lower() != str(meta.get("project") or "").lower():
                continue
            if tag and tag.strip().lower() not in [str(t).lower() for t in (meta.get("tags") or [])]:
                continue
            filtered_hits.append(h)
            if len(filtered_hits) >= limit:
                break

        q_low = query.strip().lower()
        bm_matches = [
            b
            for b in self.list_bookmarks(
                domain=domain, collection=collection, tag=tag, project=project, limit=200
            )
            if not q_low
            or q_low in b["original_url"].lower()
            or q_low in b["title"].lower()
            or q_low in b["description"].lower()
            or q_low in b["user_notes"].lower()
            or q_low in b["extracted_text"].lower()
            or any(q_low in t for t in b["tags"])
        ][:limit]
        mem_matches = [
            m
            for m in self.list_memories(project=project, include_pending=False, limit=200)
            if not q_low
            or q_low in m["title"].lower()
            or q_low in m["content"].lower()
            or any(q_low in t for t in m["tags"])
        ][:limit]
        return {
            "query": query,
            "mode": mode,
            "hits": filtered_hits,
            "bookmarks": bm_matches,
            "memories": mem_matches,
        }

    def add_relationship(
        self, source_node: str, target_node: str, relation_type: str = "related_to"
    ) -> dict[str, Any]:
        for nid in (source_node, target_node):
            if self._graph.get_entity(nid) is None:
                etype, _, name = nid.partition(":")
                self._graph.add_entity(Entity(entity_id=nid, entity_type=etype or "item", name=name or nid))
        self._graph.add_relation(
            Relation(source_id=source_node, target_id=target_node, relation_type=relation_type)
        )
        return {"linked": True, "source": source_node, "target": target_node, "relation": relation_type}

    def answer_question(self, question: str) -> dict[str, Any]:
        """Answer personal memory, hyperlink & relationship queries purely offline via local index + graph."""
        q_low = question.strip().lower()
        since_yesterday = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        if "yesterday" in q_low or "last saved" in q_low:
            recent_bms = [b for b in self.list_bookmarks(limit=10) if b["saved_at"] >= since_yesterday]
            return {"answer_type": "recent_links", "bookmarks": recent_bms, "hits": [], "memories": []}

        # Extract candidate topic/project keywords while dropping common filler words
        stop = {
            "find",
            "the",
            "a",
            "an",
            "documentation",
            "link",
            "links",
            "i",
            "saved",
            "for",
            "show",
            "related",
            "to",
            "my",
            "project",
            "article",
            "about",
            "which",
            "websites",
            "did",
            "use",
            "previous",
            "research",
            "pdf",
            "and",
            "its",
            "associated",
            "reference",
            "open",
            "in",
        }
        keywords = [w for w in re.findall(r"[a-zA-Z0-9_-]+", q_low) if w not in stop and len(w) >= 2]
        search_q = " ".join(keywords) if keywords else question
        res = self.search(search_q, limit=8)

        # Augment via project graph traversal if a project keyword matches cleanly
        graph_items: list[dict[str, Any]] = []
        for kw in keywords:
            neighbors = self._graph.neighbors(f"project:{kw}", limit=20)
            for nb in neighbors:
                graph_items.append(
                    {"entity_id": nb.entity_id, "type": nb.entity_type, "name": nb.name, **nb.properties}
                )
                if nb.entity_type == "bookmark" and nb.entity_id.startswith("bookmark:"):
                    bid = nb.entity_id.split(":", 1)[1]
                    if not any(b["id"] == bid for b in res["bookmarks"]):
                        try:
                            res["bookmarks"].append(self.get_bookmark(bid))
                        except KeyError:
                            pass
        return {**res, "keywords": keywords, "graph_matches": graph_items}

    def overview(self) -> dict[str, Any]:
        bms = self.list_bookmarks(limit=500)
        mems = self.list_memories(include_pending=True, limit=500)
        docs = self.list_documents(limit=500)
        dirs = self.list_directories()
        collections = sorted({b["collection"] for b in bms if b.get("collection")})
        tags = sorted(
            {t for b in bms for t in b.get("tags", [])} | {t for m in mems for t in m.get("tags", [])}
        )
        projects = sorted(
            {b["project"] for b in bms if b.get("project")}
            | {m["project"] for m in mems if m.get("project")}
            | {d["project"] for d in dirs if d.get("project")}
        )
        return {
            "online": self._is_online(),
            "offline_only": bool(self._connectivity.offline_only) if self._connectivity else False,
            "counts": {
                "memories": len(mems),
                "approved_memories": sum(1 for m in mems if m["approved"]),
                "pending_memories": sum(1 for m in mems if not m["approved"]),
                "bookmarks": len(bms),
                "bookmarks_indexed": sum(1 for b in bms if b["status"] == "content_indexed"),
                "documents": len(docs),
                "directories": len(dirs),
            },
            "collections": collections,
            "tags": tags,
            "projects": projects,
            "recent_bookmarks": bms[:6],
            "recent_memories": mems[:6],
        }
