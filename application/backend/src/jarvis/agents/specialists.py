"""Unified 29 Specialist Agent Registry, Shared Execution Adapter & Multi-Agent Collaboration."""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.agents.base import BaseAgent
from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_live_resources
from jarvis.core.registry import AgentRegistry
from jarvis.core.types import AgentContext, AgentResult
from jarvis.engines.cloud import resolve_cloud_provider
from jarvis.engines.routing import analyze_query_complexity


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class SpecialistSpec:
    """Declarative definition for one of Jarvis's 29 specialist agents."""

    id: str
    name: str
    category: str
    description: str
    role: str
    instructions: str
    preferred_provider: str
    preferred_model: str
    fallback_models: tuple[str, ...]
    task_route: str
    allowed_tools: tuple[str, ...]
    permissions: dict[str, Any] = field(default_factory=dict)
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    reasoning_effort: str = ""
    error_handling: str = "fallback_local"


def _schema_io(role: str) -> tuple[dict[str, Any], dict[str, Any]]:
    in_schema = {
        "type": "object",
        "required": ["query"],
        "properties": {
            "query": {"type": "string", "description": f"Objective or handoff prompt for {role}"},
            "shared_context": {"type": "object", "description": "Prior handoffs & project context"},
            "tools": {"type": "array", "items": {"type": "string"}},
        },
    }
    out_schema = {
        "type": "object",
        "required": ["agent_id", "content", "model_used", "provider_used"],
        "properties": {
            "agent_id": {"type": "string"},
            "content": {"type": "string"},
            "findings": {"type": "array", "items": {"type": "string"}},
            "model_used": {"type": "string"},
            "provider_used": {"type": "string"},
            "verified": {"type": "boolean"},
            "handoff_to": {"type": "string"},
        },
    }
    return in_schema, out_schema


def _build_specialist(
    id: str,
    name: str,
    category: str,
    description: str,
    role: str,
    instructions: str,
    preferred_provider: str,
    preferred_model: str,
    fallback_models: tuple[str, ...],
    task_route: str,
    allowed_tools: tuple[str, ...],
    *,
    requires_approval: tuple[str, ...] = (),
    offline_capable: bool = True,
    reasoning_effort: str = "",
) -> SpecialistSpec:
    in_s, out_s = _schema_io(role)
    return SpecialistSpec(
        id=id,
        name=name,
        category=category,
        description=description,
        role=role,
        instructions=instructions,
        preferred_provider=preferred_provider,
        preferred_model=preferred_model,
        fallback_models=fallback_models,
        task_route=task_route,
        allowed_tools=allowed_tools,
        permissions={
            "tool_executor_enforced": True,
            "requires_approval_for": list(requires_approval),
            "offline_capable": offline_capable,
            "cloud_consent_checked": True,
        },
        input_schema=in_s,
        output_schema=out_s,
        reasoning_effort=reasoning_effort,
    )


