"""Phase 4a tests for engines, routing policies, InferencePipeline, telemetry, and traces."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import EngineRegistry, ModelRegistry, RouterPolicyRegistry
from jarvis.core.types import Message, Role, StepType
from jarvis.db import DatabaseManager
from jarvis.engines import (
    BanditRouterPolicy,
    BudgetExceededError,
    CloudEngine,
    HeuristicRouter,
    InferencePipeline,
    MissingCredentialError,
    MultiEngine,
    OllamaEngine,
    TraceDrivenRouterPolicy,
    analyze_query_complexity,
    ensure_builtin_policies,
    get_engine_instance,
    register_builtin_models,
)
from jarvis.observability import TelemetryStore, TraceCollector, TraceStore
from jarvis.security import GuardrailsEngine, RedactionMode, SecurityBlockError


def _ollama_mock_transport(captured: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "qwen3.5:2b"}, {"name": "gemma3:4b"}]}
            )
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3]]})
        if request.url.path == "/api/pull":
            ndjson = "\n".join(
                [
                    json.dumps({"status": "pulling manifest"}),
                    json.dumps(
                        {"status": "downloading", "completed": 50, "total": 100}
                    ),
                    json.dumps({"status": "success"}),
                ]
            )
            return httpx.Response(200, content=(ndjson + "\n").encode("utf-8"))
        if request.url.path == "/api/delete":
            return httpx.Response(200, json={"status": "deleted"})
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            captured.append(payload)
            if payload.get("stream"):
                lines = [
                    json.dumps(
                        {
                            "model": payload["model"],
                            "message": {"content": "Hello "},
                            "done": False,
                        }
                    ),
                    json.dumps(
                        {
                            "model": payload["model"],
                            "message": {"content": "world"},
                            "done": False,
                        }
                    ),
                    json.dumps(
                        {
                            "model": payload["model"],
                            "message": {"content": "!"},
                            "done": True,
                            "prompt_eval_count": 12,
                            "eval_count": 3,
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
                    "message": {"content": "<think>internal</think>Answer ready"},
                    "prompt_eval_count": 15,
                    "eval_count": 5,
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_ollama_and_openai_compat_protocols() -> None:
    captured: list[dict] = []
    mock = _ollama_mock_transport(captured)
    eng = OllamaEngine(
        host="http://127.0.0.1:11434", transport=mock, async_transport=mock
    )

    assert eng.health() is True
    assert eng.list_models() == ["qwen3.5:2b", "gemma3:4b"]
    assert eng.embed("hello") == [0.1, 0.2, 0.3]
    assert eng.pull_model("qwen3.5:2b")["status"] == "success"
    assert eng.delete_model("qwen3.5:2b") is True

    out = eng.generate(
        [Message(role=Role.USER, content="Describe image", images=["aW1nMQ=="])],
        model="qwen3.5:2b",
    )
    assert "<think>" in out["content"] or "Answer ready" in out["content"]
    assert captured[0]["messages"][0]["images"] == ["aW1nMQ=="]

    chunks = [
        c
        async for c in eng.stream_full(
            [Message(role=Role.USER, content="hi")], model="qwen3.5:2b"
        )
    ]
    assert "".join(c.content for c in chunks) == "Hello world!"
    assert chunks[-1].usage == {
        "prompt_tokens": 12,
        "completion_tokens": 3,
        "total_tokens": 15,
    }

    # OpenAI-compatible runtime check (vLLM)
    def vllm_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "meta-llama/Llama-3-8B"}]})
        return httpx.Response(
            200,
            json={
                "model": "meta-llama/Llama-3-8B",
                "choices": [
                    {"message": {"content": "vllm ok"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
        )

    vllm_mock = httpx.MockTransport(vllm_handler)
    vllm = get_engine_instance(
        "vllm",
        host="http://127.0.0.1:8000",
        transport=vllm_mock,
        async_transport=vllm_mock,
    )
    assert "meta-llama/Llama-3-8B" in vllm.list_models()
    assert (
        vllm.generate(
            [Message(role=Role.USER, content="ping")], model="meta-llama/Llama-3-8B"
        )["content"]
        == "vllm ok"
    )
    assert {
        "ollama",
        "vllm",
        "sglang",
        "llamacpp",
        "mlx",
        "lmstudio",
        "exo",
        "nexa",
        "uzu",
        "cloud",
    } <= set(EngineRegistry.keys())


def test_cloud_engine_credentials_and_adapters(isolated_jarvis_env: Path) -> None:
    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    cloud = CloudEngine(credentials=creds)

    with pytest.raises(MissingCredentialError):
        cloud.generate(
            [Message(role=Role.USER, content="hello")], model="openai/gpt-4o"
        )

    creds.set_cloud_key("openai", "sk-dummy-openai")
    creds.set_cloud_key("anthropic", "sk-ant-dummy")
    creds.set_cloud_key("google", "g-dummy-key")

    def cloud_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.anthropic.com":
            assert request.headers["x-api-key"] == "sk-ant-dummy"
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "Claude response"}],
                    "usage": {"input_tokens": 20, "output_tokens": 4},
                    "stop_reason": "end_turn",
                },
            )
        if request.url.host == "generativelanguage.googleapis.com":
            assert request.url.path == "/v1beta/openai/chat/completions"
            assert request.headers["authorization"] == "Bearer g-dummy-key"
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": "Gemini free response"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 3},
                },
            )
        assert request.headers["authorization"] == "Bearer sk-dummy-openai"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "GPT response"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 14, "completion_tokens": 3},
            },
        )

    mock = httpx.MockTransport(cloud_handler)
    cloud = CloudEngine(credentials=creds, transport=mock, async_transport=mock)
    r_openai = cloud.generate(
        [Message(role=Role.USER, content="hi")], model="openai/gpt-4o"
    )
    r_ant = cloud.generate(
        [
            Message(role=Role.SYSTEM, content="Be brief"),
            Message(role=Role.USER, content="hi"),
        ],
        model="anthropic/claude-sonnet-4-6",
    )
    r_gem = cloud.generate(
        [Message(role=Role.USER, content="hi")], model="google/gemini-2.5-flash"
    )
    assert r_openai["content"] == "GPT response"
    assert r_ant["content"] == "Claude response"
    assert r_gem["content"] == "Gemini free response"


def test_adaptive_routing_policies_and_fallback(isolated_jarvis_env: Path) -> None:
    register_builtin_models()
    ensure_builtin_policies()
    db = DatabaseManager(isolated_jarvis_env)
    try:
        assert {"heuristic", "bandit", "trace_driven"} <= set(
            RouterPolicyRegistry.keys()
        )

        ctx_simple = analyze_query_complexity("hello there")
        ctx_code = analyze_query_complexity(
            "```python\ndef refactor_architecture(a, b):\n    pass\n```\nPlease compare and refactor this architecture trade-off deeply"
        )
        assert ctx_simple.complexity_tier == "simple"
        assert ctx_code.query_class == "coding"
        assert ctx_code.complexity_tier == "complex"

        candidates = [
            ModelRegistry.get("qwen3.5:2b"),
            ModelRegistry.get("qwen3.5:27b"),
            ModelRegistry.get("openai/gpt-4o"),
        ]
        heuristic = HeuristicRouter()
        picked_simple = heuristic.select(ctx_simple, candidates)
        assert picked_simple is not None and picked_simple.model_id == "qwen3.5:2b"

        # Bandit explores all candidates first, then exploits rewarded arm
        bandit = BanditRouterPolicy(db.learning)
        seen = set()
        for _ in range(3):
            sel = bandit.select(ctx_simple, candidates)
            assert sel is not None
            seen.add(sel.model_id)
            bandit.record_outcome(
                sel.model_id, 0.9 if sel.model_id == "qwen3.5:2b" else 0.1, ctx_simple
            )
        assert len(seen) == 3
        best = bandit.select(ctx_simple, candidates)
        assert best is not None and best.model_id == "qwen3.5:2b"

        # Trace-driven policy uses historical traces
        tstore = TraceStore(db.observability)
        for idx in range(2):
            col = TraceCollector(
                query=f"q{idx}", agent="simple", model="qwen3.5:27b", engine="ollama"
            )
            t = col.finish(result="great", outcome="success")
            t.feedback = 0.95
            tstore.save_trace(t)
        td = TraceDrivenRouterPolicy(db.observability)
        chosen_td = td.select(ctx_code, candidates)
        assert chosen_td is not None and chosen_td.model_id == "qwen3.5:27b"

        # MultiEngine falls back cleanly when primary throws EngineConnectionError
        dead_mock = httpx.MockTransport(
            lambda req: (_ for _ in ()).throw(httpx.ConnectError("down"))
        )
        live_mock = httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": "fallback ok"}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                },
            )
        )
        creds = CredentialStore(isolated_jarvis_env / "credentials.json")
        creds.set_cloud_key("openai", "sk-fallback")
        multi = MultiEngine(
            {
                "ollama": OllamaEngine(transport=dead_mock),
                "cloud": CloudEngine(credentials=creds, transport=live_mock),
            },
            candidates=[
                ModelRegistry.get("qwen3.5:2b"),
                ModelRegistry.get("openai/gpt-4o"),
            ],
        )
        res = multi.generate([Message(role=Role.USER, content="hi")])
        assert res["content"] == "fallback ok"
        assert res["engine"] == "cloud"
    finally:
        db.close()


@pytest.mark.asyncio
async def test_inference_pipeline_guardrails_telemetry_and_budget(
    isolated_jarvis_env: Path,
) -> None:
    register_builtin_models()
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    telemetry_store = TelemetryStore(db.observability)
    cfg = JarvisConfig()

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        # Verify multimodal images survived GuardrailsEngine.prepare_messages
        assert payload["messages"][0].get("images") == ["aW1hZ2Ux"]
        # Secret input was redacted before leaving
        assert "sk-secret1234567890abcdef" not in payload["messages"][0]["content"]
        if payload.get("stream"):
            # Stream a secret split across adjacent chunks to verify holdback redaction!
            lines = [
                json.dumps(
                    {
                        "model": "qwen3.5:2b",
                        "message": {"content": "Prefix sk-secret"},
                        "done": False,
                    }
                ),
                json.dumps(
                    {
                        "model": "qwen3.5:2b",
                        "message": {"content": "1234567890abcdef tail"},
                        "done": False,
                    }
                ),
                json.dumps(
                    {
                        "model": "qwen3.5:2b",
                        "message": {"content": ""},
                        "done": True,
                        "prompt_eval_count": 20,
                        "eval_count": 8,
                    }
                ),
            ]
            return httpx.Response(
                200, content=("\n".join(lines) + "\n").encode("utf-8")
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:2b",
                "message": {
                    "content": "Leak ghp_1234567890abcdefghij1234567890abcd here"
                },
                "prompt_eval_count": 30,
                "eval_count": 10,
            },
        )

    mock = httpx.MockTransport(handler)
    ollama = OllamaEngine(transport=mock, async_transport=mock)
    guardrails = GuardrailsEngine(mode=RedactionMode.REDACT, bus=bus)

    try:
        pipe = InferencePipeline(
            config=cfg,
            bus=bus,
            guardrails=guardrails,
            telemetry=telemetry_store,
            engines={"ollama": ollama},
        )
        sync_res = pipe.generate(
            [
                Message(
                    role=Role.USER,
                    content="Analyze image with key sk-secret1234567890abcdef",
                    images=["aW1hZ2Ux"],
                )
            ],
            model="qwen3.5:2b",
        )
        assert "ghp_" not in sync_res["content"]
        assert "REDACTED" in sync_res["content"]
        # Honest default: energy_method == "none" unless explicitly opted in
        assert sync_res["telemetry"]["energy_method"] == "none"
        assert sync_res["telemetry"]["energy_joules"] == 0.0
        assert sync_res["telemetry"]["estimated_savings_usd"] > 0

        stream_chunks = [
            c
            async for c in pipe.stream(
                [Message(role=Role.USER, content="stream check", images=["aW1hZ2Ux"])],
                model="qwen3.5:2b",
            )
        ]
        combined = "".join(c.content for c in stream_chunks)
        assert "sk-secret1234567890abcdef" not in combined
        assert "REDACTED" in combined
        assert "telemetry" in stream_chunks[-1].metadata

        summary = telemetry_store.summary()
        assert summary["total_calls"] == 2
        assert summary["local_calls"] == 2
        assert summary["estimated_savings_usd"] > 0

        # Trace search FTS5 + feedback
        tstore = TraceStore(db.observability)
        col = TraceCollector(
            query="analyze solar output",
            agent="research",
            model="qwen3.5:2b",
            engine="ollama",
        )
        with col.step(StepType.GENERATE, input_data={"prompt": "analyze"}):
            pass
        tr = col.finish(result="solar summary complete", total_tokens=40)
        tstore.save_trace(tr)
        assert len(tstore.search_traces("solar")) == 1
        assert tstore.record_feedback(tr.trace_id, 1.0, outcome="success") is True
        loaded = tstore.get_trace(tr.trace_id)
        assert loaded is not None and loaded.feedback == 1.0

        # EventBus emitted start/end
        types = [e.event_type for e in bus.history()]
        assert EventType.INFERENCE_START in types
        assert EventType.INFERENCE_END in types

        # BLOCK mode halts inference cleanly
        block_pipe = InferencePipeline(
            config=cfg,
            bus=bus,
            guardrails=GuardrailsEngine(mode=RedactionMode.BLOCK, bus=bus),
            telemetry=telemetry_store,
            engines={"ollama": ollama},
        )
        with pytest.raises(SecurityBlockError):
            block_pipe.generate(
                [Message(role=Role.USER, content="key sk-secret1234567890abcdef")]
            )

        # Budget enforcement
        cfg.telemetry.monthly_budget_usd = 0.01
        telemetry_store.record(
            __import__(
                "jarvis.core.types", fromlist=["TelemetryRecord"]
            ).TelemetryRecord(
                model_id="openai/gpt-4o",
                engine="cloud",
                prompt_tokens=100,
                completion_tokens=50,
                total_tokens=150,
                cost_usd=0.05,
            )
        )
        with pytest.raises(BudgetExceededError):
            pipe.generate(
                [Message(role=Role.USER, content="hi")],
                model="openai/gpt-4o",
                engine="cloud",
            )
    finally:
        db.close()
