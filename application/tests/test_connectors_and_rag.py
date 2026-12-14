"""Phase 4b tests for 27-connector catalog, IngestionPipeline, SyncEngine, and HybridSearch (F027-F029)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import httpx
import pytest
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import ConnectorRegistry
from jarvis.db import DatabaseManager
from jarvis.memory import (
    CONNECTOR_SPECS,
    ArxivConnector,
    BaseConnector,
    FetchBatch,
    GitHubConnector,
    GoogleCalendarConnector,
    HackerNewsConnector,
    HybridSearch,
    IngestionPipeline,
    LocalFolderConnector,
    ObsidianConnector,
    RawDocument,
    RSSConnector,
    SyncEngine,
    WeatherConnector,
    build_oauth_authorize_url,
    ensure_builtin_connectors,
    get_connector_catalog,
)
from pypdf import PdfWriter


def _minimal_pdf_bytes() -> bytes:
    """Create a real blank valid PDF stream using pypdf."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_connector_catalog_and_oauth_url(isolated_jarvis_env: Path) -> None:
    ensure_builtin_connectors()
    assert len(CONNECTOR_SPECS) == 27
    assert len(ConnectorRegistry.keys()) == 27

    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    creds.set_connector_tokens("github", {"token": "ghp_dummy"})
    catalog = get_connector_catalog(creds)
    by_id = {c["id"]: c for c in catalog}
    assert by_id["github"]["configured"] is True
    assert by_id["rss"]["configured"] is True
    assert by_id["gmail"]["configured"] is False

    url = build_oauth_authorize_url(
        "gmail",
        client_id="client-123",
        redirect_uri="http://127.0.0.1:8000/oauth/callback",
        state="st-abc",
    )
    assert "accounts.google.com" in url
    assert "client_id=client-123" in url
    assert "state=st-abc" in url


def test_ingestion_chunking_dedup_and_attachments(
    isolated_jarvis_env: Path, tmp_path: Path
) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    pipe = IngestionPipeline(db.knowledge, isolated_jarvis_env / "attachments", bus=bus)

    try:
        long_text = "\n\n".join(
            [
                f"# Section {i}\n\n" + ("Jarvis retrieves local notes reliably. " * 25)
                for i in range(4)
            ]
        )
        doc = RawDocument(
            source="notes",
            source_id="note-1",
            content=long_text,
            doc_type="markdown",
            title="Architecture Note",
            author="alice",
            attachments=[("diagram.png", "image/png", b"png-bytes-123")],
        )
        r1 = pipe.ingest_document(doc)
        assert r1["status"] == "ingested"
        assert r1["chunks_written"] >= 2
        assert r1["attachments"] == 1

        # Re-ingesting identical content skips writes
        r2 = pipe.ingest_document(doc)
        assert r2["status"] == "unchanged"

        # Binary attachment deduplication
        att2 = pipe.attachments.save("copy.png", b"png-bytes-123")
        assert att2["filename"] == "diagram.png"
        assert len(pipe.attachments.list_attachments()) == 1

        # PDF + HTML ingest
        html_file = tmp_path / "page.html"
        html_file.write_text(
            "<html><script>bad()</script><body><h1>Solar Plan</h1><p>Phase 2</p></body></html>",
            encoding="utf-8",
        )
        r_html = pipe.ingest_file(html_file)
        assert r_html["status"] == "ingested"

        r_pdf = pipe.ingest_bytes("empty.pdf", _minimal_pdf_bytes())
        assert r_pdf["status"] in {"empty", "ingested"}

        assert any(e.event_type == EventType.MEMORY_STORE for e in bus.history())
    finally:
        db.close()


def test_sync_engine_local_connectors_and_watermark_preservation(
    isolated_jarvis_env: Path,
    tmp_path: Path,
) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    pipe = IngestionPipeline(db.knowledge, isolated_jarvis_env / "attachments", bus=bus)
    sync = SyncEngine(db.knowledge, pipe, bus=bus)

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "daily.md").write_text(
        "# Daily\nMet with Bob about #roadmap and #jarvis.", encoding="utf-8"
    )
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "readme.txt").write_text(
        "Quarterly budget targets Q3 revenue milestone.", encoding="utf-8"
    )

    try:
        res_obs = sync.sync_connector(
            ObsidianConnector(), config={"vault_path": str(vault)}
        )
        assert res_obs["status"] == "synced"
        assert res_obs["ingested"] == 1

        # Second run detects unchanged content
        res_obs_2 = sync.sync_connector(
            ObsidianConnector(), config={"vault_path": str(vault)}
        )
        assert res_obs_2["unchanged"] == 1

        res_folder = sync.sync_connector(
            LocalFolderConnector(), config={"path": str(folder)}
        )
        assert res_folder["ingested"] == 1

        # Failing connector sync must NOT erase existing cursor or last_sync!
        before = sync.get_status("obsidian")[0]
        assert before["cursor"] == "1"
        assert before["last_sync"] is not None

        class _BrokenObsidian(BaseConnector):
            connector_id = "obsidian"

            def fetch_documents(self, *, cursor=None, config=None) -> FetchBatch:
                raise RuntimeError("transient read error")

        fail_res = sync.sync_connector(_BrokenObsidian())
        assert fail_res["status"] == "error"
        after = sync.get_status("obsidian")[0]
        assert after["cursor"] == before["cursor"]
        assert after["last_sync"] == before["last_sync"]
        assert "transient read error" in after["error"]
    finally:
        db.close()


