"""Hierarchical TOML + environment configuration management for Jarvis (F001, F043)."""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from jarvis.core.hardware import detect_hardware, recommend_engine, recommend_model
from jarvis.core.paths import get_components_dir, get_config_path, get_jarvis_home
from jarvis.core.types import HardwareInfo

SUPPORTED_PROVIDERS: tuple[str, ...] = ("google", "openai", "anthropic", "ollama")
DEFAULT_PROVIDER_PRIORITY: tuple[str, ...] = ("google", "openai", "anthropic", "ollama")

DEFAULT_TASK_ROUTES: dict[str, str] = {
    "general": "google/gemini-4-hydrogen",
    "coding": "qwen2.5-coder:3b",
    "complex": "google/gemini-4-neon",
    "classification": "google/gemini-4-hydrogen",
    "voice": "qwen3.5:2b",
    "research": "google/gemini-4-neon",
    "deep_research": "google/gemini-4-neon",
    "document_analysis": "google/gemini-4-neon",
    "pdf_analysis": "google/gemini-4-hydrogen",
    "planning": "google/gemini-4-neon",
    "agent_workers": "google/gemini-4-hydrogen",
    "code_review": "google/gemini-4-neon",
    "debugging": "google/gemini-4-neon",
    "vision": "openai/gpt-6.1-terra",
    "security_research": "google/gemini-4-neon",
    "knowledge_retrieval": "qwen3.5:2b",
}

DEFAULT_ROUTE_FALLBACKS: dict[str, list[str]] = {
    "general": [
        "google/gemini-4-hydrogen",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5-5",
        "qwen3.5:2b",
    ],
    "coding": [
        "qwen2.5-coder:3b",
        "google/gemini-4-hydrogen",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5-5",
        "qwen3.5:2b",
    ],
    "complex": ["google/gemini-4-neon", "openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"],
    "classification": [
        "google/gemini-4-hydrogen",
        "openai/gpt-6-luna",
        "anthropic/claude-haiku-5-5",
        "qwen3.5:2b",
    ],
    "voice": ["qwen3.5:2b", "google/gemini-4-hydrogen", "openai/gpt-6-luna"],
    "research": ["google/gemini-4-neon", "openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5", "qwen3.5:2b"],
    "deep_research": [
        "google/gemini-4-neon",
        "openai/gpt-6.3-astra",
        "anthropic/claude-opus-5-5",
        "qwen3.5:2b",
    ],
    "document_analysis": [
        "google/gemini-4-neon",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5-5",
        "qwen3.5:2b",
    ],
    "pdf_analysis": [
        "google/gemini-4-hydrogen",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5-5",
        "qwen3.5:2b",
    ],
    "planning": ["google/gemini-4-neon", "openai/gpt-6.3-astra", "anthropic/claude-opus-5-5", "qwen3.5:2b"],
    "agent_workers": [
        "google/gemini-4-hydrogen",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-5-5",
        "qwen3.5:2b",
    ],
    "code_review": [
        "google/gemini-4-neon",
        "openai/gpt-6.3-astra",
        "anthropic/claude-sonnet-5-5",
        "qwen2.5-coder:3b",
    ],
    "debugging": [
        "google/gemini-4-neon",
        "openai/gpt-6.2-sol",
        "anthropic/claude-sonnet-4-6",
        "qwen2.5-coder:3b",
    ],
    "vision": [
        "openai/gpt-6.1-terra",
        "google/gemini-4-hydrogen",
        "anthropic/claude-sonnet-5-5",
        "gemma3:4b",
    ],
    "security_research": [
        "google/gemini-4-neon",
        "openai/gpt-6.3-astra",
        "anthropic/claude-opus-5-5",
        "qwen3.5:2b",
    ],
    "knowledge_retrieval": ["qwen3.5:2b", "google/gemini-4-hydrogen", "openai/gpt-6-luna"],
}


