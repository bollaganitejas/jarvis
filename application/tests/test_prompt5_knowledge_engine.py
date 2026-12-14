"""Prompt 5 Comprehensive Acceptance Suite (19 Required Capabilities + Regressions)."""

from __future__ import annotations

import io
import socket
import zipfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.memory.knowledge_engine import KnowledgeIntelligenceService
from jarvis.services.runtime import build_runtime
from pypdf import PdfWriter


def _make_pdf_bytes(text: str = "FastAPI architecture reference PDF content") -> bytes:
    """Create a real valid minimal PDF using installed pypdf."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode("latin-1"))
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    res = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): writer._add_object(font)}
            )
        }
    )
    page[NameObject("/Resources")] = res
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_docx_bytes(
    paragraph_text: str = "Jarvis DOCX knowledge specification for offline RAG.",
) -> bytes:
    """Build a valid OOXML .docx archive containing word/document.xml."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{paragraph_text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def _test_app(tmp_path: Path, *, offline_only: bool = False, probe_ok: bool = True):
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = offline_only
    container = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        probe_fn=lambda: probe_ok,
    )
    app = create_app(container, mount_static=False)
    return app, container


def test_01_02_personal_memory_crud_approval_and_secret_rejection(
    tmp_path: Path,
) -> None:
    app, container = _test_app(tmp_path)
    with TestClient(app) as client:
        # 1. Create approved preference + project knowledge
        m1 = client.post(
            "/v1/knowledge/memories",
            json={
                "category": "preference",
                "title": "Editor Choice",
                "content": "Prefer concise British responses and SQLite FTS5 indexing.",
                "project": "jarvis",
                "tags": ["prefs", "local"],
            },
        )
        assert m1.status_code == 201
        mem_id = m1.json()["id"]
        assert m1.json()["approved"] is True

        # Retrieval check via FTS5/hybrid
        res = client.get(
            "/v1/knowledge/search",
            params={"q": "British responses", "project": "jarvis"},
        )
        assert res.status_code == 200
        assert any(m["id"] == mem_id for m in res.json()["memories"])

        # Explicit confirmation flow for sensitive personal info
        pending = client.post(
            "/v1/knowledge/memories",
            json={
                "category": "fact",
                "title": "Passport Renewal Month",
                "content": "Personal reminder: renew travel documents next October.",
                "require_approval": True,
            },
        )
        assert pending.status_code == 201
        pend_id = pending.json()["id"]
        assert pending.json()["approved"] is False
        # Must NOT be retrievable while unapproved
        pre_search = client.get(
            "/v1/knowledge/search", params={"q": "travel documents"}
        ).json()
        assert not any(m["id"] == pend_id for m in pre_search["memories"])

        approved = client.post(f"/v1/knowledge/memories/{pend_id}/approve")
        assert approved.status_code == 200 and approved.json()["approved"] is True
        post_search = client.get(
            "/v1/knowledge/search", params={"q": "travel documents"}
        ).json()
        assert any(m["id"] == pend_id for m in post_search["memories"])

        # Secret rejection safeguard
        secret_try = client.post(
            "/v1/knowledge/memories",
            json={
                "category": "note",
                "content": "My OpenAI key is sk-proj-abcdefghijklmnopqrstuvwxyz123456",
            },
        )
        assert secret_try.status_code == 400

        # 2. Editing & Deletion
        upd = client.patch(
            f"/v1/knowledge/memories/{mem_id}",
            json={"content": "Updated personal preference: dark holographic cyan UI."},
        )
        assert upd.status_code == 200
        assert any(
            m["id"] == mem_id
            for m in client.get(
                "/v1/knowledge/search", params={"q": "holographic cyan"}
            ).json()["memories"]
        )
        deleted = client.delete(f"/v1/knowledge/memories/{mem_id}")
        assert deleted.status_code == 200 and deleted.json()["deleted"] is True
        assert (
            client.get("/v1/knowledge/search", params={"q": "holographic cyan"}).json()[
                "memories"
            ]
            == []
        )
    container.close()


