"""Prompt 12 & 13 Comprehensive Tests: Read-Only Digital Twin & Jarvis Research Department."""

from __future__ import annotations

import json
import os
from io import BytesIO
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.core.hardware import (
    detect_hardware,
    detect_live_resources,
    detect_physical_cores,
)
from jarvis.desktop.windows import _windows_list_processes
from jarvis.engines import OllamaEngine
from jarvis.memory.ingestion import extract_text_from_file
from jarvis.services.research import build_text_pdf_bytes
from jarvis.services.runtime import build_runtime


def _make_runtime(
    tmp_path: Path,
    *,
    offline_only: bool = True,
    with_ollama_mock: bool = True,
    online_reachable: bool = False,
    research_transport: httpx.BaseTransport | None = None,
):
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "jarvis_home"
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = offline_only
    cfg.intelligence.default_model = "qwen3.5:2b"

    unload_calls: list[str] = []

    def ollama_handler(req: httpx.Request) -> httpx.Response:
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
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            if body.get("keep_alive") == 0 and body.get("messages") == []:
                unload_calls.append(str(body.get("model")))
                return httpx.Response(200, json={"done": True})
            return httpx.Response(
                200,
                json={
                    "model": body.get("model", "qwen3.5:2b"),
                    "message": {
                        "role": "assistant",
                        "content": (
                            "Grounded executive summary synthesizing retrieved sources [S1] and [S2].\n"
                            "- Both sources highlight bounded 8 GB RAM optimization [S1, S2]."
                        ),
                    },
                    "eval_count": 32,
                },
            )
        return httpx.Response(404)

    engines = (
        {"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))}
        if with_ollama_mock
        else None
    )
    rt = build_runtime(
        config=cfg,
        home=home,
        engines=engines,
        probe_fn=lambda: online_reachable,
    )
    rt.desktop_service.update_policy(authorized_dirs=[str(ws)])
    if research_transport is not None and rt.research_service is not None:
        rt.research_service._transport = research_transport
    return rt, ws, unload_calls


def test_p12_real_windows_hardware_and_process_memory_telemetry(tmp_path: Path) -> None:
    """Verify genuine physical cores, GPU probe keys, and non-zero process RAM on Windows."""
    hw = detect_hardware()
    assert hw.ram_gb > 0
    assert hw.cpu_count >= 1
    cores = detect_physical_cores()
    if cores is not None:
        assert 1 <= cores <= hw.cpu_count

    live = detect_live_resources(
        include_gpu=bool(hw.gpu and hw.gpu.vendor == "nvidia"),
        refresh=True,
    )
    assert "cpu_threads" in live and live["cpu_threads"] >= 1
    assert "cpu_physical_cores" in live
    assert "gpu_temp_c" in live

    rt, _ws, _ = _make_runtime(tmp_path, offline_only=True)
    metrics = rt.desktop_service.system_metrics()
    assert metrics["ram_total_gb"] > 0
    assert "cpu_threads" in metrics
    assert "gpu" in metrics and (
        metrics["gpu"] is None or "temperature_c" in metrics["gpu"]
    )

    if os.name == "nt":
        procs = _windows_list_processes()
        assert len(procs) > 0
        # Current Python process or desktop processes expose working-set memory_kb
        assert any(p["memory_kb"] > 0 for p in procs)


def test_p12_digital_twin_all_18_dimensions_read_only_and_voice(tmp_path: Path) -> None:
    """Verify read-only Digital Twin snapshot, 7-state SVG map data, history, and voice queries."""
    rt, _ws, unload_calls = _make_runtime(tmp_path, offline_only=True)
    rt.desktop_service._process_list_fn = lambda: [
        {"pid": 1001, "name": "python.exe", "session": "Console", "memory_kb": 245760},
        {"pid": 1002, "name": "ollama.exe", "session": "Console", "memory_kb": 1048576},
        {"pid": 1003, "name": "node.exe", "session": "Console", "memory_kb": 184320},
    ]
    agent = rt.agent_manager.create_agent(name="TwinMonitorTest", agent_type="simple")
    task = rt.orchestrator.create_task("Verify digital twin state")
    rt.orchestrator._update_fields(task["id"], status="waiting_for_approval")
    rt.notification_service.notify(
        event_type="task_started",
        title="Twin check",
        message="Telemetry active",
        dedup_key="twin-check-1",
    )

    client = TestClient(create_app(rt))

    # 1. Read-only snapshot + second poll builds real history
    r1 = client.get("/v1/digital-twin/snapshot")
    r2 = client.get("/v1/digital-twin/snapshot")
    assert r1.status_code == 200
    assert r2.status_code == 200
    snap = r2.json()
    assert snap["read_only"] is True
    assert rt.digital_twin.read_only is True

    # Hardware (1-8)
    assert snap["hardware"]["cpu"]["threads"] >= 1
    assert snap["hardware"]["ram"]["total_gb"] > 0
    assert "temperature_c" in snap["hardware"]["gpu"]
    assert isinstance(snap["hardware"]["disks"], list)
    assert snap["network"]["offline_only"] is True

    # Processes (9), Ollama (10), Models (11)
    assert snap["processes"]["relevant_count"] == 3
    assert snap["processes"]["top_ram"][0]["name"] == "ollama.exe"
    assert snap["processes"]["top_ram"][0]["memory_mb"] == 1024.0
    assert snap["ollama"]["running"] is True
    assert "qwen3.5:2b" in snap["ollama"]["loaded_models"]
    assert snap["models"]["default_model"] == "qwen3.5:2b"

    # Services (12-16): backend, frontend, database, voice, plugins
    svc = snap["services"]
    assert svc["backend"]["state"] == "healthy"
    assert svc["database"]["connected"] is True
    assert svc["voice"]["stt_backend"] == "faster_whisper"
    assert svc["plugins"]["total"] >= 8

    # Agents (17) & Background Tasks (18)
    assert snap["agents"]["managed_total"] >= 1
    assert any(a["id"] == agent["id"] for a in snap["agents"]["managed"])
    assert snap["agents"]["specialists_total"] >= 29
    assert snap["tasks"]["autonomous_total"] >= 1
    assert snap["tasks"]["waiting_for_approval"] >= 1

    # Interactive architecture map: 7 pipeline stages, valid visual states, edges, plugin deps
    amap = snap["architecture_map"]
    node_ids = [n["id"] for n in amap["nodes"]]
    assert node_ids == [
        "user_input",
        "voice_engine",
        "ai_router",
        "agent",
        "tool_plugin",
        "result",
        "notification",
    ]
    valid_states = {
        "healthy",
        "idle",
        "active",
        "waiting",
        "warning",
        "failed",
        "offline",
    }
    for n in amap["nodes"]:
        assert n["state"] in valid_states
    assert len(amap["edges"]) == 7
    assert len(amap["plugin_dependencies"]) >= 8

    # History endpoint records actual captured samples without mutation
    hist_res = client.get("/v1/digital-twin/history?limit=10")
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["read_only"] is True
    assert len(hist_data["history"]) >= 2

    # Strictly read-only HTTP contract (no mutating endpoints exposed)
    assert client.post("/v1/digital-twin/snapshot").status_code == 405
    assert client.delete("/v1/digital-twin/snapshot").status_code == 405
    assert client.post("/v1/digital-twin/history").status_code == 405
    assert unload_calls == []

    # 2. Voice directives for Digital Twin
    v_show = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, show me your digital twin", "speak": False},
    )
    assert v_show.status_code == 200
    assert v_show.json()["intent"] == "digital_twin_show"
    assert v_show.json()["ui_action"]["route"] == "/digital-twin"

    v_ram = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, what is consuming my RAM?", "speak": False},
    )
    assert v_ram.status_code == 200
    assert v_ram.json()["intent"] == "digital_twin_ram"
    assert "ollama.exe" in v_ram.json()["response"]

    v_agents = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, show active agents", "speak": False},
    )
    assert v_agents.status_code == 200
    assert v_agents.json()["intent"] == "digital_twin_agents"
    assert "specialist roles registered" in v_agents.json()["response"]


