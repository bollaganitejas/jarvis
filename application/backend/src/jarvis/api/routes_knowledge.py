"""Connectors catalog, OAuth/sync, uploads, Deep Research SSE, memory search, facts, and graph routes."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from jarvis.agents import ResearchLoopAgent
from jarvis.api.schemas import (
    BookmarkCreateRequest,
    BookmarkImportRequest,
    BookmarkUpdateRequest,
    ConnectorConnectRequest,
    ConnectorSyncRequest,
    DirectoryIndexRequest,
    FactCreateRequest,
    KnowledgeAskRequest,
    MemoryStoreRequest,
    OAuthExchangeRequest,
    PasteIngestRequest,
    PersonalMemoryCreateRequest,
    PersonalMemoryUpdateRequest,
    RelationCreateRequest,
)
from jarvis.core.container import RuntimeContainer
from jarvis.core.registry import ConnectorRegistry
from jarvis.engines.routing import OfflineModeError
from jarvis.memory import (
    RawDocument,
    build_oauth_authorize_url,
    exchange_oauth_code,
    get_connector_catalog,
    validate_slack_user_token,
)
from jarvis.security import SSRFError

_ALLOWED_UPLOAD_EXTS = frozenset(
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
        ".log",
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
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _connector_configs_path(container: RuntimeContainer) -> Path:
    return container.home / "connector_configs.json"


def _load_connector_configs(container: RuntimeContainer) -> dict[str, dict[str, Any]]:
    path = _connector_configs_path(container)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_connector_config(container: RuntimeContainer, connector_id: str, cfg: dict[str, Any]) -> None:
    all_cfg = _load_connector_configs(container)
    all_cfg[connector_id] = cfg
    _connector_configs_path(container).write_text(json.dumps(all_cfg, indent=2), encoding="utf-8")


def create_knowledge_router(container: RuntimeContainer) -> APIRouter:
    """Mount `/v1/connectors/*`, `/api/research`, and `/v1/memory/*` endpoints."""
    router = APIRouter(tags=["knowledge"])

    @router.get("/v1/connectors/catalog")
    def connector_catalog() -> dict[str, Any]:
        catalog = get_connector_catalog(container.credentials)
        statuses = {s["connector_id"]: s for s in container.sync_engine.get_status()}
        saved_cfgs = _load_connector_configs(container)
        for item in catalog:
            cid = item["id"]
            st = statuses.get(cid, {})
            item["sync_status"] = st.get("status", "idle")
            item["items_synced"] = int(st.get("items_synced") or 0)
            item["last_sync"] = st.get("last_sync")
            item["error"] = st.get("error")
            if cid in saved_cfgs and not item["configured"]:
                item["configured"] = True
        return {"connectors": catalog}

    @router.post("/v1/connectors/{connector_id}/connect")
    def connect_connector(connector_id: str, req: ConnectorConnectRequest) -> dict[str, Any]:
        if not ConnectorRegistry.contains(connector_id):
            raise HTTPException(status_code=404, detail=f"Unknown connector: {connector_id}")
        tokens = dict(req.tokens or {})
        if connector_id == "slack" and tokens.get("access_token"):
            tok = str(tokens["access_token"]).strip()
            if not tok.startswith("xoxp-"):
                raise HTTPException(
                    status_code=400,
                    detail="Slack personal search requires a User OAuth Token starting with 'xoxp-'.",
                )
            if req.verify_slack:
                try:
                    validate_slack_user_token(tok)
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc

        if tokens:
            container.credentials.set_connector_tokens(connector_id, tokens)
        if req.config:
            _save_connector_config(container, connector_id, dict(req.config))
        return {"connector_id": connector_id, "configured": True}

    @router.delete("/v1/connectors/{connector_id}/disconnect")
    def disconnect_connector(connector_id: str) -> dict[str, Any]:
        removed = container.credentials.delete_connector_tokens(connector_id)
        all_cfg = _load_connector_configs(container)
        if connector_id in all_cfg:
            all_cfg.pop(connector_id, None)
            _connector_configs_path(container).write_text(json.dumps(all_cfg, indent=2), encoding="utf-8")
            removed = True
        return {"connector_id": connector_id, "disconnected": removed}

    @router.get("/v1/connectors/{connector_id}/oauth/url")
    def connector_oauth_url(
        connector_id: str,
        client_id: str,
        redirect_uri: str,
        state: str = "",
    ) -> dict[str, str]:
        try:
            url = build_oauth_authorize_url(
                connector_id,
                client_id=client_id,
                redirect_uri=redirect_uri,
                state=state or secrets.token_urlsafe(16),
            )
            return {"connector_id": connector_id, "authorize_url": url}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/connectors/{connector_id}/oauth/exchange")
    def connector_oauth_exchange(connector_id: str, req: OAuthExchangeRequest) -> dict[str, Any]:
        try:
            tokens = exchange_oauth_code(
                connector_id,
                code=req.code,
                client_id=req.client_id,
                client_secret=req.client_secret,
                redirect_uri=req.redirect_uri,
                credentials=container.credentials,
            )
            return {
                "connector_id": connector_id,
                "configured": True,
                "token_type": tokens.get("token_type", "Bearer"),
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/connectors/{connector_id}/sync")
    def sync_connector_endpoint(connector_id: str, req: ConnectorSyncRequest) -> dict[str, Any]:
        if not ConnectorRegistry.contains(connector_id):
            raise HTTPException(status_code=404, detail=f"Unknown connector: {connector_id}")
        saved = _load_connector_configs(container).get(connector_id, {})
        merged_cfg = {**saved, **(req.config or {})}
        cls = ConnectorRegistry.get(connector_id)
        try:
            instance = cls(credentials=container.credentials)
        except TypeError:
            instance = cls()
        summary = container.sync_engine.sync_connector(instance, config=merged_cfg, full=req.full)
        return summary

    @router.post("/v1/connectors/upload/ingest")
    async def upload_ingest(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(data) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds 25 MB limit.")
        safe_name = Path(file.filename or "upload.txt").name
        ext = Path(safe_name).suffix.lower() or ".txt"
        if ext not in _ALLOWED_UPLOAD_EXTS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported or unsafe file extension '{ext}'. "
                    "Allowed: text, markdown, pdf, docx, and code."
                ),
            )
        return container.ingestion_pipeline.ingest_bytes(
            safe_name,
            data,
            mime_type=file.content_type or "",
            source="upload",
        )

    @router.get("/v1/connectors/upload/files")
    def list_uploaded_files(limit: int = 100) -> dict[str, Any]:
        return {"files": container.ingestion_pipeline.attachments.list_attachments(limit=limit)}

    @router.post("/v1/connectors/paste")
    def ingest_pasted_text(req: PasteIngestRequest) -> dict[str, Any]:
        if not req.content.strip():
            raise HTTPException(status_code=400, detail="Content cannot be empty.")
        doc = RawDocument(
            source=req.source or "paste",
            source_id=f"paste_{secrets.token_hex(6)}",
            content=req.content,
            doc_type="note",
            title=req.title or "Pasted Note",
        )
        return container.ingestion_pipeline.ingest_document(doc)

    @router.post("/api/research")
    async def deep_research_sse(req: dict[str, Any]) -> StreamingResponse:
        query = str(req.get("query") or "").strip()
        if not query:
            raise HTTPException(status_code=400, detail="Research query is required.")
        model = req.get("model")
        clarification_answer = str(req.get("clarification_answer") or "")
        loop_agent = ResearchLoopAgent(
            pipeline=container.pipeline,
            hybrid_search=container.hybrid_search,
            max_iterations=container.config.deep_research.max_iterations,
        )

        async def _stream() -> Any:
            try:
                for ev in loop_agent.stream_research(
                    query,
                    model=model,
                    clarification_answer=clarification_answer,
                ):
                    yield f"data: {json.dumps(ev)}\n\n"
            except Exception as exc:  # noqa: BLE001
                yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_stream(), media_type="text/event-stream")

    @router.get("/v1/memory/search")
    def search_memory(
        q: str = "",
        limit: int = 10,
        sources: str = "",
        person: str = "",
        chronological: bool = False,
    ) -> dict[str, Any]:
        src_list = [s.strip() for s in sources.split(",") if s.strip()] or None
        hits = container.hybrid_search.search(
            q,
            limit=limit,
            sources=src_list,
            person=person or None,
            include_thread_context=True,
            chronological=chronological,
        )
        facts = (
            container.fact_store.search_facts(q, limit=5) if q else container.fact_store.list_facts(limit=10)
        )
        return {"hits": hits, "facts": facts, "count": len(hits)}

    @router.post("/v1/memory/store")
    def store_memory(req: MemoryStoreRequest) -> dict[str, Any]:
        doc_id = container.memory_store.store(req.content, source=req.source, metadata=req.metadata)
        return {"doc_id": doc_id, "stored": True}

    @router.get("/v1/memory/facts")
    def list_facts(trust: str | None = None, limit: int = 50) -> dict[str, Any]:
        return {"facts": container.fact_store.list_facts(trust=trust, limit=limit)}

    @router.post("/v1/memory/facts", status_code=201)
    def add_fact(req: FactCreateRequest) -> dict[str, Any]:
        try:
            fid = container.fact_store.add_fact(req.fact, category=req.category, trust=req.trust)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": fid, "fact": req.fact, "trust": req.trust}

    @router.delete("/v1/memory/facts/{fact_id}")
    def delete_fact(fact_id: str) -> dict[str, Any]:
        return {"deleted": container.fact_store.delete_fact(fact_id), "id": fact_id}

    @router.get("/v1/memory/graph")
    def get_memory_graph(limit: int = 50) -> dict[str, Any]:
        kdb = container.db_manager.knowledge
        entities = [
            {
                "entity_id": r["entity_id"],
                "entity_type": r["entity_type"],
                "name": r["name"],
                "properties": json.loads(r["properties"] or "{}"),
            }
            for r in kdb.fetchall("SELECT * FROM entities ORDER BY created_at DESC LIMIT ?", (limit,))
        ]
        relations = [
            {
                "id": r["id"],
                "source_id": r["source_id"],
                "target_id": r["target_id"],
                "relation_type": r["relation_type"],
                "weight": float(r["weight"]),
            }
            for r in kdb.fetchall("SELECT * FROM relations ORDER BY created_at DESC LIMIT ?", (limit,))
        ]
        return {"entities": entities, "relations": relations}

    # --- Unified Knowledge Intelligence Engine (`/v1/knowledge/*`) ---

    def _ks() -> Any:
        if container.knowledge_service is None:
            raise HTTPException(status_code=503, detail="Knowledge service unavailable.")
        return container.knowledge_service

    @router.get("/v1/knowledge/overview")
    def knowledge_overview() -> dict[str, Any]:
        return _ks().overview()

    @router.get("/v1/knowledge/search")
    def knowledge_search(
        q: str = "",
        mode: str = "hybrid",
        domain: str | None = None,
        collection: str | None = None,
        tag: str | None = None,
        project: str | None = None,
        doc_type: str | None = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        return _ks().search(
            q,
            mode=mode,
            domain=domain,
            collection=collection,
            tag=tag,
            project=project,
            doc_type=doc_type,
            limit=limit,
        )

    @router.post("/v1/knowledge/ask")
    def knowledge_ask(req: KnowledgeAskRequest) -> dict[str, Any]:
        if not req.question.strip():
            raise HTTPException(status_code=400, detail="Question cannot be empty.")
        return _ks().answer_question(req.question)

    @router.get("/v1/knowledge/memories")
    def list_personal_memories(
        category: str | None = None,
        project: str | None = None,
        include_pending: bool = True,
        limit: int = 100,
    ) -> dict[str, Any]:
        return {
            "memories": _ks().list_memories(
                category=category,
                project=project,
                include_pending=include_pending,
                limit=limit,
            )
        }

    @router.post("/v1/knowledge/memories", status_code=201)
    def create_personal_memory(req: PersonalMemoryCreateRequest) -> dict[str, Any]:
        try:
            return _ks().create_memory(
                content=req.content,
                category=req.category,
                title=req.title,
                project=req.project,
                tags=req.tags,
                require_approval=req.require_approval,
                source=req.source,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/v1/knowledge/memories/{memory_id}")
    def update_personal_memory(memory_id: str, req: PersonalMemoryUpdateRequest) -> dict[str, Any]:
        try:
            return _ks().update_memory(
                memory_id,
                content=req.content,
                title=req.title,
                category=req.category,
                project=req.project,
                tags=req.tags,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/knowledge/memories/{memory_id}/approve")
    def approve_personal_memory(memory_id: str, approval_id: str = "") -> dict[str, Any]:
        try:
            return _ks().approve_memory(memory_id, approval_id=approval_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.delete("/v1/knowledge/memories/{memory_id}")
    def delete_personal_memory(memory_id: str) -> dict[str, Any]:
        return {"deleted": _ks().delete_memory(memory_id), "id": memory_id}

    @router.get("/v1/knowledge/documents")
    def list_indexed_documents(limit: int = 100) -> dict[str, Any]:
        return {"documents": _ks().list_documents(limit=limit)}

    @router.delete("/v1/knowledge/documents/{doc_id:path}")
    def delete_indexed_document(doc_id: str) -> dict[str, Any]:
        return _ks().delete_document(doc_id)

    @router.get("/v1/knowledge/directories")
    def list_approved_directories() -> dict[str, Any]:
        return {"directories": _ks().list_directories()}

    @router.post("/v1/knowledge/directories/index")
    def index_approved_directory(req: DirectoryIndexRequest) -> dict[str, Any]:
        try:
            return _ks().approve_and_index_directory(
                req.path,
                project=req.project,
                approved=req.approved,
                max_files=req.max_files,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/v1/knowledge/bookmarks")
    def list_saved_bookmarks(
        domain: str | None = None,
        collection: str | None = None,
        tag: str | None = None,
        project: str | None = None,
        status: str | None = None,
        sort_by: str = "saved_at",
        limit: int = 100,
    ) -> dict[str, Any]:
        return {
            "bookmarks": _ks().list_bookmarks(
                domain=domain,
                collection=collection,
                tag=tag,
                project=project,
                status=status,
                sort_by=sort_by,
                limit=limit,
            )
        }

    @router.post("/v1/knowledge/bookmarks", status_code=201)
    def save_saved_bookmark(req: BookmarkCreateRequest) -> dict[str, Any]:
        try:
            return _ks().save_bookmark(
                req.url,
                title=req.title,
                description=req.description,
                tags=req.tags,
                collection=req.collection,
                project=req.project,
                user_notes=req.user_notes,
                fetch=req.fetch,
                related_doc_ids=req.related_doc_ids,
            )
        except (SSRFError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OfflineModeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/v1/knowledge/bookmarks/import")
    def import_saved_bookmarks(req: BookmarkImportRequest) -> dict[str, Any]:
        try:
            return _ks().import_bookmarks(
                req.raw_content,
                collection=req.collection,
                project=req.project,
                authorized=req.authorized,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/v1/knowledge/bookmarks/export")
    def export_saved_bookmarks(
        fmt: str = "json",
        collection: str | None = None,
        project: str | None = None,
    ) -> Response:
        body = _ks().export_bookmarks(fmt=fmt, collection=collection, project=project)
        media = "text/html; charset=utf-8" if fmt.lower() == "html" else "application/json; charset=utf-8"
        return Response(content=body, media_type=media)

    @router.patch("/v1/knowledge/bookmarks/{bookmark_id}")
    def update_saved_bookmark(bookmark_id: str, req: BookmarkUpdateRequest) -> dict[str, Any]:
        try:
            return _ks().update_bookmark(
                bookmark_id,
                title=req.title,
                description=req.description,
                tags=req.tags,
                collection=req.collection,
                project=req.project,
                user_notes=req.user_notes,
                mark_visited=req.mark_visited,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/v1/knowledge/bookmarks/{bookmark_id}/refresh")
    def refresh_saved_bookmark(bookmark_id: str, mark_outdated: bool = False) -> dict[str, Any]:
        try:
            return _ks().refresh_bookmark(bookmark_id, mark_outdated=mark_outdated)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OfflineModeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SSRFError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/v1/knowledge/bookmarks/{bookmark_id}")
    def delete_saved_bookmark(bookmark_id: str) -> dict[str, Any]:
        return {"deleted": _ks().delete_bookmark(bookmark_id), "id": bookmark_id}

    @router.post("/v1/knowledge/relations")
    def create_knowledge_relation(req: RelationCreateRequest) -> dict[str, Any]:
        return _ks().add_relationship(req.source_node, req.target_node, req.relation_type)

    return router
