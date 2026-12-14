"""Verification tests for Prompt 13: Response Speed, Streaming, Context & Project Caching."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient
from jarvis.api.app import create_app
from jarvis.core.config import JarvisConfig
from jarvis.core.types import Message, Role, StreamChunk
from jarvis.engines.base import InferenceEngine
from jarvis.engines.cloud import CloudEngine
from jarvis.memory.project_cache import ProjectIntelligenceCache
from jarvis.prompts.context_optimizer import optimize_messages
from jarvis.services.runtime import build_runtime


class _MultiChunkStreamEngine(InferenceEngine):
    """Fake engine emitting short incremental deltas to verify zero-stall streaming."""

    def __init__(self, engine_id: str = "cloud") -> None:
        self.engine_id = engine_id
        self.calls = 0

    def health(self) -> bool:
        return True

    def list_models(self) -> list[str]:
        return (
            ["google/gemini-4-hydrogen", "google/gemini-4-neon"]
            if self.engine_id == "cloud"
            else ["qwen3.5:2b"]
        )

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        return {
            "content": f"Answer from {model} (thinking={kwargs.get('reasoning_effort', '')})",
            "model": model,
            "usage": {"prompt_tokens": 18, "completion_tokens": 10, "total_tokens": 28},
        }

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        self.calls += 1
        for idx, tok in enumerate(["Hi ", "there, ", "fast ", "Jarvis!"]):
            yield StreamChunk(
                content=tok,
                model=model,
                finish_reason="stop" if idx == 3 else None,
            )


def test_fast_mode_gemini4_thinking_config_and_zero_thinking_budget(
    tmp_path: Path,
) -> None:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        seen.append({"path": req.url.path, "body": body})
        if ":generateContent" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Deep Neon native response."}]}}
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 20,
                        "candidatesTokenCount": 8,
                        "totalTokenCount": 28,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [
                    {
                        "message": {"content": "Hydrogen low-thinking reply."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 14, "completion_tokens": 6},
            },
        )

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.offline_only = False
    cfg.intelligence.cloud_consent_history = True
    cfg.intelligence.cloud_consent_source_code = True
    rt = build_runtime(config=cfg, home=tmp_path / "home", probe_fn=lambda: True)
    try:
        transport = httpx.MockTransport(handler)
        rt.pipeline.register_engine(
            "cloud",
            CloudEngine(
                credentials=rt.credentials,
                transport=transport,
                async_transport=transport,
            ),
        )
        rt.credentials.set_cloud_key("google", "AIzaTestKey123")

        # Ordinary question with model=None routes to Gemini 4 Hydrogen + LOW thinking, never thinking_budget
        res_simple = rt.pipeline.generate(
            [Message(role=Role.USER, content="What is FastAPI?")]
        )
        assert res_simple["model"] == "google/gemini-4-hydrogen"
        assert seen[-1]["body"].get("reasoning_effort") == "low"
        assert "thinking_budget" not in seen[-1]["body"]

        # Complex debugging routes to Gemini 4 Neon + HIGH thinking
        res_debug = rt.pipeline.generate(
            [Message(role=Role.USER, content="Debug concurrency deadlock")],
            task_type="debugging",
        )
        assert res_debug["model"] == "google/gemini-4-neon"
        assert seen[-1]["body"].get("reasoning_effort") == "high"
        assert "thinking_budget" not in seen[-1]["body"]

        # XHIGH on supported Gemini 4 Neon uses native thinkingConfig.thinkingLevel = "XHIGH", never thinking_budget
        res_xhigh = rt.pipeline.generate(
            [Message(role=Role.USER, content="Deep mathematical proof analysis")],
            model="google/gemini-4-neon",
            model_override=True,
            reasoning_effort="xhigh",
        )
        assert "Deep Neon native response." in res_xhigh["content"]
        native_req = seen[-1]["body"]
        assert (
            native_req["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "XHIGH"
        )
        assert "thinking_budget" not in str(native_req)
    finally:
        rt.close()


def test_zero_stall_streaming_direct_fast_path_and_perf_metrics(tmp_path: Path) -> None:
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.intelligence.cloud_consent_history = True
    cloud_mock = _MultiChunkStreamEngine("cloud")
    local_mock = _MultiChunkStreamEngine("ollama")
    rt = build_runtime(
        config=cfg,
        home=tmp_path / "home",
        engines={"cloud": cloud_mock, "ollama": local_mock},
        probe_fn=lambda: True,
    )
    try:
        rt.credentials.set_cloud_key("google", "AIzaTestStream")
        rt.connectivity.set_offline_only(False)
        with TestClient(create_app(container=rt)) as client:
            # 1. Incremental SSE streaming does NOT buffer short chunks up to 64 chars
            deltas: list[str] = []
            with client.stream(
                "POST",
                "/v1/chat/completions",
                json={
                    "stream": True,
                    "response_style": "brief",
                    "messages": [
                        {"role": "user", "content": "Explain caching concisely."}
                    ],
                },
            ) as sresp:
                assert sresp.status_code == 200
                for line in sresp.iter_lines():
                    if line.startswith("data: "):
                        raw = line[6:].strip()
                        if raw and raw != "[DONE]":
                            pkt = json.loads(raw)
                            d = (
                                (pkt.get("choices") or [{}])[0].get("delta") or {}
                            ).get("content") or ""
                            if d:
                                deltas.append(d)
            assert len(deltas) >= 4
            assert "".join(deltas) == "Hi there, fast Jarvis!"

            # 2. Direct zero-LLM fast path handles greeting & system info immediately
            calls_before = cloud_mock.calls + local_mock.calls
            fast_greet = client.post(
                "/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "Hello Jarvis"}]},
            )
            assert fast_greet.status_code == 200
            assert fast_greet.json()["telemetry"]["fast_path"] is True
            fast_ram = client.post(
                "/v1/chat/completions",
                json={
                    "messages": [
                        {"role": "user", "content": "How much ram is available?"}
                    ]
                },
            )
            assert fast_ram.status_code == 200
            assert "RAM" in fast_ram.json()["choices"][0]["message"]["content"]
            assert (cloud_mock.calls + local_mock.calls) == calls_before

            # 3. Live /v1/performance & /v1/diagnostics report measured TTFT, latency & fast hits
            perf = client.get("/v1/performance").json()["pipeline"]
            assert perf["fast_path_hits"] >= 2
            assert perf["model_calls"] >= 1
            assert perf["avg_latency_ms"] >= 0.0
            diag = client.get("/v1/diagnostics").json()
            assert "performance" in diag and "project_cache" in diag
    finally:
        rt.close()


def test_context_optimizer_and_incremental_project_cache(tmp_path: Path) -> None:
    msgs = [
        Message(role=Role.SYSTEM, content="You are Jarvis."),
        Message(role=Role.SYSTEM, content="You are Jarvis."),  # duplicate
    ]
    for i in range(14):
        msgs.append(
            Message(role=Role.USER, content=f"Turn {i}: Architecture note " * 8)
        )
        msgs.append(
            Message(role=Role.ASSISTANT, content=f"Reply {i}: Summary note " * 8)
        )
    msgs.append(Message(role=Role.USER, content="Final question?"))

    opt = optimize_messages(
        msgs, max_context_tokens=450, keep_recent_turns=4, response_style="brief"
    )
    assert opt.deduplicated_blocks == 1
    assert opt.compressed_turns > 0
    assert opt.optimized_tokens < opt.original_tokens
    assert opt.messages[-1].content == "Final question?"
    assert any(
        "Response style: BRIEF" in m.content
        for m in opt.messages
        if m.role == Role.SYSTEM
    )

    # Incremental SQLite ProjectIntelligenceCache
    cfg = JarvisConfig()
    rt = build_runtime(config=cfg, home=tmp_path / "home", probe_fn=lambda: True)
    try:
        proj = tmp_path / "demo_proj"
        proj.mkdir()
        (proj / "app.py").write_text(
            "import os\ndef main():\n    return 1\n", encoding="utf-8"
        )
        (proj / "ui.ts").write_text(
            "export function renderHud() { return true; }\n", encoding="utf-8"
        )

        cache: ProjectIntelligenceCache = rt.project_cache
        r1 = cache.index_project(proj)
        assert (
            r1["total_files"] == 2 and r1["reindexed"] == 2 and r1["cache_hit"] is False
        )

        # Second pass with unchanged files hits cache (0 reindexed)
        r2 = cache.index_project(proj)
        assert r2["cache_hit"] is True and r2["reindexed"] == 0

        # Modify only 1 file -> incremental reindex touches only changed file
        time.sleep(0.02)
        (proj / "app.py").write_text(
            "import sys\ndef updated_main():\n    return 2\n", encoding="utf-8"
        )
        r3 = cache.index_project(proj)
        assert (
            r3["cache_hit"] is False and r3["reindexed"] == 1 and r3["unchanged"] == 1
        )
        syms = cache.search_symbols("updated_main", project_dir=proj)
        assert len(syms) == 1 and "updated_main" in syms[0]["symbols"]
    finally:
        rt.close()


def test_voice_response_style_tts_stream_and_background_task(tmp_path: Path) -> None:
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cloud_mock = _MultiChunkStreamEngine("cloud")
    local_mock = _MultiChunkStreamEngine("ollama")
    rt = build_runtime(
        config=cfg,
        home=tmp_path / "home",
        engines={"cloud": cloud_mock, "ollama": local_mock},
        probe_fn=lambda: True,
    )
    try:
        with TestClient(create_app(container=rt)) as client:
            # Voice response style command updates runtime style with zero LLM call
            calls_before = local_mock.calls + cloud_mock.calls
            vres = client.post(
                "/v1/voice/command",
                json={
                    "transcript": "Hey Jarvis, switch to brief responses",
                    "speak": False,
                },
            )
            assert vres.status_code == 200
            assert vres.json()["intent"] == "set_response_style"
            assert rt.connectivity.status_snapshot()["response_style"] == "brief"
            assert (local_mock.calls + cloud_mock.calls) == calls_before

            # Streaming sentence TTS produces incremental chunks cleanly
            tts = client.post(
                "/v1/speech/tts/stream",
                json={
                    "text": "First sentence ready. Second sentence follows.",
                    "backend": "local",
                },
            )
            assert tts.status_code == 200
            assert "chunk_index" in tts.text and "[DONE]" in tts.text

            # Background task queues immediately without blocking and completes asynchronously
            bg = client.post(
                "/v1/orchestrator/tasks",
                json={"goal": "Analyze architecture overview", "background": True},
            )
            assert bg.status_code == 200
            task_id = bg.json()["id"]
            assert bg.json()["background"] is True

            final_status = bg.json()["status"]
            for _ in range(40):
                detail = client.get(f"/v1/orchestrator/tasks/{task_id}").json()
                final_status = detail["status"]
                if final_status in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(0.05)
            assert final_status == "completed"
    finally:
        rt.close()