def test_03_04_05_06_07_15_formats_explicit_folder_permissions_and_incremental(
    tmp_path: Path,
) -> None:
    app, container = _test_app(tmp_path)
    proj_dir = tmp_path / "approved_repo"
    proj_dir.mkdir()
    (proj_dir / "design.md").write_text(
        "# Architecture\nLocal-first JARVIS RAG guide.", encoding="utf-8"
    )
    (proj_dir / "worker.py").write_text(
        "def compute_local_vectors():\n    return 'sqlite_fts5_ready'\n",
        encoding="utf-8",
    )
    (proj_dir / "manual.pdf").write_bytes(_make_pdf_bytes("PDF Neural Engine Guide"))
    (proj_dir / "spec.docx").write_bytes(
        _make_docx_bytes("DOCX Offline Vector Specification")
    )
    ignored_dir = proj_dir / ".git"
    ignored_dir.mkdir()
    (ignored_dir / "config.txt").write_text(
        "SHOULD_NOT_BE_INDEXED_SECRET_INTERNAL", encoding="utf-8"
    )

    with TestClient(app) as client:
        # Unapproved directory indexing must be refused (403)
        denied = client.post(
            "/v1/knowledge/directories/index",
            json={"path": str(proj_dir), "project": "jarvis", "approved": False},
        )
        assert denied.status_code == 403

        # Whole-computer/root indexing must be rejected even if approved=True
        root_drive = Path(proj_dir.anchor)
        blocked_root = client.post(
            "/v1/knowledge/directories/index",
            json={"path": str(root_drive), "approved": True},
        )
        assert blocked_root.status_code in {400, 403}

        # Approved specific folder indexes PDF, DOCX, Markdown, source code cleanly
        ok = client.post(
            "/v1/knowledge/directories/index",
            json={"path": str(proj_dir), "project": "jarvis", "approved": True},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["indexed"] == 4
        assert body["unchanged"] == 0

        # Verify PDF, DOCX, Markdown, and Source-Code retrieval
        assert client.get(
            "/v1/knowledge/search", params={"q": "Neural Engine Guide"}
        ).json()["hits"]
        assert client.get(
            "/v1/knowledge/search", params={"q": "DOCX Offline Vector"}
        ).json()["hits"]
        assert client.get(
            "/v1/knowledge/search", params={"q": "JARVIS RAG guide"}
        ).json()["hits"]
        assert client.get(
            "/v1/knowledge/search", params={"q": "compute_local_vectors"}
        ).json()["hits"]
        assert not client.get(
            "/v1/knowledge/search", params={"q": "SHOULD_NOT_BE_INDEXED"}
        ).json()["hits"]

        # Incremental indexing: second pass skips all 4 unchanged files
        inc1 = client.post(
            "/v1/knowledge/directories/index",
            json={"path": str(proj_dir), "project": "jarvis", "approved": True},
        ).json()
        assert inc1["indexed"] == 0 and inc1["unchanged"] == 4

        # Modify only 1 file -> strictly 1 reindexed, 3 skipped
        (proj_dir / "design.md").write_text(
            "# Architecture\nUpdated local RAG v2 notes.", encoding="utf-8"
        )
        inc2 = client.post(
            "/v1/knowledge/directories/index",
            json={"path": str(proj_dir), "project": "jarvis", "approved": True},
        ).json()
        assert inc2["indexed"] == 1 and inc2["unchanged"] == 3

        # Also check upload endpoint supports DOCX + rejects unsafe .exe
        up_docx = client.post(
            "/v1/connectors/upload/ingest",
            files={
                "file": (
                    "report.docx",
                    _make_docx_bytes("Uploaded DOCX executive summary"),
                    "application/octet-stream",
                )
            },
        )
        assert up_docx.status_code == 200 and up_docx.json()["chunks_written"] >= 1
        bad_exe = client.post(
            "/v1/connectors/upload/ingest",
            files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
        )
        assert bad_exe.status_code == 400
    container.close()


def test_08_09_10_11_12_13_14_17_18_bookmarks_web_extraction_ssrf_offline_delete(
    tmp_path: Path, monkeypatch
) -> None:
    # Patch DNS resolution strictly for synthetic example domain in SSRF guard
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "redirect-ssrf" in str(request.url):
            return httpx.Response(
                302, headers={"location": "http://169.254.169.254/latest/meta-data"}
            )
        if "captcha" in str(request.url):
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text="<html><head><title>Verify you are human</title></head><body>reCAPTCHA required</body></html>",
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="""
            <html>
              <head>
                <title>FastAPI Async Documentation</title>
                <meta name="description" content="Official async guide for building APIs" />
                <meta property="article:published_time" content="2026-06-01" />
                <link rel="canonical" href="/docs/canonical" />
              </head>
              <body>
                <main>
                  <h1>FastAPI Core Guide</h1>
                  <h2>Dependency Injection</h2>
                  <p>FastAPI enables high-performance Python web APIs with automatic OpenAPI schemas.</p>
                </main>
              </body>
            </html>
            """,
        )

    app, container = _test_app(tmp_path)
    ks: KnowledgeIntelligenceService = container.knowledge_service
    ks._http_transport = httpx.MockTransport(handler)

    original_url = (
        "https://fastapi.example.org/docs/?utm_source=newsletter&topic=async#intro"
    )
    with TestClient(app) as client:
        # 17. Unsafe SSRF URLs rejected (even offline)
        for bad_url in [
            "http://127.0.0.1:8000/v1/info",
            "http://localhost/admin",
            "http://169.254.169.254/latest/meta-data",
            "http://10.0.0.12/internal",
            "file:///etc/passwd",
            "javascript:alert(1)",
        ]:
            rej = client.post("/v1/knowledge/bookmarks", json={"url": bad_url})
            assert rej.status_code == 400, f"Expected SSRF rejection for {bad_url}"

        # 8 & 10. Save URL + extract web content while preserving exact original_url!
        saved = client.post(
            "/v1/knowledge/bookmarks",
            json={
                "url": original_url,
                "collection": "development",
                "project": "jarvis",
                "tags": ["fastapi", "python"],
                "user_notes": "Primary backend reference",
                "fetch": True,
            },
        )
        assert saved.status_code == 201
        payload = saved.json()
        assert payload["created"] is True and payload["duplicate"] is False
        bm = payload["bookmark"]
        assert (
            bm["original_url"] == original_url
        )  # Must NOT be rewritten to canonical_url!
        assert bm["canonical_url"] == "https://fastapi.example.org/docs/canonical"
        assert bm["title"] == "FastAPI Async Documentation"
        assert (
            "First Steps" not in bm["headings"]
            and "FastAPI Core Guide" in bm["headings"]
        )
        assert bm["status"] == "content_indexed"

        # 11. Duplicate detection with tracking params / trailing slash / fragment
        dup = client.post(
            "/v1/knowledge/bookmarks",
            json={
                "url": "https://fastapi.example.org/docs?topic=async&utm_medium=social",
                "collection": "other",
            },
        )
        assert dup.status_code == 201 and dup.json()["duplicate"] is True

        # Restricted / CAPTCHA page fails closed gracefully -> retrieval_failed
        cap = client.post(
            "/v1/knowledge/bookmarks",
            json={"url": "https://fastapi.example.org/captcha-gate", "fetch": True},
        )
        assert cap.json()["bookmark"]["status"] == "retrieval_failed"

        # Redirect to metadata/internal IP blocked by SSRF hop validation -> 400
        redir_ssrf = client.post(
            "/v1/knowledge/bookmarks",
            json={"url": "https://fastapi.example.org/redirect-ssrf", "fetch": True},
        )
        assert redir_ssrf.status_code == 400

        # 9. Collections, tags, metadata editing, unauthorized vs authorized import & export
        assert (
            len(
                client.get(
                    "/v1/knowledge/bookmarks", params={"collection": "development"}
                ).json()["bookmarks"]
            )
            == 1
        )
        assert (
            len(
                client.get("/v1/knowledge/bookmarks", params={"tag": "python"}).json()[
                    "bookmarks"
                ]
            )
            == 1
        )
        assert (
            len(
                client.get(
                    "/v1/knowledge/bookmarks", params={"project": "jarvis"}
                ).json()["bookmarks"]
            )
            == 1
        )

        unauth_imp = client.post(
            "/v1/knowledge/bookmarks/import",
            json={
                "raw_content": '<DT><A HREF="https://python.org">Python</A>',
                "authorized": False,
            },
        )
        assert unauth_imp.status_code == 403

        auth_imp = client.post(
            "/v1/knowledge/bookmarks/import",
            json={
                "raw_content": '<DT><A HREF="https://docs.python.org/3/">Python 3 Docs</A><DT><A HREF="http://127.0.0.1/bad">Bad</A>',
                "authorized": True,
            },
        )
        assert auth_imp.status_code == 200
        assert (
            auth_imp.json()["imported"] == 1 and auth_imp.json()["rejected_unsafe"] == 1
        )
        assert (
            "Python 3 Docs"
            in client.get("/v1/knowledge/bookmarks/export?fmt=html").text
        )

        # 12 & 13 & 14. Full-text, semantic & offline relationship retrieval
        container.connectivity.set_offline_only(True)
        # Cannot refresh remote content when offline_only=True
        off_ref = client.post(f"/v1/knowledge/bookmarks/{bm['id']}/refresh")
        assert off_ref.status_code == 409

        # Offline full-text + semantic + natural question retrieval still works 100%!
        q1 = client.post(
            "/v1/knowledge/ask",
            json={"question": "Find the documentation link I saved for FastAPI"},
        ).json()
        assert any(b["id"] == bm["id"] for b in q1["bookmarks"])

        q2 = client.post(
            "/v1/knowledge/ask",
            json={"question": "Show links related to my Jarvis project"},
        ).json()
        assert any(b["id"] == bm["id"] for b in q2["bookmarks"])

        # Semantic query using terms from extracted body without URL domain words
        sem = client.get(
            "/v1/knowledge/search",
            params={"q": "automatic OpenAPI schemas Python web"},
        ).json()
        assert len(sem["hits"]) >= 1

        # 18. Deletion removes database record + search index chunks + FTS5 entries while keeping audit log!
        bm_id = bm["id"]
        del_res = client.delete(f"/v1/knowledge/bookmarks/{bm_id}")
        assert del_res.status_code == 200 and del_res.json()["deleted"] is True

        post_fts = client.get(
            "/v1/knowledge/search", params={"q": "Dependency Injection"}
        ).json()
        assert not any(h.get("doc_id", "").endswith(bm_id) for h in post_fts["hits"])
        assert not any(b["id"] == bm_id for b in post_fts["bookmarks"])
        audit_events = container.audit_logger.list_events(limit=20)
        assert any(
            "bookmark_delete" in str(ev.get("action_taken", "")) for ev in audit_events
        )
    container.close()