class IntelligenceConfig(BaseModel):
    default_model: str = "qwen2.5:3b"
    preferred_engine: str = "ollama"
    provider: str = "ollama"
    offline_only: bool = False
    auto_fallback_local: bool = True
    fallback_model: str = "qwen2.5:3b"
    routing_mode: Literal["auto", "manual"] = "auto"
    short_response_mode: bool = False
    response_style: Literal["brief", "normal", "detailed"] = "normal"
    fast_response_mode: bool = True
    context_max_tokens: int = 6000
    reasoning_effort: str = ""
    provider_priority: list[str] = Field(default_factory=lambda: list(DEFAULT_PROVIDER_PRIORITY))
    cloud_consent_history: bool = False
    cloud_consent_documents: bool = False
    cloud_consent_source_code: bool = False
    enabled_providers: dict[str, bool] = Field(
        default_factory=lambda: {
            "google": True,
            "openai": True,
            "anthropic": False,
            "ollama": True,
        }
    )
    per_agent_models: dict[str, str] = Field(default_factory=dict)
    task_routes: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_TASK_ROUTES))
    route_fallbacks: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_ROUTE_FALLBACKS.items()}
    )
    route_reasoning: dict[str, str] = Field(default_factory=dict)


class EngineConfig(BaseModel):
    default: str = "ollama"
    host: str = "http://127.0.0.1:11434"
    timeout_seconds: float = 120.0
    num_ctx: int = 4096
    keep_alive: str = "120s"
    idle_unload_seconds: float = 120.0
    low_ram_threshold_gb: float = 1.1
    max_concurrent_local: int = 1
    single_large_model_guard: bool = True
    allow_cpu_fallback: bool = True


class AgentConfig(BaseModel):
    default: str = "native_react"
    max_turns: int = 12
    temperature: float = 0.7
    max_tokens: int = 2048
    context_from_memory: bool = True


class ToolsConfig(BaseModel):
    enabled: bool = True
    sandbox_mode: Literal["none", "subprocess", "docker"] = "none"
    allowed_dirs: list[str] = Field(default_factory=list)
    timeout_seconds: float = 30.0
    disabled_tools: list[str] = Field(default_factory=list)


class SecurityConfig(BaseModel):
    profile: Literal["personal", "shared", "server"] = "personal"
    guardrail_mode: Literal["warn", "redact", "block"] = "redact"
    scan_input: bool = True
    scan_output: bool = True
    enable_ssrf_guard: bool = True
    audit_enabled: bool = True
    rate_limit_per_minute: int = 120
    allow_shell_exec: bool = True


SECURITY_PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "personal": {
        "guardrail_mode": "redact",
        "allow_shell_exec": True,
        "rate_limit_per_minute": 120,
    },
    "shared": {
        "guardrail_mode": "redact",
        "allow_shell_exec": False,
        "rate_limit_per_minute": 60,
    },
    "server": {
        "guardrail_mode": "block",
        "allow_shell_exec": False,
        "rate_limit_per_minute": 30,
    },
}


class MemoryConfig(BaseModel):
    backend: Literal["sqlite", "bm25", "dense", "hybrid", "knowledge_graph"] = "hybrid"
    context_top_k: int = 5
    context_min_score: float = 0.05
    context_max_tokens: int = 1500
    chunk_max_tokens: int = 512


class MemoryFilesConfig(BaseModel):
    persona_name: str = ""
    soul_path: str = ""
    memory_path: str = ""
    user_path: str = ""
    nudge_interval: int = 10


class SystemPromptConfig(BaseModel):
    include_current_time: bool = True
    timezone: str = "UTC"
    truncation_strategy: Literal["head", "head_tail"] = "head_tail"
    soul_max_chars: int = 4000
    memory_max_chars: int = 4000
    user_max_chars: int = 2000
    skill_desc_max_chars: int = 240


class ServerAuthConfig(BaseModel):
    api_key: str = ""


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ]
    )
    auth: ServerAuthConfig = Field(default_factory=ServerAuthConfig)


class DeepResearchConfig(BaseModel):
    model: str = "qwen3.5:4b"
    max_iterations: int = 8
    embed_model: str = "nomic-embed-text"


class DigestConfig(BaseModel):
    enabled: bool = False
    schedule: str = "0 7 * * *"
    timezone: str = "UTC"
    persona: str = "jarvis"
    honorific: str = "there"
    tts_backend: str = "local"
    voice_id: str = "default"
    voice_speed: float = 1.0
    sections: list[str] = Field(default_factory=lambda: ["messages", "calendar", "health", "world"])


