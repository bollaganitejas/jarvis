"""Prompt 8 & 9 Comprehensive Suite: Plugin System (8 Plugins), Proactive Assistant & Personal Skills."""

from __future__ import annotations

import json
import socket
import zlib
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.core.events import EventType
from jarvis.engines import OllamaEngine
from jarvis.services.runtime import build_runtime
from jarvis.tools import ToolExecutionContext


def _minimal_pdf_with_text(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin1")
    compressed = zlib.compress(stream)
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode(
            "latin1"
        )
        + compressed
        + b"\nendstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_start = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin1"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("latin1"))
    out.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "latin1"
        )
    )
    return bytes(out)


def _build_env(
    tmp_path: Path, *, offline_only: bool = True, http_transport: Any = None
):
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = offline_only

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Concise AI summary verified."},
                },
            )
        return httpx.Response(404)

    rt = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: not offline_only,
    )
    rt.desktop_service.update_policy(authorized_dirs=[str(ws)])
    if http_transport is not None:
        rt.tool_executor._ctx = ToolExecutionContext(
            allowed_dirs=[str(ws)],
            working_dir=str(ws),
            desktop_service=rt.desktop_service,
            http_transport=http_transport,
        )
    return rt, ws


def test_p8_1_all_7_local_plugins_permissions_errors_and_activity_logs(
    tmp_path: Path,
) -> None:
    rt, ws = _build_env(tmp_path, offline_only=True)
    try:
        client = TestClient(create_app(rt))

        # 1. File Assistant: list, find, open (HITL approval) + boundary denial
        sample = ws / "notes_alpha.py"
        sample.write_text("print('jarvis')\n", encoding="utf-8")

        listed = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "list", "path": str(ws)}},
        )
        assert (
            listed.status_code == 200
            and "notes_alpha.py" in listed.json()["result"]["output"]
        )

        found = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "find", "path": str(ws), "pattern": "*.py"}},
        )
        assert (
            found.status_code == 200
            and "notes_alpha.py" in found.json()["result"]["output"]
        )

        rt.desktop_service.open_path = lambda p: {"path": p, "opened": True}  # type: ignore[method-assign]
        open_pend = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "open", "path": str(sample)}},
        )
        assert open_pend.status_code == 202
        aid = open_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{aid}/resolve", json={"approve": True})
        open_ok = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {"action": "open", "path": str(sample)},
                "approved_id": aid,
            },
        )
        assert open_ok.status_code == 200 and open_ok.json()["result"]["opened"] is True

        outside_err = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {"action": "read", "path": str(tmp_path / "forbidden.txt")}
            },
        )
        assert outside_err.status_code == 403

        # Activity + error logging check
        fm_meta = client.get("/v1/plugins/file_manager").json()
        assert fm_meta["activity_summary"]["total_runs"] >= 3
        act_list = client.get("/v1/plugins/file_manager/activity").json()["activity"]
        assert len(act_list) >= 3

        # 2. PDF Assistant: extract + summarize using AI engine
        pdf_file = ws / "report.pdf"
        pdf_file.write_bytes(
            _minimal_pdf_with_text("Jarvis GPU and local plugin telemetry.")
        )
        pdf_sum = client.post(
            "/v1/plugins/pdf_reader/execute",
            json={
                "arguments": {
                    "action": "summarize",
                    "path": str(pdf_file),
                    "use_llm": True,
                }
            },
        )
        assert pdf_sum.status_code == 200
        assert "Concise AI summary verified" in pdf_sum.json()["result"]["summary"]

        # 3. System Monitor: live metrics & health
        sys_res = client.post(
            "/v1/plugins/system_info/execute", json={"arguments": {}}
        ).json()["result"]
        assert "cpu_cores" in sys_res and "ram_gb" in sys_res
        assert "disk_used_pct" in sys_res and sys_res["health"] in {
            "nominal",
            "warning",
        }

        # 4. Application Launcher: list without HITL, add shortcut with validation, reject raw shell
        app_list = client.post(
            "/v1/plugins/app_launcher/execute",
            json={"arguments": {"action": "list"}},
        )
        assert app_list.status_code == 200
        assert any(a["app"] == "calculator" for a in app_list.json()["result"]["apps"])

        bad_shortcut = client.post(
            "/v1/plugins/app_launcher/execute",
            json={
                "arguments": {
                    "action": "add_shortcut",
                    "app": "badsh",
                    "command": ["powershell.exe"],
                }
            },
        )
        assert bad_shortcut.status_code == 202
        bad_aid = bad_shortcut.json()["approval_id"]
        client.post(f"/v1/approvals/{bad_aid}/resolve", json={"approve": True})
        assert (
            client.post(
                "/v1/plugins/app_launcher/execute",
                json={
                    "arguments": {
                        "action": "add_shortcut",
                        "app": "badsh",
                        "command": ["powershell.exe"],
                    },
                    "approved_id": bad_aid,
                },
            ).status_code
            == 403
        )

        # 5. Notes Manager: add, search, edit, and confirmation-gated delete
        added = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={
                "arguments": {
                    "action": "add_note",
                    "content": "Initial plugin roadmap note",
                }
            },
        ).json()["result"]
        note_id = added["id"]
        assert note_id

        listed_notes = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={"arguments": {"action": "list_notes"}},
        )
        assert listed_notes.status_code == 200
        assert any(it["id"] == note_id for it in listed_notes.json()["result"]["items"])

        searched_notes = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={"arguments": {"action": "search_notes", "query": "roadmap"}},
        )
        assert searched_notes.status_code == 200
        assert any(
            it["id"] == note_id for it in searched_notes.json()["result"]["items"]
        )

        edited = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={
                "arguments": {
                    "action": "edit_note",
                    "id": note_id,
                    "content": "Updated plugin note",
                }
            },
        )
        assert edited.status_code == 200 and edited.json()["result"]["updated"] is True
        new_id = edited.json()["result"]["id"]

        del_pend = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={"arguments": {"action": "delete_note", "id": new_id}},
        )
        assert del_pend.status_code == 202
        del_aid = del_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{del_aid}/resolve", json={"approve": True})
        del_ok = client.post(
            "/v1/plugins/local_notes_memory/execute",
            json={
                "arguments": {"action": "delete_note", "id": new_id},
                "approved_id": del_aid,
            },
        )
        assert del_ok.status_code == 200 and del_ok.json()["result"]["deleted"] is True

        # 6. Knowledge Base plugin: reuses KnowledgeIntelligenceService offline
        rt.knowledge_service.create_memory(
            content="Jarvis GTX 1650 budget hint", category="fact"
        )
        rt.knowledge_service.save_bookmark(
            "https://fastapi.tiangolo.com", title="FastAPI Docs", fetch=False
        )
        kb_res = client.post(
            "/v1/plugins/knowledge_base/execute",
            json={"arguments": {"action": "search", "query": "FastAPI"}},
        )
        assert kb_res.status_code == 200
        assert len(kb_res.json()["result"]["bookmarks"]) >= 1

        # 7. Coding Assistant: inspect_dir, propose_patch unified diff without touching disk, apply_diff HITL, run_tests HITL
        code_file = ws / "calc.py"
        code_file.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

        ins_dir = client.post(
            "/v1/plugins/coding_assistant/execute",
            json={"arguments": {"task": "inspect_dir", "path": str(ws)}},
        )
        assert (
            ins_dir.status_code == 200
            and "calc.py" in ins_dir.json()["result"]["entries"]
        )

        diff_res = client.post(
            "/v1/plugins/coding_assistant/execute",
            json={
                "arguments": {
                    "task": "propose_patch",
                    "path": str(code_file),
                    "new_code": "def add(a, b):\n    return a + b\n",
                }
            },
        )
        assert diff_res.status_code == 200
        assert "+    return a + b" in diff_res.json()["result"]["diff"]
        # File on disk MUST remain unchanged before approval!
        assert "a - b" in code_file.read_text(encoding="utf-8")

        apply_pend = client.post(
            "/v1/plugins/coding_assistant/execute",
            json={
                "arguments": {
                    "task": "apply_diff",
                    "path": str(code_file),
                    "new_code": "def add(a, b):\n    return a + b\n",
                }
            },
        )
        assert apply_pend.status_code == 202
        apply_aid = apply_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{apply_aid}/resolve", json={"approve": True})
        apply_ok = client.post(
            "/v1/plugins/coding_assistant/execute",
            json={
                "arguments": {
                    "task": "apply_diff",
                    "path": str(code_file),
                    "new_code": "def add(a, b):\n    return a + b\n",
                },
                "approved_id": apply_aid,
            },
        )
        assert apply_ok.status_code == 200 and "a + b" in code_file.read_text(
            encoding="utf-8"
        )

        # Enable/Disable check
        client.post("/v1/plugins/pdf_reader/disable")
        assert (
            client.post(
                "/v1/plugins/pdf_reader/execute",
                json={"arguments": {"path": str(pdf_file)}},
            ).status_code
            == 409
        )
        client.post("/v1/plugins/pdf_reader/enable")
    finally:
        rt.close()


