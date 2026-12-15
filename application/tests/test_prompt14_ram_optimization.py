"""Prompt 14 Verification: Critical RAM Optimization, Ollama Bounds, Streaming RAG & Stability."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.core.hardware import effective_ollama_num_ctx, get_process_memory_mb
from jarvis.core.types import HardwareInfo, Message, Role
from jarvis.engines import OllamaEngine
from jarvis.memory.ingestion import RawDocument, extract_text_from_file
from jarvis.services.research import build_text_pdf_bytes
from jarvis.services.runtime import build_runtime
from jarvis.speech.offline import FasterWhisperSTTBackend


def _make_ram_test_runtime(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "jarvis_home"
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = True
    cfg.intelligence.default_model = "qwen3.5:2b"
    cfg.engine.num_ctx = 16384  # Simulate large configured ctx to verify hardware cap

    chat_bodies: list[dict] = []
    deleted_models: list[str] = []
    unloaded_models: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:2b"}, {"name": "qwen2.5-coder:3b"}]},
            )
        if req.url.path == "/api/ps":
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen3.5:2b", "size_vram": 1_800_000_000}]},
            )
        if req.url.path == "/api/delete":
            deleted_models.append(req.content.decode("utf-8", errors="ignore"))
            return httpx.Response(200)
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body.get("keep_alive") == 0 and body.get("messages") == []:
                unloaded_models.append(str(body.get("model")))
                return httpx.Response(200, json={"done": True})
            chat_bodies.append(body)
            return httpx.Response(
                200,
                json={
                    "model": body.get("model", "qwen3.5:2b"),
                    "message": {"role": "assistant", "content": "Optimized response."},
                    "eval_count": 12,
                },
            )
        return httpx.Response(404)

    rt = build_runtime(
        config=cfg,
        home=home,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(handler))},
        probe_fn=lambda: False,
    )
    return rt, ws, home, chat_bodies, unloaded_models, deleted_models


def test_p14_ollama_ctx_keep_alive_low_ram_reclaim_and_voice_unload(
    tmp_path: Path,
) -> None:
    """Verify conservative Ollama num_ctx/keep_alive, idle/low-RAM unload, and STT model release."""
    hw_8g = HardwareInfo(
        platform="windows", cpu_brand="Test CPU", cpu_count=8, ram_gb=8.0, gpu=None
    )
    assert effective_ollama_num_ctx(16384, hardware=hw_8g, free_ram_gb=1.1) == 2048
    assert effective_ollama_num_ctx(16384, hardware=hw_8g, free_ram_gb=2.5) == 4096

    rt, _ws, _home, chat_bodies, unloaded_models, deleted_models = (
        _make_ram_test_runtime(tmp_path)
    )
    try:
        out = rt.pipeline.generate([Message(role=Role.USER, content="Hello Jarvis")])
        assert out["content"] == "Optimized response."
        assert len(chat_bodies) == 1
        assert chat_bodies[0]["keep_alive"] == "120s"
        if rt.hardware.ram_gb <= 8.5:
            assert chat_bodies[0]["options"]["num_ctx"] <= 4096

        # Simulate low free RAM reclaim without deleting any local Ollama models on disk
        eng = rt.pipeline._engines["ollama"]
        evicted = rt.pipeline._local_guard.reclaim_if_needed(
            eng, idle_seconds=120.0, min_free_ram_gb=999.0
        )
        assert "qwen3.5:2b" in evicted
        assert "qwen3.5:2b" in unloaded_models
        assert deleted_models == []

        # Verify STT lazy model unload cleanly frees Whisper reference
        stt = FasterWhisperSTTBackend(model_factory=lambda: {"dummy_weights": True})
        assert stt._get_model() == {"dummy_weights": True}
        assert stt.unload_model() is True
        assert stt.unload_model() is False
    finally:
        rt.close()


def test_p14_hybrid_search_streaming_pdf_bounds_and_wal_cleanup(tmp_path: Path) -> None:
    """Verify bounded HybridSearch batching, PDF extraction caps, and Windows DB handle release."""
    rt, ws, home, _bodies, _unloaded, _deleted = _make_ram_test_runtime(tmp_path)
    for i in range(60):
        rt.ingestion_pipeline.ingest_document(
            RawDocument(
                source="notes",
                source_id=f"doc_{i}",
                content=(
                    f"Document {i}: local quantized inference optimization on 8 GB Windows host."
                    if i % 10 == 0
                    else f"Document {i}: routine log note."
                ),
                title=f"Doc {i}",
            )
        )
    hits = rt.hybrid_search.search("quantized inference optimization", limit=5)
    assert 1 <= len(hits) <= 5
    assert any("quantized" in h["content"].lower() for h in hits)

    multi_pdf = ws / "large_sample.pdf"
    long_text = "\n".join(
        f"Page line {idx}: Jarvis memory bounds verification." for idx in range(180)
    )
    multi_pdf.write_bytes(build_text_pdf_bytes("Multi Page Bounds Test", long_text))
    extracted, dtype = extract_text_from_file(multi_pdf, max_pages=1, max_chars=400)
    assert dtype == "pdf"
    assert len(extracted) <= 400

    # Verify WAL checkpoint + close releases every SQLite lock cleanly on Windows
    rt.close()
    shutil.rmtree(home)
    assert not home.exists()


def test_p14_memory_diagnostics_bounded_history_and_loop_stability(
    tmp_path: Path,
) -> None:
    """Verify lightweight memory diagnostics, bounded buffers, and stable RSS across repeated load."""
    rt, _ws, _home, _bodies, unloaded_models, _deleted = _make_ram_test_runtime(
        tmp_path
    )
    try:
        rt.desktop_service._process_list_fn = lambda: [
            {
                "pid": 1001,
                "name": "python.exe",
                "session": "Console",
                "memory_kb": 122880,
            },
            {
                "pid": 1002,
                "name": "ollama.exe",
                "session": "Console",
                "memory_kb": 524288,
            },
            {
                "pid": 1003,
                "name": "chrome.exe",
                "session": "Console",
                "memory_kb": 327680,
            },
        ]
        client = TestClient(create_app(rt))

        start_mem = get_process_memory_mb()
        assert start_mem["rss_mb"] >= 0.0

        # Execute 35 repeated telemetry + diagnostic + cache cycles to verify stability & bounded buffers
        for i in range(35):
            r_twin = client.get("/v1/digital-twin/snapshot")
            assert r_twin.status_code == 200
            if i % 7 == 0:
                r_diag = client.get("/v1/diagnostics")
                assert r_diag.status_code == 200

        snap = client.get("/v1/digital-twin/snapshot").json()
        mem_diag = snap["memory_diagnostics"]
        assert mem_diag["total_ram_gb"] > 0
        assert mem_diag["ollama_memory_mb"] == 512.0
        assert mem_diag["frontend_memory_mb"] == 320.0
        assert "backend_memory_mb" in mem_diag
        assert "active_workers" in mem_diag
        assert "active_agents" in mem_diag

        # Bounded Digital Twin history (capped at default 30, never growing unbounded)
        hist = client.get("/v1/digital-twin/history?limit=100").json()["history"]
        assert len(hist) <= 30

        diag = client.get("/v1/diagnostics").json()
        assert "memory_diagnostics" in diag
        assert "backend_memory_mb" in diag["memory_diagnostics"]

        # Unload models + clear response caches cleanly
        rt.pipeline._response_cache["k1"] = (time.monotonic(), {"content": "cached"})
        rec = client.post(
            "/v1/diagnostics/recover",
            json={"action": "unload_models"},
        )
        assert rec.status_code == 200
        rec_data = rec.json()
        assert rec_data["cache_cleared"] >= 1
        assert "qwen3.5:2b" in unloaded_models

        end_mem = get_process_memory_mb()
        if start_mem["rss_mb"] > 0 and end_mem["rss_mb"] > 0:
            # Verify no runaway memory growth across 35 full telemetry + diagnostic snapshots
            assert (end_mem["rss_mb"] - start_mem["rss_mb"]) < 35.0

        # Orchestrator cancel tracking & concurrency=1 bounds
        t1 = rt.orchestrator.create_task("Cancelled stress task")
        rt.orchestrator.cancel_task(t1["id"], reason="memory_test")
        assert len(rt.orchestrator._active_task_ids) == 0
    finally:
        rt.close()
