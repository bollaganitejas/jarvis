"""DAG WorkflowGraph (3-color DFS cycle detection + Kahn topological sort) & WorkflowEngine (F034)."""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from jarvis.core.types import ToolCall


class WorkflowCycleError(ValueError):
    """Raised when a workflow graph contains a dependency cycle."""


class NodeType(StrEnum):
    """Supported workflow node primitives."""

    AGENT = "agent"
    TOOL = "tool"
    CONDITION = "condition"
    PARALLEL = "parallel"
    TRANSFORM = "transform"


@dataclass(slots=True)
class WorkflowNode:
    id: str
    node_type: NodeType = NodeType.TRANSFORM
    target: str = ""
    config: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class WorkflowEdge:
    source: str
    target: str
    condition: str = ""


@dataclass(slots=True)
class WorkflowStepResult:
    node_id: str
    output: Any
    success: bool
    duration_ms: float


@dataclass(slots=True)
class WorkflowResult:
    workflow_name: str
    steps: list[WorkflowStepResult]
    outputs: dict[str, Any]
    success: bool
    total_duration_ms: float


class WorkflowGraph:
    """Directed acyclic graph of composable workflow steps."""

    def __init__(self, name: str = "workflow") -> None:
        self.name = name
        self._nodes: dict[str, WorkflowNode] = {}
        self._edges: list[WorkflowEdge] = []

    def add_node(self, node: WorkflowNode) -> WorkflowGraph:
        if node.id in self._nodes:
            raise ValueError(f"Duplicate workflow node ID: {node.id!r}")
        self._nodes[node.id] = node
        return self

    def add_edge(self, source: str, target: str, *, condition: str = "") -> WorkflowGraph:
        if source not in self._nodes or target not in self._nodes:
            raise KeyError(f"Unknown workflow edge endpoint: {source!r} -> {target!r}")
        self._edges.append(WorkflowEdge(source=source, target=target, condition=condition))
        return self

    def validate(self) -> tuple[bool, str]:
        color: dict[str, int] = {nid: 0 for nid in self._nodes}
        adj: dict[str, list[str]] = {nid: [] for nid in self._nodes}
        for e in self._edges:
            adj[e.source].append(e.target)

        def dfs(u: str) -> bool:
            color[u] = 1
            for v in adj[u]:
                if color[v] == 1:
                    return True
                if color[v] == 0 and dfs(v):
                    return True
            color[u] = 2
            return False

        for nid in self._nodes:
            if color[nid] == 0 and dfs(nid):
                return False, f"Cycle detected involving node {nid!r}"
        return True, "Valid DAG"

    def topological_stages(self) -> list[list[WorkflowNode]]:
        ok, msg = self.validate()
        if not ok:
            raise WorkflowCycleError(msg)
        indeg: dict[str, int] = {nid: 0 for nid in self._nodes}
        adj: dict[str, list[str]] = {nid: [] for nid in self._nodes}
        for e in self._edges:
            adj[e.source].append(e.target)
            indeg[e.target] += 1

        q: deque[str] = deque(nid for nid, d in indeg.items() if d == 0)
        stages: list[list[WorkflowNode]] = []
        seen = 0
        while q:
            stage_ids = list(q)
            q.clear()
            stages.append([self._nodes[i] for i in stage_ids])
            seen += len(stage_ids)
            for u in stage_ids:
                for v in adj[u]:
                    indeg[v] -= 1
                    if indeg[v] == 0:
                        q.append(v)
        if seen != len(self._nodes):
            raise WorkflowCycleError("Unreachable cycle detected in workflow graph.")
        return stages


class WorkflowEngine:
    """Executes validated WorkflowGraph stages with context variable passing."""

    def __init__(
        self,
        *,
        tool_executor: Any = None,
        agent_runner: Callable[[str, str], str] | None = None,
    ) -> None:
        self._tool_executor = tool_executor
        self._agent_runner = agent_runner

    def execute(self, graph: WorkflowGraph, *, initial_input: dict[str, Any] | None = None) -> WorkflowResult:
        started = time.perf_counter()
        stages = graph.topological_stages()
        context: dict[str, Any] = dict(initial_input or {})
        steps: list[WorkflowStepResult] = []
        all_ok = True

        for stage in stages:
            for node in stage:
                t0 = time.perf_counter()
                success = True
                out: Any = None
                try:
                    out = self._run_node(node, context)
                except Exception as exc:  # noqa: BLE001
                    success = False
                    all_ok = False
                    out = f"Error: {exc}"
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                context[node.id] = out
                steps.append(
                    WorkflowStepResult(node_id=node.id, output=out, success=success, duration_ms=dur_ms)
                )
        return WorkflowResult(
            workflow_name=graph.name,
            steps=steps,
            outputs=context,
            success=all_ok,
            total_duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )

    def _run_node(self, node: WorkflowNode, context: dict[str, Any]) -> Any:
        if node.node_type == NodeType.TOOL:
            if self._tool_executor is None:
                raise RuntimeError("No ToolExecutor configured for workflow tool node.")
            args = {}
            for k, v in (node.config.get("args") or {}).items():
                args[k] = v.format(**context) if isinstance(v, str) else v
            res = self._tool_executor.execute_call(ToolCall(id=node.id, name=node.target, arguments=args))
            if not res.success:
                raise RuntimeError(res.content)
            return res.content

        if node.node_type == NodeType.AGENT:
            if self._agent_runner is None:
                raise RuntimeError("No agent runner configured for workflow agent node.")
            prompt_tmpl = str(node.config.get("prompt") or "{input}")
            return self._agent_runner(node.target, prompt_tmpl.format(**context))

        if node.node_type == NodeType.CONDITION:
            key = str(node.config.get("key") or "")
            expected = node.config.get("equals")
            val = context.get(key)
            return (val == expected) if expected is not None else bool(val)

        # TRANSFORM / PARALLEL pass-through or format template
        tmpl = str(node.config.get("template") or "")
        if tmpl:
            return tmpl.format(**context)
        return json.loads(json.dumps(context, default=str))