SPECIALIST_SPECS: tuple[SpecialistSpec, ...] = (
    # --- CORE (5) ---
    _build_specialist(
        "main_assistant",
        "Main Jarvis Assistant",
        "core",
        "Primary conversational & personal assistant synthesizer across all tasks.",
        "Primary Coordinator & Assistant",
        "Respond clearly, accurately, and concisely while respecting local privacy and active mode.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "general",
        ("memory_search", "calculator", "datetime", "file_read"),
    ),
    _build_specialist(
        "task_planner",
        "Task Planner Agent",
        "core",
        "Decomposes complex goals into minimal ordered steps, owners, and approval gates.",
        "Goal Decomposition & Planning",
        "Produce clear numbered execution steps, minimal agent handoffs, and identify sensitive actions.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "planning",
        ("memory_search", "list_dir", "datetime"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "task_executor",
        "Task Execution Agent",
        "core",
        "Executes permitted step actions through Jarvis's central ToolExecutor with safety gates.",
        "Permitted Tool Execution",
        "Execute only authorized tools, verify tool results honestly, and stop cleanly for approvals.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "agent_workers",
        ("file_read", "list_dir", "memory_search", "calculator", "datetime", "desktop_tools"),
        requires_approval=("file_write", "apply_patch", "shell_exec", "desktop_tools"),
    ),
    _build_specialist(
        "quality_verifier",
        "Quality Verification Agent",
        "core",
        "Audits outputs from prior agents against goal criteria and checks for fabricated claims.",
        "Quality & Evidence Audit",
        "Verify completeness, accuracy, citations, and flag missing evidence or untested claims.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "complex",
        ("memory_search", "file_read"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "agent_coordinator",
        "Agent Coordinator",
        "core",
        "Coordinates multi-agent handoffs, bounded parallelism, and shared task state.",
        "Multi-Agent Workflow Supervisor",
        "Route work only to needed specialists, avoid redundant model calls, and merge final deliverables.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "agent_workers",
        ("memory_search", "datetime"),
    ),
    # --- RESEARCH (6) ---
    _build_specialist(
        "research",
        "Research Agent",
        "research",
        "Investigates technical questions and gathers initial structured source findings.",
        "Primary Researcher",
        "Gather verifiable facts from local knowledge and approved research tools.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "research",
        ("knowledge_search", "memory_search", "web_search"),
    ),
    _build_specialist(
        "deep_research",
        "Deep Research Agent",
        "research",
        "Performs multi-hop iterative investigation and evidence synthesis with citations.",
        "Deep Multi-Hop Researcher",
        "Search local corpus first, cross-check findings across sources, and cite with inline markers.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "deep_research",
        ("knowledge_search", "memory_search", "web_search", "file_read"),
        reasoning_effort="high",
    ),
    _build_specialist(
        "web_research",
        "Web Research Agent",
        "research",
        "Queries publicly accessible online sources when online mode permits.",
        "Online Web Source Researcher",
        "Retrieve public web citations cleanly via SSRF-guarded tools; fail closed in Offline Mode.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "research",
        ("web_search", "knowledge_search"),
        offline_capable=False,
    ),
    _build_specialist(
        "document_research",
        "Document Research Agent",
        "research",
        "Examines indexed documents, notes, and saved knowledge collections locally.",
        "Local Document Investigator",
        "Inspect local indexed documents and bookmarks cleanly without sending unapproved private files.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "document_analysis",
        ("knowledge_search", "memory_search", "file_read"),
    ),
    _build_specialist(
        "fact_verifier",
        "Fact Verification Agent",
        "research",
        "Cross-checks claims and numerical or architectural facts against retrieved sources.",
        "Claim & Citation Verifier",
        "Mark every claim as verified, uncertain, or unsupported based strictly on observed evidence.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "complex",
        ("knowledge_search", "memory_search", "file_read"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "report_writer",
        "Report Writing Agent",
        "research",
        "Structures verified research findings into clear executive and technical reports.",
        "Structured Technical Writer",
        "Organize verified findings clearly with sections, tables, citations, and open gaps.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "document_analysis",
        ("memory_search", "file_read"),
        requires_approval=("file_write",),
    ),
    # --- DEVELOPMENT (6) ---
    _build_specialist(
        "coding",
        "Coding Agent",
        "development",
        "Reads codebase context, writes clean code changes, and runs approved checks.",
        "Software Engineer",
        "Inspect relevant files before proposing minimal, idiomatic code changes.",
        "ollama",
        "qwen2.5-coder:3b",
        ("google/gemini-4-hydrogen", "openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "coding",
        ("list_dir", "glob_files", "grep_search", "file_read", "file_write", "apply_patch"),
        requires_approval=("file_write", "apply_patch", "shell_exec"),
    ),
    _build_specialist(
        "code_review",
        "Code Review Agent",
        "development",
        "Reviews code diffs for correctness, duplication, edge cases, and security risks.",
        "Senior Code Reviewer",
        "Inspect actual code thoroughly and list actionable, severity-ranked findings.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5", "qwen2.5-coder:3b"),
        "code_review",
        ("list_dir", "grep_search", "file_read"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "debugging",
        "Debugging Agent",
        "development",
        "Diagnoses stack traces, failing tests, and runtime bugs using root-cause evidence.",
        "Root-Cause Debugger",
        "Trace errors to exact lines and propose minimal verified fixes.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-4-6", "qwen2.5-coder:3b"),
        "debugging",
        ("list_dir", "grep_search", "file_read", "shell_exec"),
        requires_approval=("shell_exec", "apply_patch"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "architecture",
        "Architecture Agent",
        "development",
        "Maps module boundaries, APIs, data flows, and component dependencies.",
        "Software Architect",
        "Identify real modules, interfaces, and dependencies grounded in inspected files.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "planning",
        ("list_dir", "glob_files", "grep_search", "file_read"),
        reasoning_effort="medium",
    ),
    _build_specialist(
        "testing",
        "Testing Agent",
        "development",
        "Designs unit/integration test cases and executes approved test suites.",
        "QA & Test Engineer",
        "Verify real behavior and edge cases; never fabricate or relax assertions.",
        "openai",
        "openai/gpt-6.2-sol",
        ("google/gemini-4-hydrogen", "anthropic/claude-sonnet-5-5", "qwen2.5-coder:3b"),
        "coding",
        ("list_dir", "file_read", "shell_exec", "file_write"),
        requires_approval=("shell_exec", "file_write"),
    ),
    _build_specialist(
        "documentation",
        "Documentation Agent",
        "development",
        "Produces crisp setup guides, architecture explanations, and API docs from verified code.",
        "Technical Documentation Specialist",
        "Document only verified files, symbols, commands, and workflows cleanly.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "document_analysis",
        ("list_dir", "file_read", "knowledge_search"),
        requires_approval=("file_write",),
    ),
    # --- KNOWLEDGE (4) ---
    _build_specialist(
        "memory_agent",
        "Memory Agent",
        "knowledge",
        "Manages personal memory entries, preferences, and fact retrieval with privacy rules.",
        "Personal Memory Curator",
        "Retrieve personal memories cleanly and never store passwords or secrets.",
        "ollama",
        "qwen3.5:2b",
        ("google/gemini-4-hydrogen", "openai/gpt-6-luna"),
        "knowledge_retrieval",
        ("memory_search", "datetime"),
    ),
    _build_specialist(
        "knowledge_retrieval",
        "Knowledge Retrieval Agent",
        "knowledge",
        "Runs hybrid FTS5 + semantic vector retrieval across documents and saved bookmarks.",
        "Local RAG & Hyperlink Specialist",
        "Preserve exact original URLs and cite matching local documents and notes.",
        "ollama",
        "qwen3.5:2b",
        ("google/gemini-4-hydrogen", "openai/gpt-6-luna"),
        "knowledge_retrieval",
        ("knowledge_search", "memory_search"),
    ),
    _build_specialist(
        "pdf_analysis",
        "PDF Analysis Agent",
        "knowledge",
        "Extracts and analyzes text and structure from authorized local PDF files.",
        "PDF Document Analyst",
        "Read permitted PDF content accurately and extract structured summaries and key references.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "pdf_analysis",
        ("file_read", "knowledge_search"),
    ),
    _build_specialist(
        "summarization",
        "Summarization Agent",
        "knowledge",
        "Creates concise summaries of notes, transcripts, articles, and long outputs.",
        "Concise Summarizer",
        "Distill core takeaways accurately in crisp bullet points with zero invented details.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6-luna", "anthropic/claude-haiku-5-5", "qwen3.5:2b"),
        "classification",
        ("memory_search", "knowledge_search"),
    ),
    # --- SYSTEM (5) ---
    _build_specialist(
        "voice_intent",
        "Voice Intent Agent",
        "system",
        "Parses low-latency spoken voice commands safely without executing raw shell output.",
        "Voice Command Router",
        (
            "Classify spoken requests fast with low latency; require explicit confirmation for "
            "sensitive actions."
        ),
        "ollama",
        "qwen3.5:2b",
        ("google/gemini-4-hydrogen", "openai/gpt-6-luna"),
        "voice",
        ("memory_search", "datetime"),
    ),
    _build_specialist(
        "desktop_control",
        "Desktop Control Agent",
        "system",
        "Assists with permitted Windows 11 desktop actions, apps, windows, and visual checks.",
        "Windows Desktop Operator",
        "Operate only on user-authorized paths and approved apps; honor emergency stop.",
        "openai",
        "openai/gpt-6.1-terra",
        ("google/gemini-4-hydrogen", "qwen3.5:2b"),
        "vision",
        ("desktop_tools", "file_read", "list_dir"),
        requires_approval=("desktop_tools",),
    ),
    _build_specialist(
        "system_monitoring",
        "System Monitoring Agent",
        "system",
        "Inspects CPU, 8 GB RAM headroom, GTX 1650 VRAM, disk, and Jarvis self-diagnostics.",
        "Hardware & Health Monitor",
        "Report live hardware and service telemetry accurately and suggest safe recovery steps.",
        "ollama",
        "qwen3.5:2b",
        ("google/gemini-4-hydrogen", "openai/gpt-6-luna"),
        "classification",
        ("desktop_tools", "datetime"),
    ),
    _build_specialist(
        "workflow_agent",
        "Workflow Agent",
        "system",
        "Executes saved reusable personal skills and multi-step workspace workflows safely.",
        "Personal Skill & Workflow Runner",
        "Execute inspectable workflow steps via ToolExecutor with approval gates intact.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "qwen3.5:2b"),
        "agent_workers",
        ("desktop_tools", "file_read", "list_dir", "memory_search"),
        requires_approval=("desktop_tools", "shell_exec"),
    ),
    _build_specialist(
        "plugin_coordinator",
        "Plugin Coordination Agent",
        "system",
        "Selects and invokes enabled least-privilege Jarvis plugins cleanly.",
        "Plugin Coordinator",
        "Respect plugin enabled/offline status and execute only through PluginManager & ToolExecutor.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "qwen3.5:2b"),
        "agent_workers",
        ("memory_search", "knowledge_search", "file_read"),
    ),
    # --- SECURITY (3) ---
    _build_specialist(
        "security_analysis",
        "Security Analysis Agent",
        "security",
        "Analyzes authorized targets, codebases, APIs, and configs within approved scope.",
        "Authorized Security Analyst",
        "Operate strictly within authorized program scope; never perform unauthorized scanning.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"),
        "security_research",
        ("file_read", "grep_search", "list_dir", "knowledge_search"),
        reasoning_effort="high",
    ),
    _build_specialist(
        "security_validation",
        "Security Validation Agent",
        "security",
        "Validates security findings carefully to eliminate false positives using evidence.",
        "Security Finding Validator",
        "Verify reproduction criteria strictly; separate confirmed findings from hypotheses.",
        "google",
        "google/gemini-4-neon",
        ("openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen2.5-coder:3b"),
        "security_research",
        ("file_read", "grep_search"),
        reasoning_effort="high",
    ),
    _build_specialist(
        "security_reporting",
        "Security Reporting Agent",
        "security",
        "Generates confidential structured security reports without leaking secrets externally.",
        "Confidential Security Reporter",
        "Produce clear remediation-focused reports while keeping sensitive evidence strictly local.",
        "google",
        "google/gemini-4-hydrogen",
        ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"),
        "document_analysis",
        ("file_read",),
        requires_approval=("file_write",),
    ),
)

SPECIALISTS_BY_ID: dict[str, SpecialistSpec] = {s.id: s for s in SPECIALIST_SPECS}


class SpecialistAgent(BaseAgent):
    """Unified BaseAgent implementation backing any specialist via the shared InferencePipeline."""

    def __init__(self, spec: SpecialistSpec, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.spec = spec
        self.agent_id = spec.id

    def run(self, query: str, *, context: AgentContext | None = None) -> AgentResult:
        ctx = context or AgentContext(max_turns=4)
        requested_tools = [
            t for t in (ctx.tools or list(self.spec.allowed_tools)) if t in self.spec.allowed_tools
        ]
        override_model = str(ctx.metadata.get("model") or "").strip() or None
        merged_extra = (
            f"Role: {self.spec.role}\n"
            f"Instructions: {self.spec.instructions}\n"
            f"Permitted tools: {', '.join(requested_tools) or 'none'}"
        )

        # Single fast direct generation when no tool loop is needed
        if not requested_tools or self.tool_executor is None or ctx.max_turns <= 1:
            messages = self._build_messages(
                query,
                context=ctx,
                extra_system=merged_extra,
                images=list(ctx.metadata.get("images") or []),
            )
            res = self.pipeline.generate(
                messages,
                model=override_model,
                agent=self.agent_id,
                task_type=self.spec.task_route,
                temperature=ctx.temperature,
                max_tokens=ctx.max_tokens,
                model_override=bool(override_model),
                **({"reasoning_effort": self.spec.reasoning_effort} if self.spec.reasoning_effort else {}),
            )
            return AgentResult(
                content=str(res.get("content") or ""),
                turns=1,
                metadata={
                    "agent_id": self.agent_id,
                    "model": res.get("model"),
                    "provider": res.get("provider"),
                    "engine": res.get("engine"),
                    "fallback_used": bool(res.get("fallback_used", False)),
                    "cache_hit": bool(res.get("cache_hit", False)),
                    "telemetry": res.get("telemetry"),
                },
            )

        res = self._run_tool_loop(
            query,
            context=ctx,
            tool_names=requested_tools,
            extra_system=merged_extra,
            force_final_synthesis=True,
        )
        res.metadata["agent_id"] = self.agent_id
        return res


def register_specialist_agents() -> None:
    """Register factories for all 29 specialist agents inside `AgentRegistry`."""
    for spec in SPECIALIST_SPECS:
        # Preserve specialized DeepResearchAgent implementation while backing all 29 specs cleanly
        if spec.id == "deep_research" and AgentRegistry.contains("deep_research"):
            continue

        def _make_cls(s: SpecialistSpec) -> type[BaseAgent]:
            return type(
                f"Specialist_{s.id}",
                (SpecialistAgent,),
                {
                    "agent_id": s.id,
                    "__init__": lambda self, _spec=s, **kw: SpecialistAgent.__init__(self, _spec, **kw),
                },
            )

        AgentRegistry.register_value(spec.id, _make_cls(spec))


class SpecialistCoordinator:
    """Manages runtime stats, per-agent model overrides, cached project analysis, and collaboration."""

    def __init__(
        self,
        *,
        config: Any,
        pipeline: Any,
        connectivity: Any = None,
        agent_factory: Any = None,
        project_cache: Any = None,
        bus: EventBus | None = None,
    ) -> None:
        self._config = config
        self._pipeline = pipeline
        self._connectivity = connectivity
        self._agent_factory = agent_factory
        self._intel_cache = project_cache
        self._bus = bus
        self._lock = threading.RLock()
        self._status: dict[str, dict[str, Any]] = {}
        self._runs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._project_cache: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def _effective_assignment(self, spec: SpecialistSpec) -> tuple[str, str, list[str], bool]:
        intel = self._config.intelligence
        override = str(intel.per_agent_models.get(spec.id) or "").strip()
        if override:
            if "/" in override:
                try:
                    prov = resolve_cloud_provider(override)[0]
                except Exception:  # noqa: BLE001
                    prov = "ollama"
            else:
                prov = "ollama"
            return prov, override, list(spec.fallback_models), True
        route_model = str(intel.task_routes.get(spec.task_route) or spec.preferred_model).strip()
        prov = resolve_cloud_provider(route_model)[0] if "/" in route_model else "ollama"
        fallbacks = list(intel.route_fallbacks.get(spec.task_route) or spec.fallback_models)
        return prov, route_model, fallbacks, False

    def list_specialists(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with self._lock:
            for spec in SPECIALIST_SPECS:
                prov, mod, fallbacks, overridden = self._effective_assignment(spec)
                st = self._status.get(spec.id, {})
                out.append(
                    {
                        "id": spec.id,
                        "name": spec.name,
                        "category": spec.category,
                        "description": spec.description,
                        "role": spec.role,
                        "instructions": spec.instructions,
                        "preferred_provider": prov,
                        "preferred_model": mod,
                        "default_provider": spec.preferred_provider,
                        "default_model": spec.preferred_model,
                        "fallback_models": fallbacks,
                        "task_route": spec.task_route,
                        "is_overridden": overridden,
                        "allowed_tools": list(spec.allowed_tools),
                        "permissions": dict(spec.permissions),
                        "input_schema": dict(spec.input_schema),
                        "output_schema": dict(spec.output_schema),
                        "reasoning_effort": spec.reasoning_effort,
                        "error_handling": spec.error_handling,
                        "execution_status": st.get("execution_status", "idle"),
                        "task_history": list(st.get("task_history", []))[-20:],
                        "last_error": st.get("last_error", ""),
                    }
                )
        return out

    def get_specialist(self, agent_id: str) -> dict[str, Any] | None:
        return next((s for s in self.list_specialists() if s["id"] == agent_id), None)

    def update_assignment(
        self,
        agent_id: str,
        *,
        model: str | None = None,
        provider: str | None = None,
        fallback_models: list[str] | None = None,
    ) -> dict[str, Any]:
        if agent_id not in SPECIALISTS_BY_ID:
            raise KeyError(f"Unknown specialist '{agent_id}'.")
        spec = SPECIALISTS_BY_ID[agent_id]
        chosen_model = (model or "").strip()
        if (
            chosen_model
            and "/" not in chosen_model
            and provider
            and provider.lower() in {"google", "openai", "anthropic"}
        ):
            chosen_model = f"{provider.lower()}/{chosen_model}"

        if self._connectivity is not None:
            self._connectivity.update_routing(per_agent_models={agent_id: chosen_model})
        elif chosen_model:
            self._config.intelligence.per_agent_models[agent_id] = chosen_model
        else:
            self._config.intelligence.per_agent_models.pop(agent_id, None)

        if fallback_models is not None and self._connectivity is not None:
            clean_fb = [m.strip() for m in fallback_models if m.strip()]
            if clean_fb:
                self._connectivity.update_routing(route_fallbacks={spec.task_route: clean_fb})
        return self.get_specialist(agent_id) or {}

    def _record_agent_run(
        self,
        agent_id: str,
        *,
        status: str,
        goal: str,
        model_used: str = "",
        provider_used: str = "",
        duration_ms: float = 0.0,
        error: str = "",
    ) -> None:
        with self._lock:
            st = self._status.setdefault(
                agent_id, {"execution_status": "idle", "task_history": [], "last_error": ""}
            )
            st["execution_status"] = status
            st["last_error"] = error
            st["task_history"].append(
                {
                    "goal": goal[:120],
                    "status": status,
                    "model_used": model_used,
                    "provider_used": provider_used,
                    "duration_ms": round(duration_ms, 1),
                    "error": error[:200],
                    "timestamp": _utc_now(),
                }
            )
            if len(st["task_history"]) > 50:
                st["task_history"] = st["task_history"][-50:]

    def select_collaboration_workflow(self, goal: str, *, workflow: str = "auto") -> list[dict[str, Any]]:
        """Choose minimal needed workflow stages: single call for simple prompts, multi-agent when needed."""
        low = goal.lower()
        ctx = analyze_query_complexity(goal)
        wf = workflow.strip().lower()

        if wf == "project_analysis" or (
            wf == "auto"
            and any(k in low for k in ("analyze my", "architecture", "project", "codebase", "explain its"))
            and ctx.complexity_tier != "simple"
        ):
            return [
                {
                    "stage": 1,
                    "agents": ["task_planner"],
                    "parallel": False,
                    "role": "Plan repository analysis",
                },
                {
                    "stage": 2,
                    "agents": ["coding", "architecture"],
                    "parallel": True,
                    "role": "Analyze code & component relationships",
                },
                {
                    "stage": 3,
                    "agents": ["documentation"],
                    "parallel": False,
                    "role": "Synthesize clear technical explanation",
                },
                {
                    "stage": 4,
                    "agents": ["quality_verifier"],
                    "parallel": False,
                    "role": "Verify claims & structure",
                },
                {
                    "stage": 5,
                    "agents": ["main_assistant"],
                    "parallel": False,
                    "role": "Deliver cohesive final response",
                },
            ]

        if wf == "research_report" or (
            wf == "auto"
            and any(k in low for k in ("research", "detailed report", "report", "literature"))
            and ctx.complexity_tier != "simple"
        ):
            return [
                {
                    "stage": 1,
                    "agents": ["research", "document_research"],
                    "parallel": True,
                    "role": "Collect sources & examine documents",
                },
                {
                    "stage": 2,
                    "agents": ["fact_verifier"],
                    "parallel": False,
                    "role": "Verify important claims",
                },
                {
                    "stage": 3,
                    "agents": ["report_writer"],
                    "parallel": False,
                    "role": "Draft structured report",
                },
                {
                    "stage": 4,
                    "agents": ["quality_verifier"],
                    "parallel": False,
                    "role": "Audit final deliverable",
                },
            ]

        if wf == "security_audit" or (wf == "auto" and ctx.query_class == "security_research"):
            return [
                {
                    "stage": 1,
                    "agents": ["task_planner"],
                    "parallel": False,
                    "role": "Scope verification & planning",
                },
                {
                    "stage": 2,
                    "agents": ["security_analysis"],
                    "parallel": False,
                    "role": "Analyze authorized target",
                },
                {
                    "stage": 3,
                    "agents": ["security_validation"],
                    "parallel": False,
                    "role": "Validate findings rigorously",
                },
                {
                    "stage": 4,
                    "agents": ["security_reporting"],
                    "parallel": False,
                    "role": "Draft confidential remediation report",
                },
            ]

        # Simple routine tasks stay single-agent with zero unnecessary multi-agent overhead
        if ctx.complexity_tier == "simple" and wf == "auto":
            return [
                {"stage": 1, "agents": ["main_assistant"], "parallel": False, "role": "Direct fast answer"}
            ]

        # Moderate / general multi-step task
        return [
            {"stage": 1, "agents": ["task_planner"], "parallel": False, "role": "Plan steps"},
            {"stage": 2, "agents": ["task_executor"], "parallel": False, "role": "Execute task"},
            {"stage": 3, "agents": ["quality_verifier"], "parallel": False, "role": "Verify quality"},
        ]

    def run_collaboration(
        self,
        goal: str,
        *,
        workflow: str = "auto",
        agent_ids: list[str] | None = None,
        max_parallel: int = 2,
        use_cache: bool = True,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        clean_goal = goal.strip()
        if not clean_goal:
            raise ValueError("Collaboration goal cannot be empty.")

        rid = run_id or f"collab_{uuid.uuid4().hex[:10]}"
        cancel_ev = threading.Event()
        with self._lock:
            self._cancel_flags[rid] = cancel_ev

        t_start = time.perf_counter()
        project_intel_summary = ""
        project_digest = ""
        project_cache_hit = False
        wf_clean = workflow.strip().lower()
        if (
            self._intel_cache is not None
            and wf_clean in {"project_analysis", "auto"}
            and any(k in clean_goal.lower() for k in ("project", "codebase", "architecture", "repo"))
        ):
            try:
                allowed = list(getattr(self._config.tools, "allowed_dirs", []) or [])
                target_dir = allowed[0] if allowed else str(Path.cwd())
                if Path(target_dir).is_dir():
                    idx_res = self._intel_cache.index_project(target_dir)
                    project_intel_summary = str(idx_res.get("summary") or "")
                    project_digest = str(idx_res.get("digest") or "")
                    project_cache_hit = bool(idx_res.get("cache_hit", False))
            except Exception:  # noqa: BLE001
                project_intel_summary = ""

        cache_key = hashlib.sha256(f"{workflow}:{clean_goal}:{project_digest}".encode()).hexdigest()
        if use_cache and workflow in {"project_analysis", "auto"}:
            with self._lock:
                hit = self._project_cache.get(cache_key)
                if hit and (time.monotonic() - hit[0]) < 300.0:
                    return {
                        "run_id": rid,
                        "status": "completed",
                        "goal": clean_goal,
                        "workflow": workflow,
                        "cache_hit": True,
                        "project_cache_hit": True,
                        "final_output": hit[1],
                        "handoffs": [],
                        "metrics": {
                            "duration_ms": round((time.perf_counter() - t_start) * 1000, 1),
                            "ttft_ms": 0.0,
                            "model_calls": 0,
                            "agent_calls": 0,
                            "tokens_consumed": 0,
                            "cache_hits": 1,
                        },
                    }

        if agent_ids:
            valid_ids = [aid for aid in agent_ids if aid in SPECIALISTS_BY_ID]
            if not valid_ids:
                raise ValueError("No valid specialist IDs supplied.")
            stages = [
                {"stage": idx + 1, "agents": [aid], "parallel": False, "role": SPECIALISTS_BY_ID[aid].role}
                for idx, aid in enumerate(valid_ids)
            ]
        else:
            stages = self.select_collaboration_workflow(clean_goal, workflow=workflow)

        # Protect local RAM/VRAM & API quotas by keeping concurrency tightly bounded (max 2, 1 when tight)
        offline_only = bool(getattr(self._config.intelligence, "offline_only", False))
        avail_ram = detect_live_resources(include_gpu=False).get("ram_available_gb")
        ram_tight = isinstance(avail_ram, (int, float)) and float(avail_ram) < 1.5
        eff_parallel = 1 if (offline_only or ram_tight) else max(1, min(2, int(max_parallel)))

        shared_context: dict[str, Any] = {
            "goal": clean_goal,
            "outputs": [],
            "providers_used": [],
            "models_used": [],
        }
        handoffs: list[dict[str, Any]] = []
        total_tokens = 0
        model_calls = 0
        agent_calls = 0
        first_ttft_ms: float | None = None

        def _exec_one(aid: str, stage_role: str) -> dict[str, Any]:
            spec = SPECIALISTS_BY_ID[aid]
            prior_text = "\n\n".join(
                f"[{item['agent_id']}]: {item['content'][:600]}" for item in shared_context["outputs"][-4:]
            )
            intel_block = (
                f"\n\nCached Project Index:\n{project_intel_summary}" if project_intel_summary else ""
            )
            sub_prompt = (
                f"Objective: {clean_goal}\nStage focus: {stage_role}"
                + intel_block
                + (f"\n\nPrior agent handoffs:\n{prior_text}" if prior_text else "")
            )
            t0 = time.perf_counter()
            self._record_agent_run(aid, status="running", goal=clean_goal)
            if self._bus:
                self._bus.publish(
                    EventType.AGENT_STATUS, {"run_id": rid, "agent_id": aid, "status": "running"}
                )
            try:
                if self._agent_factory is not None:
                    ag = self._agent_factory(aid)
                    ctx = AgentContext(session_id=rid, max_turns=1, metadata={"task_route": spec.task_route})
                    res = ag.run(sub_prompt, context=ctx)
                    content = res.content
                    meta = res.metadata or {}
                else:
                    gen = self._pipeline.generate(
                        [],
                        agent=aid,
                        task_type=spec.task_route,
                    )
                    content = str(gen.get("content") or "")
                    meta = gen
                tel = meta.get("telemetry") or {}
                dur_ms = round((time.perf_counter() - t0) * 1000, 1)
                m_used = str(meta.get("model") or tel.get("model") or "")
                p_used = str(meta.get("provider") or tel.get("provider") or "")
                toks = int(tel.get("total_tokens") or 0)
                ttft = float(tel.get("ttft") or 0.0) * 1000.0
                self._record_agent_run(
                    aid,
                    status="idle",
                    goal=clean_goal,
                    model_used=m_used,
                    provider_used=p_used,
                    duration_ms=dur_ms,
                )
                return {
                    "agent_id": aid,
                    "agent_name": spec.name,
                    "stage_role": stage_role,
                    "content": content,
                    "model_used": m_used,
                    "provider_used": p_used,
                    "tokens": toks,
                    "duration_ms": dur_ms,
                    "ttft_ms": round(ttft, 1),
                    "fallback_used": bool(meta.get("fallback_used", False)),
                    "status": "completed",
                }
            except Exception as exc:  # noqa: BLE001
                dur_ms = round((time.perf_counter() - t0) * 1000, 1)
                self._record_agent_run(
                    aid, status="error", goal=clean_goal, duration_ms=dur_ms, error=str(exc)
                )
                raise

        try:
            for st in stages:
                if cancel_ev.is_set():
                    out = {
                        "run_id": rid,
                        "status": "cancelled",
                        "goal": clean_goal,
                        "workflow": workflow,
                        "handoffs": handoffs,
                        "final_output": "",
                    }
                    self._store_run(rid, out)
                    return out

                stage_agents = list(st["agents"])
                stage_results: list[dict[str, Any]] = []
                if st.get("parallel") and eff_parallel > 1 and len(stage_agents) > 1:
                    with ThreadPoolExecutor(max_workers=min(eff_parallel, len(stage_agents))) as pool:
                        futs = {pool.submit(_exec_one, aid, st["role"]): aid for aid in stage_agents}
                        for fut in as_completed(futs):
                            stage_results.append(fut.result())
                else:
                    for aid in stage_agents:
                        if cancel_ev.is_set():
                            break
                        stage_results.append(_exec_one(aid, st["role"]))

                for item in stage_results:
                    handoffs.append(item)
                    shared_context["outputs"].append(item)
                    agent_calls += 1
                    model_calls += 1
                    total_tokens += int(item.get("tokens") or 0)
                    if item.get("model_used"):
                        shared_context["models_used"].append(item["model_used"])
                    if item.get("provider_used"):
                        shared_context["providers_used"].append(item["provider_used"])
                    if first_ttft_ms is None:
                        first_ttft_ms = float(item.get("ttft_ms") or item.get("duration_ms") or 0.0)

            final_output = handoffs[-1]["content"] if handoffs else ""
            if final_output and use_cache:
                with self._lock:
                    self._project_cache[cache_key] = (time.monotonic(), final_output)
                    while len(self._project_cache) > 24:
                        self._project_cache.popitem(last=False)

            perf = (
                self._pipeline.performance_snapshot()
                if hasattr(self._pipeline, "performance_snapshot")
                else {}
            )
            result = {
                "run_id": rid,
                "status": "completed",
                "goal": clean_goal,
                "workflow": workflow,
                "cache_hit": False,
                "project_cache_hit": project_cache_hit,
                "stages_executed": len(stages),
                "handoffs": handoffs,
                "final_output": final_output,
                "metrics": {
                    "duration_ms": round((time.perf_counter() - t_start) * 1000, 1),
                    "ttft_ms": round(first_ttft_ms or 0.0, 1),
                    "model_calls": model_calls,
                    "agent_calls": agent_calls,
                    "tokens_consumed": total_tokens,
                    "cache_hits": perf.get("cache_hits", 0),
                    "api_failures": perf.get("api_failures", 0),
                    "providers_used": list(dict.fromkeys(shared_context["providers_used"])),
                    "models_used": list(dict.fromkeys(shared_context["models_used"])),
                },
            }
            self._store_run(rid, result)
            return result
        finally:
            with self._lock:
                self._cancel_flags.pop(rid, None)

    def cancel_run(self, run_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(run_id)
            if ev is not None:
                ev.set()
                return True
            return False

    def _store_run(self, run_id: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._runs[run_id] = payload
            while len(self._runs) > 50:
                self._runs.popitem(last=False)

    def list_runs(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(list(self._runs.values())))
