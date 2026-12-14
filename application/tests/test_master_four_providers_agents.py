"""Master Prompt verification: 4 AI providers, 16 routes, 29 specialists & multi-agent workflows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.agents import SPECIALIST_SPECS, SPECIALISTS_BY_ID
from jarvis.api import create_app
from jarvis.core.config import DEFAULT_TASK_ROUTES, JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.types import Message, Role
from jarvis.engines import (
    PROVIDER_HEALTH,
    PROVIDER_METADATA,
    SUPPORTED_CLOUD_PROVIDERS,
    SUPPORTED_PROVIDERS,
    CloudEngine,
    ConnectivityService,
    EngineConnectionError,
    InferencePipeline,
    OllamaEngine,
    register_builtin_models,
)
from jarvis.engines.cloud import resolve_cloud_provider
from jarvis.services import build_runtime


def test_only_four_providers_and_complete_curated_models(tmp_path: Path) -> None:
    PROVIDER_HEALTH.clear()
    register_builtin_models()

    assert set(SUPPORTED_PROVIDERS) == {"google", "openai", "anthropic", "ollama"}
    assert set(SUPPORTED_CLOUD_PROVIDERS) == {"google", "openai", "anthropic"}
    assert set(PROVIDER_METADATA.keys()) == {"google", "openai", "anthropic", "ollama"}

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    assert set(cfg.intelligence.enabled_providers.keys()) == {
        "google",
        "openai",
        "anthropic",
        "ollama",
    }

    rt = build_runtime(
        config=cfg, home=tmp_path / "jarvis_home", probe_fn=lambda: False
    )
    try:
        client = TestClient(create_app(rt))
        prov_res = client.get("/v1/providers")
        assert prov_res.status_code == 200
        providers = prov_res.json()["providers"]
        assert [p["id"] for p in providers] == [
            "google",
            "openai",
            "anthropic",
            "ollama",
        ]

        # Disallowed third-party providers must be rejected cleanly
        for blocked in ("nvidia", "nim", "groq", "deepseek", "mistral", "openrouter"):
            assert client.post(f"/v1/providers/{blocked}/discover").status_code == 400
            assert (
                client.post(
                    f"/v1/providers/{blocked}/credentials", json={"api_key": "k"}
                ).status_code
                == 400
            )

        models_res = client.get("/v1/models")
        assert models_res.status_code == 200
        by_id = {m["id"]: m for m in models_res.json()["data"]}

        expected_required = {
            # Gemini
            "google/gemini-4-hydrogen",
            "google/gemini-4-neon",
            "google/gemini-3.1-pro-preview",
            # OpenAI
            "openai/gpt-6.3-astra",
            "openai/gpt-6.2-sol",
            "openai/gpt-6.1-terra",
            "openai/gpt-6-luna",
            # Anthropic Claude (9 current + 1 legacy)
            "anthropic/claude-sonnet-5-5",
            "anthropic/claude-opus-5-5",
            "anthropic/claude-sonnet-5",
            "anthropic/claude-sonnet-4-6",
            "anthropic/claude-opus-5",
            "anthropic/claude-opus-4-8",
            "anthropic/claude-opus-4-7",
            "anthropic/claude-opus-4-6",
            "anthropic/claude-haiku-5-5",
            "anthropic/claude-sonnet-4-0",
            # Ollama
            "qwen3.5:2b",
            "qwen2.5-coder:3b",
        }
        assert expected_required <= set(by_id.keys())
        assert by_id["google/gemini-3.1-pro-preview"]["legacy"] is True
        assert by_id["anthropic/claude-sonnet-4-0"]["legacy"] is True
        assert by_id["openai/gpt-6.1-terra"]["supports_vision"] is True
        assert all(m["owned_by"] in SUPPORTED_PROVIDERS for m in by_id.values())
    finally:
        rt.close()


def test_independent_providers_capabilities_and_unconfigured_claude(
    tmp_path: Path,
) -> None:
    PROVIDER_HEALTH.clear()
    seen_payloads: list[dict[str, Any]] = []

    def cloud_handler(req: httpx.Request) -> httpx.Response:
        if (
            req.url.host == "generativelanguage.googleapis.com"
            and req.url.path == "/v1beta/models"
        ):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-4-hydrogen",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-4-neon",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        if req.url.host == "api.openai.com" and req.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}]},
            )
        if req.url.host == "api.anthropic.com" and req.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-opus-5-5"}]},
            )
        body = json.loads(req.content.decode("utf-8"))
        seen_payloads.append({"host": req.url.host, "path": req.url.path, "body": body})
        if req.url.host == "api.anthropic.com" and req.url.path == "/v1/messages":
            if body.get("stream"):
                sse = (
                    'data: {"type":"message_start","message":{"usage":{"input_tokens":11}}}\n\n'
                    'data: {"type":"content_block_delta","delta":{"text":"Claude SSE "}}\n\n'
                    'data: {"type":"content_block_delta","delta":{"text":"ok"}}\n\n'
                    'data: {"type":"message_delta","usage":{"output_tokens":4}}\n\n'
                    'data: {"type":"message_stop"}\n\n'
                )
                return httpx.Response(
                    200,
                    content=sse.encode(),
                    headers={"content-type": "text/event-stream"},
                )
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Claude official OK"}],
                    "usage": {"input_tokens": 10, "output_tokens": 3},
                    "stop_reason": "end_turn",
                },
            )
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [
                    {
                        "message": {"content": f"Reply from {body['model']}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    transport = httpx.MockTransport(cloud_handler)
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = False
    rt = build_runtime(config=cfg, home=tmp_path / "jarvis_home", probe_fn=lambda: True)
    try:
        rt.pipeline.register_engine(
            "cloud",
            CloudEngine(
                credentials=rt.credentials,
                transport=transport,
                async_transport=transport,
            ),
        )
        client = TestClient(create_app(rt))

        # Claude unconfigured initially: must honestly state not configured / credentials required
        prov_before = {
            p["id"]: p for p in client.get("/v1/providers").json()["providers"]
        }
        assert prov_before["anthropic"]["has_credential"] is False
        assert prov_before["anthropic"]["connection_status"] == "not_configured"
        assert (
            "credentials required"
            in prov_before["anthropic"]["connection_label"].lower()
        )

        from jarvis.engines.provider_discovery import check_provider_connection

        claude_unconf = check_provider_connection(
            "anthropic",
            credentials=rt.credentials,
            connectivity=rt.connectivity,
            transport=transport,
        )
        assert claude_unconf["ok"] is False
        assert "consumer claude" in claude_unconf["message"].lower()

        # Configure Gemini & OpenAI and verify capability-aware payloads
        rt.credentials.set_cloud_key("google", "AIzaTestGemini")
        rt.credentials.set_cloud_key("openai", "sk-TestOpenAI")

        g_res = rt.pipeline.generate(
            [Message(role=Role.USER, content="Hello Hydrogen")],
            model="google/gemini-4-hydrogen",
            model_override=True,
            reasoning_effort="low",
        )
        assert g_res["model"] == "google/gemini-4-hydrogen"
        assert g_res["provider"] == "google"
        assert seen_payloads[-1]["body"].get("reasoning_effort") == "low"

        # OpenAI GPT-6 uses max_completion_tokens rather than max_tokens; Terra omits unsupported reasoning_effort
        o_res = rt.pipeline.generate(
            [Message(role=Role.USER, content="Describe UI screenshot")],
            model="openai/gpt-6.1-terra",
            model_override=True,
            reasoning_effort="high",
        )
        assert o_res["model"] == "openai/gpt-6.1-terra"
        assert "max_completion_tokens" in seen_payloads[-1]["body"]
        assert "max_tokens" not in seen_payloads[-1]["body"]
        assert "reasoning_effort" not in seen_payloads[-1]["body"]

        # Add Claude credentials later without code changes & verify sync + SSE streaming
        assert (
            client.post(
                "/v1/providers/anthropic/credentials",
                json={"api_key": "sk-ant-test-key"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/v1/providers/anthropic/toggle", json={"enabled": True}
            ).status_code
            == 200
        )
        claude_res = rt.pipeline.generate(
            [Message(role=Role.USER, content="Hello Claude")],
            model="anthropic/claude-sonnet-5-5",
            model_override=True,
        )
        assert "Claude official OK" in claude_res["content"]

        # Real SSE streaming on /v1/chat/completions for Anthropic
        sse_res = client.post(
            "/v1/chat/completions",
            json={
                "model": "anthropic/claude-sonnet-5-5",
                "model_override": True,
                "stream": True,
                "messages": [{"role": "user", "content": "Stream Claude"}],
            },
        )
        assert sse_res.status_code == 200
        sse_deltas: list[str] = []
        for raw_line in sse_res.text.splitlines():
            if not raw_line.startswith("data: "):
                continue
            item = raw_line[6:].strip()
            if item and item != "[DONE]":
                pkt = json.loads(item)
                d = ((pkt.get("choices") or [{}])[0].get("delta") or {}).get(
                    "content"
                ) or ""
                if d:
                    sse_deltas.append(d)
        assert "".join(sse_deltas) == "Claude SSE ok"
        assert len(sse_deltas) >= 2

        # Unsupported provider must raise cleanly
        with pytest.raises(EngineConnectionError):
            resolve_cloud_provider("nvidia/llama-3")
    finally:
        rt.close()


def test_16_routes_provider_priority_quota_fallback_privacy_and_offline_mode(
    tmp_path: Path,
) -> None:
    PROVIDER_HEALTH.clear()
    assert len(DEFAULT_TASK_ROUTES) == 16

    call_log: list[dict[str, Any]] = []

    def fallback_cloud_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        call_log.append({"host": req.url.host, "model": body["model"]})
        if req.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": 429,
                        "message": "You exceeded your current quota.",
                    }
                },
            )
        if req.url.host == "api.openai.com":
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [
                        {
                            "message": {"content": "OpenAI Sol fallback OK"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )
        return httpx.Response(404)

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:2b"}, {"name": "qwen2.5-coder:3b"}]},
            )
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            call_log.append({"host": "ollama", "model": body["model"]})
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": f"Local {body['model']} reply"},
                    "prompt_eval_count": 8,
                    "eval_count": 4,
                },
            )
        return httpx.Response(404)

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = False
    cfg.intelligence.fallback_model = "qwen3.5:2b"
    cfg.intelligence.short_response_mode = True
    creds = CredentialStore(tmp_path / "creds.json")
    creds.set_cloud_key("google", "AIzaTest")
    creds.set_cloud_key("openai", "sk-OpenAITest")
    conn = ConnectivityService(
        config=cfg, home=tmp_path / "home", probe_fn=lambda: True
    )
    pipe = InferencePipeline(
        config=cfg,
        credentials=creds,
        connectivity=conn,
        engines={
            "cloud": CloudEngine(
                credentials=creds, transport=httpx.MockTransport(fallback_cloud_handler)
            ),
            "ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler)),
        },
    )

    # 1. Google 429 quota fails -> falls back to #2 OpenAI cleanly for non-private query
    res = pipe.generate(
        [Message(role=Role.USER, content="Summarize climate policy trends")],
        model="google/gemini-4-neon",
        task_type="complex",
    )
    assert res["provider"] == "openai"
    assert res["fallback_used"] is True
    assert "OpenAI Sol" in res["content"] or "astra" in res["model"]

    # Check honest quota error recorded on Google
    g_snap = PROVIDER_HEALTH.snapshot(
        "google", has_credential=True, enabled=True, offline_only=False
    )
    assert g_snap["connection_status"] == "quota_exceeded"

    # 2. Privacy rule: private document MUST NOT silently fail over from Google to OpenAI when consent denied
    call_log.clear()
    priv_res = pipe.generate(
        [Message(role=Role.USER, content="[document] confidential contract terms")],
        model="google/gemini-4-neon",
        task_type="document_analysis",
    )
    assert priv_res["provider"] == "ollama"
    assert priv_res["model"] == "qwen3.5:2b"
    assert all(entry["host"] == "ollama" for entry in call_log)

    # 3. Deterministic response cache hit on repeated classification call
    c1 = pipe.generate(
        [Message(role=Role.USER, content="Classify sentiment: great")],
        model="qwen3.5:2b",
        task_type="classification",
        temperature=0.0,
    )
    c2 = pipe.generate(
        [Message(role=Role.USER, content="Classify sentiment: great")],
        model="qwen3.5:2b",
        task_type="classification",
        temperature=0.0,
    )
    assert c1["cache_hit"] is False and c2["cache_hit"] is True
    assert pipe.performance_snapshot()["cache_hits"] >= 1

    # 4. Offline mode blocks all cloud providers cleanly
    conn.set_offline_only(True)
    call_log.clear()
    off_res = pipe.generate(
        [Message(role=Role.USER, content="Solve math puzzle")],
        model="openai/gpt-6.3-astra",
        task_type="complex",
    )
    assert off_res["provider"] == "ollama"
    assert all(entry["host"] == "ollama" for entry in call_log)


def test_29_specialist_agents_assignments_and_multi_agent_collaboration(
    tmp_path: Path,
) -> None:
    assert len(SPECIALIST_SPECS) == 29
    assert len(SPECIALISTS_BY_ID) == 29

    categories = {s.category for s in SPECIALIST_SPECS}
    assert categories == {
        "core",
        "research",
        "development",
        "knowledge",
        "system",
        "security",
    }

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:2b"}, {"name": "qwen2.5-coder:3b"}]},
            )
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {
                        "content": f"[{body['model']}] Specialist verified analysis."
                    },
                    "prompt_eval_count": 15,
                    "eval_count": 8,
                },
            )
        return httpx.Response(404)

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = True
    cfg.intelligence.fallback_model = "qwen3.5:2b"
    rt = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: False,
    )
    try:
        client = TestClient(create_app(rt))

        sp_res = client.get("/v1/specialists")
        assert sp_res.status_code == 200
        data = sp_res.json()
        assert data["total"] == 29
        assert data["categories"] == {
            "core": 5,
            "research": 6,
            "development": 6,
            "knowledge": 4,
            "system": 5,
            "security": 3,
        }

        # Reassign coding specialist model cleanly via configuration endpoint
        assign = client.post(
            "/v1/specialists/coding/assignment",
            json={"model": "qwen3.5:2b", "provider": "ollama"},
        )
        assert assign.status_code == 200
        assert assign.json()["preferred_model"] == "qwen3.5:2b"
        assert assign.json()["is_overridden"] is True

        # Simple prompt must NOT waste multi-agent calls
        simple_collab = client.post(
            "/v1/agents/collaborate",
            json={"goal": "hello", "workflow": "auto", "use_cache": False},
        )
        assert simple_collab.status_code == 200
        assert simple_collab.json()["metrics"]["agent_calls"] == 1

        # Complex project analysis runs structured multi-agent workflow & caches repeat
        proj_collab = client.post(
            "/v1/agents/collaborate",
            json={
                "goal": "Analyze my Python project and explain its architecture.",
                "workflow": "project_analysis",
                "max_parallel": 2,
                "use_cache": True,
            },
        )
        assert proj_collab.status_code == 200
        p_body = proj_collab.json()
        handoff_ids = [h["agent_id"] for h in p_body["handoffs"]]
        assert "task_planner" in handoff_ids
        assert "coding" in handoff_ids and "architecture" in handoff_ids
        assert "documentation" in handoff_ids and "quality_verifier" in handoff_ids
        assert p_body["metrics"]["model_calls"] >= 5

        # Cached repeat returns immediately cleanly
        cached_proj = client.post(
            "/v1/agents/collaborate",
            json={
                "goal": "Analyze my Python project and explain its architecture.",
                "workflow": "project_analysis",
                "use_cache": True,
            },
        )
        assert cached_proj.status_code == 200
        assert cached_proj.json()["cache_hit"] is True
    finally:
        rt.close()
