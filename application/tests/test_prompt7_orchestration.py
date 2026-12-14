"""Prompt 7 Comprehensive Suite: Autonomous Task Orchestrator, Planning, Retries, Approvals & Safety."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jarvis.agents.base import AgentResult
from jarvis.agents.orchestrator import (
    AutonomousTaskOrchestrator,
    OrchestratorBusyError,
    OrchestratorHaltedError,
)
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.core.types import ToolCall, ToolResult
from jarvis.services.runtime import build_runtime


def _build_env(tmp_path: Path):
    ws = tmp_path / "jarvis_workspace"
    ws.mkdir(parents=True, exist_ok=True)
    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    cfg.intelligence.offline_only = True
    cfg.intelligence.fallback_model = "qwen2.5:3b"
    container = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        probe_fn=lambda: False,
    )
    return container, ws


def test_p7_1_decomposition_agent_model_tool_selection_and_verified_completion(
    tmp_path: Path,
) -> None:
    container, _ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator

        class _FakeAgent:
            def __init__(self, agent_id: str) -> None:
                self.agent_id = agent_id

            def run(self, query: str, *, context=None) -> AgentResult:
                return AgentResult(
                    content=f"[{self.agent_id}] Verified output for step: {query.splitlines()[1]}",
                    turns=1,
                    metadata={
                        "model": context.metadata.get("model")
                        if context
                        else "qwen2.5:3b"
                    },
                )

        orch._agent_factory = lambda agent_id: _FakeAgent(agent_id)

        # Coding goal -> claude_code + local offline model + file tools
        coding_task = orch.create_task(
            "Inspect Python API code and summarize structure",
            auto_plan=True,
        )
        assert coding_task["id"].startswith("task_")
        assert coding_task["status"] == "pending"
        assert coding_task["selected_agent"] == "claude_code"
        assert coding_task["selected_model"] == "qwen2.5-coder:3b"
        assert "file_read" in coding_task["selected_tools"]
        assert len(coding_task["steps"]) >= 2

        completed = orch.run_task(coding_task["id"])
        assert completed["status"] == "completed"
        assert completed["progress"] == 100
        assert completed["started_at"] is not None
        assert completed["completed_at"] is not None
        assert completed["verification"]["verified"] is True
        assert "Completed" in completed["completion_summary"]
        assert completed["result"]

        # Research goal -> deep_research + memory_search tool + local fallback model
        research_task = orch.create_task(
            "Analyze local knowledge documents and study Ollama latency",
            auto_plan=True,
        )
        assert research_task["selected_agent"] == "deep_research"
        assert research_task["selected_model"] == "qwen2.5:3b"
        assert "memory_search" in research_task["selected_tools"]

        history_completed = orch.list_tasks(status="completed")
        assert any(t["id"] == coding_task["id"] for t in history_completed)
    finally:
        container.close()


def test_p7_2_honest_verification_blocks_incomplete_or_empty_results(
    tmp_path: Path,
) -> None:
    container, _ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator

        class _EmptyAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                return AgentResult(content="   ", tool_results=[], turns=1)

        orch._agent_factory = lambda _aid: _EmptyAgent()
        t1 = orch.create_task("Summarize local architecture notes", max_retries=0)
        res1 = orch.run_task(t1["id"])
        assert res1["status"] == "failed"
        assert res1["verification"]["verified"] is False
        assert res1["completion_summary"] == ""
        assert res1["result"] == ""
        assert len(res1["errors"]) >= 1

        # Custom verification hook returning False must prevent completed status
        class _FalseClaimAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                return AgentResult(
                    content="Report saved!",
                    tool_results=[
                        ToolResult(
                            tool_name="file_read", content="missing", success=False
                        )
                    ],
                )

        orch._agent_factory = lambda _aid: _FalseClaimAgent()
        t2 = orch.create_task("Check system logs", max_retries=0)
        res2 = orch.run_task(t2["id"])
        assert res2["status"] == "failed"
        assert res2["verification"]["verified"] is False
    finally:
        container.close()


def test_p7_3_retry_policy_recovers_transient_error_and_fails_on_exhaustion(
    tmp_path: Path,
) -> None:
    container, _ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator
        attempts = {"count": 0}

        class _FlakyOnceAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise RuntimeError("Transient local engine hiccup")
                return AgentResult(content="Recovered deliverable verified.", turns=1)

        orch._agent_factory = lambda _aid: _FlakyOnceAgent()
        task = orch.create_task("Inspect workspace logs", max_retries=2)
        done = orch.run_task(task["id"])
        assert done["status"] == "completed"
        assert done["retries_used"] == 1
        assert len(done["errors"]) == 1
        assert "Transient local engine hiccup" in done["errors"][0]["error"]

        class _AlwaysBrokenAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                raise ValueError("Persistent tool crash")

        orch._agent_factory = lambda _aid: _AlwaysBrokenAgent()
        doomed = orch.create_task("Inspect broken module", max_retries=1)
        failed = orch.run_task(doomed["id"])
        assert failed["status"] == "failed"
        assert failed["retries_used"] == 1
        assert len(failed["errors"]) == 2
        assert failed["completed_at"] is not None
    finally:
        container.close()


def test_p7_4_approval_checkpoint_resume_vs_deny_and_single_tool_bypass_on_approve(
    tmp_path: Path,
) -> None:
    container, ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator
        target_file = ws / "orchestrator_note.txt"

        class _WritingAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                if "Verify Output" in query:
                    return AgentResult(
                        content=f"Verified file exists: {target_file.exists()}"
                    )
                chk_id = (
                    str(context.metadata.get("approved_checkpoint_id") or "")
                    if context
                    else ""
                )
                tr = container.tool_executor.execute_call(
                    ToolCall(
                        id="tc_write_1",
                        name="file_write",
                        arguments={
                            "path": str(target_file),
                            "content": "Verified content",
                        },
                    ),
                    agent_id="claude_code",
                    approved_checkpoint_id=chk_id or None,
                )
                return AgentResult(
                    content=tr.content,
                    tool_results=[tr],
                    turns=1,
                )

        orch._agent_factory = lambda _aid: _WritingAgent()

        # Sensitive write goal stops at waiting_for_approval BEFORE touching disk
        t_approve = orch.create_task(
            "Write configuration notes to file", auto_plan=True
        )
        paused = orch.run_task(t_approve["id"])
        assert paused["status"] == "waiting_for_approval"
        assert paused["approval_id"]
        assert not target_file.exists()
        assert any(
            a["id"] == paused["approval_id"]
            for a in container.approval_store.list_pending()
        )

        # Approving checkpoint executes the approved write safely & finishes verified synthesis
        resumed = orch.resolve_approval(
            t_approve["id"], approve=True, notes="Proceed safely"
        )
        assert resumed["status"] == "completed"
        assert resumed["verification"]["verified"] is True
        assert target_file.exists()
        assert target_file.read_text(encoding="utf-8") == "Verified content"

        # Denying checkpoint halts cleanly without touching disk
        second_file = ws / "denied.txt"
        t_deny = orch.create_task("Write denied output to disk", require_approval=True)
        waiting = orch.run_task(t_deny["id"])
        assert waiting["status"] == "waiting_for_approval"
        denied = orch.resolve_approval(t_deny["id"], approve=False, notes="Too risky")
        assert denied["status"] == "failed"
        assert not second_file.exists()
        assert any("denied" in e["error"].lower() for e in denied["errors"])
    finally:
        container.close()


def test_p7_5_sequential_concurrency_limit_and_cancellation(tmp_path: Path) -> None:
    container, _ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator
        assert orch.get_controls()["max_concurrent_tasks"] == 1

        active_counter = {"now": 0, "max_seen": 0}
        lock = threading.Lock()
        first_entered = threading.Event()
        allow_finish = threading.Event()

        class _SlowSequentialAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                with lock:
                    active_counter["now"] += 1
                    active_counter["max_seen"] = max(
                        active_counter["max_seen"], active_counter["now"]
                    )
                first_entered.set()
                allow_finish.wait(timeout=2.0)
                with lock:
                    active_counter["now"] -= 1
                return AgentResult(content="Sequential step completed")

        orch._agent_factory = lambda _aid: _SlowSequentialAgent()

        t1 = orch.create_task("Read project overview")
        t2 = orch.create_task("Read secondary overview")

        results: dict[str, Any] = {}
        th1 = threading.Thread(
            target=lambda: results.__setitem__("t1", orch.run_task(t1["id"]))
        )
        th1.start()
        assert first_entered.wait(timeout=2.0)

        # Immediate non-blocking attempt rejects when 1 task already holds sequential slot
        try:
            orch.run_task(t2["id"], wait_for_slot=False)
            raise AssertionError("Expected OrchestratorBusyError when slot is occupied")
        except OrchestratorBusyError:
            pass

        # Thread 2 queued with wait_for_slot=True runs sequentially AFTER t1 finishes
        th2 = threading.Thread(
            target=lambda: results.__setitem__("t2", orch.run_task(t2["id"]))
        )
        th2.start()
        time.sleep(0.1)
        allow_finish.set()
        th1.join(timeout=3.0)
        th2.join(timeout=3.0)

        assert active_counter["max_seen"] == 1
        assert results["t1"]["status"] == "completed"
        assert results["t2"]["status"] == "completed"

        # Cancellation works for pending & waiting tasks
        t_cancel = orch.create_task("Cancelable inspection goal")
        cancelled = orch.cancel_task(t_cancel["id"], reason="User aborted")
        assert cancelled["status"] == "cancelled"
        assert cancelled["completed_at"] is not None
    finally:
        container.close()


def test_p7_6_global_pause_emergency_stop_and_api_endpoints(tmp_path: Path) -> None:
    container, _ws = _build_env(tmp_path)
    try:
        orch: AutonomousTaskOrchestrator = container.orchestrator

        class _FastAgent:
            def run(self, query: str, *, context=None) -> AgentResult:
                return AgentResult(content=f"Executed cleanly: {query.splitlines()[0]}")

        orch._agent_factory = lambda _aid: _FastAgent()

        app = create_app(container)
        client = TestClient(app)

        # Create & inspect via HTTP API
        resp = client.post(
            "/v1/orchestrator/tasks",
            json={
                "goal": "Calculate repository stats",
                "auto_run": False,
                "require_approval": False,
            },
        )
        assert resp.status_code == 200
        created = resp.json()
        assert created["status"] == "pending"

        # Global pause blocks starting new tasks
        pause_resp = client.post(
            "/v1/orchestrator/controls",
            json={"action": "global_pause", "reason": "Maintenance window"},
        )
        assert pause_resp.status_code == 200
        assert pause_resp.json()["global_paused"] is True

        blocked_run = client.post(f"/v1/orchestrator/tasks/{created['id']}/run")
        assert blocked_run.status_code == 409

        # Resume -> task runs and completes cleanly
        resume_resp = client.post(
            "/v1/orchestrator/controls", json={"action": "global_resume"}
        )
        assert resume_resp.status_code == 200
        assert resume_resp.json()["global_paused"] is False

        ok_run = client.post(f"/v1/orchestrator/tasks/{created['id']}/run")
        assert ok_run.status_code == 200
        assert ok_run.json()["status"] == "completed"
        assert ok_run.json()["verification"]["verified"] is True

        # Create pending task then trigger Emergency Stop -> cancels active/pending + blocks desktop + audits
        pending_t = orch.create_task(
            "Write sensitive file later", require_approval=True
        )
        paused_t = orch.run_task(pending_t["id"])
        assert paused_t["status"] == "waiting_for_approval"

        estop = client.post(
            "/v1/orchestrator/controls",
            json={"action": "emergency_stop", "reason": "Safety test trigger"},
        )
        assert estop.status_code == 200
        estop_data = estop.json()
        assert estop_data["emergency_stop"] is True
        assert pending_t["id"] in estop_data["cancelled_tasks"]
        assert container.desktop_service.policy.emergency_stop is True

        after_stop = client.get(f"/v1/orchestrator/tasks/{pending_t['id']}").json()
        assert after_stop["status"] == "cancelled"

        # New creation blocked while emergency stop is active
        try:
            orch.create_task("Should be blocked")
            raise AssertionError("Expected OrchestratorHaltedError")
        except OrchestratorHaltedError:
            pass

        # Reset restores normal operation
        reset = client.post(
            "/v1/orchestrator/controls",
            json={"action": "reset_emergency_stop", "notes": "All clear"},
        )
        assert reset.status_code == 200
        assert reset.json()["emergency_stop"] is False
        assert container.desktop_service.policy.emergency_stop is False

        # Audit chain intact
        valid_chain, checked = container.audit_logger.verify_chain()
        assert valid_chain is True and checked > 0
    finally:
        container.close()
