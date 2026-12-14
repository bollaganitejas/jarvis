"""Model Context Protocol (MCP) Server & Client bridging `ToolRegistry` and external servers (F033)."""

from __future__ import annotations

import json
import subprocess
import uuid
from typing import Any

import httpx

from jarvis.core.registry import ToolRegistry
from jarvis.core.types import ToolCall, ToolResult
from jarvis.security.ssrf import check_ssrf
from jarvis.tools.base import BaseTool, ToolDefinition, ToolExecutionContext
from jarvis.tools.executor import ToolExecutor


class MCPServer:
    """Handles MCP JSON-RPC 2.0 requests (`initialize`, `tools/list`, `tools/call`)."""

    SERVER_NAME = "jarvis-mcp"
    SERVER_VERSION = "0.1.0"
    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self, executor: ToolExecutor | None = None) -> None:
        self._executor = executor or ToolExecutor()

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any]:
        req_id = request.get("id")
        method = str(request.get("method") or "")
        params = request.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": self.SERVER_NAME, "version": self.SERVER_VERSION},
                },
            }

        if method == "tools/list":
            schemas = self._executor.get_openai_schemas()
            tools = [
                {
                    "name": s["function"]["name"],
                    "description": s["function"]["description"],
                    "inputSchema": s["function"]["parameters"],
                }
                for s in schemas
            ]
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            args = dict(params.get("arguments") or {})
            try:
                res = self._executor.execute_call(
                    ToolCall(id=f"mcp_{uuid.uuid4().hex[:8]}", name=tool_name, arguments=args)
                )
            except Exception as exc:  # noqa: BLE001
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": res.content}],
                    "isError": not res.success,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


class RemoteMCPTool(BaseTool):
    """Proxies a remote HTTP or stdio MCP tool into Jarvis `ToolRegistry`."""

    def __init__(
        self,
        *,
        server_name: str,
        remote_name: str,
        description: str,
        input_schema: dict[str, Any],
        client: MCPClient,
    ) -> None:
        self._server_name = server_name
        self._remote_name = remote_name
        self._client = client
        self.definition = ToolDefinition(
            name=f"mcp_{server_name}_{remote_name}",
            description=description or f"Remote MCP tool {remote_name} ({server_name})",
            category="mcp",
            parameters=input_schema or {"type": "object", "properties": {}},
            capabilities=["network"],
            taints_session="external_connector",
        )

    def execute(self, args: dict[str, Any], _ctx: ToolExecutionContext) -> ToolResult:
        try:
            payload = self._client.call_tool(self._remote_name, args)
            blocks = payload.get("content") or []
            text = "\n".join(str(b.get("text", "")) for b in blocks if isinstance(b, dict))
            return ToolResult(
                tool_name=self.definition.name,
                content=text or json.dumps(payload),
                success=not bool(payload.get("isError")),
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(tool_name=self.definition.name, content=f"MCP error: {exc}", success=False)


class MCPClient:
    """Connects to an HTTP or stdio MCP server, lists tools, and invokes them cleanly."""

    def __init__(
        self,
        *,
        server_name: str,
        url: str = "",
        command: str = "",
        args: list[str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.server_name = server_name
        self.url = url.strip()
        self.command = command.strip()
        self.args = list(args or [])
        self._transport = transport

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": method, "params": params or {}}
        if self.url:
            if err := check_ssrf(self.url):
                raise ValueError(f"SSRF blocked MCP URL: {err}")
            with httpx.Client(timeout=15.0, transport=self._transport) as client:
                resp = client.post(self.url, json=req)
                resp.raise_for_status()
                body = resp.json()
        elif self.command:
            proc = subprocess.run(
                [self.command, *self.args],
                input=json.dumps(req) + "\n",
                capture_output=True,
                text=True,
                timeout=15.0,
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr or f"MCP stdio failed ({proc.returncode})")
            first_line = next((ln for ln in proc.stdout.splitlines() if ln.strip()), "{}")
            body = json.loads(first_line)
        else:
            raise ValueError(f"MCP client {self.server_name!r} requires `url` or `command`.")

        if "error" in body:
            raise RuntimeError(body["error"].get("message", "Unknown MCP JSON-RPC error"))
        return dict(body.get("result") or {})

    def list_tools(self) -> list[dict[str, Any]]:
        res = self._rpc("tools/list")
        return list(res.get("tools") or [])

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._rpc("tools/call", {"name": name, "arguments": arguments})

    def register_remote_tools(self) -> list[str]:
        """Discover remote tools and register them into `ToolRegistry`."""
        registered: list[str] = []
        for entry in self.list_tools():
            r_name = str(entry.get("name") or "")
            if not r_name:
                continue
            proxy = RemoteMCPTool(
                server_name=self.server_name,
                remote_name=r_name,
                description=str(entry.get("description") or ""),
                input_schema=dict(entry.get("inputSchema") or {}),
                client=self,
            )
            ToolRegistry.register_value(proxy.definition.name, proxy)
            registered.append(proxy.definition.name)
        return registered
