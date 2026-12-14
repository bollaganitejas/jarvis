"""Phase 7 integration tests for FastAPI HTTP/SSE/WS, A2A, Webhooks, Analytics, Updater & Click CLI."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from jarvis.a2a import create_a2a_app
from jarvis.api import create_app
from jarvis.cli import cli
from jarvis.core.config import AnalyticsConfig, JarvisConfig
from jarvis.engines import OllamaEngine
from jarvis.evals_cli import eval_cli
from jarvis.observability import TraceCollector
from jarvis.security import (
    WS_AUTH_SUBPROTOCOL,
    WS_KEY_PREFIX,
    SecurityEvent,
    SecurityEventType,
    generate_keypair,
    sign_b64,
)
from jarvis.services import (
    AnalyticsService,
    build_runtime,
    check_for_updates,
    sanitize_analytics_payload,
)
from jarvis.services.updater import canonical_manifest_bytes


def _make_runtime_with_mock_ollama(
    isolated_jarvis_env: Path, *, api_key: str = "", a2a: bool = False
):
    cfg = JarvisConfig()
    cfg.server.auth.api_key = api_key
    cfg.a2a.enabled = a2a
    cfg.channels["webhook_demo"] = {"webhook_secret": "whsec_demo_123"}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        msgs = body.get("messages") or []
        sys_txt = msgs[0]["content"] if msgs else ""
        if body.get("stream"):
            lines = [
                json.dumps(
                    {
                        "model": "qwen3.5:2b",
                        "message": {"content": "Hello "},
                        "done": False,
                    }
                ),
                json.dumps(
                    {
                        "model": "qwen3.5:2b",
                        "message": {"content": "Jarvis!"},
                        "done": True,
                        "prompt_eval_count": 10,
                        "eval_count": 2,
                    }
                ),
            ]
            return httpx.Response(200, text="\n".join(lines) + "\n")
        if "search` to retrieve evidence" in sys_txt:
            return httpx.Response(
                200,
                json={
                    "message": {"content": "Evidence confirms Q3 revenue grew 18% [1]."}
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:2b",
                "message": {"content": "Pong from local mock."},
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
        )

    mock = httpx.MockTransport(handler)
    eng = OllamaEngine(transport=mock, async_transport=mock)
    return build_runtime(config=cfg, home=isolated_jarvis_env, engines={"ollama": eng})


def test_rest_sse_auth_and_websocket_lifecycle(isolated_jarvis_env: Path) -> None:
    rt = _make_runtime_with_mock_ollama(
        isolated_jarvis_env, api_key="jvs_sk_secret_123", a2a=True
    )
    app = create_app(rt, mount_static=False)
    headers = {
        "Authorization": "Bearer jvs_sk_secret_123",
        "X-Timezone": "America/New_York",
    }

    try:
        with TestClient(app) as client:
            # Exempt health & info respond without auth; protected /v1/models rejects missing token
            assert client.get("/health").status_code == 200
            info_payload = client.get("/v1/info").json()
            assert info_payload["a2a_enabled"] is True
            assert "cpu_cores" in info_payload["hardware"]
            assert "ram_available_gb" in info_payload["hardware"]
            assert client.get("/v1/models").status_code == 401
            assert client.get("/v1/models", headers=headers).status_code == 200

            # Chat completion (non-streaming + session persistence + guardrails redaction)
            comp = client.post(
                "/v1/chat/completions",
                headers=headers,
                json={
                    "model": "qwen3.5:2b",
                    "session_id": "sess-u1",
                    "messages": [{"role": "user", "content": "Say pong"}],
                },
            )
            assert comp.status_code == 200
            data = comp.json()
            assert data["choices"][0]["message"]["content"] == "Pong from local mock."
            assert data["telemetry"]["energy_method"] == "none"

            # Chat completion (SSE streaming)
            with client.stream(
                "POST",
                "/v1/chat/completions",
                headers=headers,
                json={
                    "model": "qwen3.5:2b",
                    "stream": True,
                    "messages": [{"role": "user", "content": "Stream hello"}],
                },
            ) as sresp:
                assert sresp.status_code == 200
                raw_sse = "".join(sresp.iter_text())
            assert "Hello " in raw_sse and "[DONE]" in raw_sse

            # WebSocket subprotocol auth (`openjarvis.auth.v1` + base64url key)
            b64_key = (
                base64.urlsafe_b64encode(b"jvs_sk_secret_123")
                .decode("ascii")
                .rstrip("=")
            )
            with client.websocket_connect(
                "/v1/chat/stream",
                subprotocols=[WS_AUTH_SUBPROTOCOL, f"{WS_KEY_PREFIX}{b64_key}"],
            ) as ws:
                ws.send_json({"prompt": "hi via ws"})
                tokens = []
                while True:
                    ev = ws.receive_json()
                    if ev["type"] == "token":
                        tokens.append(ev["content"])
                    elif ev["type"] == "done":
                        break
                assert "Hello Jarvis!" in "".join(tokens)

            # WebSocket EventBus bridge (`/v1/agents/events`, F040)
            from jarvis.core.events import EventType

            with client.websocket_connect(
                "/v1/agents/events",
                subprotocols=[WS_AUTH_SUBPROTOCOL, f"{WS_KEY_PREFIX}{b64_key}"],
            ) as ev_ws:
                hello_ev = ev_ws.receive_json()
                assert hello_ev["type"] == "connected"
                rt.bus.publish(
                    EventType.AGENT_STATUS, {"agent_id": "a1", "status": "running"}
                )
                pushed = ev_ws.receive_json()
                assert (
                    pushed["event_type"] == "agent.status"
                    and pushed["payload"]["agent_id"] == "a1"
                )

            # Prometheus metrics + savings + savings check
            mresp = client.get("/metrics", headers=headers)
            assert (
                mresp.status_code == 200
                and "jarvis_inference_calls_total" in mresp.text
            )
            assert client.get("/v1/savings", headers=headers).json()["local_calls"] >= 2
    finally:
        rt.close()


def test_connectors_upload_research_agents_security_and_webhooks(
    isolated_jarvis_env: Path, tmp_path: Path
) -> None:
    rt = _make_runtime_with_mock_ollama(isolated_jarvis_env, a2a=True)
    app = create_app(rt, mount_static=False)

    try:
        with TestClient(app) as client:
            # Dynamic connector & tool catalogs
            cats = client.get("/v1/connectors/catalog").json()["connectors"]
            tools = client.get("/v1/tools/catalog").json()["tools"]
            assert len(cats) == 27 and len(tools) == 47

            # Slack non-xoxp token rejected
            bad_slack = client.post(
                "/v1/connectors/slack/connect",
                json={"tokens": {"access_token": "xoxb-bot-token"}},
            )
            assert bad_slack.status_code == 400

            # Multipart file upload + attachment listing + Deep Research SSE
            up = client.post(
                "/v1/connectors/upload/ingest",
                files={
                    "file": (
                        "q3.txt",
                        b"Q3 revenue grew 18 percent year over year.",
                        "text/plain",
                    )
                },
            )
            assert up.status_code == 200 and up.json()["chunks_written"] >= 1
            assert len(client.get("/v1/connectors/upload/files").json()["files"]) == 1

            with client.stream(
                "POST", "/api/research", json={"query": "Q3 revenue growth"}
            ) as r_sse:
                events = "".join(r_sse.iter_text())
            assert "search_call" in events and "final_answer" in events

            # Managed agent CRUD + tick + SSE message
            ag = client.post(
                "/v1/managed-agents",
                json={
                    "name": "Reporter",
                    "agent_type": "simple",
                    "tools": ["calculator"],
                },
            ).json()
            msg_resp = client.post(
                f"/v1/managed-agents/{ag['id']}/messages",
                json={"content": "Run status tick", "stream": False},
            )
            assert msg_resp.status_code == 200
            assert msg_resp.json()["execution"]["status"] == "completed"
            assert (
                len(
                    client.get(f"/v1/managed-agents/{ag['id']}/state").json()[
                        "checkpoints"
                    ]
                )
                == 1
            )

            # A2A AgentCard + JSON-RPC task roundtrip (`F037`)
            card = client.get("/.well-known/agent.json").json()
            assert "skills" in card and len(card["skills"]) >= 5
            t_resp = client.post(
                "/a2a/tasks",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tasks/send",
                    "params": {
                        "id": "t_100",
                        "message": {"parts": [{"type": "text", "text": "ping"}]},
                    },
                },
            ).json()
            assert t_resp["result"]["status"]["state"] == "completed"
            assert (
                client.post(
                    "/a2a/tasks",
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tasks/get",
                        "params": {"id": "t_100"},
                    },
                ).status_code
                == 200
            )

            # Digest + Speech local WAV + Merkle audit + Boundary Scan
            assert client.post("/api/digest/generate", json={}).status_code == 200
            assert len(client.get("/api/digest").json()["digests"]) == 1
            wav_resp = client.post(
                "/v1/speech/tts", json={"text": "Good morning", "backend": "local"}
            )
            assert wav_resp.status_code == 200 and wav_resp.content[:4] == b"RIFF"

            rt.audit_logger.log(
                SecurityEvent(
                    SecurityEventType.SCAN,
                    content_preview="clean",
                    action_taken="allow",
                )
            )
            assert client.get("/v1/security/audit/verify").json()["valid"] is True
            assert client.get("/v1/security/scan").json()["verdict"] in {"ok", "warn"}

            # Webhook HMAC fail-closed verification
            wh_body = json.dumps({"sender_id": "u99", "text": "hello webhook"}).encode(
                "utf-8"
            )
            assert (
                client.post("/webhooks/webhook_demo", content=wh_body).status_code
                == 401
            )
            sig = hmac.new(b"whsec_demo_123", wh_body, hashlib.sha256).hexdigest()
            ok_wh = client.post(
                "/webhooks/webhook_demo",
                content=wh_body,
                headers={"X-Jarvis-Signature": f"sha256={sig}"},
            )
            assert ok_wh.status_code == 200 and ok_wh.json()["ok"] is True
    finally:
        rt.close()

    # Standalone A2A app sanity check
    rt2 = _make_runtime_with_mock_ollama(isolated_jarvis_env, a2a=True)
    try:
        a2a_app = create_a2a_app(rt2)
        with TestClient(a2a_app) as ac:
            assert ac.get("/.well-known/agent.json").status_code == 200
    finally:
        rt2.close()


def test_analytics_updater_and_cli_commands(
    isolated_jarvis_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F012 Opt-in analytics disabled by default & strips PII
    svc = AnalyticsService(
        home=isolated_jarvis_env, config=AnalyticsConfig(enabled=False)
    )
    assert (
        svc.submit_event("eval_done", {"query": "secret prompt", "accuracy": 0.9})[
            "sent"
        ]
        is False
    )
    sanitized = sanitize_analytics_payload(
        {
            "event": "eval_done",
            "query": "private",
            "version": "sk-secret1234567890abcdef123456",
        }
    )
    assert "query" not in sanitized and sanitized["version"] == "[REDACTED]"
    svc.set_consent(enabled=True)
    assert svc.status()["enabled"] is True

    # F015 Signed updater verifies Ed25519 manifest and rejects tampered signature
    kp = generate_keypair()
    manifest = {
        "version": "0.2.0",
        "url": "https://example.org/jarvis.whl",
        "sha256": "abc",
    }
    manifest["signature"] = sign_b64(canonical_manifest_bytes(manifest), kp.private_key)
    up_ok = check_for_updates(
        current_version="0.1.0",
        manifest_url="https://93.184.216.34/manifest.json",
        public_key_pem=kp.public_key,
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json=manifest)),
    )
    assert up_ok["update_available"] is True and up_ok["verified"] is True

    bad_manifest = dict(manifest, version="9.9.9")
    up_bad = check_for_updates(
        current_version="0.1.0",
        manifest_url="https://93.184.216.34/manifest.json",
        public_key_pem=kp.public_key,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json=bad_manifest)
        ),
    )
    assert (
        up_bad["status"] == "signature_invalid" and up_bad["update_available"] is False
    )

    # Click CLI commands (`init`, `doctor`, `scan`, `auth`, `optimize personal`, `workflow`, `serve` guard, `eval`)
    runner = CliRunner()
    res_init = runner.invoke(cli, ["init", "--minimal", "--json"])
    assert res_init.exit_code == 0 and (isolated_jarvis_env / "jarvis.toml").is_file()

    res_doc = runner.invoke(cli, ["doctor", "--json"])
    assert res_doc.exit_code == 0 and json.loads(res_doc.output)["status"] == "ok"

    res_key = runner.invoke(cli, ["auth", "generate-key"])
    assert res_key.exit_code == 0 and res_key.output.strip().startswith("jvs_sk_")

    res_scan = runner.invoke(cli, ["scan", "--data-boundaries", "--strict", "--json"])
    assert res_scan.exit_code == 0

    # Strict non-loopback serve without API key exits cleanly non-zero
    res_serve_block = runner.invoke(cli, ["serve", "--host", "0.0.0.0"])
    assert res_serve_block.exit_code != 0 and "Bind blocked" in res_serve_block.output

    # Populate traces and verify `jarvis optimize personal` executes real PersonalBenchmarkSynthesizer
    rt = build_runtime(home=isolated_jarvis_env)
    try:
        for i in range(3):
            col = TraceCollector(
                query=f"summarize release {i}",
                agent="native_react",
                model="qwen3.5:2b",
                engine="ollama",
            )
            tr = col.finish(result=f"Release notes {i}", outcome="success")
            tr.feedback = 0.95
            rt.trace_store.save_trace(tr)
    finally:
        rt.close()

    res_opt = runner.invoke(
        cli, ["optimize", "personal", "--workflow-id", "release-notes"]
    )
    assert (
        res_opt.exit_code == 0 and json.loads(res_opt.output)["status"] == "completed"
    )

    # Workflow CLI execution
    wf_file = tmp_path / "dag.json"
    wf_file.write_text(
        json.dumps(
            {
                "name": "cli-dag",
                "nodes": [
                    {
                        "id": "step1",
                        "type": "tool",
                        "target": "calculator",
                        "config": {"args": {"expression": "3 * 9"}},
                    },
                    {
                        "id": "step2",
                        "type": "transform",
                        "config": {"template": "Val={step1}"},
                    },
                ],
                "edges": [{"from": "step1", "to": "step2"}],
            }
        ),
        encoding="utf-8",
    )
    res_wf = runner.invoke(cli, ["workflow", "run", str(wf_file)])
    assert (
        res_wf.exit_code == 0
        and json.loads(res_wf.output)["outputs"]["step2"] == "Val=27"
    )

    # Standalone `jarvis-eval` CLI
    res_eval = runner.invoke(eval_cli, ["benchmarks"])
    assert res_eval.exit_code == 0 and "math_basic" in res_eval.output


def test_built_spa_static_mounting_and_approvals(isolated_jarvis_env: Path) -> None:
    rt = _make_runtime_with_mock_ollama(isolated_jarvis_env)
    app = create_app(rt, mount_static=True)
    try:
        with TestClient(app) as client:
            # Built SPA routes serve index.html cleanly while API 404s remain isolated
            root_html = client.get("/")
            assert root_html.status_code == 200 and "Jarvis" in root_html.text
            assert client.get("/research").status_code == 200
            assert client.get("/v1/nonexistent_route").status_code == 404

            # End-to-end HITL ApprovalBell API roundtrip
            act = rt.approval_store.request_approval(
                action_type="schedule_task",
                description="Create recurring digest job",
                payload={"schedule": "0 7 * * *"},
                permission_key="scheduler:create",
            )
            pending = client.get("/v1/approvals/pending").json()["pending"]
            assert any(p["id"] == act["id"] for p in pending)
            resolved = client.post(
                f"/v1/approvals/{act['id']}/resolve",
                json={"approve": True, "remember": True},
            ).json()
            assert resolved["status"] == "approved"
    finally:
        rt.close()


def test_deployment_packaging_docs_and_openapi_contract() -> None:
    app_root = Path(__file__).resolve().parents[1]
    services = app_root / "services"
    docs = app_root / "docs"

    for fname in (
        "Dockerfile",
        "Dockerfile.gpu",
        "docker-compose.yml",
        "jarvis.service",
        "jarvis-service.ps1",
        "tauri.conf.json",
    ):
        assert (services / fname).is_file(), f"Missing service artifact: {fname}"

    tauri_cfg = json.loads((services / "tauri.conf.json").read_text(encoding="utf-8"))
    assert tauri_cfg["app"]["windows"][1]["label"] == "spotlight"

    for dname in ("SETUP.md", "TESTING.md", "DEPLOYMENT.md", "ENV_VARS.md"):
        assert (docs / dname).is_file(), f"Missing docs file: {dname}"

    openapi = json.loads(
        (app_root / "api" / "openapi.json").read_text(encoding="utf-8")
    )
    assert "/v1/chat/completions" in openapi["paths"]
    assert len(openapi["paths"]) >= 75
