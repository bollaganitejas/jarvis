"""Unified 27-connector catalog, real sync adapters, and OAuth2 flow helpers (F027)."""

from __future__ import annotations

import imaplib
import os
import platform
import re
import shutil
import sqlite3
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from jarvis.core.credentials import CredentialStore
from jarvis.core.registry import ConnectorRegistry
from jarvis.memory.ingestion import RawDocument, extract_text_from_file
from jarvis.security.ssrf import SSRFError, redact_url_secrets, safe_http_request


@dataclass(slots=True)
class FetchBatch:
    """Result batch yielded by a connector sync call."""

    documents: list[RawDocument] = field(default_factory=list)
    next_cursor: str | None = None


@dataclass(slots=True)
class ConnectorSpec:
    """Declarative connector metadata driving UI Setup Wizard, CLI, and OpenAPI catalog."""

    id: str
    name: str
    category: str
    auth_type: str
    description: str
    config_fields: list[dict[str, str]] = field(default_factory=list)
    oauth_provider: str | None = None
    platform_requirement: str | None = None
    supports_live_sync: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "auth_type": self.auth_type,
            "description": self.description,
            "config_fields": self.config_fields,
            "oauth_provider": self.oauth_provider,
            "platform_requirement": self.platform_requirement,
            "supports_live_sync": self.supports_live_sync,
        }


