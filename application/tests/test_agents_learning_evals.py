"""Phase 6 tests covering agents, hybrid paradigms, workflow, scheduler, channels, speech, learning, evals, and mining."""

from __future__ import annotations

import json
import wave
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from jarvis.agents import (
    AgentExecutor,
    AgentManager,
    AgentScheduler,
    DeepResearchAgent,
    DigestEvaluator,
    LoopGuard,
    MorningDigestAgent,
    NativeReActAgent,
    ResearchLoopAgent,
    SimpleAgent,
    ensure_builtin_agents,
)
from jarvis.channels import (
    CHANNEL_SPECS,
    ChannelGateway,
    ChannelMessage,
    TelegramChannel,
    WebChatChannel,
    WebhookChannel,
    ensure_builtin_channels,
)
from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus
from jarvis.core.registry import (
    AgentRegistry,
    ChannelRegistry,
    MinerRegistry,
    SpeechRegistry,
    TTSRegistry,
)
from jarvis.core.types import AgentContext
from jarvis.db import DatabaseManager
from jarvis.engines import InferencePipeline, OllamaEngine
from jarvis.evals import (
    EvalRunner,
    ExactMatchScorer,
    comparison_report,
    reparse_results,
)
from jarvis.learning import (
    GRPORouterPolicy,
    LearningOrchestrator,
    OptimizationEngine,
    PersonalBenchmarkSynthesizer,
    ensure_builtin_learning,
)
from jarvis.memory import (
    HybridSearch,
    IngestionPipeline,
    RawDocument,
    SQLiteFTSMemory,
    UnifiedSessionStore,
)
from jarvis.mining import (
    MiningSidecarManager,
    ensure_builtin_miners,
    inspect_pearl_artifact,
    parse_prometheus_mining_metrics,
)
from jarvis.observability import TelemetryStore, TraceCollector, TraceStore
from jarvis.prompts import SystemPromptBuilder
from jarvis.scheduler import SchedulerStore, TaskScheduler, parse_cron_next
from jarvis.security import CapabilityPolicy
from jarvis.skills import SkillManager
from jarvis.speech import (
    CartesiaTTSBackend,
    OpenAIWhisperSTTBackend,
    ensure_builtin_speech,
    speech_health_summary,
)
from jarvis.tools import ToolExecutionContext, ToolExecutor
from jarvis.workflow import (
    NodeType,
    WorkflowCycleError,
    WorkflowEngine,
    WorkflowGraph,
    WorkflowNode,
)


def _mock_pipeline(
    isolated_jarvis_env: Path, handler
) -> tuple[InferencePipeline, DatabaseManager, EventBus]:
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    cfg = JarvisConfig()
    mock = httpx.MockTransport(handler)
    ollama = OllamaEngine(transport=mock, async_transport=mock)
    pipe = InferencePipeline(
        config=cfg,
        bus=bus,
        telemetry=TelemetryStore(db.observability),
        engines={"ollama": ollama},
    )
    return pipe, db, bus