def test_remote_connectors_and_hybrid_search(
    isolated_jarvis_env: Path, mock_public_dns: None
) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    pipe = IngestionPipeline(db.knowledge, isolated_jarvis_env / "attachments")
    sync = SyncEngine(db.knowledge, pipe)

    rss_xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel>
      <item><title>Local AI Update</title><link>https://example.org/ai</link>
      <description>Running Qwen models locally with low latency.</description>
      <pubDate>2026-06-01T10:00:00Z</pubDate><guid>rss-1</guid></item>
    </channel></rss>"""

    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2601.0001</id>
        <title>Efficient Memory Indexing</title>
        <summary>Reciprocal rank fusion improves recall.</summary>
        <published>2026-06-02T00:00:00Z</published>
        <author><name>Dr. Alice</name></author>
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "example.org/feed.xml" in url:
            return httpx.Response(200, text=rss_xml)
        if "hn.algolia.com" in url:
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "objectID": "99",
                            "title": "Rust vs Python Agents",
                            "author": "bob",
                            "points": 250,
                        }
                    ]
                },
            )
        if "export.arxiv.org" in url:
            return httpx.Response(200, text=arxiv_xml)
        if "api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {"temperature_2m": 21.5, "time": "2026-06-03T07:00"},
                    "daily": {"temperature_2m_max": [24], "temperature_2m_min": [14]},
                },
            )
        if "api.github.com" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 7,
                        "title": "Support WAL backup",
                        "body": "Snapshot SQLite.",
                        "user": {"login": "alice"},
                        "updated_at": "2026-06-03T08:00:00Z",
                    }
                ],
            )
        if "googleapis.com/calendar" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "ev2",
                            "summary": "Dinner with Alice",
                            "start": {"dateTime": "2026-06-10T19:00:00Z"},
                            "attendees": [{"email": "alice@example.com"}],
                        },
                        {
                            "id": "ev1",
                            "summary": "Morning Standup",
                            "start": {"dateTime": "2026-06-10T09:00:00Z"},
                        },
                    ]
                },
            )
        return httpx.Response(404)

    mock = httpx.MockTransport(handler)
    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    creds.set_connector_tokens("gcalendar", {"access_token": "tok-cal"})

    try:
        # SSRF protection verified in RSS connector
        with pytest.raises(ValueError, match="Blocked RSS URL"):
            RSSConnector(transport=mock).fetch_documents(
                config={"urls": "http://169.254.169.254/latest"}
            )

        assert (
            sync.sync_connector(
                RSSConnector(transport=mock),
                config={"urls": "https://example.org/feed.xml"},
            )["ingested"]
            == 1
        )
        assert (
            sync.sync_connector(
                HackerNewsConnector(transport=mock), config={"query": "agents"}
            )["ingested"]
            == 1
        )
        assert (
            sync.sync_connector(
                ArxivConnector(transport=mock), config={"query": "fusion"}
            )["ingested"]
            == 1
        )
        assert sync.sync_connector(WeatherConnector(transport=mock))["ingested"] == 1
        assert (
            sync.sync_connector(
                GitHubConnector(transport=mock), config={"repo": "org/jarvis"}
            )["ingested"]
            == 1
        )
        assert (
            sync.sync_connector(
                GoogleCalendarConnector(credentials=creds, transport=mock)
            )["ingested"]
            == 2
        )

        # Add conversational email thread chunks for thread hydration verification
        pipe.ingest_document(
            RawDocument(
                source="gmail",
                source_id="m1",
                content="Alice: Can we review the SQLite WAL migration tomorrow?",
                doc_type="email",
                title="WAL Migration",
                author="alice",
                thread_id="th-wal",
                timestamp="2026-06-04T09:00:00Z",
            )
        )
        pipe.ingest_document(
            RawDocument(
                source="gmail",
                source_id="m2",
                content="Bob: Yes, approved SQLite WAL benchmarks look solid.",
                doc_type="email",
                title="Re: WAL Migration",
                author="bob",
                thread_id="th-wal",
                timestamp="2026-06-04T09:30:00Z",
            )
        )

        search = HybridSearch(db.knowledge)
        hits = search.search(
            "SQLite WAL migration", person="alice", include_thread_context=True
        )
        assert len(hits) >= 1
        assert hits[0]["source"] == "gmail"
        assert len(hits[0].get("thread_context", [])) == 1

        # Chronological calendar schedule mode sorts earliest event first
        cal_hits = search.search("", sources=["gcalendar"], chronological=True)
        assert [h["title"] for h in cal_hits] == [
            "Morning Standup",
            "Dinner with Alice",
        ]
    finally:
        db.close()


def test_oauth_token_exchange_and_slack_user_token_validation(
    isolated_jarvis_env: Path, mock_public_dns: None
) -> None:
    from jarvis.memory import exchange_oauth_code, validate_slack_user_token

    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    with pytest.raises(PermissionError, match="xoxp-"):
        validate_slack_user_token("xoxb-bot-token")

    slack_mock = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"ok": True, "user": "alice"})
    )
    info = validate_slack_user_token("xoxp-user-valid", transport=slack_mock)
    assert info["ok"] is True

    with pytest.raises(ValueError, match="Missing OAuth client_id"):
        exchange_oauth_code(
            "gmail",
            code="auth-code-123",
            client_id="",
            client_secret="sec",
            redirect_uri="http://127.0.0.1:8000/cb",
            credentials=creds,
        )

    oauth_mock = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"access_token": "ya29.real", "refresh_token": "1//ref"}
        )
    )
    tokens = exchange_oauth_code(
        "gmail",
        code="auth-code-123",
        client_id="cid",
        client_secret="csec",
        redirect_uri="http://127.0.0.1:8000/cb",
        credentials=creds,
        transport=oauth_mock,
    )
    assert tokens["access_token"] == "ya29.real"
    assert creds.get_connector_tokens("gmail")["access_token"] == "ya29.real"