class LearningConfig(BaseModel):
    routing_policy: Literal["heuristic", "bandit", "trace_driven", "sft", "task"] = "heuristic"
    agent_policy: str = "trace_driven"
    auto_optimize_skills: bool = False
    min_traces_per_skill: int = 20
    min_sft_pairs: int = 10
    min_quality: float = 0.7
    min_improvement: float = 0.02


class AnalyticsConfig(BaseModel):
    enabled: bool = False
    host: str = ""
    key: str = ""
    leaderboard_enabled: bool = False


class A2AConfig(BaseModel):
    enabled: bool = False
    agent_name: str = "Jarvis Local Assistant"
    agent_url: str = "http://127.0.0.1:8010"


class MCPServerSpec(BaseModel):
    command: str = ""
    args: list[str] = Field(default_factory=list)
    url: str = ""
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class MCPConfig(BaseModel):
    servers: dict[str, MCPServerSpec] = Field(default_factory=dict)


class TelemetryConfig(BaseModel):
    enabled: bool = True
    allow_energy_estimates: bool = False
    monthly_budget_usd: float = 0.0


class JarvisConfig(BaseModel):
    intelligence: IntelligenceConfig = Field(default_factory=IntelligenceConfig)
    engine: EngineConfig = Field(default_factory=EngineConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    memory_files: MemoryFilesConfig = Field(default_factory=MemoryFilesConfig)
    system_prompt: SystemPromptConfig = Field(default_factory=SystemPromptConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    deep_research: DeepResearchConfig = Field(default_factory=DeepResearchConfig)
    digest: DigestConfig = Field(default_factory=DigestConfig)
    learning: LearningConfig = Field(default_factory=LearningConfig)
    analytics: AnalyticsConfig = Field(default_factory=AnalyticsConfig)
    a2a: A2AConfig = Field(default_factory=A2AConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)
    channels: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        home = get_jarvis_home(create=False)
        if not self.memory_files.soul_path:
            self.memory_files.soul_path = str(home / "SOUL.md")
        if not self.memory_files.memory_path:
            self.memory_files.memory_path = str(home / "MEMORY.md")
        if not self.memory_files.user_path:
            self.memory_files.user_path = str(home / "USER.md")


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    if val := os.environ.get("OLLAMA_HOST", "").strip():
        data.setdefault("engine", {})["host"] = val
    if val := os.environ.get("JARVIS_DEFAULT_ENGINE", "").strip():
        data.setdefault("engine", {})["default"] = val
        data.setdefault("intelligence", {})["preferred_engine"] = val
    if val := os.environ.get("JARVIS_DEFAULT_MODEL", "").strip():
        data.setdefault("intelligence", {})["default_model"] = val
    if val := os.environ.get("JARVIS_OFFLINE_ONLY", "").strip().lower():
        if val in {"1", "true", "yes", "on"}:
            data.setdefault("intelligence", {})["offline_only"] = True
        elif val in {"0", "false", "no", "off"}:
            data.setdefault("intelligence", {})["offline_only"] = False
    if val := os.environ.get("JARVIS_NUM_CTX", "").strip():
        if val.isdigit():
            data.setdefault("engine", {})["num_ctx"] = int(val)
    if val := os.environ.get("JARVIS_OLLAMA_KEEP_ALIVE", "").strip():
        data.setdefault("engine", {})["keep_alive"] = val
    if val := os.environ.get("JARVIS_LOW_RAM_THRESHOLD_GB", "").strip():
        try:
            data.setdefault("engine", {})["low_ram_threshold_gb"] = float(val)
        except ValueError:
            pass
    if val := os.environ.get("JARVIS_HOST", "").strip():
        data.setdefault("server", {})["host"] = val
    if val := os.environ.get("JARVIS_PORT", "").strip():
        if val.isdigit():
            data.setdefault("server", {})["port"] = int(val)
    if val := os.environ.get("JARVIS_API_KEY", "").strip():
        data.setdefault("server", {}).setdefault("auth", {})["api_key"] = val
    if val := os.environ.get("JARVIS_CORS_ORIGINS", "").strip():
        origins = [o.strip() for o in val.split(",") if o.strip() and o.strip() != "*"]
        if origins:
            data.setdefault("server", {})["cors_origins"] = origins
    return data


def _apply_security_profile_defaults(data: dict[str, Any]) -> dict[str, Any]:
    sec = data.get("security")
    if isinstance(sec, dict) and sec.get("profile") in SECURITY_PROFILE_DEFAULTS:
        profile_vals = SECURITY_PROFILE_DEFAULTS[sec["profile"]]
        for key, value in profile_vals.items():
            sec.setdefault(key, value)
    return data


def _cascade_default_model_routes(data: dict[str, Any]) -> dict[str, Any]:
    """Cascade explicit local default_model into fallback/general routes when unset."""
    intel = data.get("intelligence")
    if not isinstance(intel, dict):
        return data
    default_model = str(intel.get("default_model") or "").strip()
    if not default_model or "/" in default_model:
        return data
    if not str(intel.get("fallback_model") or "").strip():
        intel["fallback_model"] = default_model

    base_routes = dict(IntelligenceConfig().task_routes)
    user_routes = intel.get("task_routes") if isinstance(intel.get("task_routes"), dict) else {}
    for key in ("general", "classification", "voice"):
        if key not in user_routes:
            base_routes[key] = default_model
    base_routes.update({str(k): str(v) for k, v in user_routes.items()})
    intel["task_routes"] = base_routes
    return data


@lru_cache(maxsize=1)
def load_config(config_path: str | Path | None = None) -> JarvisConfig:
    """Load, migrate, and cache JarvisConfig from TOML + environment overrides."""
    path = Path(config_path).expanduser() if config_path else get_config_path()
    raw: dict[str, Any] = {}
    if path.is_file():
        with open(path, "rb") as fh:
            loaded = tomllib.load(fh)
            if isinstance(loaded, dict):
                raw = loaded
    raw = _apply_security_profile_defaults(raw)
    raw = _apply_env_overrides(raw)
    raw = _cascade_default_model_routes(raw)
    return JarvisConfig.model_validate(raw)


def clear_config_cache() -> None:
    """Invalidate the cached configuration instance."""
    load_config.cache_clear()


def available_presets() -> dict[str, Path]:
    """Return mapping of bundled preset name -> TOML path."""
    presets_dir = get_components_dir() / "presets"
    if not presets_dir.is_dir():
        return {}
    return {p.stem: p for p in sorted(presets_dir.glob("*.toml"))}


def generate_minimal_toml(
    hw: HardwareInfo | None = None,
    *,
    engine: str | None = None,
    host: str | None = None,
) -> str:
    """Generate a concise hardware-tailored jarvis.toml file."""
    info = hw if hw is not None else detect_hardware()
    chosen_engine = engine or recommend_engine(info)
    chosen_model = recommend_model(info, chosen_engine) or "qwen2.5:3b"
    chosen_host = host or "http://127.0.0.1:11434"
    rec_ctx = 2048 if info.ram_gb <= 8.5 else 4096
    return (
        f"[intelligence]\n"
        f'default_model = "{chosen_model}"\n'
        f'preferred_engine = "{chosen_engine}"\n'
        f'provider = "{chosen_engine}"\n\n'
        f"[engine]\n"
        f'default = "{chosen_engine}"\n'
        f'host = "{chosen_host}"\n'
        f"num_ctx = {rec_ctx}\n"
        f'keep_alive = "120s"\n\n'
        f"[security]\n"
        f'profile = "personal"\n'
        f'guardrail_mode = "redact"\n'
    )


def generate_default_toml(
    hw: HardwareInfo | None = None,
    *,
    engine: str | None = None,
    host: str | None = None,
) -> str:
    """Generate a full jarvis.toml with hardware-recommended defaults."""
    info = hw if hw is not None else detect_hardware()
    chosen_engine = engine or recommend_engine(info)
    chosen_model = recommend_model(info, chosen_engine) or "qwen2.5:3b"
    chosen_host = host or "http://127.0.0.1:11434"
    minimal = generate_minimal_toml(info, engine=chosen_engine, host=chosen_host)
    return (
        minimal
        + "\n[agent]\n"
        + 'default = "native_react"\n'
        + "max_turns = 12\n"
        + "context_from_memory = true\n\n"
        + "[memory]\n"
        + 'backend = "hybrid"\n'
        + "context_top_k = 5\n\n"
        + "[deep_research]\n"
        + f'model = "{chosen_model}"\n'
        + "max_iterations = 8\n\n"
        + "[server]\n"
        + 'host = "127.0.0.1"\n'
        + "port = 8000\n"
    )