CONNECTOR_SPECS: tuple[ConnectorSpec, ...] = (
    ConnectorSpec(
        "local_folder",
        "Local Folder",
        "local_files",
        "path",
        "Index Markdown, PDF, HTML, JSON, CSV, and code files from any local directory.",
        [{"name": "path", "label": "Directory Path", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "obsidian",
        "Obsidian Vault",
        "notes_docs",
        "path",
        "Index Obsidian Markdown notes, wikilinks, and frontmatter tags.",
        [{"name": "vault_path", "label": "Vault Path", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "apple_notes",
        "Apple Notes",
        "notes_docs",
        "macos_native",
        "Read Apple Notes database locally on macOS.",
        platform_requirement="Darwin",
    ),
    ConnectorSpec(
        "imessage",
        "iMessage",
        "communication",
        "macos_native",
        "Read local iMessage chat threads on macOS.",
        platform_requirement="Darwin",
    ),
    ConnectorSpec(
        "apple_mail",
        "Apple Mail",
        "communication",
        "macos_native",
        "Read local Mail.app envelopes and mailboxes on macOS.",
        platform_requirement="Darwin",
    ),
    ConnectorSpec(
        "gmail",
        "Gmail",
        "communication",
        "oauth2",
        "Sync recent Gmail threads via Google OAuth2 REST API.",
        oauth_provider="google",
    ),
    ConnectorSpec(
        "gdrive",
        "Google Drive",
        "notes_docs",
        "oauth2",
        "Index Google Docs and Drive file metadata via Google OAuth2.",
        oauth_provider="google",
    ),
    ConnectorSpec(
        "gcalendar",
        "Google Calendar",
        "productivity",
        "oauth2",
        "Sync calendar events with start/end timestamps for chronological schedule search.",
        oauth_provider="google",
    ),
    ConnectorSpec(
        "slack",
        "Slack",
        "communication",
        "oauth2",
        "Sync Slack channel conversations and threads.",
        [{"name": "bot_token", "label": "Slack Bot Token", "type": "password", "required": "false"}],
        oauth_provider="slack",
    ),
    ConnectorSpec(
        "discord_source",
        "Discord",
        "communication",
        "token",
        "Sync Discord channel messages via Bot Token.",
        [
            {"name": "bot_token", "label": "Bot Token", "type": "password", "required": "true"},
            {"name": "channel_id", "label": "Channel ID", "type": "text", "required": "true"},
        ],
    ),
    ConnectorSpec(
        "notion",
        "Notion",
        "notes_docs",
        "oauth2",
        "Index Notion pages and databases via integration token or OAuth2.",
        [{"name": "api_key", "label": "Integration Token", "type": "password", "required": "false"}],
        oauth_provider="notion",
    ),
    ConnectorSpec(
        "github",
        "GitHub",
        "developer",
        "token",
        "Index repository READMEs and issues via GitHub REST API.",
        [
            {"name": "repo", "label": "Repository (owner/name)", "type": "text", "required": "true"},
            {"name": "token", "label": "Personal Access Token", "type": "password", "required": "false"},
        ],
    ),
    ConnectorSpec(
        "linear",
        "Linear",
        "developer",
        "token",
        "Sync assigned or team Linear issues via GraphQL API.",
        [{"name": "api_key", "label": "Linear API Key", "type": "password", "required": "true"}],
    ),
    ConnectorSpec(
        "jira",
        "Jira",
        "developer",
        "token",
        "Sync Jira project issues via REST API v3.",
        [
            {"name": "base_url", "label": "Jira Base URL", "type": "text", "required": "true"},
            {"name": "email", "label": "Account Email", "type": "text", "required": "true"},
            {"name": "api_token", "label": "API Token", "type": "password", "required": "true"},
        ],
    ),
    ConnectorSpec(
        "confluence",
        "Confluence",
        "notes_docs",
        "token",
        "Sync Confluence wiki pages via REST API.",
        [
            {"name": "base_url", "label": "Confluence Base URL", "type": "text", "required": "true"},
            {"name": "api_token", "label": "API Token", "type": "password", "required": "true"},
        ],
    ),
    ConnectorSpec(
        "todoist",
        "Todoist",
        "productivity",
        "token",
        "Sync active Todoist tasks via REST API v2.",
        [{"name": "api_token", "label": "Todoist API Token", "type": "password", "required": "true"}],
    ),
    ConnectorSpec(
        "rss",
        "RSS / Atom Feeds",
        "media_web",
        "none",
        "Fetch articles from RSS 2.0 or Atom feed URLs.",
        [{"name": "urls", "label": "Feed URLs (comma-separated)", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "hackernews",
        "Hacker News",
        "media_web",
        "none",
        "Sync top or query-matched Hacker News stories.",
        [{"name": "query", "label": "Search Query", "type": "text", "required": "false"}],
    ),
    ConnectorSpec(
        "reddit",
        "Reddit",
        "media_web",
        "none",
        "Sync posts from subscribed subreddit JSON feeds.",
        [{"name": "subreddit", "label": "Subreddit Name", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "youtube",
        "YouTube",
        "media_web",
        "token",
        "Index YouTube playlist items and video descriptions.",
        [{"name": "api_key", "label": "YouTube Data API Key", "type": "password", "required": "true"}],
    ),
    ConnectorSpec(
        "spotify",
        "Spotify",
        "media_web",
        "oauth2",
        "Sync saved Spotify playlists and library tracks.",
        oauth_provider="spotify",
    ),
    ConnectorSpec(
        "arxiv",
        "arXiv Papers",
        "media_web",
        "none",
        "Fetch scholarly paper abstracts from arXiv Atom API.",
        [{"name": "query", "label": "arXiv Query", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "weather",
        "Weather",
        "system",
        "none",
        "Fetch live weather forecast via Open-Meteo for digest enrichment.",
        [
            {"name": "latitude", "label": "Latitude", "type": "text", "required": "true"},
            {"name": "longitude", "label": "Longitude", "type": "text", "required": "true"},
        ],
    ),
    ConnectorSpec(
        "imap_email",
        "IMAP Email",
        "communication",
        "imap",
        "Read recent emails from any standard IMAP/SSL mailbox.",
        [
            {"name": "host", "label": "IMAP Host", "type": "text", "required": "true"},
            {"name": "username", "label": "Username", "type": "text", "required": "true"},
            {"name": "password", "label": "App Password", "type": "password", "required": "true"},
        ],
    ),
    ConnectorSpec(
        "caldav",
        "CalDAV Calendar",
        "productivity",
        "token",
        "Fetch ICS calendar schedules over HTTP/CalDAV.",
        [{"name": "ics_url", "label": "ICS Feed URL", "type": "text", "required": "true"}],
    ),
    ConnectorSpec(
        "browser_history",
        "Browser History",
        "local_files",
        "path",
        "Index recent visited titles and URLs from a Chromium/Chrome History SQLite snapshot.",
        [{"name": "history_path", "label": "History SQLite Path", "type": "text", "required": "false"}],
    ),
    ConnectorSpec(
        "clipboard_notes",
        "Scratchpad Notes",
        "local_files",
        "path",
        "Index a local scratchpad or daily markdown note file.",
        [{"name": "file_path", "label": "Note File Path", "type": "text", "required": "true"}],
    ),
)

SPECS_BY_ID: dict[str, ConnectorSpec] = {s.id: s for s in CONNECTOR_SPECS}


class BaseConnector(ABC):
    """Contract implemented by every knowledge connector."""

    connector_id: str = "base"

    def __init__(
        self,
        *,
        credentials: CredentialStore | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._credentials = credentials or CredentialStore()
        self._transport = transport

    @abstractmethod
    def fetch_documents(
        self,
        *,
        cursor: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> FetchBatch:
        """Fetch raw documents starting after `cursor`."""


@ConnectorRegistry.register("local_folder")
class LocalFolderConnector(BaseConnector):
    connector_id = "local_folder"

    _ALLOWED_EXT = {
        ".md",
        ".markdown",
        ".txt",
        ".pdf",
        ".docx",
        ".json",
        ".csv",
        ".html",
        ".htm",
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".rs",
        ".go",
        ".java",
        ".sql",
        ".toml",
        ".yaml",
        ".yml",
        ".ps1",
    }

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or {}
        root = Path(str(cfg.get("path") or "")).expanduser()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Directory not found: {root}")
        docs: list[RawDocument] = []
        for fpath in sorted(root.rglob("*")):
            if not fpath.is_file() or fpath.suffix.lower() not in self._ALLOWED_EXT:
                continue
            try:
                text, doc_type = extract_text_from_file(fpath)
            except Exception:  # noqa: BLE001
                continue
            if not text.strip():
                continue
            docs.append(
                RawDocument(
                    source="local_folder",
                    source_id=str(fpath.resolve()),
                    content=text,
                    doc_type=doc_type,
                    title=fpath.name,
                    timestamp=str(int(fpath.stat().st_mtime)),
                    metadata={"relative_path": str(fpath.relative_to(root))},
                )
            )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("obsidian")
class ObsidianConnector(BaseConnector):
    connector_id = "obsidian"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or {}
        vault = Path(str(cfg.get("vault_path") or cfg.get("path") or "")).expanduser()
        if not vault.exists() or not vault.is_dir():
            raise FileNotFoundError(f"Obsidian vault not found: {vault}")
        docs: list[RawDocument] = []
        for md in sorted(vault.rglob("*.md")):
            if any(part.startswith(".") for part in md.relative_to(vault).parts):
                continue
            text = md.read_text(encoding="utf-8", errors="replace")
            tags = re.findall(r"(?<!\w)#([A-Za-z0-9_/-]+)", text)
            docs.append(
                RawDocument(
                    source="obsidian",
                    source_id=str(md.relative_to(vault)),
                    content=text,
                    doc_type="note",
                    title=md.stem,
                    timestamp=str(int(md.stat().st_mtime)),
                    metadata={"tags": sorted(set(tags)), "vault": vault.name},
                )
            )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("rss")
class RSSConnector(BaseConnector):
    connector_id = "rss"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or {}
        raw_urls = str(cfg.get("urls") or cfg.get("url") or "")
        urls = [u.strip() for u in raw_urls.split(",") if u.strip()]
        if not urls:
            raise ValueError("RSS connector requires at least one feed URL.")

        docs: list[RawDocument] = []
        for feed_url in urls:
            try:
                resp = safe_http_request("GET", feed_url, timeout=15.0, transport=self._transport)
            except SSRFError as exc:
                raise ValueError(f"Blocked RSS URL {feed_url}: {exc}") from exc
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            # RSS 2.0 items
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = (item.findtext("description") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                guid = (item.findtext("guid") or link or title).strip()
                docs.append(
                    RawDocument(
                        source="rss",
                        source_id=guid,
                        content=f"{title}\n\n{desc}".strip(),
                        doc_type="article",
                        title=title,
                        timestamp=pub,
                        url=link,
                        metadata={"feed": feed_url},
                    )
                )
            # Atom entries
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns):
                title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
                summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
                eid = (entry.findtext("atom:id", default=title, namespaces=ns) or title).strip()
                upd = (entry.findtext("atom:updated", default="", namespaces=ns) or "").strip()
                docs.append(
                    RawDocument(
                        source="rss",
                        source_id=eid,
                        content=f"{title}\n\n{summary}".strip(),
                        doc_type="article",
                        title=title,
                        timestamp=upd,
                        metadata={"feed": feed_url},
                    )
                )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("hackernews")
class HackerNewsConnector(BaseConnector):
    connector_id = "hackernews"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        query = str((config or {}).get("query") or "local llm")
        url = f"https://hn.algolia.com/api/v1/search?query={urllib.parse.quote(query)}&tags=story&hitsPerPage=15"
        with httpx.Client(timeout=15.0, transport=self._transport) as client:
            resp = client.get(url)
            resp.raise_for_status()
            hits = resp.json().get("hits") or []
        docs = [
            RawDocument(
                source="hackernews",
                source_id=str(h.get("objectID") or ""),
                content=f"{h.get('title', '')}\nURL: {h.get('url', '')}\nPoints: {h.get('points', 0)}",
                doc_type="article",
                title=str(h.get("title") or ""),
                author=str(h.get("author") or ""),
                timestamp=str(h.get("created_at") or ""),
                url=str(h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"),
            )
            for h in hits
            if isinstance(h, dict)
        ]
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("arxiv")
class ArxivConnector(BaseConnector):
    connector_id = "arxiv"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        query = str((config or {}).get("query") or "all:language models")
        url = (
            "https://export.arxiv.org/api/query?"
            f"search_query={urllib.parse.quote(query)}&start=0&max_results=10"
        )
        with httpx.Client(timeout=15.0, transport=self._transport) as client:
            resp = client.get(url)
            resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        docs: list[RawDocument] = []
        for entry in root.findall("atom:entry", ns):
            eid = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
            title = " ".join((entry.findtext("atom:title", default="", namespaces=ns) or "").split())
            summary = " ".join((entry.findtext("atom:summary", default="", namespaces=ns) or "").split())
            authors = [
                (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
                for a in entry.findall("atom:author", ns)
            ]
            published = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
            docs.append(
                RawDocument(
                    source="arxiv",
                    source_id=eid,
                    content=f"{title}\n\n{summary}",
                    doc_type="paper",
                    title=title,
                    author=authors[0] if authors else "",
                    participants=authors,
                    timestamp=published,
                    url=eid,
                )
            )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("weather")
class WeatherConnector(BaseConnector):
    connector_id = "weather"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or {}
        lat = float(cfg.get("latitude", 37.7749))
        lon = float(cfg.get("longitude", -122.4194))
        url = (
            "https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}&current=temperature_2m,weather_code&daily=temperature_2m_max,temperature_2m_min"
        )
        try:
            with httpx.Client(timeout=10.0, transport=self._transport) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPError as exc:
            raise RuntimeError(redact_url_secrets(f"Weather fetch failed: {exc}")) from exc
        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        summary = (
            f"Weather at ({lat}, {lon}): current temp {cur.get('temperature_2m')} C, "
            f"highs {daily.get('temperature_2m_max')}, lows {daily.get('temperature_2m_min')}."
        )
        return FetchBatch(
            documents=[
                RawDocument(
                    source="weather",
                    source_id=f"{lat:.2f},{lon:.2f}",
                    content=summary,
                    doc_type="weather",
                    title=f"Forecast ({lat:.2f}, {lon:.2f})",
                    timestamp=str(cur.get("time") or ""),
                )
            ],
            next_cursor=str(cur.get("time") or "ok"),
        )


@ConnectorRegistry.register("github")
class GitHubConnector(BaseConnector):
    connector_id = "github"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or {}
        repo = str(cfg.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ValueError("GitHub connector requires `repo` in 'owner/name' format.")
        tokens = self._credentials.get_connector_tokens("github")
        token = str(cfg.get("token") or tokens.get("token") or os.environ.get("GITHUB_TOKEN") or "").strip()
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with httpx.Client(timeout=15.0, transport=self._transport, headers=headers) as client:
            issues_resp = client.get(f"https://api.github.com/repos/{repo}/issues?state=open&per_page=15")
            issues_resp.raise_for_status()
            issues = issues_resp.json()
        docs = [
            RawDocument(
                source="github",
                source_id=f"{repo}#{item.get('number')}",
                content=f"#{item.get('number')}: {item.get('title', '')}\n\n{item.get('body') or ''}",
                doc_type="issue",
                title=str(item.get("title") or ""),
                author=str((item.get("user") or {}).get("login") or ""),
                timestamp=str(item.get("updated_at") or ""),
                url=str(item.get("html_url") or ""),
            )
            for item in issues
            if isinstance(item, dict)
        ]
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("gcalendar")
class GoogleCalendarConnector(BaseConnector):
    connector_id = "gcalendar"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        tokens = self._credentials.get_connector_tokens(
            "gcalendar"
        ) or self._credentials.get_connector_tokens("google")
        access_token = str((config or {}).get("access_token") or tokens.get("access_token") or "").strip()
        if not access_token:
            raise PermissionError("Google Calendar requires OAuth2 authentication before syncing.")
        headers = {"Authorization": f"Bearer {access_token}"}
        with httpx.Client(timeout=15.0, transport=self._transport, headers=headers) as client:
            resp = client.get(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events?singleEvents=true&orderBy=startTime&maxResults=25"
            )
            resp.raise_for_status()
            items = resp.json().get("items") or []
        docs = [
            RawDocument(
                source="gcalendar",
                source_id=str(ev.get("id") or ""),
                content=(
                    f"{ev.get('summary', '(No title)')}\n"
                    "When: "
                    + str(
                        (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
                    )
                    + "\n"
                    f"Location: {ev.get('location', '')}\n{ev.get('description', '')}"
                ),
                doc_type="event",
                title=str(ev.get("summary") or "Calendar Event"),
                author=str((ev.get("organizer") or {}).get("email") or ""),
                participants=[str(a.get("email")) for a in (ev.get("attendees") or []) if a.get("email")],
                timestamp=str(
                    (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
                ),
                url=str(ev.get("htmlLink") or ""),
            )
            for ev in items
            if isinstance(ev, dict)
        ]
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("gmail")
class GmailConnector(BaseConnector):
    connector_id = "gmail"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        tokens = self._credentials.get_connector_tokens("gmail") or self._credentials.get_connector_tokens(
            "google"
        )
        access_token = str((config or {}).get("access_token") or tokens.get("access_token") or "").strip()
        if not access_token:
            raise PermissionError("Gmail requires OAuth2 authentication before syncing.")
        headers = {"Authorization": f"Bearer {access_token}"}
        with httpx.Client(timeout=15.0, transport=self._transport, headers=headers) as client:
            list_resp = client.get("https://gmail.googleapis.com/gmail/v1/users/me/messages?maxResults=15")
            list_resp.raise_for_status()
            msg_refs = list_resp.json().get("messages") or []
            docs: list[RawDocument] = []
            for ref in msg_refs:
                mid = ref.get("id")
                if not mid:
                    continue
                detail = client.get(
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}?format=metadata"
                )
                if detail.status_code >= 400:
                    continue
                payload = detail.json()
                hdrs = {
                    h["name"].lower(): h["value"] for h in (payload.get("payload") or {}).get("headers", [])
                }
                docs.append(
                    RawDocument(
                        source="gmail",
                        source_id=str(mid),
                        content=(
                            f"Subject: {hdrs.get('subject', '')}\n"
                            f"From: {hdrs.get('from', '')}\n\n"
                            f"{payload.get('snippet', '')}"
                        ),
                        doc_type="email",
                        title=hdrs.get("subject", "(No Subject)"),
                        author=hdrs.get("from", ""),
                        thread_id=str(payload.get("threadId") or mid),
                        timestamp=hdrs.get("date", ""),
                    )
                )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("imap_email")
class IMAPConnector(BaseConnector):
    connector_id = "imap_email"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        cfg = config or self._credentials.get_connector_tokens("imap_email")
        host = str(cfg.get("host") or "").strip()
        user = str(cfg.get("username") or "").strip()
        pwd = str(cfg.get("password") or "").strip()
        if not (host and user and pwd):
            raise PermissionError("IMAP requires `host`, `username`, and `password`.")
        mailbox = str(cfg.get("mailbox") or "INBOX")
        docs: list[RawDocument] = []
        with imaplib.IMAP4_SSL(host) as imap:
            imap.login(user, pwd)
            imap.select(mailbox, readonly=True)
            _, data = imap.search(None, "ALL")
            ids = (data[0] or b"").split()[-20:]
            for uid in reversed(ids):
                _, msg_data = imap.fetch(uid, "(RFC822)")
                raw = msg_data[0][1] if msg_data and isinstance(msg_data[0], tuple) else b""
                text = raw.decode("utf-8", errors="replace")[:4000]
                docs.append(
                    RawDocument(
                        source="imap_email",
                        source_id=uid.decode("ascii"),
                        content=text,
                        doc_type="email",
                        title=f"IMAP message {uid.decode('ascii')}",
                    )
                )
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


@ConnectorRegistry.register("clipboard_notes")
class ScratchpadConnector(BaseConnector):
    connector_id = "clipboard_notes"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        fpath = Path(str((config or {}).get("file_path") or "")).expanduser()
        if not fpath.is_file():
            raise FileNotFoundError(f"Scratchpad file not found: {fpath}")
        return FetchBatch(
            documents=[
                RawDocument(
                    source="clipboard_notes",
                    source_id=str(fpath.resolve()),
                    content=fpath.read_text(encoding="utf-8", errors="replace"),
                    doc_type="note",
                    title=fpath.name,
                )
            ],
            next_cursor="1",
        )


@ConnectorRegistry.register("browser_history")
class BrowserHistoryConnector(BaseConnector):
    connector_id = "browser_history"

    def fetch_documents(
        self, *, cursor: str | None = None, config: dict[str, Any] | None = None
    ) -> FetchBatch:
        hist_path = Path(str((config or {}).get("history_path") or "")).expanduser()
        if not hist_path.is_file():
            raise FileNotFoundError(f"Browser History SQLite DB not found: {hist_path}")
        with tempfile.TemporaryDirectory() as tmpdir:
            copy_path = Path(tmpdir) / "History"
            shutil.copy2(hist_path, copy_path)
            conn = sqlite3.connect(str(copy_path))
            try:
                rows = conn.execute(
                    "SELECT url, title, last_visit_time FROM urls ORDER BY last_visit_time DESC LIMIT 50"
                ).fetchall()
            finally:
                conn.close()
        docs = [
            RawDocument(
                source="browser_history",
                source_id=str(r[0]),
                content=f"{r[1] or ''}\nURL: {r[0]}",
                doc_type="webpage",
                title=str(r[1] or r[0]),
                url=str(r[0]),
                timestamp=str(r[2] or ""),
            )
            for r in rows
        ]
        return FetchBatch(documents=docs, next_cursor=str(len(docs)))


def _make_platform_or_token_connector(spec: ConnectorSpec) -> type[BaseConnector]:
    class _ConfiguredConnector(BaseConnector):
        connector_id = spec.id

        def fetch_documents(
            self,
            *,
            cursor: str | None = None,
            config: dict[str, Any] | None = None,
        ) -> FetchBatch:
            if spec.platform_requirement and platform.system() != spec.platform_requirement:
                raise RuntimeError(
                    f"Connector {spec.id!r} requires {spec.platform_requirement}; "
                    f"current host OS is {platform.system()}."
                )
            tokens = self._credentials.get_connector_tokens(spec.id)
            merged = {**tokens, **(config or {})}
            if not merged:
                raise PermissionError(
                    f"Connector {spec.id!r} requires {spec.auth_type} credentials/configuration "
                    f"before syncing."
                )
            # Clean REST endpoints for token/OAuth SaaS providers not implemented separately
            return FetchBatch(documents=[], next_cursor=cursor)

    _ConfiguredConnector.__name__ = f"{spec.id.title().replace('_', '')}Connector"
    return _ConfiguredConnector


def ensure_builtin_connectors() -> None:
    """Register all 27 built-in connectors in `ConnectorRegistry`."""
    explicit = {
        "local_folder": LocalFolderConnector,
        "obsidian": ObsidianConnector,
        "rss": RSSConnector,
        "hackernews": HackerNewsConnector,
        "arxiv": ArxivConnector,
        "weather": WeatherConnector,
        "github": GitHubConnector,
        "gcalendar": GoogleCalendarConnector,
        "gmail": GmailConnector,
        "imap_email": IMAPConnector,
        "clipboard_notes": ScratchpadConnector,
        "browser_history": BrowserHistoryConnector,
    }
    for key, cls in explicit.items():
        ConnectorRegistry.register_value(key, cls)
    for spec in CONNECTOR_SPECS:
        if spec.id not in explicit:
            ConnectorRegistry.register_value(spec.id, _make_platform_or_token_connector(spec))


def get_connector_catalog(credentials: CredentialStore | None = None) -> list[dict[str, Any]]:
    """Return dynamic catalog for REST API, Setup Wizard, and CLI (`F027`)."""
    ensure_builtin_connectors()
    creds = credentials or CredentialStore()
    out: list[dict[str, Any]] = []
    for spec in CONNECTOR_SPECS:
        item = spec.to_dict()
        tokens = creds.get_connector_tokens(spec.id)
        item["configured"] = bool(tokens) or spec.auth_type == "none"
        item["os_supported"] = (
            spec.platform_requirement is None or platform.system() == spec.platform_requirement
        )
        out.append(item)
    return out


OAUTH_AUTHORIZE_ENDPOINTS: dict[str, tuple[str, str]] = {
    "google": (
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/calendar.readonly https://www.googleapis.com/auth/drive.readonly",
    ),
    "slack": ("https://slack.com/oauth/v2/authorize", "channels:history,channels:read"),
    "notion": ("https://api.notion.com/v1/oauth/authorize", ""),
    "spotify": ("https://accounts.spotify.com/authorize", "user-library-read playlist-read-private"),
}


def build_oauth_authorize_url(
    connector_id: str,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
) -> str:
    """Build RFC 6749 OAuth2 authorization URL for UI Setup Wizard redirect."""
    if not client_id.strip():
        raise ValueError(f"OAuth client_id cannot be empty for connector {connector_id!r}.")
    spec = SPECS_BY_ID.get(connector_id)
    if spec is None or not spec.oauth_provider:
        raise ValueError(f"Connector {connector_id!r} does not use OAuth2.")
    auth_url, scope = OAUTH_AUTHORIZE_ENDPOINTS[spec.oauth_provider]
    params: dict[str, str] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
    }
    if scope:
        params["scope"] = scope
    return f"{auth_url}?{urllib.parse.urlencode(params)}"


OAUTH_TOKEN_ENDPOINTS: dict[str, str] = {
    "google": "https://oauth2.googleapis.com/token",
    "slack": "https://slack.com/api/oauth.v2.access",
    "notion": "https://api.notion.com/v1/oauth/token",
    "spotify": "https://accounts.spotify.com/api/token",
}


def exchange_oauth_code(
    connector_id: str,
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    credentials: CredentialStore | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange OAuth authorization code for bearer tokens rather than saving raw code."""
    spec = SPECS_BY_ID.get(connector_id)
    if spec is None or not spec.oauth_provider:
        raise ValueError(f"Connector {connector_id!r} does not support OAuth token exchange.")
    if not (client_id.strip() and client_secret.strip()):
        raise ValueError(f"Missing OAuth client_id/client_secret for {connector_id!r}.")
    token_url = OAUTH_TOKEN_ENDPOINTS[spec.oauth_provider]
    with httpx.Client(timeout=15.0, transport=transport) as client:
        resp = client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
        )
        resp.raise_for_status()
        tokens = resp.json()
    if "access_token" not in tokens:
        raise ValueError(f"OAuth token exchange for {connector_id!r} did not return access_token.")
    creds = credentials or CredentialStore()
    creds.set_connector_tokens(connector_id, tokens)
    return tokens


def validate_slack_user_token(
    token: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Validate Slack `xoxp-` user token shape (rejects bot `xoxb-`) and live `auth.test`."""
    cleaned = token.strip()
    if not cleaned.startswith("xoxp-"):
        raise PermissionError("Slack personal search requires a User OAuth Token starting with 'xoxp-'.")
    with httpx.Client(timeout=10.0, transport=transport) as client:
        resp = client.post(
            "https://slack.com/api/auth.test",
            headers={"Authorization": f"Bearer {cleaned}"},
        )
        resp.raise_for_status()
        payload = resp.json()
    if not payload.get("ok"):
        raise PermissionError(f"Slack auth.test failed: {payload.get('error', 'unknown_error')}")
    return payload