def test_p8_2_whatsapp_official_cloud_api_config_test_and_offline_block(
    tmp_path: Path, monkeypatch
) -> None:
    orig_getaddrinfo = socket.getaddrinfo

    def _mock_meta_dns(host, port, *args, **kwargs):
        if str(host).lower() == "graph.facebook.com":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    ("157.240.229.174", int(port or 443)),
                )
            ]
        return orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _mock_meta_dns)

    sent_payloads: list[dict[str, Any]] = []

    def meta_transport(req: httpx.Request) -> httpx.Response:
        if req.url.host == "graph.facebook.com" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "123456789",
                    "display_phone_number": "+1 415 555 0100",
                    "verified_name": "Jarvis Lab",
                },
            )
        if req.url.host == "graph.facebook.com" and req.method == "POST":
            sent_payloads.append(json.loads(req.content.decode("utf-8")))
            return httpx.Response(200, json={"messages": [{"id": "wamid.HBgLMQ=="}]})
        return httpx.Response(404)

    rt, _ws = _build_env(
        tmp_path, offline_only=False, http_transport=httpx.MockTransport(meta_transport)
    )
    try:
        client = TestClient(create_app(rt))

        # Kept disabled by default & honestly reports unconfigured/disabled
        initial = client.get("/v1/plugins/whatsapp_notifications").json()
        assert initial["enabled"] is False
        assert initial["connection_status"]["status"] == "disabled"
        assert initial["connection_status"]["verified"] is False

        # Enable without credentials -> never claims active/connected
        client.post("/v1/plugins/whatsapp_notifications/enable")
        no_creds = client.post(
            "/v1/plugins/whatsapp_notifications/execute",
            json={"arguments": {"action": "status"}},
        )
        assert no_creds.status_code == 200
        assert no_creds.json()["result"]["status"] == "unconfigured"
        assert (
            client.post(
                "/v1/plugins/whatsapp_notifications/execute",
                json={"arguments": {"action": "test_connection"}},
            ).status_code
            == 403
        )

        # Configure official Meta WhatsApp Business API credentials + verify connection
        rt.credentials.set_tool_credential(
            "whatsapp", "WHATSAPP_ACCESS_TOKEN", "meta_tok_test_123"
        )
        rt.credentials.set_tool_credential(
            "whatsapp", "WHATSAPP_PHONE_NUMBER_ID", "123456789"
        )

        test_ok = client.post(
            "/v1/plugins/whatsapp_notifications/execute",
            json={"arguments": {"action": "test_connection"}},
        )
        assert (
            test_ok.status_code == 200 and test_ok.json()["result"]["connected"] is True
        )

        connected = client.get("/v1/plugins/whatsapp_notifications").json()
        assert connected["connection_status"]["status"] == "connected"

        # Send requires HITL confirmation & redacts secrets cleanly
        send_pend = client.post(
            "/v1/plugins/whatsapp_notifications/execute",
            json={
                "arguments": {
                    "action": "send",
                    "to": "+14155551234",
                    "message": "Task done sk-1234567890abcdef1234567890",
                }
            },
        )
        assert send_pend.status_code == 202
        aid = send_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{aid}/resolve", json={"approve": True})

        send_ok = client.post(
            "/v1/plugins/whatsapp_notifications/execute",
            json={
                "arguments": {
                    "action": "send",
                    "to": "+14155551234",
                    "message": "Task done sk-1234567890abcdef1234567890",
                },
                "approved_id": aid,
            },
        )
        assert send_ok.status_code == 200 and len(sent_payloads) == 1
        assert "sk-1234567890" not in sent_payloads[0]["text"]["body"]

        # Offline-only blocks WhatsApp execution
        client.post("/v1/runtime/mode", json={"offline_only": True})
        assert (
            client.post(
                "/v1/plugins/whatsapp_notifications/execute",
                json={"arguments": {"action": "status"}},
            ).status_code
            == 503
        )
    finally:
        rt.close()


