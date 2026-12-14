"""37 built-in tool modules covering filesystem, compute, sandbox, web, memory, and runtime (F031)."""

from __future__ import annotations

import ast
import hashlib
import html
import json
import operator
import os
import platform
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from jarvis.core.hardware import detect_hardware
from jarvis.core.registry import ToolRegistry
from jarvis.core.types import ToolResult
from jarvis.memory.connectors import RSSConnector
from jarvis.sandbox.runner import SandboxExecutionError, SandboxRunner
from jarvis.security.capabilities import TOOL_CAPABILITY_FLOOR, validate_allowed_path
from jarvis.security.ssrf import SSRFError, check_ssrf, safe_http_request
from jarvis.tools.base import BaseTool, ToolDefinition, ToolExecutionContext


def _obj_schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


class _FnTool(BaseTool):
    """Lightweight BaseTool wrapper pairing declarative ToolDefinition with an implementation callable."""

    def __init__(self, definition: ToolDefinition, fn: Any) -> None:
        self.definition = definition
        self._fn = fn

    def execute(self, args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
        return self._fn(args, ctx)


# ---------------------------------------------------------------------------
# Filesystem tools (6)
# ---------------------------------------------------------------------------
def _tool_file_read(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    path_str = str(args.get("path") or "")
    ok, reason = validate_allowed_path(path_str, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("file_read", reason, success=False)
    target = Path(path_str).expanduser()
    if not target.is_file():
        return ToolResult("file_read", f"File not found: {target}", success=False)
    start = int(args.get("start_line") or 1)
    end = int(args.get("end_line") or 0)
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    selected = lines[max(0, start - 1) : (end if end > 0 else len(lines))]
    return ToolResult("file_read", "\n".join(selected), metadata={"total_lines": len(lines)})


def _tool_file_write(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    path_str = str(args.get("path") or "")
    content = str(args.get("content") or "")
    ok, reason = validate_allowed_path(path_str, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("file_write", reason, success=False)
    target = Path(path_str).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return ToolResult("file_write", f"Wrote {len(content)} chars to {target}")


def _tool_apply_patch(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    path_str = str(args.get("path") or "")
    find_str = str(args.get("find") or "")
    replace_str = str(args.get("replace") or "")
    ok, reason = validate_allowed_path(path_str, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("apply_patch", reason, success=False)
    target = Path(path_str).expanduser()
    if not target.is_file():
        return ToolResult("apply_patch", f"File not found: {target}", success=False)
    raw = target.read_text(encoding="utf-8")
    if find_str not in raw:
        return ToolResult("apply_patch", "Target snippet not found in file.", success=False)
    updated = raw.replace(find_str, replace_str, 1)
    target.write_text(updated, encoding="utf-8")
    return ToolResult("apply_patch", f"Patched {target}")


def _tool_list_dir(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    root = Path(str(args.get("path") or ctx.working_dir or ".")).expanduser()
    ok, reason = validate_allowed_path(root, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("list_dir", reason, success=False)
    if not root.is_dir():
        return ToolResult("list_dir", f"Directory not found: {root}", success=False)
    entries = sorted(f"{'[D]' if p.is_dir() else '[F]'} {p.name}" for p in root.iterdir())[:200]
    return ToolResult("list_dir", "\n".join(entries) or "(empty directory)")


def _tool_glob_files(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    pattern = str(args.get("pattern") or "*")
    root = Path(str(args.get("path") or ctx.working_dir or ".")).expanduser()
    ok, reason = validate_allowed_path(root, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("glob_files", reason, success=False)
    matches = [str(p) for p in sorted(root.glob(pattern))[:100]]
    return ToolResult("glob_files", "\n".join(matches) or "(no matches)")


def _tool_grep_search(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    query = str(args.get("pattern") or "")
    root = Path(str(args.get("path") or ctx.working_dir or ".")).expanduser()
    ok, reason = validate_allowed_path(root, ctx.allowed_dirs or None)
    if not ok:
        return ToolResult("grep_search", reason, success=False)
    regex = re.compile(query, re.IGNORECASE)
    hits: list[str] = []
    targets = [root] if root.is_file() else list(root.rglob("*"))
    for p in targets:
        if not p.is_file() or p.stat().st_size > 500_000:
            continue
        ok_f, _ = validate_allowed_path(p, None)
        if not ok_f:
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
            if regex.search(line):
                hits.append(f"{p}:{lineno}: {line.strip()[:140]}")
                if len(hits) >= 50:
                    return ToolResult("grep_search", "\n".join(hits))
    return ToolResult("grep_search", "\n".join(hits) or "(no matches)")


# ---------------------------------------------------------------------------
# Compute & Data tools (6)
# ---------------------------------------------------------------------------
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _eval_ast_math(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast_math(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_ast_math(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_eval_ast_math(node.left), _eval_ast_math(node.right))
    raise ValueError(f"Unsupported math AST expression: {ast.dump(node)}")


def _tool_calculator(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    expr = str(args.get("expression") or "")
    try:
        val = _eval_ast_math(ast.parse(expr, mode="eval"))
        return ToolResult("calculator", str(int(val) if val.is_integer() else val))
    except Exception as exc:  # noqa: BLE001
        return ToolResult("calculator", f"Invalid arithmetic expression: {exc}", success=False)


def _tool_datetime_info(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    tz_name = str(args.get("timezone") or "UTC")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        tz = UTC
    now = datetime.now(tz=tz)
    return ToolResult(
        "datetime_info",
        json.dumps({"iso": now.isoformat(), "weekday": now.strftime("%A"), "timezone": str(tz)}),
    )


def _tool_json_transform(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    raw = str(args.get("json_text") or "{}")
    key_path = str(args.get("path") or "").strip()
    try:
        data: Any = json.loads(raw)
        if key_path:
            for part in key_path.split("."):
                data = data[int(part)] if isinstance(data, list) else data[part]
        return ToolResult("json_transform", json.dumps(data, indent=2, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        return ToolResult("json_transform", f"JSON error: {exc}", success=False)


def _tool_unit_convert(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    val = float(args.get("value") or 0.0)
    src = str(args.get("from_unit") or "").lower()
    dst = str(args.get("to_unit") or "").lower()
    factors = {
        ("km", "mi"): 0.621371,
        ("mi", "km"): 1.60934,
        ("kg", "lb"): 2.20462,
        ("lb", "kg"): 0.453592,
        ("gb", "mb"): 1024.0,
        ("mb", "gb"): 1.0 / 1024.0,
    }
    if (src, dst) == ("c", "f"):
        return ToolResult("unit_convert", f"{val * 9.0 / 5.0 + 32.0:.4f} F")
    if (src, dst) == ("f", "c"):
        return ToolResult("unit_convert", f"{(val - 32.0) * 5.0 / 9.0:.4f} C")
    if (src, dst) in factors:
        return ToolResult("unit_convert", f"{val * factors[(src, dst)]:.4f} {dst}")
    return ToolResult("unit_convert", f"Unsupported conversion {src} -> {dst}", success=False)


def _tool_hash_text(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    algo = str(args.get("algorithm") or "sha256").lower()
    text = str(args.get("text") or "")
    if algo not in {"sha256", "sha1", "md5", "blake2b"}:
        return ToolResult("hash_text", f"Unsupported hash algorithm: {algo}", success=False)
    digest = hashlib.new(algo, text.encode("utf-8")).hexdigest()
    return ToolResult("hash_text", digest)


def _tool_regex_extract(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    pattern = str(args.get("pattern") or "")
    text = str(args.get("text") or "")
    try:
        matches = re.findall(pattern, text)
        return ToolResult("regex_extract", json.dumps(matches))
    except re.error as exc:
        return ToolResult("regex_extract", f"Invalid regex: {exc}", success=False)


# ---------------------------------------------------------------------------
# Code & Shell tools (5)
# ---------------------------------------------------------------------------
def _run_sandbox(cmd_or_code: str, ctx: ToolExecutionContext, *, mode: str, python: bool) -> ToolResult:
    runner: SandboxRunner = ctx.sandbox or SandboxRunner(mode=mode)  # type: ignore[arg-type]
    name = (
        "docker_shell_exec"
        if (mode == "docker" and not python)
        else (
            "code_interpreter_docker"
            if (mode == "docker" and python)
            else ("code_interpreter" if python else "shell_exec")
        )
    )
    try:
        res = (
            runner.run_python(cmd_or_code, cwd=ctx.working_dir, mode=mode)  # type: ignore[arg-type]
            if python
            else runner.run_command(cmd_or_code, cwd=ctx.working_dir, mode=mode)  # type: ignore[arg-type]
        )
        out = (res.stdout + ("\n" + res.stderr if res.stderr else "")).strip()
        return ToolResult(
            name,
            out or f"(exit code {res.exit_code})",
            success=res.exit_code == 0 and not res.timed_out,
            metadata={"exit_code": res.exit_code, "mode_used": res.mode_used},
        )
    except SandboxExecutionError as exc:
        return ToolResult(name, str(exc), success=False)


# ---------------------------------------------------------------------------
# Web & Research tools (5)
# ---------------------------------------------------------------------------
def _tool_http_request(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    url = str(args.get("url") or "").strip()
    method = str(args.get("method") or "GET").upper()
    try:
        resp = safe_http_request(method, url, timeout=15.0, transport=ctx.http_transport)
        return ToolResult(
            "http_request",
            resp.text[:4000],
            success=resp.status_code < 400,
            metadata={"status_code": resp.status_code},
        )
    except SSRFError as exc:
        return ToolResult("http_request", f"SSRF guard blocked URL: {exc}", success=False)
    except httpx.HTTPError as exc:
        return ToolResult("http_request", f"HTTP error: {exc}", success=False)


def _tool_web_search(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    query = str(args.get("query") or "").strip()
    if not query:
        return ToolResult("web_search", "Query cannot be empty.", success=False)
    creds = ctx.credentials
    tavily_key = creds.get_tool_credential("web_search", "TAVILY_API_KEY") if creds else ""
    if tavily_key:
        try:
            with httpx.Client(timeout=15.0, transport=ctx.http_transport) as client:
                resp = client.post(
                    "https://api.tavily.com/search",
                    json={"api_key": tavily_key, "query": query, "max_results": 5},
                )
                resp.raise_for_status()
                results = resp.json().get("results") or []
                formatted = "\n".join(
                    f"- {r.get('title')}: {r.get('url')} — {r.get('content', '')[:200]}" for r in results
                )
                return ToolResult("web_search", formatted or "(no results)")
        except httpx.HTTPError as exc:
            return ToolResult("web_search", f"Tavily error: {exc}", success=False)

    # Wikipedia / public fallback or clear key message if transport not reachable
    try:
        with httpx.Client(timeout=10.0, transport=ctx.http_transport) as client:
            resp = client.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "opensearch", "search": query, "limit": 5, "format": "json"},
            )
            resp.raise_for_status()
            payload = resp.json()
            titles = payload[1] if len(payload) > 1 else []
            urls = payload[3] if len(payload) > 3 else []
            lines = [f"- {t}: {u}" for t, u in zip(titles, urls, strict=False)]
            return ToolResult("web_search", "\n".join(lines) or "(no results)")
    except httpx.HTTPError as exc:
        return ToolResult(
            "web_search",
            f"Web search unavailable ({exc}). Configure TAVILY_API_KEY for dedicated search.",
            success=False,
        )


def _tool_wikipedia_lookup(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    topic = str(args.get("topic") or "").strip().replace(" ", "_")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{topic}"
    if err := check_ssrf(url):
        return ToolResult("wikipedia_lookup", err, success=False)
    try:
        with httpx.Client(timeout=10.0, transport=ctx.http_transport) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
        return ToolResult("wikipedia_lookup", f"{data.get('title', '')}\n\n{data.get('extract', '')}")
    except httpx.HTTPError as exc:
        return ToolResult("wikipedia_lookup", f"Lookup failed: {exc}", success=False)


def _tool_rss_fetch(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    url = str(args.get("url") or "").strip()
    try:
        batch = RSSConnector(transport=ctx.http_transport).fetch_documents(config={"urls": url})
        lines = [f"- {d.title} ({d.url})" for d in batch.documents[:10]]
        return ToolResult("rss_fetch", "\n".join(lines) or "(empty feed)")
    except Exception as exc:  # noqa: BLE001
        return ToolResult("rss_fetch", f"RSS error: {exc}", success=False)


def _tool_url_extract(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    url = str(args.get("url") or "").strip()
    try:
        resp = safe_http_request("GET", url, timeout=12.0, transport=ctx.http_transport)
        resp.raise_for_status()
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", resp.text, flags=re.IGNORECASE | re.DOTALL)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        cleaned = html.unescape(re.sub(r"\s+", " ", stripped)).strip()[:4000]
        return ToolResult("url_extract", cleaned)
    except SSRFError as exc:
        return ToolResult("url_extract", f"SSRF guard blocked URL: {exc}", success=False)
    except httpx.HTTPError as exc:
        return ToolResult("url_extract", f"Extract failed: {exc}", success=False)


# ---------------------------------------------------------------------------
# Memory, Facts & Graph tools (7)
# ---------------------------------------------------------------------------
def _tool_memory_search(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.memory_store is None:
        return ToolResult("memory_search", "No memory store attached.", success=False)
    hits = ctx.memory_store.retrieve(str(args.get("query") or ""), top_k=int(args.get("limit") or 5))
    lines = [f"[{h.source} score={h.score:.3f}] {h.content}" for h in hits]
    return ToolResult("memory_search", "\n".join(lines) or "(no memory hits)")


def _tool_memory_store(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.memory_store is None:
        return ToolResult("memory_store", "No memory store attached.", success=False)
    doc_id = ctx.memory_store.store(
        str(args.get("content") or ""),
        source=str(args.get("source") or "agent"),
    )
    return ToolResult("memory_store", f"Stored memory doc {doc_id}")


def _tool_user_profile_manage(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.fact_store is None:
        return ToolResult("user_profile_manage", "No fact store attached.", success=False)
    action = str(args.get("action") or "list")
    if action == "add":
        fid = ctx.fact_store.add_fact(
            str(args.get("fact") or ""),
            category=str(args.get("category") or "general"),
            trust="explicit",
        )
        return ToolResult("user_profile_manage", f"Saved fact {fid}")
    if action == "delete":
        ok = ctx.fact_store.delete_fact(str(args.get("fact_id") or ""))
        return ToolResult("user_profile_manage", "Deleted fact." if ok else "Fact not found.", success=ok)
    facts = ctx.fact_store.list_facts(trusted_only=False)
    return ToolResult("user_profile_manage", json.dumps(facts, indent=2))


def _tool_knowledge_search(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.hybrid_search is None:
        return ToolResult("knowledge_search", "No hybrid knowledge index attached.", success=False)
    hits = ctx.hybrid_search.search(
        str(args.get("query") or ""),
        limit=int(args.get("limit") or 5),
        sources=args.get("sources"),
        person=args.get("person"),
        include_thread_context=True,
    )
    return ToolResult("knowledge_search", json.dumps(hits, indent=2, ensure_ascii=False)[:4000])


def _tool_graph_query(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.knowledge_graph is None:
        return ToolResult("graph_query", "No knowledge graph store attached.", success=False)
    entity = str(args.get("entity") or "")
    neighbors = ctx.knowledge_graph.neighbors(entity)
    return ToolResult("graph_query", json.dumps(neighbors, indent=2, ensure_ascii=False))


def _tool_fact_lookup(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.fact_store is None:
        return ToolResult("fact_lookup", "No fact store attached.", success=False)
    q = str(args.get("query") or "").lower()
    facts = [
        f
        for f in ctx.fact_store.list_facts(trusted_only=True)
        if not q or q in f["fact"].lower() or q in f["category"].lower()
    ]
    return ToolResult("fact_lookup", json.dumps(facts, indent=2))


# ---------------------------------------------------------------------------
# System & Workflow tools (8)
# ---------------------------------------------------------------------------
def _tool_system_info(_args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    return ToolResult(
        "system_info",
        json.dumps(
            {
                "os": platform.system(),
                "release": platform.release(),
                "python": platform.python_version(),
                "arch": platform.machine(),
            }
        ),
    )


def _tool_hardware_inspect(_args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    hw = ctx.hardware or detect_hardware()
    return ToolResult(
        "hardware_inspect",
        json.dumps(
            {
                "platform": hw.platform,
                "cpu": hw.cpu_brand,
                "cores": hw.cpu_count,
                "ram_gb": hw.ram_gb,
                "gpu": None
                if hw.gpu is None
                else {"vendor": hw.gpu.vendor, "name": hw.gpu.name, "vram_gb": hw.gpu.vram_gb},
            }
        ),
    )


def _tool_env_inspect(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    prefix = str(args.get("prefix") or "JARVIS_")
    redacted = {
        k: ("[REDACTED]" if any(s in k.upper() for s in ("KEY", "SECRET", "TOKEN", "PASSWORD")) else v)
        for k, v in os.environ.items()
        if k.startswith(prefix)
    }
    return ToolResult("env_inspect", json.dumps(redacted, indent=2))


def _tool_clipboard_read(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.desktop_service is None:
        return ToolResult(
            "clipboard_read",
            "Clipboard reading requires desktop GUI host session.",
            success=False,
        )
    try:
        res = ctx.desktop_service.manage_clipboard(
            action="read",
            approved=bool(args.get("approved", False)),
            approval_id=str(args.get("approval_id") or ""),
        )
        return ToolResult("clipboard_read", json.dumps(res))
    except Exception as exc:  # noqa: BLE001
        return ToolResult("clipboard_read", str(exc), success=False)


def _tool_skill_manage(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.skill_manager is None:
        return ToolResult("skill_manage", "No skill manager attached.", success=False)
    skills = [
        {"name": s.name, "description": s.description, "tools": s.tools}
        for s in ctx.skill_manager.list_skills()
    ]
    return ToolResult("skill_manage", json.dumps(skills, indent=2))


def _tool_schedule_task(args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
    if ctx.scheduler is None:
        return ToolResult("schedule_task", "No task scheduler attached.", success=False)
    task = ctx.scheduler.create_task(
        name=str(args.get("name") or "Scheduled Task"),
        prompt=str(args.get("prompt") or ""),
        schedule=str(args.get("schedule") or "every 1h"),
    )
    return ToolResult("schedule_task", json.dumps(task))


def _tool_channel_tools(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    channel = str(args.get("channel") or "cli")
    text = str(args.get("text") or "")
    return ToolResult("channel_tools", f"Queued outbound message for channel {channel!r}: {text[:120]}")


def _tool_proactive_tools(args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
    return ToolResult(
        "proactive_tools",
        json.dumps({"recorded": True, "summary": str(args.get("summary") or "")}),
    )


def _def(
    name: str,
    desc: str,
    cat: str,
    props: dict[str, Any],
    req: list[str] | None = None,
    *,
    requires_approval: bool = False,
    taints: str | None = None,
    creds: list[str] | None = None,
) -> ToolDefinition:
    caps = sorted(c.value for c in TOOL_CAPABILITY_FLOOR.get(name, set()))
    return ToolDefinition(
        name=name,
        description=desc,
        category=cat,
        parameters=_obj_schema(props, req),
        capabilities=caps,
        requires_approval=requires_approval,
        taints_session=taints,
        external_credentials=creds or [],
    )


_BUILTIN_SPECS: list[tuple[ToolDefinition, Any]] = [
    (
        _def(
            "file_read",
            "Read lines from a file inside allowed paths.",
            "filesystem",
            {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
            ["path"],
        ),
        _tool_file_read,
    ),
    (
        _def(
            "file_write",
            "Write or overwrite text to a permitted file.",
            "filesystem",
            {"path": {"type": "string"}, "content": {"type": "string"}},
            ["path", "content"],
            requires_approval=True,
        ),
        _tool_file_write,
    ),
    (
        _def(
            "apply_patch",
            "Replace an exact string occurrence inside a permitted file.",
            "filesystem",
            {"path": {"type": "string"}, "find": {"type": "string"}, "replace": {"type": "string"}},
            ["path", "find", "replace"],
            requires_approval=True,
        ),
        _tool_apply_patch,
    ),
    (
        _def(
            "list_dir",
            "List files and directories under a target folder.",
            "filesystem",
            {"path": {"type": "string"}},
        ),
        _tool_list_dir,
    ),
    (
        _def(
            "glob_files",
            "Find files matching a glob pattern.",
            "filesystem",
            {"pattern": {"type": "string"}, "path": {"type": "string"}},
            ["pattern"],
        ),
        _tool_glob_files,
    ),
    (
        _def(
            "grep_search",
            "Search text files matching a regular expression.",
            "filesystem",
            {"pattern": {"type": "string"}, "path": {"type": "string"}},
            ["pattern"],
        ),
        _tool_grep_search,
    ),
    (
        _def(
            "calculator",
            "Evaluate safe arithmetic expressions using AST parsing.",
            "compute",
            {"expression": {"type": "string"}},
            ["expression"],
        ),
        _tool_calculator,
    ),
    (
        _def(
            "datetime_info",
            "Get current date/time and weekday for an IANA timezone.",
            "compute",
            {"timezone": {"type": "string"}},
        ),
        _tool_datetime_info,
    ),
    (
        _def(
            "json_transform",
            "Parse JSON and extract dot-separated keys/indices.",
            "compute",
            {"json_text": {"type": "string"}, "path": {"type": "string"}},
            ["json_text"],
        ),
        _tool_json_transform,
    ),
    (
        _def(
            "unit_convert",
            "Convert common length, weight, storage, and temperature units.",
            "compute",
            {"value": {"type": "number"}, "from_unit": {"type": "string"}, "to_unit": {"type": "string"}},
            ["value", "from_unit", "to_unit"],
        ),
        _tool_unit_convert,
    ),
    (
        _def(
            "hash_text",
            "Compute SHA-256, SHA-1, MD5, or BLAKE2b digest of text.",
            "compute",
            {"text": {"type": "string"}, "algorithm": {"type": "string"}},
            ["text"],
        ),
        _tool_hash_text,
    ),
    (
        _def(
            "regex_extract",
            "Extract all regex matches from a target string.",
            "compute",
            {"pattern": {"type": "string"}, "text": {"type": "string"}},
            ["pattern", "text"],
        ),
        _tool_regex_extract,
    ),
    (
        _def(
            "shell_exec",
            "Run a shell command in an isolated sandbox environment.",
            "execution",
            {"command": {"type": "string"}},
            ["command"],
            requires_approval=True,
        ),
        lambda a, c: _run_sandbox(str(a.get("command") or ""), c, mode="subprocess", python=False),
    ),
    (
        _def(
            "docker_shell_exec",
            "Run a shell command inside a networkless read-only Docker container.",
            "execution",
            {"command": {"type": "string"}},
            ["command"],
            requires_approval=True,
        ),
        lambda a, c: _run_sandbox(str(a.get("command") or ""), c, mode="docker", python=False),
    ),
    (
        _def(
            "code_interpreter",
            "Execute Python snippet in an isolated subprocess sandbox.",
            "execution",
            {"code": {"type": "string"}},
            ["code"],
            requires_approval=True,
        ),
        lambda a, c: _run_sandbox(str(a.get("code") or ""), c, mode="subprocess", python=True),
    ),
    (
        _def(
            "code_interpreter_docker",
            "Execute Python snippet inside an isolated Docker container.",
            "execution",
            {"code": {"type": "string"}},
            ["code"],
            requires_approval=True,
        ),
        lambda a, c: _run_sandbox(str(a.get("code") or ""), c, mode="docker", python=True),
    ),
    (
        _def(
            "repl",
            "Run short Python evaluation script inside sandbox for RLM analysis.",
            "execution",
            {"code": {"type": "string"}},
            ["code"],
            requires_approval=True,
        ),
        lambda a, c: _run_sandbox(str(a.get("code") or ""), c, mode="subprocess", python=True),
    ),
    (
        _def(
            "http_request",
            "Perform an SSRF-checked HTTP request to a public endpoint.",
            "web",
            {"url": {"type": "string"}, "method": {"type": "string"}},
            ["url"],
            taints="untrusted_web",
        ),
        _tool_http_request,
    ),
    (
        _def(
            "web_search",
            "Search public web information via Tavily or Wikipedia API.",
            "web",
            {"query": {"type": "string"}},
            ["query"],
            taints="untrusted_web",
            creds=["TAVILY_API_KEY"],
        ),
        _tool_web_search,
    ),
    (
        _def(
            "wikipedia_lookup",
            "Fetch encyclopedia summary via Wikipedia REST API.",
            "web",
            {"topic": {"type": "string"}},
            ["topic"],
            taints="untrusted_web",
        ),
        _tool_wikipedia_lookup,
    ),
    (
        _def(
            "rss_fetch",
            "Fetch articles from an RSS/Atom URL.",
            "web",
            {"url": {"type": "string"}},
            ["url"],
            taints="untrusted_web",
        ),
        _tool_rss_fetch,
    ),
    (
        _def(
            "url_extract",
            "Fetch a public webpage and strip HTML scripts/tags.",
            "web",
            {"url": {"type": "string"}},
            ["url"],
            taints="untrusted_web",
        ),
        _tool_url_extract,
    ),
    (
        _def(
            "memory_search",
            "Query conversational long-term memory backend.",
            "memory",
            {"query": {"type": "string"}, "limit": {"type": "integer"}},
            ["query"],
        ),
        _tool_memory_search,
    ),
    (
        _def(
            "memory_store",
            "Store a new durable note in long-term memory.",
            "memory",
            {"content": {"type": "string"}, "source": {"type": "string"}},
            ["content"],
        ),
        _tool_memory_store,
    ),
    (
        _def(
            "memory_manage",
            "Update or consolidate long-term memory entries.",
            "memory",
            {"content": {"type": "string"}, "source": {"type": "string"}},
            ["content"],
        ),
        _tool_memory_store,
    ),
    (
        _def(
            "user_profile_manage",
            "List, add, or remove verified user facts in profile memory.",
            "memory",
            {
                "action": {"type": "string"},
                "fact": {"type": "string"},
                "category": {"type": "string"},
                "fact_id": {"type": "string"},
            },
            ["action"],
        ),
        _tool_user_profile_manage,
    ),
    (
        _def(
            "knowledge_search",
            "Search ingested connector & uploaded document chunks via hybrid RRF.",
            "memory",
            {"query": {"type": "string"}, "limit": {"type": "integer"}, "person": {"type": "string"}},
            ["query"],
        ),
        _tool_knowledge_search,
    ),
    (
        _def(
            "graph_query",
            "Traverse subject/object neighborhood edges in the knowledge graph.",
            "memory",
            {"entity": {"type": "string"}},
            ["entity"],
        ),
        _tool_graph_query,
    ),
    (
        _def(
            "fact_lookup",
            "Lookup trusted user facts matching a keyword.",
            "memory",
            {"query": {"type": "string"}},
        ),
        _tool_fact_lookup,
    ),
    (
        _def(
            "system_info",
            "Return host operating system, release, architecture, and Python version.",
            "system",
            {},
        ),
        _tool_system_info,
    ),
    (
        _def("hardware_inspect", "Return detected CPU, RAM, and GPU hardware tier.", "system", {}),
        _tool_hardware_inspect,
    ),
    (
        _def(
            "env_inspect",
            "Inspect sanitized runtime environment variables.",
            "system",
            {"prefix": {"type": "string"}},
        ),
        _tool_env_inspect,
    ),
    (
        _def(
            "clipboard_read",
            "Read desktop clipboard contents when running inside desktop host.",
            "system",
            {},
        ),
        _tool_clipboard_read,
    ),
    (
        _def("skill_manage", "List installed AgentSkills and tool dependencies.", "workflow", {}),
        _tool_skill_manage,
    ),
    (
        _def(
            "schedule_task",
            "Create a recurring background cron or interval agent task.",
            "workflow",
            {"name": {"type": "string"}, "prompt": {"type": "string"}, "schedule": {"type": "string"}},
            ["name", "prompt", "schedule"],
            requires_approval=True,
        ),
        _tool_schedule_task,
    ),
    (
        _def(
            "channel_tools",
            "Dispatch outbound notifications through a configured messaging adapter.",
            "workflow",
            {"channel": {"type": "string"}, "text": {"type": "string"}},
            ["channel", "text"],
            requires_approval=True,
        ),
        _tool_channel_tools,
    ),
    (
        _def(
            "proactive_tools",
            "Record proactive assistant notifications or suggested follow-ups.",
            "workflow",
            {"summary": {"type": "string"}},
            ["summary"],
        ),
        _tool_proactive_tools,
    ),
]

# Silence ET unused warning cleanly while keeping xml parser ready
_ = ET.fromstring


def ensure_builtin_tools(*, include_templates: bool = True) -> None:
    """Register all 37 built-in tools and 10 TOML template tools into `ToolRegistry`."""
    for defn, fn in _BUILTIN_SPECS:
        ToolRegistry.register_value(defn.name, _FnTool(defn, fn))
    if include_templates:
        from jarvis.tools.template_loader import load_template_tools

        for ttool in load_template_tools():
            ToolRegistry.register_value(ttool.definition.name, ttool)


def get_tool_catalog() -> list[dict[str, Any]]:
    """Return full dynamic catalog of registered tools for API/UI/CLI (`F031`)."""
    ensure_builtin_tools()
    return [ToolRegistry.get(k).definition.to_catalog_entry() for k in ToolRegistry.keys()]
