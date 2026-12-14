"""Milestone 1 tests: local-first connectivity, offline-only guarantees, intelligent routing & API/CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.cli import cli
from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.types import Message, Role
from jarvis.engines import (
    CloudEngine,
    ConnectivityService,
    InferencePipeline,
    MultiEngine,
    OfflineModeError,
    OllamaEngine,
    TaskRouterPolicy,
    register_builtin_models,
)
from jarvis.services import build_runtime


def _make_mock_ollama(captured: list[dict[str, Any]] | None = None) -> OllamaEngine:
    calls = captured if captured is not None else []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:2b"}, {"name": "qwen2.5-coder:7b"}]},
            )
        if req.url.path == "/api/chat":
            payload = json.loads(req.content.decode("utf-8"))
            calls.append(payload)
            if payload.get("stream"):
                lines = [
                    json.dumps(
                        {
                            "model": payload["model"],
                            "message": {"content": "Local "},
                            "done": False,
                        }
                    ),
                    json.dumps(
                        {
                            "model": payload["model"],
                            "message": {"content": "stream"},
                            "done": True,
                            "prompt_eval_count": 6,
                            "eval_count": 2,
                        }
                    ),
                ]
                return httpx.Response(
                    200, content=("\n".join(lines) + "\n").encode("utf-8")
                )
            return httpx.Response(
                200,
                json={
                    "model": payload["model"],
                    "message": {"content": f"Local response from {payload['model']}"},
                    "prompt_eval_count": 10,
                    "eval_count": 4,
                },
            )
        return httpx.Response(404)

    async def async_handler(req: httpx.Request) -> httpx.Response:
        return handler(req)

    return OllamaEngine(
        transport=httpx.MockTransport(handler),
        async_transport=httpx.MockTransport(async_handler),
    )


def _make_failing_cloud(
    creds: CredentialStore, calls: list[dict[str, Any]]
) -> CloudEngine:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append({"url": str(req.url)})
        raise httpx.ConnectError("Network unreachable")

    return CloudEngine(credentials=creds, transport=httpx.MockTransport(handler))


def _make_ok_cloud(creds: CredentialStore, calls: list[dict[str, Any]]) -> CloudEngine:
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        calls.append({"url": str(req.url), "model": body.get("model")})
        return httpx.Response(
            200,
            json={
                "model": body.get("model", "gemini-2.5-flash"),
                "choices": [
                    {"message": {"content": f"Cloud answer ({body.get('model')})"}}
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 5},
            },
        )

    return CloudEngine(credentials=creds, transport=httpx.MockTransport(handler))


def test_connectivity_service_offline_only_skips_probe_and_persists(
    isolated_jarvis_env: Path,
) -> None:
    probe_calls = 0

    def fake_probe() -> bool:
        nonlocal probe_calls
        probe_calls += 1
        return True

    bus = EventBus()
    events: list[str] = []
    bus.subscribe(
        EventType.RUNTIME_MODE_CHANGED, lambda ev: events.append(ev.data["status"])
    )

    cfg = JarvisConfig()
    svc = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, bus=bus, probe_fn=fake_probe
    )
    assert svc.effective_status() == "online"
    assert probe_calls == 1

    snap = svc.set_offline_only(True)
    assert snap["status"] == "offline_only"
    assert snap["internet_reachable"] is False
    assert events == ["offline_only"]

    probe_before = probe_calls
    assert svc.check_internet(force=True) is False
    assert probe_calls == probe_before  # Zero outbound probes in offline_only!

    svc.set_provider_enabled("anthropic", False)
    svc.update_routing(
        task_routes={"coding": "qwen2.5-coder:7b"},
        per_agent_models={"coder": "qwen2.5-coder:7b"},
    )

    # Reload from persisted runtime_state.json
    cfg2 = JarvisConfig()
    svc2 = ConnectivityService(
        config=cfg2, home=isolated_jarvis_env, probe_fn=fake_probe
    )
    assert svc2.offline_only is True
    assert cfg2.intelligence.enabled_providers["anthropic"] is False
    assert cfg2.intelligence.task_routes["coding"] == "qwen2.5-coder:7b"
    assert cfg2.intelligence.per_agent_models["coder"] == "qwen2.5-coder:7b"


def test_pipeline_offline_only_blocks_cloud_requests_and_supports_strict_mode(
    isolated_jarvis_env: Path,
) -> None:
    cfg = JarvisConfig()
    cfg.intelligence.offline_only = True
    cfg.intelligence.fallback_model = "qwen3.5:2b"
    creds = CredentialStore(vault_path=isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("google", "AIza_test_key")

    conn = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, probe_fn=lambda: True
    )
    bus = EventBus()
    routed_events: list[dict[str, Any]] = []
    bus.subscribe(EventType.MODEL_ROUTED, lambda ev: routed_events.append(ev.data))

    cloud_calls: list[dict[str, Any]] = []
    ollama_calls: list[dict[str, Any]] = []
    pipeline = InferencePipeline(
        config=cfg,
        bus=bus,
        credentials=creds,
        connectivity=conn,
        engines={
            "ollama": _make_mock_ollama(ollama_calls),
            "cloud": _make_ok_cloud(creds, cloud_calls),
        },
    )

    # With auto_fallback_local=True (default): silently falls back to local Ollama without touching cloud
    res = pipeline.generate(
        [Message(role=Role.USER, content="Design a distributed consensus protocol")],
        model="google/gemini-2.5-flash",
    )
    assert res["engine"] == "ollama"
    assert res["model"] == "qwen3.5:2b"
    assert res["fallback_used"] is True
    assert cloud_calls == []
    assert len(ollama_calls) == 1
    assert routed_events and routed_events[-1]["fallback_used"] is True

    # With auto_fallback_local=False: strict fail closed with OfflineModeError
    cfg.intelligence.auto_fallback_local = False
    with pytest.raises(OfflineModeError, match="offline_only"):
        pipeline.generate(
            [Message(role=Role.USER, content="Hello")],
            model="google/gemini-2.5-flash",
        )
    assert cloud_calls == []


@pytest.mark.asyncio
async def test_pipeline_cloud_outage_falls_back_in_generate_and_stream(
    isolated_jarvis_env: Path,
) -> None:
    cfg = JarvisConfig()
    cfg.intelligence.offline_only = False
    cfg.intelligence.auto_fallback_local = True
    cfg.intelligence.fallback_model = "qwen3.5:2b"
    creds = CredentialStore(vault_path=isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("google", "AIza_test_key")

    conn = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, probe_fn=lambda: True
    )
    cloud_calls: list[dict[str, Any]] = []
    ollama_calls: list[dict[str, Any]] = []
    pipeline = InferencePipeline(
        config=cfg,
        credentials=creds,
        connectivity=conn,
        engines={
            "ollama": _make_mock_ollama(ollama_calls),
            "cloud": _make_failing_cloud(creds, cloud_calls),
        },
    )

    res = pipeline.generate(
        [Message(role=Role.USER, content="Explain TLS 1.3 handshake")],
        model="google/gemini-2.5-flash",
    )
    assert res["fallback_used"] is True
    assert res["model"] == "qwen3.5:2b"
    assert "Local response from qwen3.5:2b" in res["content"]

    chunks = []
    async for ch in pipeline.stream(
        [Message(role=Role.USER, content="Explain TLS 1.3")],
        model="google/gemini-2.5-flash",
    ):
        chunks.append(ch)
    full_text = "".join(c.content for c in chunks)
    assert "Local stream" in full_text
    assert chunks[-1].metadata.get("fallback_used") is True


def test_task_router_policy_and_manual_override(isolated_jarvis_env: Path) -> None:
    cfg = JarvisConfig()
    cfg.intelligence.offline_only = False
    cfg.learning.routing_policy = "task"
    cfg.intelligence.enabled_providers["google"] = True
    cfg.intelligence.enabled_providers["anthropic"] = False
    cfg.intelligence.task_routes = {
        "coding": "qwen2.5-coder:7b",
        "complex": "google/gemini-2.5-flash",
        "classification": "qwen3.5:2b",
        "voice": "qwen3.5:2b",
        "security_research": "google/gemini-2.5-flash",
        "general": "qwen3.5:2b",
    }
    cfg.intelligence.per_agent_models = {"custom_sec_agent": "qwen2.5-coder:7b"}

    creds = CredentialStore(vault_path=isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("google", "AIza_test_key")
    conn = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, probe_fn=lambda: True
    )

    cloud_calls: list[dict[str, Any]] = []
    ollama_calls: list[dict[str, Any]] = []
    pipeline = InferencePipeline(
        config=cfg,
        credentials=creds,
        connectivity=conn,
        engines={
            "ollama": _make_mock_ollama(ollama_calls),
            "cloud": _make_ok_cloud(creds, cloud_calls),
        },
    )

    coding_preview = pipeline.preview_route(
        query="Refactor this python function and fix bug"
    )
    assert coding_preview["model"] == "qwen2.5-coder:7b"
    assert coding_preview["engine"] == "ollama"

    complex_preview = pipeline.preview_route(
        query="Compare microservices architecture tradeoffs and evaluate scalability strategy in detail"
    )
    assert complex_preview["model"] == "google/gemini-2.5-flash"
    assert complex_preview["engine"] == "cloud"

    agent_preview = pipeline.preview_route(query="Analyze", agent="custom_sec_agent")
    assert agent_preview["model"] == "qwen2.5-coder:7b"

    override_preview = pipeline.preview_route(
        query="Analyze",
        agent="custom_sec_agent",
        model="gemma3:4b",
        model_override=True,
    )
    assert override_preview["model"] == "gemma3:4b"

    # Disabled provider falls back to local Ollama cleanly
    anthropic_preview = pipeline.preview_route(
        model="anthropic/claude-sonnet-4-20250514", model_override=True
    )
    assert anthropic_preview["fallback_used"] is True
    assert anthropic_preview["engine"] == "ollama"
    assert anthropic_preview["fallback_reason"] == "provider_disabled:anthropic"

    register_builtin_models()
    policy = TaskRouterPolicy(
        task_routes=cfg.intelligence.task_routes,
        per_agent_models=cfg.intelligence.per_agent_models,
        fallback_model=cfg.intelligence.fallback_model,
        offline_only=cfg.intelligence.offline_only,
        online=True,
        enabled_providers=cfg.intelligence.enabled_providers,
    )
    multi = MultiEngine(
        engines={
            "ollama": _make_mock_ollama(ollama_calls),
            "cloud": _make_ok_cloud(creds, cloud_calls),
        },
        policy=policy,
        connectivity=conn,
    )
    eng, selected = multi.route(
        [Message(role=Role.USER, content="Audit owasp sqli vulnerability")],
        task_type="security_research",
    )
    assert eng.engine_id == "cloud"
    assert selected == "google/gemini-2.5-flash"


def test_runtime_provider_api_routes_and_cli_mode(isolated_jarvis_env: Path) -> None:
    rt = build_runtime(probe_fn=lambda: True)
    try:
        rt.pipeline.register_engine("ollama", _make_mock_ollama())
        client = TestClient(create_app(rt))

        info = client.get("/v1/info")
        assert info.status_code == 200
        assert info.json()["offline_only"] is False
        assert info.json()["runtime_status"]["status"] == "online"

        providers = client.get("/v1/providers").json()["providers"]
        provider_ids = {p["id"] for p in providers}
        assert {"ollama", "google", "anthropic"}.issubset(provider_ids)

        mode_resp = client.post(
            "/v1/runtime/mode",
            json={
                "offline_only": True,
                "auto_fallback_local": True,
                "fallback_model": "qwen3.5:2b",
            },
        )
        assert mode_resp.status_code == 200
        assert mode_resp.json()["status"] == "offline_only"

        router_resp = client.post(
            "/v1/runtime/router",
            json={
                "task_routes": {"coding": "qwen2.5-coder:7b"},
                "per_agent_models": {"coder": "qwen2.5-coder:7b"},
            },
        )
        assert router_resp.status_code == 200
        assert router_resp.json()["task_routes"]["coding"] == "qwen2.5-coder:7b"

        toggle_resp = client.post(
            "/v1/providers/anthropic/toggle", json={"enabled": True}
        )
        assert toggle_resp.status_code == 200
        assert toggle_resp.json()["enabled_providers"]["anthropic"] is True

        preview = client.post(
            "/v1/runtime/route-preview",
            json={
                "prompt": "Reason deeply",
                "model": "google/gemini-2.5-flash",
                "model_override": True,
            },
        )
        assert preview.status_code == 200
        assert preview.json()["fallback_used"] is True
        assert preview.json()["engine"] == "ollama"

        chat_ok = client.post(
            "/v1/chat/completions",
            json={
                "model": "google/gemini-2.5-flash",
                "model_override": True,
                "messages": [{"role": "user", "content": "Say hello offline"}],
            },
        )
        assert chat_ok.status_code == 200
        assert chat_ok.json()["fallback_used"] is True
        assert chat_ok.json()["model"] == "qwen3.5:2b"

        # Disable auto fallback -> strict HTTP 503 when offline_only
        client.post(
            "/v1/runtime/mode",
            json={"offline_only": True, "auto_fallback_local": False},
        )
        chat_blocked = client.post(
            "/v1/chat/completions",
            json={
                "model": "google/gemini-2.5-flash",
                "model_override": True,
                "messages": [{"role": "user", "content": "Say hello offline"}],
            },
        )
        assert chat_blocked.status_code == 503
    finally:
        rt.close()

    runner = CliRunner()
    res_off = runner.invoke(cli, ["mode", "offline"])
    assert res_off.exit_code == 0
    assert json.loads(res_off.output)["offline_only"] is True

    res_stat = runner.invoke(cli, ["mode", "status"])
    assert res_stat.exit_code == 0
    assert json.loads(res_stat.output)["status"] == "offline_only"

    res_on = runner.invoke(cli, ["mode", "online"])
    assert res_on.exit_code == 0
    assert json.loads(res_on.output)["offline_only"] is False

    res_prev = runner.invoke(cli, ["mode", "route-preview", "Fix python bug"])
    assert res_prev.exit_code == 0
    assert "model" in json.loads(res_prev.output)
