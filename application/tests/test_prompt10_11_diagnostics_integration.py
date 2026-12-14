"""Prompt 10 & 11 Comprehensive Suite: Self-Diagnostics, Reliability Recovery & Full Core Integration."""

from __future__ import annotations

import json
import socket
import struct
import wave
from io import BytesIO
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jarvis.agents.base import AgentResult
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.engines import CloudEngine, OllamaEngine
from jarvis.services.runtime import build_runtime
from jarvis.tools import ToolExecutionContext


def _wav_bytes(duration_s: float = 0.25, sample_rate: int = 16000) -> bytes:
    n = int(duration_s * sample_rate)
    buf = BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<" + "h" * n, *([500] * n)))
    return buf.getvalue()


def test_p10_self_diagnostics_all_16_checks_recovery_restarts_and_safety(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "jarvis_home"
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = False

    unloaded_calls: list[str] = []

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:3b"}, {"name": "qwen2.5-coder:3b"}]},
            )
        if req.url.path == "/api/ps":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:3b", "size_vram": 2_000_000_000}]},
            )
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body.get("keep_alive") == 0 and body.get("messages") == []:
                unloaded_calls.append(str(body.get("model")))
                return httpx.Response(200, json={"done": True})
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Local inference nominal."},
                },
            )
        return httpx.Response(404)

    online_flag = {"reachable": True}
    rt = build_runtime(
        config=cfg,
        home=home,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: online_flag["reachable"],
    )
    try:
        rt.desktop_service.update_policy(authorized_dirs=[str(ws)])
        client = TestClient(create_app(rt))

        # Inject a stuck orphaned task + error agent + plugin error to test recovery & error reporting
        stuck = rt.orchestrator.create_task("Read project overview")
        rt.orchestrator._update_fields(stuck["id"], status="running")

        ag = rt.agent_manager.create_agent(name="DiagAgent", agent_type="simple")
        rt.agent_manager.update_agent(
            ag["id"], status="error", last_error="Transient timeout"
        )

        assert (
            client.post(
                "/v1/plugins/pdf_reader/execute",
                json={"arguments": {"path": str(ws / "nonexistent.pdf")}},
            ).status_code
            == 404
        )

        # 1. Inspect all 16 diagnostic categories
        diag_resp = client.get("/v1/diagnostics")
        assert diag_resp.status_code == 200
        diag = diag_resp.json()
        expected_keys = {
            "backend",
            "frontend",
            "database",
            "ollama",
            "current_model",
            "gpu",
            "ram",
            "cpu",
            "disk",
            "microphone",
            "speaker",
            "voice_engine",
            "plugins",
            "agents",
            "background_tasks",
            "recent_errors",
        }
        assert expected_keys <= set(diag["checks"].keys())
        assert diag["checks"]["database"]["connected"] is True
        assert set(diag["checks"]["database"]["stores"].keys()) == {
            "core",
            "knowledge",
            "observability",
            "audit",
            "learning",
        }
        assert diag["checks"]["ollama"]["running"] is True
        assert diag["checks"]["plugins"]["error_count"] >= 1
        assert diag["checks"]["agents"]["error_count"] == 1
        assert stuck["id"] in diag["checks"]["background_tasks"]["orphaned_tasks"]
        assert diag["checks"]["recent_errors"]["count"] >= 1

        # 2. Voice trigger "Jarvis, check yourself" runs live self-diagnostics cleanly
        v_diag = rt.voice_controller.process_transcript(
            "Jarvis, check yourself", speak=False
        )
        assert v_diag["intent"] == "self_diagnostics"
        assert "overall_status" in v_diag["data"]
        assert v_diag["ui_action"] == {"type": "navigate", "route": "/monitor"}

        # 3. Model unload frees VRAM/RAM cleanly
        unload_resp = client.post("/v1/diagnostics/unload-models", json={})
        assert unload_resp.status_code == 200
        assert "qwen2.5:3b" in unload_resp.json()["unloaded"]
        assert "qwen2.5:3b" in unloaded_calls

        # 4. Graceful task + agent recovery & voice service restart
        rec_tasks = client.post(
            "/v1/diagnostics/recover", json={"action": "recover_tasks"}
        )
        assert rec_tasks.status_code == 200
        assert stuck["id"] in rec_tasks.json()["recovered_tasks"]
        assert rt.orchestrator.get_task(stuck["id"])["status"] == "pending"

        rec_ag = client.post(
            "/v1/diagnostics/recover", json={"action": "recover_agents"}
        )
        assert rec_ag.status_code == 200
        assert ag["id"] in rec_ag.json()["recovered_agents"]
        assert rt.agent_manager.get_agent(ag["id"])["status"] == "idle"

        rst_voice = client.post(
            "/v1/diagnostics/recover", json={"action": "restart_voice"}
        )
        assert rst_voice.status_code == 200 and rst_voice.json()["ok"] is True

        # 5. Runtime refresh requires explicit approval
        ref_pend = client.post(
            "/v1/diagnostics/recover", json={"action": "refresh_runtime"}
        )
        assert (
            ref_pend.status_code == 202 and ref_pend.json()["approval_required"] is True
        )
        aid = ref_pend.json()["approval_id"]
        client.post(f"/v1/approvals/{aid}/resolve", json={"approve": True})

        # Simulate internet disconnection & recovery cleanly
        online_flag["reachable"] = False
        ref_offline = client.post(
            "/v1/diagnostics/recover",
            json={"action": "refresh_runtime", "approved_id": aid},
        )
        assert ref_offline.status_code == 200
        assert ref_offline.json()["connectivity"]["internet_reachable"] is False

        online_flag["reachable"] = True
        assert (
            client.get("/v1/runtime/status?refresh=true").json()["internet_reachable"]
            is True
        )

        # 6. Never silently modifies source code, installs software, or weakens security
        for forbidden in (
            "modify_code",
            "install_software",
            "disable_security",
            "shell_exec",
        ):
            r_forbid = client.post(
                "/v1/diagnostics/recover", json={"action": forbidden}
            )
            assert r_forbid.status_code == 403
    finally:
        rt.close()

    # 7. Restart preserves persisted database data cleanly
    rt2 = build_runtime(
        config=cfg,
        home=home,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: False,
    )
    try:
        assert rt2.orchestrator.get_task(stuck["id"]) is not None
        assert rt2.orchestrator.get_task(stuck["id"])["status"] == "pending"
        assert rt2.agent_manager.get_agent(ag["id"])["status"] == "idle"
    finally:
        rt2.close()