def test_p8_3_voice_invocation_clarification_and_disabled_guard(tmp_path: Path) -> None:
    rt, ws = _build_env(tmp_path, offline_only=True)
    try:
        (ws / "main.py").write_text("x = 1\n", encoding="utf-8")

        # Knowledge search & find Python project
        rt.knowledge_service.create_memory(
            content="FastAPI local memory engine note", category="note"
        )
        r_kb = rt.voice_controller.process_transcript(
            "Jarvis, search my knowledge base for FastAPI", speak=False
        )
        assert r_kb["intent"] == "knowledge_search"
        assert (
            "memory" in r_kb["response"].lower() or "saved" in r_kb["response"].lower()
        )

        r_py = rt.voice_controller.process_transcript(
            "Jarvis, find my Python project", speak=False
        )
        assert r_py["intent"] == "desktop_find_file" and "main.py" in r_py["response"]

        # RAM query
        r_ram = rt.voice_controller.process_transcript(
            "Jarvis, check my computer's RAM", speak=False
        )
        assert r_ram["intent"] == "desktop_ram_available"

        # Unclear commands ask clarification politely rather than hallucinating actions
        for unclear in (
            "Jarvis, summarize this PDF",
            "Jarvis, save this note",
            "Jarvis, explain this Python error",
            "Jarvis, search my knowledge base",
        ):
            res = rt.voice_controller.process_transcript(unclear, speak=False)
            assert (
                "?" in res["response"]
                or "specify" in res["response"].lower()
                or "provide" in res["response"].lower()
            )

        # Disabled plugin cannot be invoked via voice
        rt.plugin_manager.set_enabled("knowledge_base", False)
        blocked = rt.voice_controller.process_transcript(
            "Jarvis, search my knowledge base for FastAPI", speak=False
        )
        assert (
            blocked["ok"] is False
            and blocked.get("blocked_reason") == "plugin_disabled"
        )

        # WhatsApp voice notification request blocks when disabled, then reports missing credentials when enabled without creds
        r_wa_disabled = rt.voice_controller.process_transcript(
            "Jarvis, notify me on WhatsApp when the task is complete", speak=False
        )
        assert "disabled" in r_wa_disabled["response"].lower()

        rt.plugin_manager.set_enabled("whatsapp_notifications", True)
        r_wa = rt.voice_controller.process_transcript(
            "Jarvis, notify me on WhatsApp when the task is complete", speak=False
        )
        assert "credentials" in r_wa["response"].lower()
    finally:
        rt.close()


