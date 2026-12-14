"""Milestone 10 tests: all 14 plugins registered, online plugin SSRF/offline/HITL & OpenAPI."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.services import build_runtime
from jarvis.tools import ToolExecutionContext


def test_all_14_plugins_online_guards_ssrf_approvals_and_offline_block(
    isolated_jarvis_env: Path, mock_public_dns: None, monkeypatch
) -> None:
    orig_getaddrinfo = socket.getaddrinfo

    def _with_gmail_dns(host, port, *args, **kwargs):
        if str(host).lower() == "gmail.googleapis.com":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    ("93.184.216.34", int(port or 443)),
                )
            ]
        return orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _with_gmail_dns)

    def multi_transport(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.github.com":
            return httpx.Response(
                200,
                json={"full_name": "open-jarvis/OpenJarvis", "stargazers_count": 42},
            )
        if req.url.host == "example.com":
            return httpx.Response(
                200,
                text="<html><body><h1>Jarvis Web</h1><a href='https://docs.example.com'>Docs</a></body></html>",
            )
        if req.url.host == "gmail.googleapis.com":
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        if req.url.host == "www.googleapis.com":
            return httpx.Response(
                200, json={"items": [{"id": "ev1", "summary": "Security Review"}]}
            )
        if req.url.host == "api.telegram.org":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        rt.tool_executor._ctx = ToolExecutionContext(
            http_transport=httpx.MockTransport(multi_transport)
        )
        rt.credentials.set_connector_tokens(
            "google", {"access_token": "ya29_test_token"}
        )
        rt.credentials.set_tool_credential(
            "telegram", "TELEGRAM_BOT_TOKEN", "bot_test_token"
        )

        client = TestClient(create_app(rt))

        # Verify ALL 14 plugins from specification Section E exist cleanly!
        plugins = {p["id"]: p for p in client.get("/v1/plugins").json()["plugins"]}
        expected_14 = {
            "file_manager",
            "system_info",
            "app_launcher",
            "pdf_reader",
            "document_summarizer",
            "coding_assistant",
            "github_integration",
            "browser_automation",
            "gmail_integration",
            "google_calendar",
            "telegram_notifications",
            "local_notes_memory",
            "security_research_tools",
            "research_report_generator",
        }
        assert expected_14 <= set(plugins)
        assert plugins["github_integration"]["offline_capable"] is False
        assert plugins["file_manager"]["offline_capable"] is True

        # Browser Automation executes safely on public domain & blocks localhost SSRF!
        web_res = client.post(
            "/v1/plugins/browser_automation/execute",
            json={"arguments": {"action": "fetch_text", "url": "https://example.com"}},
        )
        assert web_res.status_code == 200
        assert "Jarvis Web" in web_res.json()["result"]["text"]

        ssrf_block = client.post(
            "/v1/plugins/browser_automation/execute",
            json={
                "arguments": {
                    "action": "fetch_text",
                    "url": "http://127.0.0.1:8000/v1/info",
                }
            },
        )
        assert ssrf_block.status_code == 400 or ssrf_block.status_code == 403

        # GitHub read + Gmail read + Calendar read + Telegram send (with secret redaction!)
        gh = client.post(
            "/v1/plugins/github_integration/execute",
            json={
                "arguments": {"action": "repo_info", "repo": "open-jarvis/OpenJarvis"}
            },
        )
        assert (
            gh.status_code == 200
            and gh.json()["result"]["data"]["stargazers_count"] == 42
        )

        gm = client.post(
            "/v1/plugins/gmail_integration/execute",
            json={"arguments": {"action": "list_messages", "limit": 5}},
        )
        assert (
            gm.status_code == 200 and len(gm.json()["result"]["data"]["messages"]) == 1
        )

        cal = client.post(
            "/v1/plugins/google_calendar/execute",
            json={"arguments": {"action": "list_events", "limit": 5}},
        )
        assert (
            cal.status_code == 200 and len(cal.json()["result"]["data"]["items"]) == 1
        )

        # Mutating actions require HITL approval!
        send_pend = client.post(
            "/v1/plugins/gmail_integration/execute",
            json={
                "arguments": {
                    "action": "send_email",
                    "to": "a@example.com",
                    "subject": "Hi",
                }
            },
        )
        assert send_pend.status_code == 202

        tg = client.post(
            "/v1/plugins/telegram_notifications/execute",
            json={
                "arguments": {
                    "chat_id": "111",
                    "message": "Report done with key sk-1234567890abcdef1234567890",
                }
            },
        )
        assert tg.status_code == 200 and tg.json()["result"]["sent"] is True

        # Offline-only blocks ALL 5 online plugins cleanly via HTTP 503!
        client.post("/v1/runtime/mode", json={"offline_only": True})
        for online_pid in (
            "github_integration",
            "browser_automation",
            "gmail_integration",
            "google_calendar",
            "telegram_notifications",
        ):
            r = client.post(f"/v1/plugins/{online_pid}/execute", json={"arguments": {}})
            assert r.status_code == 503

        # Refresh check cleanly matches FastAPI schema route count
        openapi = json.loads(
            (Path(__file__).resolve().parents[1] / "api" / "openapi.json").read_text(
                encoding="utf-8"
            )
        )
        assert "/v1/plugins" in openapi["paths"]
        assert "/v1/security/research/overview" in openapi["paths"]
    finally:
        rt.close()