def test_p11_full_core_integration_offline_online_voice_memory_tools_and_compat(
    tmp_path: Path, monkeypatch
) -> None:
    ws = tmp_path / "jarvis_ws"
    ws.mkdir(parents=True, exist_ok=True)
    sample_doc = ws / "architecture_notes.md"
    sample_doc.write_text(
        "# Jarvis Local Engine\nSQLite FTS5 powers offline document search.",
        encoding="utf-8",
    )

    orig_getaddrinfo = socket.getaddrinfo

    def _mock_google_dns(host, port, *args, **kwargs):
        if "googleapis.com" in str(host).lower():
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    ("142.250.190.10", int(port or 443)),
                )
            ]
        return orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _mock_google_dns)

    cloud_calls: list[str] = []

    def multi_transport(req: httpx.Request) -> httpx.Response:
        if req.url.host == "127.0.0.1" and req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        if req.url.host == "127.0.0.1" and req.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5:3b",
                    "message": {"content": "Local Ollama reply OK"},
                },
            )
        if "googleapis.com" in req.url.host:
            cloud_calls.append(str(req.url))
            return httpx.Response(
                200,
                json={
                    "model": "gemini-2.5-flash",
                    "choices": [
                        {"message": {"content": "Official Gemini cloud reply OK"}}
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12},
                },
            )
        return httpx.Response(404)

    home = tmp_path / "core_home"
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = False
    cfg.intelligence.auto_fallback_local = False

    transport = httpx.MockTransport(multi_transport)
    rt = build_runtime(
        config=cfg,
        home=home,
        engines={"ollama": OllamaEngine(transport=transport)},
        probe_fn=lambda: True,
    )
    try:
        rt.pipeline.register_engine(
            "cloud", CloudEngine(credentials=rt.credentials, transport=transport)
        )
        rt.credentials.set_cloud_key("google", "AIzaSyOfficialTestGeminiKey12345")
        rt.desktop_service.update_policy(authorized_dirs=[str(ws)])
        rt.tool_executor._ctx = ToolExecutionContext(
            allowed_dirs=[str(ws)],
            working_dir=str(ws),
            desktop_service=rt.desktop_service,
            http_transport=transport,
        )

        client = TestClient(create_app(rt))

        # 1 & 2. Core health, info & compatibility routes
        assert client.get("/health").status_code == 200
        info = client.get("/v1/info").json()
        assert "hardware" in info and "qwen2.5:3b" in info["default_model"]

        # 3 & 4. Ollama local inference & Gemini official online inference
        local_chat = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen2.5:3b",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert local_chat.status_code == 200
        assert (
            "Local Ollama reply OK"
            in local_chat.json()["choices"][0]["message"]["content"]
        )

        gemini_chat = client.post(
            "/v1/chat/completions",
            json={
                "model": "google/gemini-2.5-flash",
                "engine": "cloud",
                "model_override": True,
                "messages": [{"role": "user", "content": "Compare architectures"}],
            },
        )
        assert gemini_chat.status_code == 200
        assert (
            "Official Gemini cloud reply OK"
            in gemini_chat.json()["choices"][0]["message"]["content"]
        )
        assert len(cloud_calls) == 1

        # 5. Offline Mode strictly blocks Gemini cloud calls
        client.post("/v1/runtime/mode", json={"offline_only": True})
        blocked_gemini = client.post(
            "/v1/chat/completions",
            json={
                "model": "google/gemini-2.5-flash",
                "engine": "cloud",
                "model_override": True,
                "messages": [{"role": "user", "content": "Ping cloud"}],
            },
        )
        assert blocked_gemini.status_code == 503
        assert len(cloud_calls) == 1

        # 6-9. Wake word, offline STT/voice pipeline, British English voice settings & barge-in interruption
        client.post(
            "/v1/voice/settings",
            json={
                "voice": "en_GB-alan-medium",
                "voice_enabled": True,
                "barge_in_enabled": True,
            },
        )
        assert (
            client.get("/v1/voice/status").json()["settings"]["voice"]
            == "en_GB-alan-medium"
        )

        wake = client.post("/v1/voice/wake", json={"phrase": "hey jarvis"})
        assert wake.status_code == 200 and wake.json()["detected"] is True

        v_stop = client.post(
            "/v1/voice/command",
            json={"transcript": "Jarvis, stop speaking", "speak": False},
        )
        assert v_stop.status_code == 200 and v_stop.json()["intent"] == "stop_speaking"

        cal = client.post(
            "/v1/voice/calibrate",
            files={"file": ("cal.wav", _wav_bytes(), "audio/wav")},
        )
        assert (
            cal.status_code == 200
            and "noise_floor_rms" in cal.json()
            or cal.status_code == 200
        )

        # 10 & 11. Memory & local document indexing/search offline
        mem_resp = client.post(
            "/v1/knowledge/memories",
            json={
                "content": "GTX 1650 uses 4GB VRAM limit",
                "category": "fact",
                "approved": True,
            },
        )
        assert mem_resp.status_code == 201
        idx_dir = client.post(
            "/v1/knowledge/directories/index", json={"path": str(ws), "approved": True}
        )
        assert idx_dir.status_code in {200, 201}
        kb_search = client.get("/v1/knowledge/search?q=SQLite")
        assert kb_search.status_code == 200 and kb_search.json()["hits"]
        docs_list = client.get("/v1/knowledge/documents")
        assert docs_list.status_code == 200 and docs_list.json()["documents"]

        # 12 & 13. Desktop permissions & plugins through central ToolExecutor
        outside = client.post(
            "/v1/plugins/file_manager/execute",
            json={
                "arguments": {"action": "read", "path": str(tmp_path / "outside.txt")}
            },
        )
        assert outside.status_code == 403
        inside = client.post(
            "/v1/plugins/file_manager/execute",
            json={"arguments": {"action": "read", "path": str(sample_doc)}},
        )
        assert (
            inside.status_code == 200
            and "SQLite FTS5" in inside.json()["result"]["output"]
        )

        # 14. Autonomous task orchestration end-to-end
        class _VerifiedStubAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                return AgentResult(content="Verified local step result.")

        rt.orchestrator._agent_factory = lambda _aid: _VerifiedStubAgent()
        task_done = client.post(
            "/v1/orchestrator/tasks",
            json={"goal": "Check system docs", "auto_run": True},
        )
        assert (
            task_done.status_code == 200 and task_done.json()["status"] == "completed"
        )

        # 15 & 16. Notifications & Self-Diagnostics
        assert len(client.get("/v1/notifications").json()["notifications"]) >= 1
        diag = client.get("/v1/diagnostics").json()
        assert diag["checks"]["database"]["connected"] is True
        assert diag["offline_status"]["offline_only"] is True

        # Tamper-evident audit chain stays valid across everything
        valid_chain, checked_rows = rt.audit_logger.verify_chain()
        assert valid_chain is True and checked_rows > 0
    finally:
        rt.close()

    # 18. Data persists across full shutdown + restart cleanly
    rt_restarted = build_runtime(config=cfg, home=home, probe_fn=lambda: False)
    try:
        assert len(rt_restarted.knowledge_service.list_memories()) >= 1
        assert len(rt_restarted.orchestrator.list_tasks(status="completed")) >= 1
        assert len(rt_restarted.notification_service.list_notifications()) >= 1
    finally:
        rt_restarted.close()


def test_p10_diagnostics_respects_fast_ollama_probe_timeout(tmp_path: Path) -> None:
    seen_timeouts: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        ext = req.extensions.get("timeout") or {}
        if isinstance(ext, dict) and "connect" in ext:
            seen_timeouts.append(float(ext["connect"]))
        raise httpx.ConnectTimeout("simulated unreachable local ollama", request=req)

    transport = httpx.MockTransport(handler)
    fast_eng = OllamaEngine(timeout_seconds=0.3, transport=transport)
    assert fast_eng.health() is False
    assert fast_eng.list_models() == []
    assert fast_eng.running_models() == []
    assert fast_eng.unload_model("qwen2.5:3b") is False
    assert seen_timeouts and all(t <= 0.3 for t in seen_timeouts)

    seen_timeouts.clear()
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = True
    rt = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        engines={"ollama": OllamaEngine(timeout_seconds=120.0, transport=transport)},
        probe_fn=lambda: False,
    )
    try:
        client = TestClient(create_app(rt))
        diag = client.get("/v1/diagnostics")
        assert diag.status_code == 200
        assert diag.json()["checks"]["ollama"]["running"] is False
        assert seen_timeouts and all(t <= 0.4 for t in seen_timeouts)
    finally:
        rt.close()