def test_p13_research_department_offline_documents_pdf_kb_and_reports(
    tmp_path: Path,
) -> None:
    """Verify full offline Research workflow: local docs, PDFs, KB, exports, notes & history."""
    rt, ws, _ = _make_runtime(tmp_path, offline_only=True)

    # Seed local knowledge + permitted Markdown & PDF documents
    rt.knowledge_service.create_memory(
        content="SQLite FTS5 hybrid search supports fast keyword and semantic retrieval without internet.",
        category="note",
        title="Offline FTS5 Retrieval",
        tags=["sqlite", "retrieval"],
        require_approval=False,
    )
    local_md = ws / "rag_architecture.md"
    local_md.write_text(
        "# Local RAG Design\n\nQuantized 2B models pair cleanly with chunked SQLite storage "
        "within 8 GB RAM limits on Windows 11.\n",
        encoding="utf-8",
    )
    local_pdf = ws / "hardware_budget.pdf"
    local_pdf.write_bytes(
        build_text_pdf_bytes(
            "Windows 11 Hardware Notes",
            "NVIDIA GTX 1650 provides 4 GB VRAM for single-model residency and fast inference.",
        )
    )

    client = TestClient(create_app(rt))

    # Execute research project offline even if use_web=True and web_urls supplied
    res = client.post(
        "/v1/research/projects",
        json={
            "topic": "Offline SQLite FTS5 and 8 GB RAM inference architecture",
            "title": "Offline Inference Report",
            "local_paths": [str(local_md), str(local_pdf)],
            "web_urls": ["https://example.com/should-be-blocked-offline"],
            "use_web": True,
            "run_now": True,
        },
    )
    assert res.status_code == 201
    proj = res.json()
    pid = proj["id"]
    assert proj["status"] == "completed"
    assert proj["mode"] == "offline"
    assert proj["plan"][2]["status"] == "skipped_offline"

    # Zero fabricated URLs in offline mode; local MD + PDF + KB captured cleanly
    src_urls = [s["url"] for s in proj["sources"] if s.get("url")]
    assert "https://example.com/should-be-blocked-offline" not in src_urls
    src_titles = " ".join(s["title"] for s in proj["sources"])
    assert "rag_architecture.md" in src_titles
    assert "hardware_budget.pdf" in src_titles
    assert len(proj["facts"]) >= 2
    assert len(proj["comparisons"]) >= 1
    assert any("Offline mode active" in gap for gap in proj["uncertain_claims"])
    assert "## Verified Facts & Citations" in proj["report_markdown"]

    # Notes update
    patched = client.patch(
        f"/v1/research/projects/{pid}",
        json={"notes": "Confirmed zero external network calls during offline pass."},
    )
    assert patched.status_code == 200
    assert "zero external network calls" in patched.json()["notes"]

    # Exports: Markdown, TXT, Sources JSON, PDF (parsed via Jarvis PDF extractor)
    md_exp = client.get(f"/v1/research/projects/{pid}/export?fmt=markdown")
    assert md_exp.status_code == 200
    assert "# Offline Inference Report" in md_exp.text
    assert "## Research Notes" in md_exp.text

    txt_exp = client.get(f"/v1/research/projects/{pid}/export?fmt=text")
    assert txt_exp.status_code == 200
    assert "Mode: offline" in txt_exp.text

    src_exp = client.get(f"/v1/research/projects/{pid}/export?fmt=sources")
    assert src_exp.status_code == 200
    assert src_exp.json()["project_id"] == pid

    pdf_exp = client.get(f"/v1/research/projects/{pid}/export?fmt=pdf")
    assert pdf_exp.status_code == 200
    assert pdf_exp.headers["content-type"].startswith("application/pdf")
    assert pdf_exp.content.startswith(b"%PDF-1.4")
    exported_pdf_path = tmp_path / "exported.pdf"
    exported_pdf_path.write_bytes(pdf_exp.content)
    extracted_txt, doc_type = extract_text_from_file(exported_pdf_path)
    assert doc_type == "pdf"
    assert "Offline Inference Report" in extracted_txt

    # Save structured findings into Knowledge Base
    save_kb = client.post(f"/v1/research/projects/{pid}/save-knowledge")
    assert save_kb.status_code == 200
    assert save_kb.json()["saved"] is True
    kb_memories = rt.knowledge_service.list_memories(category="research")
    assert any(
        "Offline Inference Report" in (m.get("title") or "") for m in kb_memories
    )

    # List & Delete lifecycle
    listed = client.get("/v1/research/projects")
    assert listed.status_code == 200
    assert any(p["id"] == pid for p in listed.json()["projects"])
    assert client.delete(f"/v1/research/projects/{pid}").status_code == 200
    assert client.get(f"/v1/research/projects/{pid}").status_code == 404


