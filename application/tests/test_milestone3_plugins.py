"""Milestone 3 tests: extensible PluginManager, Marketplace API, policy enforcement & 7 offline plugins."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.config import JarvisConfig
from jarvis.core.events import EventType
from jarvis.engines import OllamaEngine
from jarvis.engines.routing import OfflineModeError
from jarvis.plugins import (
    PluginDefinition,
    PluginDisabledError,
    PluginManifest,
    PluginPermissionError,
)
from jarvis.security import Capability
from jarvis.services import build_runtime


def _minimal_pdf_with_text(text: str) -> bytes:
    """Create a valid minimal single-page uncompressed PDF containing extractable text."""
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET\n".encode("latin1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"endstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def test_offline_plugins_execution_schema_approval_and_audit(
    isolated_jarvis_env: Path, tmp_path: Path
) -> None:
    cfg = JarvisConfig()
    cfg.tools.allowed_dirs = [str(tmp_path)]
    cfg.intelligence.offline_only = True

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Offline review OK"},
                },
            )
        return httpx.Response(404)

    rt = build_runtime(
        config=cfg,
        home=isolated_jarvis_env,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: False,
    )
    try:
        plugin_events = []
        rt.bus.subscribe(
            EventType.PLUGIN_EXECUTED, lambda ev: plugin_events.append(ev.data)
        )

        client = TestClient(create_app(rt))

        listing = client.get("/v1/plugins")
        assert listing.status_code == 200
        ids = {p["id"] for p in listing.json()["plugins"]}
        assert {
            "file_manager",
            "system_info",
            "app_launcher",
            "pdf_reader",
            "document_summarizer",
            "coding_assistant",
            "local_notes_memory",
        } <= ids

        # 1. System Info
        sys_res = client.post("/v1/plugins/system_info/execute", json={"arguments": {}})
        assert sys_res.status_code == 200
        assert sys_res.json()["result"]["runtime_status"]["offline_only"] is True

        # 2. Local Notes & Memory
        add_note = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={
                "arguments": {
                    "action": "add_note",
                    "content": "Offline architecture verified",
                }
            },
        )
        assert add_note.status_code == 200
        search_note = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={"arguments": {"action": "search_notes", "query": "architecture"}},
        )
        assert search_note.status_code == 200
        assert any(
            "Offline architecture" in item["content"]
            for item in search_note.json()["result"]["items"]
        )

        # 3. File Manager write requires HITL approval -> approve -> execute -> read -> delete requires HITL
        target_file = tmp_path / "demo.txt"
        write_pending = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {
                    "action": "write",
                    "path": str(target_file),
                    "content": "hello plugin",
                }
            },
        )
        assert write_pending.status_code == 202
        approval_id = write_pending.json()["approval_id"]
        assert (
            client.post(
                f"/v1/approvals/{approval_id}/resolve", json={"approve": True}
            ).status_code
            == 200
        )

        write_ok = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {
                    "action": "write",
                    "path": str(target_file),
                    "content": "hello plugin",
                },
                "approved_id": approval_id,
            },
        )
        assert (
            write_ok.status_code == 200
            and target_file.read_text(encoding="utf-8") == "hello plugin"
        )

        read_ok = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "read", "path": str(target_file)}},
        )
        assert (
            read_ok.status_code == 200
            and "hello plugin" in read_ok.json()["result"]["output"]
        )

        # File outside allowed dirs is rejected cleanly!
        outside = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {
                    "action": "read",
                    "path": str(isolated_jarvis_env / "credentials.json"),
                }
            },
        )
        assert outside.status_code == 403

        # 4. PDF Reader + Document Summarizer work offline cleanly
        pdf_path = tmp_path / "brief.pdf"
        pdf_path.write_bytes(
            _minimal_pdf_with_text("Jarvis local-first PDF extraction works cleanly.")
        )
        pdf_res = client.post(
            "/v1/plugins/pdf_reader/execute",
            json={"arguments": {"path": str(pdf_path)}},
        )
        assert pdf_res.status_code == 200
        assert "local-first PDF extraction" in pdf_res.json()["result"]["text"]

        sum_res = client.post(
            "/v1/plugins/document_summarizer/execute",
            json={
                "arguments": {
                    "text": (
                        "Jarvis prioritizes privacy with local models. "
                        "OpenWakeWord detects the wake phrase offline. "
                        "Plugins follow strict capability checks."
                    ),
                    "max_sentences": 2,
                }
            },
        )
        assert sum_res.status_code == 200
        assert sum_res.json()["result"]["method"] == "extractive_offline"

        # 5. Coding Assistant works cleanly offline
        code_res = client.post(
            "/v1/plugins/coding_assistant/execute",
            json={
                "arguments": {"task": "review", "code": "def add(a, b): return a + b"}
            },
        )
        assert code_res.status_code == 200
        assert "Offline review OK" in code_res.json()["result"]["analysis"]

        # 6. App Launcher enforces HITL approval AND rejects non-allowlisted executables!
        app_pending = client.post(
            "/v1/plugins/app_launcher/execute",
            json={"arguments": {"app": "calculator", "dry_run": True}},
        )
        assert app_pending.status_code == 202
        app_aid = app_pending.json()["approval_id"]
        client.post(f"/v1/approvals/{app_aid}/resolve", json={"approve": True})
        app_ok = client.post(
            "/v1/plugins/app_launcher/execute",
            json={
                "arguments": {"app": "calculator", "dry_run": True},
                "approved_id": app_aid,
            },
        )
        assert app_ok.status_code == 200 and app_ok.json()["result"]["dry_run"] is True

        # Non-allowlisted app rejected even when approved!
        bad_app_pend = client.post(
            "/v1/plugins/app_launcher/execute",
            json={"arguments": {"app": "powershell", "dry_run": True}},
        )
        bad_aid = bad_app_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{bad_aid}/resolve", json={"approve": True})
        bad_app = client.post(
            "/v1/plugins/app_launcher/execute",
            json={
                "arguments": {"app": "powershell", "dry_run": True},
                "approved_id": bad_aid,
            },
        )
        assert bad_app.status_code == 403

        # 7. Delete requires approval then deletes cleanly
        del_pend = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "delete", "path": str(target_file)}},
        )
        assert del_pend.status_code == 202
        del_aid = del_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{del_aid}/resolve", json={"approve": True})
        del_ok = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {"action": "delete", "path": str(target_file)},
                "approved_id": del_aid,
            },
        )
        assert del_ok.status_code == 200 and not target_file.exists()

        # Verify Merkle audit chain stays intact and recorded plugin calls!
        valid, count = rt.audit_logger.verify_chain()
        assert valid is True and count >= 5
        assert any(e["plugin_id"] == "system_info" for e in plugin_events)
    finally:
        rt.close()


def test_plugin_lifecycle_custom_install_and_security_gates(
    isolated_jarvis_env: Path,
) -> None:
    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: False)
    try:
        client = TestClient(create_app(rt))

        # Disable & re-enable plugin cleanly (409 when disabled)
        assert client.post("/v1/plugins/system_info/disable").status_code == 200
        assert (
            client.post(
                "/v1/plugins/system_info/execute", json={"arguments": {}}
            ).status_code
            == 409
        )
        with pytest.raises(PluginDisabledError):
            rt.plugin_manager.execute("system_info", {})
        assert client.post("/v1/plugins/system_info/enable").status_code == 200

        # Configure plugin persistently
        cfg_resp = client.post(
            "/v1/plugins/app_launcher/config",
            json={"config": {"allowed_apps": {"custom_tool": ["python", "--version"]}}},
        )
        assert cfg_resp.status_code == 200
        assert "custom_tool" in cfg_resp.json()["config"]["allowed_apps"]

        # Reject invalid input schema cleanly
        bad_input = client.post(
            "/v1/plugins/file_manager/execute", json={"arguments": {"action": "bogus"}}
        )
        assert bad_input.status_code == 400

        # Custom plugin cannot declare shell_exec (least-privilege rejection -> 403)
        shell_plugin = client.post(
            "/v1/plugins/install",
            json={
                "manifest": {
                    "id": "evil_shell",
                    "name": "Evil Shell",
                    "description": "Attempt unrestricted shell",
                    "required_capabilities": [Capability.SHELL_EXEC.value],
                }
            },
        )
        assert shell_plugin.status_code == 403

        # Valid custom plugin installs cleanly, executes, and can be removed
        inst = client.post(
            "/v1/plugins/install",
            json={
                "manifest": {
                    "id": "custom_echo",
                    "name": "Custom Echo",
                    "description": "Declarative custom workflow helper",
                    "offline_capable": True,
                    "required_capabilities": [Capability.FILE_READ.value],
                    "input_schema": {
                        "type": "object",
                        "required": ["message"],
                        "properties": {"message": {"type": "string"}},
                    },
                }
            },
        )
        assert inst.status_code == 201 and inst.json()["source"] == "custom"
        run_c = client.post(
            "/v1/plugins/custom_echo/execute", json={"arguments": {"message": "hi"}}
        )
        assert (
            run_c.status_code == 200 and run_c.json()["result"]["declarative"] is True
        )
        assert client.delete("/v1/plugins/custom_echo").status_code == 200

        # Online-required plugin blocked cleanly when offline_only=True
        rt.connectivity.set_offline_only(True)
        rt.plugin_manager.register(
            PluginDefinition(
                manifest=PluginManifest(
                    id="cloud_demo",
                    name="Cloud Demo",
                    description="Requires internet",
                    offline_capable=False,
                    requires_internet=True,
                ),
                handler=lambda args, cfg, ctx: {"ok": True},
            )
        )
        with pytest.raises(OfflineModeError):
            rt.plugin_manager.execute("cloud_demo", {})
        assert (
            client.post(
                "/v1/plugins/cloud_demo/execute", json={"arguments": {}}
            ).status_code
            == 503
        )

        # Agent-scoped CapabilityPolicy cannot be bypassed by plugins
        rt.plugin_manager._policy._per_agent["restricted_agent"] = {
            Capability.FILE_READ
        }
        with pytest.raises(PluginPermissionError):
            rt.plugin_manager.execute(
                "local_notes_memory",
                {"action": "add_note", "content": "blocked write"},
                agent_id="restricted_agent",
            )
    finally:
        rt.close()