def test_builtin_agents_loop_guard_research_and_digest(
    isolated_jarvis_env: Path,
) -> None:
    ensure_builtin_agents()
    assert {
        "simple",
        "native_react",
        "orchestrator",
        "rlm",
        "deep_research",
        "proactive",
        "morning_digest",
        "claude_code",
        "opencode",
        "minions",
        "conductor",
        "archon",
        "advisors",
        "skillorchestra",
        "toolorchestra",
    } <= set(AgentRegistry.keys())

    call_idx = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        call_idx["n"] += 1
        msgs = body["messages"]
        sys_txt = msgs[0]["content"] if msgs else ""
        # ResearchLoop tries clarify before search on first call -> blocked until search executes!
        if "search` to retrieve evidence" in sys_txt:
            if not any(m.get("role") == "tool" for m in msgs):
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "function": {
                                        "name": "clarify",
                                        "arguments": {"question": "Which quarter?"},
                                    },
                                },
                                {
                                    "id": "s1",
                                    "function": {
                                        "name": "search",
                                        "arguments": {"query": "revenue Q3"},
                                    },
                                },
                            ],
                        }
                    },
                )
            return httpx.Response(
                200, json={"message": {"content": "Q3 revenue grew 22% [1]."}}
            )

        if "plain-text spoken morning briefing" in msgs[-1]["content"]:
            return httpx.Response(
                200,
                json={
                    "message": {
                        "content": "Good morning. Q3 revenue report mentions 22 percent growth today."
                    }
                },
            )

        # ReAct agent uses calculator tool then responds
        if body.get("tools") and not any(m.get("role") == "tool" for m in msgs):
            return httpx.Response(
                200,
                json={
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "t1",
                                "function": {
                                    "name": "calculator",
                                    "arguments": {"expression": "8 * 7"},
                                },
                            }
                        ],
                    }
                },
            )
        return httpx.Response(200, json={"message": {"content": "Final result is 56."}})

    pipe, db, bus = _mock_pipeline(isolated_jarvis_env, handler)
    try:
        mem = SQLiteFTSMemory(db.knowledge)
        tstore = TraceStore(db.observability)
        exec_ = ToolExecutor(
            config=JarvisConfig(), capability_policy=CapabilityPolicy(bus=bus), bus=bus
        )

        simple = SimpleAgent(
            pipeline=pipe,
            prompt_builder=SystemPromptBuilder(JarvisConfig()),
            memory_store=mem,
        )
        assert "56" in simple.run("hello").content

        react = NativeReActAgent(
            pipeline=pipe, tool_executor=exec_, trace_store=tstore, bus=bus
        )
        res = react.run("Compute 8 * 7")
        assert "56" in res.content and len(res.tool_results) == 1

        # LoopGuard stops repetitive identical calls
        lg = LoopGuard(max_repeats=2)
        assert lg.check("calculator", {"x": 1}) is True
        assert lg.check("calculator", {"x": 1}) is False

        # DeepResearch & ResearchLoop
        ingest = IngestionPipeline(db.knowledge, isolated_jarvis_env / "attachments")
        ingest.ingest_document(
            RawDocument(
                source="gmail",
                source_id="rev-q3",
                content="Q3 revenue report shows 22% growth.",
                doc_type="email",
                title="Q3 Revenue",
            )
        )
        dr = DeepResearchAgent(pipeline=pipe, tool_executor=exec_, trace_store=tstore)
        assert dr.run("Summarize Q3").content

        rl = ResearchLoopAgent(pipeline=pipe, hybrid_search=HybridSearch(db.knowledge))
        events = list(rl.stream_research("What happened with Q3 revenue?"))
        etypes = [e["type"] for e in events]
        assert (
            "search_call" in etypes
            and "search_result" in etypes
            and "final_answer" in etypes
        )
        assert (
            "clarify_call" not in etypes
        )  # verify clarify before search was rejected!

        # MorningDigestAgent + working DigestEvaluator (F023)
        digest_agent = MorningDigestAgent(
            core_db=db.core, knowledge_db=db.knowledge, pipeline=pipe
        )
        digest = digest_agent.generate_digest(sections=["messages"])
        assert digest["quality_score"] >= 0.6 and digest["passed"] is True
        assert len(db.core.fetchall("SELECT * FROM digests")) == 1

        # Markdown artifacts penalized by DigestEvaluator
        ev_bad = DigestEvaluator().evaluate(
            "**Bold** [link](https://x.com) words", source_evidence=["revenue growth"]
        )
        assert ev_bad.has_markdown_artifacts is True and ev_bad.quality_score < 0.8

        # Hybrid paradigms cleanly run through InferencePipeline
        for h_key in (
            "minions",
            "conductor",
            "archon",
            "advisors",
            "skillorchestra",
            "toolorchestra",
        ):
            agent = AgentRegistry.get(h_key)(pipeline=pipe, tool_executor=exec_)
            assert agent.run(
                "Solve subproblem",
                context=AgentContext(metadata={"model": "qwen3.5:2b"}),
            ).content
    finally:
        db.close()


