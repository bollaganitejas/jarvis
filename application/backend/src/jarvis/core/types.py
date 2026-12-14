"""Shared core domain types for Jarvis."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Role(StrEnum):
    """Chat message author roles."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class StepType(StrEnum):
    """Execution step taxonomy for interaction traces."""

    ROUTE = "route"
    RETRIEVE = "retrieve"
    GENERATE = "generate"
    TOOL_CALL = "tool_call"
    RESPOND = "respond"
    EVALUATE = "evaluate"


@dataclass(slots=True)
class ToolCall:
    """A requested invocation of a registered tool."""

    id: str
    name: str
    arguments: str | dict[str, Any] = "{}"


@dataclass(slots=True)
class ToolResult:
    """Normalized execution output from a tool."""

    tool_name: str
    content: str
    success: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)
    tool_call_id: str = ""


@dataclass(slots=True)
class Message:
    """Canonical multi-modal message passed across engines, agents, and sessions."""

    role: Role
    content: str
    name: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    images: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StreamChunk:
    """Incremental chunk yielded during unified streaming generation."""

    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] | None = None
    finish_reason: str | None = None
    model: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class GpuInfo:
    """Detected GPU hardware metadata."""

    vendor: str
    name: str
    vram_gb: float = 0.0
    count: int = 1


@dataclass(slots=True)
class HardwareInfo:
    """Host CPU, RAM, OS, and GPU profile."""

    platform: str
    cpu_brand: str
    cpu_count: int
    ram_gb: float
    gpu: GpuInfo | None = None


@dataclass(slots=True)
class ModelSpec:
    """Model metadata stored in the unified ModelRegistry."""

    model_id: str
    provider: str
    engine: str
    parameter_count_b: float = 0.0
    context_window: int = 8192
    supports_tools: bool = True
    supports_vision: bool = False
    estimated_vram_gb: float = 0.0
    input_cost_per_1m: float = 0.0
    output_cost_per_1m: float = 0.0
    tags: list[str] = field(default_factory=list)
    display_name: str = ""
    legacy: bool = False
    supports_reasoning_effort: bool = False
    reasoning_efforts: tuple[str, ...] = ()
    max_tokens_param: str = "max_tokens"
    supports_temperature: bool = True
    recommended_roles: tuple[str, ...] = ()
    status_note: str = ""


@dataclass(slots=True)
class RoutingContext:
    """Signals supplied to router policies when selecting an engine/model."""

    query: str
    complexity_score: float = 0.0
    complexity_tier: str = "simple"
    query_class: str = "general"
    prefer_local: bool = True
    budget_remaining_usd: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AgentContext:
    """Execution context handed to an agent turn."""

    session_id: str = ""
    user_id: str = "local"
    channel: str = "cli"
    max_turns: int = 12
    temperature: float = 0.7
    max_tokens: int = 2048
    tools: list[str] = field(default_factory=list)
    system_prompt: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AgentResult:
    """Final output returned by an agent execution."""

    content: str
    tool_results: list[ToolResult] = field(default_factory=list)
    turns: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TraceStep:
    """Single step captured inside an execution trace."""

    step_type: StepType
    timestamp: float = field(default_factory=time.time)
    duration_seconds: float = 0.0
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Trace:
    """Full interaction trace recorded to observability storage."""

    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    query: str = ""
    agent: str = "simple"
    model: str = ""
    engine: str = ""
    result: str = ""
    outcome: str | None = None
    feedback: float | None = None
    started_at: float = field(default_factory=time.time)
    ended_at: float = field(default_factory=time.time)
    total_tokens: int = 0
    total_latency_seconds: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)
    steps: list[TraceStep] = field(default_factory=list)


@dataclass(slots=True)
class TelemetryRecord:
    """Token, timing, cost, and multi-rail energy record for an inference call."""

    timestamp: float = field(default_factory=time.time)
    model_id: str = ""
    engine: str = ""
    agent: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_seconds: float = 0.0
    ttft: float = 0.0
    cost_usd: float = 0.0
    energy_joules: float = 0.0
    power_watts: float = 0.0
    cpu_energy_joules: float = 0.0
    gpu_energy_joules: float = 0.0
    dram_energy_joules: float = 0.0
    ane_energy_joules: float = 0.0
    soc_energy_joules: float = 0.0
    energy_basis: str = "gpu"
    energy_method: str = "none"
    throughput_tok_per_sec: float = 0.0
    mean_itl_ms: float = 0.0
    p95_itl_ms: float = 0.0
    estimated_flops: float = 0.0
    is_streaming: bool = False
    token_counting_version: int = 2
    metadata: dict[str, Any] = field(default_factory=dict)
