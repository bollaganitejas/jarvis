"""Prompt 3 verification: local-first AI brain, hardware guard, CPU fallback, privacy consent & offline isolation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.hardware import recommend_model
from jarvis.core.types import GpuInfo, HardwareInfo, Message, Role
from jarvis.engines import (
    CloudEngine,
    ConnectivityService,
    InferencePipeline,
    LocalInferenceGuard,
    OllamaEngine,
    register_builtin_models,
)
from jarvis.services import build_runtime
from jarvis.services.analytics import AnalyticsService


def test_default_models_and_gtx1650_recommendation() -> None:
    register_builtin_models()
    cfg = JarvisConfig()
    assert cfg.intelligence.default_model == "qwen2.5:3b"
    assert cfg.intelligence.fallback_model == "qwen2.5:3b"
    assert cfg.intelligence.task_routes["coding"] == "qwen2.5-coder:3b"
    assert cfg.engine.max_concurrent_local == 1
    assert cfg.intelligence.enabled_providers["anthropic"] is False

    gtx1650 = HardwareInfo(
        platform="windows",
        cpu_brand="Intel i5-9300H",
        cpu_count=8,
        ram_gb=7.84,
        gpu=GpuInfo(vendor="nvidia", name="NVIDIA GeForce GTX 1650", vram_gb=4.0),
    )
    assert recommend_model(gtx1650) == "qwen2.5:3b"


def test_single_model_residency_concurrency_and_cpu_fallback(
    isolated_jarvis_env: Path,
) -> None:
    cfg = JarvisConfig()
    cfg.intelligence.offline_only = True
    loaded_state = {"models": [{"name": "qwen2.5:3b", "size_vram": 2400000000}]}
    unload_calls: list[str] = []
    chat_payloads: list[dict[str, Any]] = []
    attempt_count = 0

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:3b"}, {"name": "qwen2.5-coder:3b"}]},
            )
        if req.url.path == "/api/ps":
            return httpx.Response(200, json=loaded_state)
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body.get("keep_alive") == 0:
                unload_calls.append(str(body["model"]))
                loaded_state["models"] = [
                    m for m in loaded_state["models"] if m["name"] != body["model"]
                ]
                return httpx.Response(200, json={"done": True})
            chat_payloads.append(body)
            attempt_count += 1
            # Simulate CUDA OOM on first GPU attempt, then succeed when retried on CPU (num_gpu == 0)
            if attempt_count == 1 and body.get("options", {}).get("num_gpu", 1) != 0:
                return httpx.Response(
                    500,
                    text="CUDA error: out of memory trying to allocate VRAM on GTX 1650",
                )
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": f"Answered with {body['model']}"},
                    "prompt_eval_count": 8,
                    "eval_count": 4,
                },
            )
        return httpx.Response(404)

    gtx1650 = HardwareInfo(
        platform="windows",
        cpu_brand="Intel i5-9300H",
        cpu_count=8,
        ram_gb=8.0,
        gpu=GpuInfo(vendor="nvidia", name="NVIDIA GeForce GTX 1650", vram_gb=4.0),
    )
    eng = OllamaEngine(transport=httpx.MockTransport(ollama_handler))
    guard = LocalInferenceGuard(
        hardware=gtx1650,
        max_concurrent=1,
        single_model_guard=True,
        allow_cpu_fallback=True,
        acquire_timeout=0.5,
    )
    pipe = InferencePipeline(
        config=cfg,
        engines={"ollama": eng},
        hardware=gtx1650,
        local_guard=guard,
    )

    # Switching to qwen2.5-coder:3b evicts qwen2.5:3b first AND recovers from CUDA OOM via num_gpu=0!
    res = pipe.generate(
        [Message(role=Role.USER, content="Write a function")],
        model="qwen2.5-coder:3b",
    )
    assert "qwen2.5:3b" in unload_calls
    assert res["cpu_fallback_used"] is True
    assert res["execution_device"] == "cpu"
    assert chat_payloads[-1]["options"]["num_gpu"] == 0

    # Safe concurrency limit (max_concurrent=1) times out cleanly while slot is held!
    with guard.acquire_sync(), pytest.raises(Exception, match="Local inference busy"):
        pipe.generate(
            [Message(role=Role.USER, content="Concurrent call")],
            model="qwen2.5:3b",
        )


def test_no_gpu_uses_cpu_immediately(isolated_jarvis_env: Path) -> None:
    cfg = JarvisConfig()
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        seen.append(body)
        return httpx.Response(
            200,
            json={"model": body["model"], "message": {"content": "CPU reply"}},
        )

    cpu_only = HardwareInfo(
        platform="windows", cpu_brand="i5", cpu_count=8, ram_gb=8.0, gpu=None
    )
    pipe = InferencePipeline(
        config=cfg,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(handler))},
        hardware=cpu_only,
    )
    res = pipe.generate([Message(role=Role.USER, content="Hello")], model="qwen2.5:3b")
    assert res["execution_device"] == "cpu"
    assert seen[-1]["options"]["num_gpu"] == 0


def test_privacy_consent_gate_cloud_timeout_and_offline_isolation(
    isolated_jarvis_env: Path,
) -> None:
    cfg = JarvisConfig()
    cfg.intelligence.offline_only = False
    cfg.intelligence.enabled_providers["google"] = True
    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("google", "AIza_official_test_key")

    conn = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, probe_fn=lambda: True
    )
    cloud_calls = 0

    def timeout_cloud(_req: httpx.Request) -> httpx.Response:
        nonlocal cloud_calls
        cloud_calls += 1
        raise httpx.ReadTimeout("Gemini request timed out")

    def local_ollama(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        body = json.loads(req.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"model": body["model"], "message": {"content": "Local safe reply"}},
        )

    pipe = InferencePipeline(
        config=cfg,
        credentials=creds,
        connectivity=conn,
        engines={
            "cloud": CloudEngine(
                credentials=creds, transport=httpx.MockTransport(timeout_cloud)
            ),
            "ollama": OllamaEngine(transport=httpx.MockTransport(local_ollama)),
        },
        hardware=HardwareInfo(
            platform="windows", cpu_brand="i5", cpu_count=8, ram_gb=8.0
        ),
    )

    # 1. Source code / conversation history / private documents blocked from cloud by default consent
    code_route = pipe.preview_route(
        query="Review ```def secret(): return 1```",
        model="google/gemini-2.5-flash",
        model_override=True,
    )
    assert code_route["fallback_used"] is True
    assert "privacy_consent_required:source_code" in code_route["fallback_reason"]
    assert cloud_calls == 0

    history_res = pipe.generate(
        [
            Message(role=Role.USER, content="Turn 1"),
            Message(role=Role.ASSISTANT, content="Reply 1"),
            Message(role=Role.USER, content="Turn 2"),
        ],
        model="google/gemini-2.5-flash",
        model_override=True,
    )
    assert history_res["fallback_used"] is True
    assert history_res["model"] == "qwen2.5:3b"
    assert cloud_calls == 0

    doc_route = pipe.preview_route(
        query="[Document: tax_return.pdf] Summarize numbers",
        model="google/gemini-2.5-flash",
        model_override=True,
    )
    assert "privacy_consent_required:documents" in doc_route["fallback_reason"]

    # 2. Explicit consent allows Gemini; timeout gracefully falls back locally to qwen2.5:3b!
    conn.update_mode_settings(
        cloud_consent={"source_code": True, "history": True, "documents": True}
    )
    timed_res = pipe.generate(
        [Message(role=Role.USER, content="Analyze architecture trade-offs")],
        model="google/gemini-2.5-flash",
        model_override=True,
    )
    assert cloud_calls == 1
    assert timed_res["fallback_used"] is True
    assert timed_res["model"] == "qwen2.5:3b"

    # 3. Simulated disconnected internet (probe returns False) + Offline analytics block
    conn_offline = ConnectivityService(
        config=cfg, home=isolated_jarvis_env, probe_fn=lambda: False
    )
    conn_offline.set_offline_only(True)
    analytics = AnalyticsService(
        home=isolated_jarvis_env, config=cfg.analytics, connectivity=conn_offline
    )
    analytics.set_consent(enabled=True, leaderboard_enabled=False)
    assert analytics.submit_event("test_event")["reason"] == "offline_mode"


def test_models_list_health_and_real_disconnected_mode(
    isolated_jarvis_env: Path,
) -> None:
    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "qwen2.5:3b"},
                        {"name": "qwen2.5-coder:3b"},
                        {"name": "custom-local:latest"},
                    ]
                },
            )
        if req.url.path == "/api/ps":
            return httpx.Response(
                200, json={"models": [{"name": "qwen2.5:3b", "size_vram": 2400000000}]}
            )
        body = json.loads(req.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"model": body["model"], "message": {"content": "Offline ok"}},
        )

    # Disconnected probe fails closed -> ONLINE status shows offline/internet_reachable=False
    rt = build_runtime(
        home=isolated_jarvis_env,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: False,
    )
    try:
        client = TestClient(create_app(rt))

        # Verify /v1/models accurately detects BOTH built-in & custom installed local models!
        m_resp = client.get("/v1/models")
        assert m_resp.status_code == 200
        models = {m["id"]: m for m in m_resp.json()["data"]}
        assert models["qwen2.5:3b"]["installed_local"] is True
        assert models["qwen2.5-coder:3b"]["installed_local"] is True
        assert models["custom-local:latest"]["installed_local"] is True

        # Verify /v1/models/health inspects Ollama, GPU/RAM fit & Gemini consumer-subscription notice
        h_resp = client.get("/v1/models/health")
        assert h_resp.status_code == 200
        health = h_resp.json()
        assert health["ollama"]["running"] is True
        assert health["configured_models"]["assistant"]["model"] == "qwen2.5:3b"
        assert health["configured_models"]["assistant"]["installed"] is True
        assert health["configured_models"]["assistant"]["loaded"] is True
        assert health["configured_models"]["coding"]["model"] == "qwen2.5-coder:3b"
        assert (
            "consumer Gemini subscription"
            in health["cloud_providers"]["google"]["note"]
        )
        assert health["cloud_providers"]["anthropic"]["optional_future"] is True

        # Activate strict OFFLINE MODE explicitly -> zero cloud plugins, zero cloud calls
        mode_res = client.post("/v1/runtime/mode", json={"offline_only": True}).json()
        assert mode_res["status"] == "offline_only"
        plugins = {p["id"]: p for p in client.get("/v1/plugins").json()["plugins"]}
        assert plugins["github_integration"]["blocked_by_offline_mode"] is True
        assert plugins["file_manager"]["available_now"] is True

        # Chat executes locally on qwen2.5:3b seamlessly with internet disconnected
        chat = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Status report"}]},
        )
        assert chat.status_code == 200
        assert chat.json()["model"] == "qwen2.5:3b"
    finally:
        rt.close()


def test_toml_default_model_cascades_and_ollama_404_falls_back_to_installed(
    tmp_path: Path,
) -> None:
    from jarvis.core.config import clear_config_cache, load_config

    toml_path = tmp_path / "jarvis.toml"
    toml_path.write_text(
        '[intelligence]\ndefault_model = "qwen3.5:2b"\n',
        encoding="utf-8",
    )
    clear_config_cache()
    try:
        loaded = load_config(toml_path)
    finally:
        clear_config_cache()
    assert loaded.intelligence.default_model == "qwen3.5:2b"
    assert loaded.intelligence.fallback_model == "qwen3.5:2b"
    assert loaded.intelligence.task_routes["general"] == "qwen3.5:2b"
    assert loaded.intelligence.task_routes["classification"] == "qwen3.5:2b"
    assert loaded.intelligence.task_routes["voice"] == "qwen3.5:2b"
    assert loaded.intelligence.task_routes["coding"] == "qwen2.5-coder:3b"

    def sync_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:2b"}]})
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body["model"] == "qwen2.5:3b":
                return httpx.Response(
                    404,
                    json={"error": "model 'qwen2.5:3b' not found"},
                )
            assert body.get("think") is False
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Recovered via qwen3.5:2b"},
                },
            )
        return httpx.Response(404)

    async def async_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body["model"] == "qwen2.5:3b":
                return httpx.Response(
                    404,
                    json={"error": "model 'qwen2.5:3b' not found"},
                )
            assert body.get("think") is False
            payload = json.dumps(
                {
                    "model": body["model"],
                    "message": {"content": "Stream ok"},
                    "done": True,
                }
            )
            return httpx.Response(200, content=f"{payload}\n".encode())
        return httpx.Response(404)

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.default_model = "qwen3.5:2b"
    rt = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        engines={
            "ollama": OllamaEngine(
                transport=httpx.MockTransport(sync_handler),
                async_transport=httpx.MockTransport(async_handler),
            )
        },
        probe_fn=lambda: False,
    )
    try:
        client = TestClient(create_app(rt))

        # Request referencing unpulled qwen2.5:3b auto-recovers onto installed qwen3.5:2b
        res = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen2.5:3b",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["model"] == "qwen3.5:2b"
        assert data["fallback_used"] is True
        assert "Recovered via qwen3.5:2b" in data["choices"][0]["message"]["content"]

        # Streaming SSE also recovers cleanly from Ollama HTTP 404 before any token
        s_res = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen2.5:3b",
                "stream": True,
                "messages": [{"role": "user", "content": "Hello stream"}],
            },
        )
        assert s_res.status_code == 200
        assert "Stream ok" in s_res.text
        assert "Ollama HTTP 404" not in s_res.text

        # Explicit model_override=True surfaces clear actionable install hint
        ov_res = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen2.5:3b",
                "model_override": True,
                "messages": [{"role": "user", "content": "Strict override"}],
            },
        )
        assert ov_res.status_code == 502
        assert "ollama pull" in ov_res.text
        assert "qwen3.5:2b" in ov_res.text
    finally:
        rt.close()