def test_managed_agents_workflow_and_full_cron_scheduler(
    isolated_jarvis_env: Path,
) -> None:
    ensure_builtin_agents()

    def ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "Tick completed"}})

    pipe, db, bus = _mock_pipeline(isolated_jarvis_env, ok_handler)
    try:
        mgr = AgentManager(db.core, bus=bus)
        ag = mgr.create_agent(
            name="Watcher",
            agent_type="simple",
            schedule_type="interval",
            schedule_value="60",
        )
        mgr.enqueue_message(ag["id"], content="Check status")
        mgr.create_task(ag["id"], title="Verify inbox")
        binding = mgr.bind_channel(ag["id"], channel="webchat", peer_id="u1")
        assert len(mgr.list_bindings(ag["id"])) == 1

        executor = AgentExecutor(
            manager=mgr,
            agent_factory=lambda k: AgentRegistry.get(k)(pipeline=pipe),
            bus=bus,
        )
        sched = AgentScheduler(mgr, executor)
        due_runs = sched.run_due_agents()
        assert len(due_runs) == 1 and due_runs[0]["status"] == "completed"
        assert len(mgr.list_checkpoints(ag["id"])) == 1

        mgr.pause(ag["id"])
        assert (
            executor.execute_tick(ag["id"], prompt_override="ignored")["skipped"]
            is True
        )
        mgr.resume(ag["id"])
        mgr.unbind_channel(binding["id"])

        # Workflow DAG cycle check + multi-stage execution
        g = WorkflowGraph("etl")
        g.add_node(
            WorkflowNode(
                "calc",
                NodeType.TOOL,
                target="calculator",
                config={"args": {"expression": "10 + 5"}},
            )
        )
        g.add_node(
            WorkflowNode(
                "fmt", NodeType.TRANSFORM, config={"template": "Result={calc}"}
            )
        )
        g.add_edge("calc", "fmt")
        wf_exec = WorkflowEngine(
            tool_executor=ToolExecutor(
                config=JarvisConfig(), context=ToolExecutionContext()
            )
        )
        wf_res = wf_exec.execute(g)
        assert wf_res.success and wf_res.outputs["fmt"] == "Result=15"

        cyclic = WorkflowGraph("bad")
        cyclic.add_node(WorkflowNode("a"))
        cyclic.add_node(WorkflowNode("b"))
        cyclic.add_edge("a", "b").add_edge("b", "a")
        with pytest.raises(WorkflowCycleError):
            cyclic.topological_stages()

        # Full cron expression parser supporting steps, ranges, lists
        t0 = datetime(2026, 6, 1, 9, 5, tzinfo=UTC)  # Monday
        nxt = parse_cron_next("*/15 9-17 * * 1,3,5", after=t0)
        assert nxt == datetime(2026, 6, 1, 9, 15, tzinfo=UTC)

        sstore = SchedulerStore(db.core)
        tsched = TaskScheduler(sstore, executor_fn=lambda ag_name, p: f"{ag_name}:{p}")
        t = tsched.create_task(name="Ping", prompt="health check", schedule="60s")
        # Force next_run due immediately
        db.core.execute(
            "UPDATE scheduled_tasks SET next_run = '2020-01-01T00:00:00+00:00' WHERE id = ?",
            (t["id"],),
        )
        ran = tsched.run_due_tasks()
        assert len(ran) == 1 and ran[0]["output"] == "native_react:health check"
        assert len(sstore.list_logs(t["id"])) == 1
    finally:
        db.close()


