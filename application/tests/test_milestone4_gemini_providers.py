"""Milestone 4 tests: Google Gemini official API discovery, connection tests & usage tracking."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.credentials import CredentialStore
from jarvis.core.registry import ModelRegistry
from jarvis.core.types import Message, Role
from jarvis.engines import (
    CloudEngine,
    EngineConnectionError,
    MissingCredentialError,
    OllamaEngine,
    check_provider_connection,
    discover_gemini_models,
    provider_usage_breakdown,
)
from jarvis.services import build_runtime


def test_discover_gemini_models_and_connection_testing(
    isolated_jarvis_env: Path,
) -> None:
    creds = CredentialStore(isolated_jarvis_env / "credentials.json")

    with pytest.raises(MissingCredentialError, match="consumer Gemini subscriptions"):
        discover_gemini_models(creds)

    creds.set_cloud_key("google", "AIza_invalid_test")

    def bad_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "API key invalid"}})

    with pytest.raises(EngineConnectionError, match="403"):
        discover_gemini_models(creds, transport=httpx.MockTransport(bad_handler))

    creds.set_cloud_key("google", "AIza_official_valid")

    def ok_gemini_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1beta/models"
        assert req.url.params["key"] == "AIza_official_valid"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "displayName": "Gemini 2.5 Flash",
                        "inputTokenLimit": 1048576,
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/gemini-2.5-pro",
                        "displayName": "Gemini 2.5 Pro",
                        "inputTokenLimit": 1048576,
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/embedding-001",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
        )

    models = discover_gemini_models(
        creds, transport=httpx.MockTransport(ok_gemini_handler)
    )
    ids = {m["id"] for m in models}
    assert ids == {"google/gemini-2.5-flash", "google/gemini-2.5-pro"}
    assert ModelRegistry.contains("google/gemini-2.5-pro")

    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        # In strict offline-only mode, testing Gemini does NOT hit network!
        outbound_calls = 0

        def counting_handler(_req: httpx.Request) -> httpx.Response:
            nonlocal outbound_calls
            outbound_calls += 1
            return httpx.Response(200, json={})

        rt.connectivity.set_offline_only(True)
        offline_test = check_provider_connection(
            "google",
            credentials=creds,
            connectivity=rt.connectivity,
            transport=httpx.MockTransport(counting_handler),
        )
        assert offline_test["ok"] is False
        assert offline_test["blocked_offline"] is True
        assert outbound_calls == 0

        # Online test with mock transport succeeds cleanly
        rt.connectivity.set_offline_only(False)
        online_test = check_provider_connection(
            "google",
            credentials=creds,
            connectivity=rt.connectivity,
            transport=httpx.MockTransport(ok_gemini_handler),
        )
        assert online_test["ok"] is True
        assert "google/gemini-2.5-flash" in online_test["models"]
    finally:
        rt.close()


def test_provider_api_credentials_usage_and_offline_discovery_block(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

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
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ]
                },
            )
        body = json.loads(req.content.decode("utf-8"))
        calls.append(body)
        return httpx.Response(
            200,
            json={
                "model": body.get("model", "gemini-2.5-flash"),
                "choices": [{"message": {"content": "Gemini live OK"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25},
            },
        )

    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:2b"}]})
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:2b",
                "message": {"content": "Local OK"},
                "prompt_eval_count": 20,
                "eval_count": 10,
            },
        )

    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        rt.pipeline.register_engine(
            "ollama", OllamaEngine(transport=httpx.MockTransport(ollama_handler))
        )
        rt.pipeline.register_engine(
            "cloud",
            CloudEngine(
                credentials=rt.credentials, transport=httpx.MockTransport(cloud_handler)
            ),
        )
        client = TestClient(create_app(rt))

        # Store official Gemini key via API (never echoes secret)
        cred_resp = client.post(
            "/v1/providers/google/credentials",
            json={"api_key": "AIza_api_endpoint_key"},
        )
        assert cred_resp.status_code == 200 and cred_resp.json()["configured"] is True
        assert rt.credentials.get_cloud_key("google") == "AIza_api_endpoint_key"

        # Empty key rejected cleanly
        assert (
            client.post(
                "/v1/providers/google/credentials", json={"api_key": "   "}
            ).status_code
            == 400
        )

        # Provider list surfaces consumer-vs-API distinction & Anthropic optionality
        provs = {p["id"]: p for p in client.get("/v1/providers").json()["providers"]}
        assert "consumer Gemini" in provs["google"]["auth_note"]
        assert provs["anthropic"]["enabled"] is False
        assert provs["google"]["has_credential"] is True

        # Generate one cloud Gemini call and one local Ollama call, then check usage aggregation
        rt.pipeline.generate(
            [Message(role=Role.USER, content="Complex analysis prompt")],
            model="google/gemini-2.5-flash",
            model_override=True,
        )
        rt.pipeline.generate(
            [Message(role=Role.USER, content="Hello")], model="qwen3.5:2b"
        )

        usage = provider_usage_breakdown(rt.telemetry_store)
        assert usage["by_provider"]["google"]["calls"] == 1
        assert usage["by_provider"]["google"]["tokens"] == 125
        assert usage["by_provider"]["ollama"]["calls"] == 1
        assert client.get("/v1/providers/usage").status_code == 200

        # Ollama test passes offline cleanly, whereas Gemini discovery returns 503 when offline_only=True
        client.post("/v1/runtime/mode", json={"offline_only": True})
        assert client.post("/v1/providers/google/discover").status_code == 503
        test_res = client.post("/v1/providers/google/test").json()
        assert test_res["blocked_offline"] is True

        # Discovery route works online with official endpoint
        client.post("/v1/runtime/mode", json={"offline_only": False})
        monkeypatch.setattr(
            "jarvis.engines.provider_discovery.discover_gemini_models",
            lambda creds, **kw: [
                {"id": "google/gemini-2.5-flash", "provider": "google"}
            ],
        )
        disc = client.post("/v1/providers/google/discover")
        assert disc.status_code == 200 and disc.json()["count"] == 1
    finally:
        rt.close()
