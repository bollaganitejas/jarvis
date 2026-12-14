"""Phase 5 tests for 37+10 tools, sandbox, skills, MCP JSON-RPC, prompts, recipes, and templates."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from jarvis.core.config import JarvisConfig
from jarvis.core.events import EventBus
from jarvis.core.registry import ToolRegistry
from jarvis.core.types import ToolCall
from jarvis.db import DatabaseManager
from jarvis.mcp import MCPClient, MCPServer
from jarvis.memory import SQLiteFTSMemory
from jarvis.prompts import (
    SystemPromptBuilder,
    head_tail_truncate,
    load_recipes,
    load_templates,
)
from jarvis.sandbox import SandboxExecutionError, SandboxRunner
from jarvis.security import ApprovalStore, Capability, CapabilityPolicy, RateLimiter
from jarvis.skills import (
    SkillDefinition,
    SkillManager,
    parse_hermes_skill,
    parse_openclaw_skill,
)
from jarvis.tools import (
    ApprovalRequiredError,
    ToolExecutionContext,
    ToolExecutor,
    ensure_builtin_tools,
    get_tool_catalog,
)


def test_tool_catalog_37_builtin_plus_10_templates(
    isolated_jarvis_env: Path, tmp_path: Path, mock_public_dns: None
) -> None:
    ensure_builtin_tools()
    catalog = get_tool_catalog()
    names = {c["name"] for c in catalog}
    assert len(catalog) == 47
    assert "calculator" in names
    assert "tmpl_wikipedia_summary" in names
    assert "tmpl_python_env" in names

    cfg = JarvisConfig()
    cfg.tools.allowed_dirs = [str(tmp_path)]
    db = DatabaseManager(isolated_jarvis_env)
    try:
        mem = SQLiteFTSMemory(db.knowledge)
        ctx = ToolExecutionContext(
            working_dir=tmp_path, allowed_dirs=[str(tmp_path)], memory_store=mem
        )
        exec_ = ToolExecutor(config=cfg, context=ctx)

        calc = exec_.execute_call(
            ToolCall(id="1", name="calculator", arguments={"expression": "6 * (4 + 3)"})
        )
        assert calc.success and calc.content == "42"

        target = tmp_path / "hello.txt"
        w = exec_.execute_call(
            ToolCall(
                id="2",
                name="file_write",
                arguments={"path": str(target), "content": "alpha line\nbeta"},
            ),
            bypass_approval=True,
        )
        assert w.success
        p = exec_.execute_call(
            ToolCall(
                id="3",
                name="apply_patch",
                arguments={"path": str(target), "find": "beta", "replace": "gamma"},
            ),
            bypass_approval=True,
        )
        assert p.success
        r = exec_.execute_call(
            ToolCall(id="4", name="file_read", arguments={"path": str(target)})
        )
        assert "gamma" in r.content

        # Sensitive credential filenames and outside dirs are rejected cleanly
        bad_env = exec_.execute_call(
            ToolCall(
                id="5", name="file_read", arguments={"path": str(tmp_path / ".env")}
            )
        )
        assert not bad_env.success

        exec_.execute_call(
            ToolCall(
                id="6",
                name="memory_store",
                arguments={"content": "User likes dark mode"},
            )
        )
        m_hit = exec_.execute_call(
            ToolCall(id="7", name="memory_search", arguments={"query": "dark mode"})
        )
        assert "dark mode" in m_hit.content

        # Template CLI tool runs safely
        py_res = exec_.execute_call(
            ToolCall(id="8", name="tmpl_python_env", arguments={}), bypass_approval=True
        )
        assert py_res.success and "Python" in py_res.content

        # Template HTTP tool runs over httpx transport + SSRF guard
        http_ctx = ToolExecutionContext(
            http_transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200, json={"title": "Rust", "extract": "Systems language"}
                )
            )
        )
        wiki = exec_.execute_call(
            ToolCall(
                id="9", name="tmpl_wikipedia_summary", arguments={"topic": "Rust"}
            ),
            context_override=http_ctx,
        )
        assert wiki.success and "Systems language" in wiki.content
    finally:
        db.close()


def test_tool_executor_security_taint_rate_and_approvals(
    isolated_jarvis_env: Path, tmp_path: Path, mock_public_dns: None
) -> None:
    db = DatabaseManager(isolated_jarvis_env)
    bus = EventBus(record_history=True)
    approvals = ApprovalStore(db.core, bus=bus)
    policy = CapabilityPolicy(
        allowed_capabilities={
            Capability.FILE_READ,
            Capability.FILE_WRITE,
            Capability.NETWORK,
        },
        bus=bus,
    )
    limiter = RateLimiter(max_calls=2, window_seconds=60.0, bus=bus)
    cfg = JarvisConfig()
    cfg.tools.allowed_dirs = [str(tmp_path)]

    try:
        http_ctx = ToolExecutionContext(
            allowed_dirs=[str(tmp_path)],
            http_transport=httpx.MockTransport(
                lambda req: httpx.Response(200, text="<html>web page</html>")
            ),
        )
        exec_ = ToolExecutor(
            config=cfg,
            capability_policy=policy,
            rate_limiter=limiter,
            approval_store=approvals,
            bus=bus,
            context=http_ctx,
        )

        # Capability check denies shell_exec cleanly
        denied = exec_.execute_call(
            ToolCall(id="c1", name="shell_exec", arguments={"command": "echo hi"})
        )
        assert not denied.success and "Capability denied" in denied.content

        # Web request succeeds and marks session tainted (`untrusted_web`)
        web = exec_.execute_call(
            ToolCall(
                id="w1", name="http_request", arguments={"url": "https://example.com"}
            )
        )
        assert web.success
        assert exec_.taint_tracker.has_taint()

        # Taint policy now blocks `file_write`
        tainted_write = exec_.execute_call(
            ToolCall(
                id="fw",
                name="file_write",
                arguments={"path": str(tmp_path / "x.txt"), "content": "hi"},
            )
        )
        assert (
            not tainted_write.success
            and "Taint policy blocked" in tainted_write.content
        )

        # Clear taint, then verify HITL approval flow on file_write
        exec_.taint_tracker.clear()
        with pytest.raises(ApprovalRequiredError) as exc_info:
            exec_.execute_call(
                ToolCall(
                    id="fw2",
                    name="file_write",
                    arguments={"path": str(tmp_path / "ok.txt"), "content": "ok"},
                )
            )
        action_id = exc_info.value.action["id"]
        approvals.resolve(action_id, approve=True, remember=True)

        approved_res = exec_.execute_call(
            ToolCall(
                id="fw3",
                name="file_write",
                arguments={"path": str(tmp_path / "ok.txt"), "content": "ok"},
            )
        )
        assert approved_res.success

        # Rate limiter triggers on 3rd rapid call to same tool
        assert exec_.execute_call(
            ToolCall(id="r1", name="calculator", arguments={"expression": "1+1"})
        ).success
        assert exec_.execute_call(
            ToolCall(id="r2", name="calculator", arguments={"expression": "2+2"})
        ).success
        r3 = exec_.execute_call(
            ToolCall(id="r3", name="calculator", arguments={"expression": "3+3"})
        )
        assert not r3.success and "Rate limit exceeded" in r3.content
    finally:
        db.close()


def test_sandbox_isolation_timeout_and_docker_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leak")
    sbx = SandboxRunner(mode="subprocess", default_timeout=5.0)
    res = sbx.run_python(
        "import os; print(os.environ.get('OPENAI_API_KEY', 'MISSING'))"
    )
    assert res.exit_code == 0
    assert res.stdout.strip() == "MISSING"

    t_res = sbx.run_python("import time; time.sleep(2)", timeout=0.3)
    assert t_res.timed_out is True

    # Docker mode raises cleanly when docker CLI is absent on host
    monkeypatch.setattr("shutil.which", lambda _cmd: None)
    with pytest.raises(SandboxExecutionError, match="Docker CLI"):
        SandboxRunner(mode="docker").run_command("echo hi")


def test_skills_cycle_pruning_overlays_and_importers(
    isolated_jarvis_env: Path, mock_public_dns: None
) -> None:
    mgr = SkillManager()
    skills = mgr.load_all()
    assert {
        "research",
        "summarize",
        "code_review",
        "daily_digest",
        "memory_curator",
    } <= set(skills.keys())

    # Apply optimization overlay and verify reload appends cleanly
    mgr.save_overlay("summarize", "Always include exact file links.")
    reloaded = mgr.get_skill("summarize")
    assert reloaded is not None and "Always include exact file links." in reloaded.body

    # Mutual cycle A -> B -> A must break cleanly instead of recursing forever
    mgr.save_skill(
        SkillDefinition(name="alpha", description="A", depends_on=["beta"], body="Do A")
    )
    mgr.save_skill(
        SkillDefinition(name="beta", description="B", depends_on=["alpha"], body="Do B")
    )
    ordered, cycles = mgr.resolve_dependencies(["alpha"])
    assert {s.name for s in ordered} == {"alpha", "beta"}
    assert len(cycles) == 1

    # Hermes & OpenClaw format conversion + GitHub import mock
    h_skill = parse_hermes_skill(
        {
            "skill_id": "triage",
            "summary": "Triage bugs",
            "allowed_tools": ["grep_search"],
            "instructions": "Inspect logs.",
        }
    )
    oc_skill = parse_openclaw_skill(
        {
            "id": "claw_sec",
            "capabilities": ["file_read"],
            "system_prompt": "Audit perms.",
        }
    )
    assert h_skill.name == "triage" and oc_skill.name == "claw_sec"

    mock = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            text="---\nname: remote_skill\ndescription: From GitHub\ntools:\n  - file_read\n---\nHello world.",
        )
    )
    imported = mgr.import_from_github(
        "https://github.com/org/skill-demo", transport=mock
    )
    assert imported.name == "remote_skill"
    assert mgr.get_skill("remote_skill") is not None


def test_mcp_bidirectional_server_and_client(isolated_jarvis_env: Path) -> None:
    srv = MCPServer()
    init_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp["result"]["serverInfo"]["name"] == "jarvis-mcp"

    listed = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(listed["result"]["tools"]) == 47

    def mcp_http(request: httpx.Request) -> httpx.Response:
        rpc_req = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=srv.handle_request(rpc_req))

    client = MCPClient(
        server_name="local",
        url="https://93.184.216.34/rpc",
        transport=httpx.MockTransport(mcp_http),
    )
    added = client.register_remote_tools()
    assert "mcp_local_calculator" in added
    res = ToolRegistry.get("mcp_local_calculator").execute(
        {"expression": "9 * 7"}, ToolExecutionContext()
    )
    assert res.success and res.content == "63"


def test_cache_stable_system_prompt_recipes_and_templates(
    isolated_jarvis_env: Path,
) -> None:
    cfg = JarvisConfig()
    soul_file = Path(cfg.memory_files.soul_path)
    soul_file.parent.mkdir(parents=True, exist_ok=True)
    soul_file.write_text(
        "Intro text.\n" + ("Padding\n" * 80) + "RECENT_SOUL_RULE: Cite files.",
        encoding="utf-8",
    )
    cfg.system_prompt.soul_max_chars = 180

    builder = SystemPromptBuilder(cfg)
    t1 = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    t2 = t1 + timedelta(hours=2)
    p1 = builder.build_prompt(
        skills_summary=[("research", "Gather cited evidence.")],
        channel="web",
        now_override=t1,
    )
    p2 = builder.build_prompt(
        skills_summary=[("research", "Gather cited evidence.")],
        channel="web",
        now_override=t2,
    )

    prefix = builder.build_frozen_prefix(
        skills_summary=[("research", "Gather cited evidence.")]
    )
    assert p1.startswith(prefix) and p2.startswith(prefix)
    assert "RECENT_SOUL_RULE: Cite files." in prefix
    assert p1 != p2  # Only tail timestamp changed; KV prefix stayed byte-identical!

    clipped = head_tail_truncate(
        "START-" + ("X" * 200) + "-END", 60, strategy="head_tail"
    )
    assert clipped.startswith("START-") and clipped.endswith("-END")

    templates = load_templates()
    recipes = load_recipes()
    assert {"research-assistant", "security-auditor", "daily-briefer"} <= set(
        templates.keys()
    )
    assert {"code-audit", "morning-briefing", "weekly-synthesis"} <= set(recipes.keys())
    rendered = recipes["code-audit"].render({"target_dir": "src/jarvis"})
    assert "src/jarvis" in rendered

    from jarvis.tools import TemplateTool

    b64_tool = TemplateTool(
        {
            "name": "tmpl_b64",
            "description": "Base64 encode text",
            "kind": "transform",
            "operation": "base64_encode",
            "parameters": {
                "type": "object",
                "properties": {"input": {"type": "string"}},
            },
        }
    )
    res_b64 = b64_tool.execute({"input": "jarvis"}, ToolExecutionContext())
    assert res_b64.success and res_b64.content == "amFydmlz"