def test_channels_speech_learning_evals_and_mining(
    isolated_jarvis_env: Path, tmp_path: Path, mock_public_dns: None
) -> None:
    ensure_builtin_channels()
    ensure_builtin_speech()
    ensure_builtin_learning()
    ensure_builtin_miners()

    assert len(CHANNEL_SPECS) >= 30 and len(ChannelRegistry.keys()) >= 30
    assert {"openai_whisper", "deepgram", "faster_whisper"} <= set(
        SpeechRegistry.keys()
    )
    assert {"cartesia", "elevenlabs", "openai", "local"} <= set(TTSRegistry.keys())
    assert {"vllm-pearl", "cpu-pearl", "apple-mps-pearl"} <= set(MinerRegistry.keys())

    # ChannelGateway `/more` pagination + Telegram & Webhook SSRF
    db = DatabaseManager(isolated_jarvis_env)
    sessions = UnifiedSessionStore(db.core)
    long_text = "word " * 500
    gw = ChannelGateway(
        session_store=sessions, reply_fn=lambda m: long_text, max_reply_chars=120
    )
    wc = WebChatChannel()
    p1 = gw.handle_inbound(ChannelMessage("webchat", "u1", "hi"), adapter=wc)
    assert "[Reply `/more` for remainder]" in p1
    p2 = gw.handle_inbound(ChannelMessage("webchat", "u1", "/more"), adapter=wc)
    assert len(p2) > 10 and len(wc.sent) == 2

    tg = TelegramChannel(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"ok": True})
        )
    )
    with pytest.raises(PermissionError, match="TELEGRAM_BOT_TOKEN"):
        tg.send("chat1", "hello")
    assert tg.send("chat1", "hello", config={"token": "tg-test-token"})["ok"] is True
    with pytest.raises(ValueError, match="Webhook URL blocked"):
        WebhookChannel().send("r1", "hi", config={"url": "http://127.0.0.1:9000/hook"})

    # Speech STT/TTS adapters + Local WAV synthesis
    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("openai", "sk-speech")
    creds.set_tool_credential("text_to_speech", "CARTESIA_API_KEY", "car-key")
    stt = OpenAIWhisperSTTBackend(
        credentials=creds,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"text": "hello jarvis"})
        ),
    )
    assert stt.transcribe(b"RIFF....")["text"] == "hello jarvis"
    tts = CartesiaTTSBackend(
        credentials=creds,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=b"WAVDATA")
        ),
    )
    assert tts.synthesize("hi") == b"WAVDATA"
    local_wav = TTSRegistry.get("local")().synthesize("Hello Jarvis")
    with wave.open(BytesIO(local_wav), "rb") as wf:
        assert wf.getframerate() == 16000
    assert speech_health_summary(creds)["tts"]["cartesia"] is True

    try:
        # GRPO router policy updates group preferences
        grpo = GRPORouterPolicy(temperature=0.5, lr=0.2)
        grpo.update_group([("qwen3.5:2b", 0.95), ("qwen3.5:27b", 0.15)])
        assert grpo.weights()["qwen3.5:2b"] > grpo.weights()["qwen3.5:27b"]

        # Closed-loop LearningOrchestrator + SkillOptimizer overlay + PersonalBenchmarkSynthesizer (F048-F050)
        tstore = TraceStore(db.observability)
        smgr = SkillManager()
        for i in range(6):
            col = TraceCollector(
                query=f"summarize doc {i}",
                agent="native_react",
                model="qwen3.5:4b",
                engine="ollama",
            )
            tr = col.finish(result=f"Summary {i} ready", outcome="success")
            tr.feedback = 0.9
            tr.metadata = {"skills": ["summarize"]}
            tstore.save_trace(tr)

        orch = LearningOrchestrator(
            obs_db=db.observability, learning_db=db.learning, skill_manager=smgr
        )
        cycle = orch.run_cycle(
            min_improvement=0.02, baseline_score=0.6, eval_fn=lambda _cfg: 0.72
        )
        assert cycle["accepted"] is True and cycle["sft_pairs"] == 6
        assert any(s["status"] == "optimized" for s in cycle["skill_optimizations"])
        assert "Verified avg quality" in (
            smgr.get_skill("summarize").body if smgr.get_skill("summarize") else ""
        )

        # OptimizationEngine Pareto search
        opt = OptimizationEngine(db.learning)
        run = opt.run_search(
            benchmark="math_basic",
            search_space={"temperature": [0.0, 0.7], "max_tokens": [512, 1024]},
            evaluate_fn=lambda cfg: {
                "accuracy": 0.9 if cfg["temperature"] == 0.0 else 0.7,
                "latency_ms": float(cfg["max_tokens"]),
            },
            max_trials=4,
        )
        assert (
            len(run["pareto_frontier"]) >= 1 and opt.get_run(run["run_id"]) is not None
        )

        # Working PersonalBenchmarkSynthesizer (F049)
        psynth = PersonalBenchmarkSynthesizer(db.observability, db.learning)
        pres = psynth.run_personal_optimization(
            workflow_id="daily-summary", max_trials=3
        )
        assert pres["status"] == "completed" and pres["samples"] == 6

        # EvalRunner + reparse + comparison report (F051)
        eval_mock = httpx.MockTransport(
            lambda req: (
                httpx.Response(
                    200, json={"message": {"content": "<think>calc</think>408"}}
                )
                if "17 * 24" in req.content.decode("utf-8")
                else httpx.Response(200, json={"message": {"content": "7"}})
            )
        )
        eval_pipe = InferencePipeline(
            config=JarvisConfig(), engines={"ollama": OllamaEngine(transport=eval_mock)}
        )
        runner = EvalRunner(pipeline=eval_pipe)
        eval_out = tmp_path / "eval_out"
        esum = runner.run_benchmark(
            "math_basic", model="qwen3.5:2b", engine="ollama", output_dir=eval_out
        )
        assert esum["accuracy"] == 1.0 and esum["passed"] == 2
        reparsed = reparse_results(
            eval_out / "math_basic.jsonl", scorer=ExactMatchScorer()
        )
        assert reparsed["accuracy"] == 1.0
        comp = comparison_report([esum])
        assert comp["count"] == 1

        # Mining metrics & Pearl artifact inspection (F052)
        parsed_m = parse_prometheus_mining_metrics(
            "pearl_shares_submitted_total 12\npearl_shares_accepted_total 11\npearl_hashrate 42.5\n"
        )
        assert parsed_m["shares_accepted"] == 11 and parsed_m["hashrate"] == 42.5
        m_dir = tmp_path / "pearl_model"
        m_dir.mkdir()
        (m_dir / "config.json").write_text(
            json.dumps({"quantization_config": {"quant_method": "pearl"}}),
            encoding="utf-8",
        )
        (m_dir / "model.safetensors").write_bytes(b"weights")
        assert inspect_pearl_artifact(str(m_dir))["valid"] is True
        sidecar = MiningSidecarManager(
            db.observability, sidecar_path=tmp_path / "sidecar.json"
        )
        sidecar.record_stats("cpu-pearl", parsed_m)
        assert len(sidecar.recent_stats()) == 1
    finally:
        db.close()
