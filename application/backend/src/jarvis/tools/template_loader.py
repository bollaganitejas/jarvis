"""Declarative TOML template tool loader and executor (F031)."""

from __future__ import annotations

import base64
import hashlib
import json
import shlex
import tomllib
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from jarvis.core.paths import get_components_dir
from jarvis.core.types import ToolResult
from jarvis.sandbox.runner import SandboxRunner
from jarvis.security.ssrf import SSRFError, safe_http_request
from jarvis.tools.base import BaseTool, ToolDefinition, ToolExecutionContext


class TemplateTool(BaseTool):
    """Executes declarative `kind = 'http'` or `kind = 'cli'` TOML tool templates."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.kind = str(spec.get("kind") or "http").lower()
        name = str(spec["name"])
        caps = ["network"] if self.kind == "http" else (["shell_exec"] if self.kind == "cli" else [])
        self.definition = ToolDefinition(
            name=name,
            description=str(spec.get("description") or name),
            category="template",
            parameters=dict(spec.get("parameters") or {"type": "object", "properties": {}}),
            capabilities=caps,
            requires_approval=(self.kind == "cli"),
            is_template=True,
            taints_session="untrusted_web" if self.kind == "http" else None,
        )

    def execute(self, args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
        if self.kind == "http":
            return self._exec_http(args, ctx)
        if self.kind == "cli":
            return self._exec_cli(args, ctx)
        if self.kind == "transform":
            return self._exec_transform(args)
        return ToolResult(
            tool_name=self.definition.name,
            content=f"Unsupported template tool kind: {self.kind}",
            success=False,
        )

    def _exec_transform(self, args: dict[str, Any]) -> ToolResult:
        op = str(self.spec.get("operation") or "").lower()
        val = str(args.get("input") or args.get("text") or "")
        if op == "base64_encode":
            return ToolResult(self.definition.name, base64.b64encode(val.encode("utf-8")).decode("ascii"))
        if op == "upper":
            return ToolResult(self.definition.name, val.upper())
        if op == "lower":
            return ToolResult(self.definition.name, val.lower())
        if op == "reverse":
            return ToolResult(self.definition.name, val[::-1])
        if op == "length":
            return ToolResult(self.definition.name, str(len(val)))
        if op == "sha256":
            return ToolResult(self.definition.name, hashlib.sha256(val.encode("utf-8")).hexdigest())
        return ToolResult(self.definition.name, f"Unsupported transform operation: {op}", success=False)

    def _exec_http(self, args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
        template_url = str(self.spec.get("url") or "")
        safe_args = {k: urllib.parse.quote(str(v), safe="") for k, v in args.items()}
        try:
            url = template_url.format(**safe_args)
        except KeyError as exc:
            return ToolResult(
                tool_name=self.definition.name,
                content=f"Missing required template parameter: {exc}",
                success=False,
            )

        method = str(self.spec.get("method") or "GET").upper()
        headers = {"User-Agent": "Jarvis-Assistant/0.1"}
        try:
            resp = safe_http_request(method, url, timeout=15.0, headers=headers, transport=ctx.http_transport)
            body = resp.text[:4000]
            try:
                body = json.dumps(resp.json(), indent=2, ensure_ascii=False)[:4000]
            except ValueError:
                pass
            return ToolResult(
                tool_name=self.definition.name,
                content=body,
                success=resp.status_code < 400,
                metadata={"status_code": resp.status_code, "url": str(resp.url)},
            )
        except SSRFError as exc:
            return ToolResult(
                tool_name=self.definition.name, content=f"Blocked by SSRF policy: {exc}", success=False
            )
        except httpx.HTTPError as exc:
            return ToolResult(tool_name=self.definition.name, content=f"HTTP error: {exc}", success=False)

    def _exec_cli(self, args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
        template_cmd = str(self.spec.get("command") or "")
        safe_args = {k: shlex.quote(str(v)) for k, v in args.items()}
        try:
            cmd = template_cmd.format(**safe_args)
        except KeyError as exc:
            return ToolResult(
                tool_name=self.definition.name,
                content=f"Missing required CLI parameter: {exc}",
                success=False,
            )
        runner: SandboxRunner = ctx.sandbox or SandboxRunner(mode="subprocess")
        res = runner.run_command(cmd, cwd=ctx.working_dir)
        combined = (res.stdout + ("\n" + res.stderr if res.stderr else "")).strip()
        return ToolResult(
            tool_name=self.definition.name,
            content=combined or f"(exit code {res.exit_code})",
            success=res.exit_code == 0 and not res.timed_out,
            metadata={"exit_code": res.exit_code, "mode_used": res.mode_used},
        )


def load_template_tools(tools_dir: Path | None = None) -> list[TemplateTool]:
    """Load declarative TOML template tools from `components/tools/`."""
    directory = tools_dir or (get_components_dir() / "tools")
    if not directory.is_dir():
        return []
    tools: list[TemplateTool] = []
    for path in sorted(directory.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for entry in data.get("tool", []):
            if isinstance(entry, dict) and "name" in entry:
                tools.append(TemplateTool(entry))
    return tools