def test_16_19_voice_knowledge_commands_confirm_and_legacy_memory_regression(
    tmp_path: Path,
) -> None:
    app, container = _test_app(tmp_path)
    vc = container.voice_controller

    # 16. Save hyperlink by voice, save project note by voice, search/find/open/summarize & confirm delete
    save_bm = vc.process_transcript(
        "Hey Jarvis, remember this link https://ollama.com/library to my ai bookmarks",
        require_wake=True,
        speak=False,
    )
    assert save_bm["intent"] == "knowledge_save_link"
    assert "ollama.com/library" in save_bm["response"]

    save_note = vc.process_transcript(
        "Jarvis, save this note to my jarvis project: Keep local embeddings lightweight for 8GB RAM",
        require_wake=True,
        speak=False,
    )
    assert save_note["intent"] == "knowledge_save_note"

    find_links = vc.process_transcript(
        "Jarvis, show all links related to Ollama",
        require_wake=True,
        speak=False,
    )
    assert find_links["intent"] == "knowledge_find_links"
    assert len(find_links["data"]["bookmarks"]) >= 1

    kb_search = vc.process_transcript(
        "Jarvis, search my knowledge base for embeddings",
        require_wake=True,
        speak=False,
    )
    assert kb_search["intent"] == "knowledge_search"
    assert len(kb_search["data"]["memories"]) >= 1

    open_last = vc.process_transcript(
        "Jarvis, open my last saved research reference",
        require_wake=True,
        speak=False,
    )
    assert open_last["intent"] == "knowledge_open_last_link"
    assert open_last["ui_action"]["url"] == "https://ollama.com/library"

    sum_art = vc.process_transcript(
        "Jarvis, summarize this saved article Ollama",
        require_wake=True,
        speak=False,
    )
    assert sum_art["intent"] == "knowledge_summarize_article"

    # Destructive voice delete requires explicit confirmation
    req_del = vc.process_transcript(
        "Jarvis, delete bookmark ollama.com",
        require_wake=True,
        speak=False,
    )
    assert req_del["requires_confirmation"] is True
    approval_id = req_del["data"]["approval_id"]
    conf_del = vc.process_transcript(
        f"confirm {approval_id}", require_wake=False, speak=False
    )
    assert conf_del["data"]["deleted"] is True
    assert container.knowledge_service.list_bookmarks() == []

    # 19. Legacy memory API regression checks (`/v1/memory/*` & `/v1/connectors/*`)
    with TestClient(app) as client:
        st = client.post(
            "/v1/memory/store",
            json={"content": "Legacy memory store regression phrase", "source": "cli"},
        )
        assert st.status_code == 200 and st.json()["stored"] is True
        sr = client.get("/v1/memory/search", params={"q": "Legacy memory"})
        assert sr.status_code == 200 and sr.json()["count"] >= 1
        ft = client.post(
            "/v1/memory/facts",
            json={"fact": "Local SQLite stays fast", "trust": "trusted"},
        )
        assert ft.status_code == 201
        assert client.get("/v1/memory/facts").status_code == 200
        assert client.get("/v1/memory/graph").status_code == 200
    container.close()