def test_p13_research_online_ssrf_citations_security_isolation_and_voice(
    tmp_path: Path, mock_public_dns: None
) -> None:
    """Verify online web citation tracking, SSRF protection, security isolation, and voice."""
    seen_urls: list[str] = []

    def research_http_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        seen_urls.append(url)
        if url.startswith("https://example.com/research-note"):
            html = (
                "<html><head><title>Structured Local RAG Study</title>"
                '<meta name="description" content="Benchmark of hybrid FTS5 and dense retrieval.">'
                "</head><body><main><p>Hybrid SQLite FTS5 indexing cuts tail latency by 45 percent "
                "compared to full directory scans on 8 GB hosts.</p></main></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "en.wikipedia.org/w/api.php" in url:
            return httpx.Response(
                200,
                json=[
                    "hybrid search",
                    ["Full-text search"],
                    ["Technique for searching text collections with inverted indexes."],
                    ["https://en.wikipedia.org/wiki/Full-text_search"],
                ],
            )
        if "en.wikipedia.org/api/rest_v1/page/summary/" in url:
            return httpx.Response(
                200,
                json={
                    "extract": (
                        "Full-text search examines all words in stored documents to match user queries "
                        "rapidly using precomputed inverted index tables."
                    )
                },
            )
        return httpx.Response(404)

    rt, _ws, _ = _make_runtime(
        tmp_path,
        offline_only=False,
        online_reachable=True,
        research_transport=httpx.MockTransport(research_http_handler),
    )

    client = TestClient(create_app(rt))
    res = client.post(
        "/v1/research/projects",
        json={
            "topic": "Hybrid full-text retrieval benchmarks",
            "web_urls": [
                "https://example.com/research-note",
                "http://127.0.0.1:8080/internal-admin",
            ],
            "use_web": True,
            "run_now": True,
        },
    )
    assert res.status_code == 201
    proj = res.json()
    assert proj["mode"] == "online"
    source_urls = [s["url"] for s in proj["sources"]]
    # Public URL & Wikipedia discovery recorded with retrieved_at timestamps
    assert "https://example.com/research-note" in source_urls
    assert "https://en.wikipedia.org/wiki/Full-text_search" in source_urls
    # SSRF localhost URL rejected cleanly and never requested
    assert "http://127.0.0.1:8080/internal-admin" not in source_urls
    assert not any("127.0.0.1:8080" in u for u in seen_urls)
    assert all(bool(s.get("retrieved_at")) for s in proj["sources"])

    # Security Research Department remains isolated (zero bug-bounty engagements created)
    sec_list = client.get("/v1/security/engagements")
    if sec_list.status_code == 200:
        assert sec_list.json().get("engagements", []) == []

    # Voice commands for Research Department
    v1 = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, research local vector retrieval", "speak": False},
    )
    assert v1.status_code == 200
    assert v1.json()["intent"] == "research_topic"
    assert v1.json()["ui_action"]["route"] == "/research"

    v2 = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, prepare a research report", "speak": False},
    )
    assert v2.status_code == 200
    assert v2.json()["intent"] == "research_report"

    v3 = client.post(
        "/v1/voice/command",
        json={"transcript": "Jarvis, summarize my previous research", "speak": False},
    )
    assert v3.status_code == 200
    assert v3.json()["intent"] == "research_summarize"
    assert "Summary of your latest research" in v3.json()["response"]
    assert isinstance(BytesIO().getvalue(), bytes)