def test_p9_proactive_reminders_health_failure_quiet_hours_dedup_and_personal_skills(
    tmp_path: Path,
) -> None:
    rt, ws = _build_env(tmp_path, offline_only=True)
    try:
        client = TestClient(create_app(rt))
        desktop_sent: list[dict[str, Any]] = []
        tg_sent: list[tuple[str, str]] = []
        rt.notification_service._desktop_sender = lambda p: (
            desktop_sent.append(p) or True
        )
        rt.notification_service._telegram_sender = lambda c, t: (
            tg_sent.append((c, t)) or {"ok": True}
        )

        # 1. Reminders: task & project reminders trigger notifications
        r_task = client.post(
            "/v1/proactive/reminders",
            json={"title": "Review PR tests", "kind": "task", "priority": "high"},
        )
        r_proj = client.post(
            "/v1/proactive/reminders",
            json={
                "title": "Update architecture docs",
                "kind": "project",
                "project": "jarvis",
                "priority": "normal",
            },
        )
        assert r_task.status_code == 201 and r_proj.status_code == 201

        checked = client.post("/v1/proactive/check-reminders")
        assert checked.status_code == 200 and checked.json()["triggered_count"] == 2

        # 2. Daily summary & System health alert
        daily = client.post("/v1/proactive/daily-summary")
        assert (
            daily.status_code == 200
            and "Daily Jarvis Summary" in daily.json()["summary"]
        )

        health = rt.proactive_service.check_system_health(
            live_override={"ram_available_gb": 0.4, "memory_load_pct": 94.0}
        )
        assert (
            health["healthy"] is False
            and health["notification"]["event_type"] == "system_health"
        )

        # 3. Model failure & Plugin failure alerts via bus / hook
        rt.bus.publish(
            EventType.INFERENCE_END,
            {"model": "qwen2.5:3b", "error": "CUDA out of memory"},
        )
        assert (
            client.post(
                "/v1/plugins/pdf_reader/execute",
                json={"arguments": {"path": str(ws / "missing.pdf")}},
            ).status_code
            == 404
        )

        all_notifs = client.get("/v1/notifications").json()["notifications"]
        ev_types = {n["event_type"] for n in all_notifs}
        assert {
            "task_reminder",
            "project_reminder",
            "daily_summary",
            "system_health",
            "model_failure",
            "plugin_failure",
        } <= ev_types

        # 4. Duplicate prevention within dedup window
        rt.notification_service.update_settings(dedup_window_seconds=300)
        d1 = rt.notification_service.notify(
            "task_finished", "Build Complete", "Tests passed cleanly."
        )
        d2 = rt.notification_service.notify(
            "task_finished", "Build Complete", "Tests passed cleanly."
        )
        assert d1.get("id") and d2.get("deduplicated") is True

        # 5. Quiet hours suppress normal notifications while allowing critical alerts
        rt.notification_service.update_settings(
            quiet_hours_enabled=True,
            quiet_hours_start="22:00",
            quiet_hours_end="07:00",
            quiet_hours_allow_critical=True,
            tts_announce=True,
        )
        quiet_norm = rt.notification_service.notify(
            "task_finished",
            "Nightly info",
            "Should be muted",
            priority="normal",
            quiet_hhmm_override="23:30",
        )
        assert quiet_norm["channels"]["desktop"] == "quiet_hours_suppressed"
        assert quiet_norm["channels"]["tts"] == "quiet_hours_suppressed"

        quiet_crit = rt.notification_service.notify(
            "system_health",
            "Critical Alert",
            "Critical disk failure",
            severity="critical",
            priority="critical",
            quiet_hhmm_override="23:30",
        )
        assert quiet_crit["channels"]["desktop"] == "sent"

        # 6. Teachable Personal Workflow Skills + Edit + Enable/Disable + Voice + Approval + Delete
        teach_resp = client.post(
            "/v1/skills/personal",
            json={
                "instruction": (
                    "When I say prepare my development workspace, open VS Code, "
                    "open my Jarvis project folder and check the backend"
                )
            },
        )
        assert teach_resp.status_code == 201
        skill = teach_resp.json()
        sid = skill["id"]
        assert skill["trigger_phrase"] == "prepare my development workspace"
        assert skill["requires_approval"] is True
        assert [s["type"] for s in skill["steps"]] == [
            "open_app",
            "open_path",
            "check_system",
        ]

        # Edit skill trigger/description cleanly
        upd = client.put(
            f"/v1/skills/personal/{sid}",
            json={"description": "Custom dev workspace launcher"},
        )
        assert (
            upd.status_code == 200
            and upd.json()["description"] == "Custom dev workspace launcher"
        )

        # Running skill with sensitive steps pauses for approval (202) -> then executes cleanly after approval
        rt.desktop_service.open_app = lambda app, dry_run=False: {
            "app": app,
            "launched": True,
        }  # type: ignore[method-assign]
        rt.desktop_service.open_path = lambda p: {"path": p, "opened": True}  # type: ignore[method-assign]

        run_pend = client.post(f"/v1/skills/personal/{sid}/run")
        assert (
            run_pend.status_code == 202 and run_pend.json()["approval_required"] is True
        )
        sk_aid = run_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{sk_aid}/resolve", json={"approve": True})

        run_ok = client.post(
            f"/v1/skills/personal/{sid}/run", json={"approved_id": sk_aid}
        )
        assert run_ok.status_code == 200 and run_ok.json()["ok"] is True

        # Voice invocation triggers enabled skill -> queues confirmation cleanly
        v_skill = rt.voice_controller.process_transcript(
            "Jarvis, prepare my development workspace", speak=False
        )
        assert (
            v_skill["intent"] == "personal_skill"
            and "Confirmation required" in v_skill["response"]
        )
        v_conf = rt.voice_controller.confirm_action(approved=True)
        assert v_conf["approved"] is True and v_conf["skill_run"]["ok"] is True

        # Disable blocks execution
        client.post(f"/v1/skills/personal/{sid}/disable")
        assert client.post(f"/v1/skills/personal/{sid}/run").status_code == 409

        # Delete removes skill
        assert client.delete(f"/v1/skills/personal/{sid}").status_code == 200
        assert client.get(f"/v1/skills/personal/{sid}").status_code == 404
    finally:
        rt.close()
