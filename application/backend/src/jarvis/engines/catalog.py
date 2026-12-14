"""Model catalog, local port discovery, and Hugging Face metadata lookup (F007)."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import httpx

from jarvis.core.registry import EngineRegistry, ModelRegistry
from jarvis.core.types import ModelSpec

SUPPORTED_PROVIDERS: tuple[str, ...] = ("google", "openai", "anthropic", "ollama")
SUPPORTED_CLOUD_PROVIDERS: tuple[str, ...] = ("google", "openai", "anthropic")

BUILTIN_MODELS: tuple[ModelSpec, ...] = (
    # --- Ollama Local Models (Retain existing & never auto-delete) ---
    ModelSpec(
        "qwen3.5:2b",
        "ollama",
        "ollama",
        2.0,
        32768,
        True,
        False,
        2.2,
        display_name="Qwen 3.5 2B (Local)",
        tags=["local", "assistant", "voice", "classification", "offline"],
        recommended_roles=("general", "voice", "classification", "knowledge_retrieval", "summarization"),
    ),
    ModelSpec(
        "qwen2.5-coder:3b",
        "ollama",
        "ollama",
        3.0,
        32768,
        True,
        False,
        2.4,
        display_name="Qwen 2.5 Coder 3B (Local)",
        tags=["local", "coding", "offline"],
        recommended_roles=("coding", "debugging", "code_review"),
    ),
    ModelSpec(
        "qwen2.5:3b",
        "ollama",
        "ollama",
        3.0,
        32768,
        True,
        False,
        2.4,
        display_name="Qwen 2.5 3B (Local)",
        tags=["local", "assistant", "local-default", "offline"],
        recommended_roles=("general", "voice", "classification"),
    ),
    ModelSpec(
        "qwen3.5:4b", "ollama", "ollama", 4.0, 32768, True, False, 4.1, display_name="Qwen 3.5 4B (Local)"
    ),
    ModelSpec(
        "qwen3.5:9b", "ollama", "ollama", 9.0, 32768, True, False, 7.2, display_name="Qwen 3.5 9B (Local)"
    ),
    ModelSpec(
        "qwen3.5:27b", "ollama", "ollama", 27.0, 32768, True, False, 19.5, display_name="Qwen 3.5 27B (Local)"
    ),
    ModelSpec(
        "gemma3:4b",
        "ollama",
        "ollama",
        4.0,
        16384,
        True,
        True,
        4.3,
        display_name="Gemma 3 4B (Local Vision)",
        tags=["local", "vision", "offline"],
        recommended_roles=("vision",),
    ),
    ModelSpec(
        "gemma4:31b",
        "ollama",
        "ollama",
        31.0,
        32768,
        True,
        True,
        21.0,
        display_name="Gemma 4 31B (Local Research)",
        tags=["research"],
    ),
    ModelSpec(
        "nomic-embed-text",
        "ollama",
        "ollama",
        0.14,
        8192,
        False,
        False,
        0.5,
        display_name="Nomic Embed Text (Local Embeddings)",
        tags=["embed", "offline"],
        recommended_roles=("knowledge_retrieval",),
    ),
    # --- Google Gemini (Preferred Primary Provider) ---
    ModelSpec(
        "google/gemini-4-hydrogen",
        "google",
        "cloud",
        0.0,
        1048576,
        True,
        True,
        0.0,
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
        display_name="Gemini 4 Hydrogen",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high"),
        tags=["cloud", "gemini", "fast", "general", "voice", "coding"],
        recommended_roles=(
            "general",
            "coding",
            "voice",
            "classification",
            "agent_workers",
            "pdf_analysis",
            "summarization",
        ),
        status_note="Official GEMINI_API_KEY required; primary general & fast-agent Gemini model.",
    ),
    ModelSpec(
        "google/gemini-4-neon",
        "google",
        "cloud",
        0.0,
        1048576,
        True,
        True,
        0.0,
        input_cost_per_1m=1.25,
        output_cost_per_1m=10.00,
        display_name="Gemini 4 Neon",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high", "xhigh"),
        tags=["cloud", "gemini", "reasoning", "research", "planning"],
        recommended_roles=(
            "complex",
            "research",
            "deep_research",
            "planning",
            "document_analysis",
            "code_review",
            "debugging",
            "security_research",
        ),
        status_note=(
            "Official GEMINI_API_KEY required; primary complex reasoning & deep research Gemini model."
        ),
    ),
    ModelSpec(
        "google/gemini-3.1-pro-preview",
        "google",
        "cloud",
        0.0,
        1048576,
        True,
        True,
        0.0,
        input_cost_per_1m=1.25,
        output_cost_per_1m=10.00,
        display_name="Gemini 3.1 Pro (Legacy / Preview)",
        legacy=True,
        tags=["cloud", "gemini", "legacy", "compatibility"],
        recommended_roles=("complex", "document_analysis"),
        status_note="Optional legacy Gemini model; verify live availability against API quota.",
    ),
    # Legacy compat entries for prior tests/traces (marked legacy)
    ModelSpec(
        "google/gemini-2.5-flash",
        "google",
        "cloud",
        0.0,
        1000000,
        True,
        True,
        0.0,
        display_name="Gemini 2.5 Flash (Legacy Compat)",
        legacy=True,
        tags=["legacy", "gemini"],
    ),
    ModelSpec(
        "google/gemini-2.5-pro",
        "google",
        "cloud",
        0.0,
        1000000,
        True,
        True,
        0.0,
        input_cost_per_1m=1.25,
        output_cost_per_1m=10.00,
        display_name="Gemini 2.5 Pro (Legacy Compat)",
        legacy=True,
        tags=["legacy", "gemini"],
    ),
    # --- OpenAI Models ---
    ModelSpec(
        "openai/gpt-6.3-astra",
        "openai",
        "cloud",
        0.0,
        256000,
        True,
        True,
        0.0,
        input_cost_per_1m=5.00,
        output_cost_per_1m=15.00,
        display_name="GPT-6.3 Astra",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high"),
        max_tokens_param="max_completion_tokens",
        tags=["cloud", "openai", "reasoning", "research", "coding", "planning"],
        recommended_roles=(
            "complex",
            "research",
            "deep_research",
            "planning",
            "code_review",
            "security_research",
        ),
        status_note="Official OPENAI_API_KEY & funded billing credits required.",
    ),
    ModelSpec(
        "openai/gpt-6.2-sol",
        "openai",
        "cloud",
        0.0,
        256000,
        True,
        True,
        0.0,
        input_cost_per_1m=2.00,
        output_cost_per_1m=8.00,
        display_name="GPT-6.2 Sol",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high"),
        max_tokens_param="max_completion_tokens",
        tags=["cloud", "openai", "general", "coding", "agents"],
        recommended_roles=("general", "coding", "debugging", "agent_workers", "document_analysis"),
        status_note="Official OPENAI_API_KEY & funded billing credits required.",
    ),
    ModelSpec(
        "openai/gpt-6.1-terra",
        "openai",
        "cloud",
        0.0,
        256000,
        True,
        True,
        0.0,
        input_cost_per_1m=1.50,
        output_cost_per_1m=6.00,
        display_name="GPT-6.1 Terra",
        max_tokens_param="max_completion_tokens",
        tags=["cloud", "openai", "vision", "computer-use"],
        recommended_roles=("vision", "desktop_control"),
        status_note="Visual reasoning & interface understanding (Official OPENAI_API_KEY required).",
    ),
    ModelSpec(
        "openai/gpt-6-luna",
        "openai",
        "cloud",
        0.0,
        128000,
        True,
        False,
        0.0,
        input_cost_per_1m=0.30,
        output_cost_per_1m=1.20,
        display_name="GPT-6 Luna",
        max_tokens_param="max_completion_tokens",
        tags=["cloud", "openai", "classification", "fast"],
        recommended_roles=("classification", "knowledge_retrieval", "voice"),
        status_note="Fast classification, extraction & routine tasks (Official OPENAI_API_KEY required).",
    ),
    ModelSpec(
        "openai/gpt-4o",
        "openai",
        "cloud",
        0.0,
        128000,
        True,
        True,
        0.0,
        input_cost_per_1m=2.50,
        output_cost_per_1m=10.00,
        display_name="GPT-4o (Legacy Compat)",
        legacy=True,
        tags=["legacy", "openai"],
    ),
    # --- Anthropic Claude Models (Optional Future Provider) ---
    ModelSpec(
        "anthropic/claude-sonnet-5-5",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=3.00,
        output_cost_per_1m=15.00,
        display_name="Claude Sonnet 5.5",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high"),
        tags=["cloud", "anthropic", "claude", "coding", "agents"],
        recommended_roles=("general", "coding", "agent_workers", "research", "document_analysis"),
        status_note="Anthropic API credentials required (consumer subscription does not grant API access).",
    ),
    ModelSpec(
        "anthropic/claude-opus-5-5",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=15.00,
        output_cost_per_1m=75.00,
        display_name="Claude Opus 5.5",
        supports_reasoning_effort=True,
        reasoning_efforts=("low", "medium", "high"),
        tags=["cloud", "anthropic", "claude", "reasoning", "deep-analysis"],
        recommended_roles=("complex", "deep_research", "planning", "code_review", "security_research"),
        status_note="Anthropic API credentials required.",
    ),
    ModelSpec(
        "anthropic/claude-sonnet-5",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=3.00,
        output_cost_per_1m=15.00,
        display_name="Claude Sonnet 5",
        tags=["cloud", "anthropic", "claude"],
        recommended_roles=("coding", "agent_workers"),
        status_note="Anthropic API credentials required.",
    ),
    ModelSpec(
        "anthropic/claude-sonnet-4-6",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=3.00,
        output_cost_per_1m=15.00,
        display_name="Claude Sonnet 4.6",
        tags=["cloud", "anthropic", "claude", "compatibility"],
        recommended_roles=("coding", "debugging"),
        status_note="Compatibility and alternative coding model (API credentials required).",
    ),
    ModelSpec(
        "anthropic/claude-opus-5",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=15.00,
        output_cost_per_1m=75.00,
        display_name="Claude Opus 5",
        tags=["cloud", "anthropic", "claude", "compatibility"],
        recommended_roles=("complex",),
        status_note="Optional compatibility and comparison model.",
    ),
    ModelSpec(
        "anthropic/claude-opus-4-8",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=15.00,
        output_cost_per_1m=75.00,
        display_name="Claude Opus 4.8",
        tags=["cloud", "anthropic", "claude", "compatibility"],
        recommended_roles=("complex",),
        status_note="Optional compatibility and comparison model.",
    ),
    ModelSpec(
        "anthropic/claude-opus-4-7",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=15.00,
        output_cost_per_1m=75.00,
        display_name="Claude Opus 4.7",
        tags=["cloud", "anthropic", "claude", "compatibility"],
        recommended_roles=("complex",),
        status_note="Optional compatibility and comparison model.",
    ),
    ModelSpec(
        "anthropic/claude-opus-4-6",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        True,
        0.0,
        input_cost_per_1m=15.00,
        output_cost_per_1m=75.00,
        display_name="Claude Opus 4.6",
        tags=["cloud", "anthropic", "claude", "compatibility"],
        recommended_roles=("complex",),
        status_note="Optional compatibility and comparison model.",
    ),
    ModelSpec(
        "anthropic/claude-haiku-5-5",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        False,
        0.0,
        input_cost_per_1m=0.80,
        output_cost_per_1m=4.00,
        display_name="Claude Haiku 5.5",
        tags=["cloud", "anthropic", "claude", "fast", "classification"],
        recommended_roles=("classification", "knowledge_retrieval"),
        status_note="Fast classification, extraction & short tasks (API credentials required).",
    ),
    ModelSpec(
        "anthropic/claude-sonnet-4-0",
        "anthropic",
        "cloud",
        0.0,
        200000,
        True,
        False,
        0.0,
        input_cost_per_1m=3.00,
        output_cost_per_1m=15.00,
        display_name="Claude Sonnet 4 (Legacy)",
        legacy=True,
        tags=["cloud", "anthropic", "claude", "legacy"],
        status_note="LEGACY MODEL — do not assume retired models remain callable.",
    ),
)

LOCAL_PROBE_URLS: dict[str, str] = {
    "ollama": "http://127.0.0.1:11434/api/tags",
}


def register_builtin_models() -> None:
    """Populate ModelRegistry with curated model specifications."""
    for spec in BUILTIN_MODELS:
        ModelRegistry.register_value(spec.model_id, spec)


def ensure_builtin_engines() -> None:
    """Re-populate EngineRegistry & RouterPolicyRegistry if registries were cleared."""
    if not EngineRegistry.contains("ollama"):
        from jarvis.engines.cloud import AppleFMEngine, CloudEngine, NIMEngine
        from jarvis.engines.ollama import OllamaEngine
        from jarvis.engines.openai_compat import _COMPAT_PROFILES, OpenAICompatEngine
        from jarvis.engines.routing import MultiEngine

        EngineRegistry.register_value("ollama", OllamaEngine)
        EngineRegistry.register_value("cloud", CloudEngine)
        EngineRegistry.register_value("nim", NIMEngine)
        EngineRegistry.register_value("apple_fm", AppleFMEngine)
        EngineRegistry.register_value("multi", MultiEngine)
        for key, host in _COMPAT_PROFILES.items():
            cls = type(
                f"{key.title().replace('_', '')}Engine",
                (OpenAICompatEngine,),
                {"engine_id": key, "default_host": host},
            )
            EngineRegistry.register_value(key, cls)

    from jarvis.engines.routing import ensure_builtin_policies

    ensure_builtin_policies()


def discover_running_engines(*, timeout: float = 0.8) -> list[str]:
    """Probe local ports returning engine keys that respond cleanly."""
    running: list[str] = []
    for key, url in LOCAL_PROBE_URLS.items():
        try:
            resp = httpx.get(url, timeout=timeout)
            if resp.status_code < 500:
                running.append(key)
        except httpx.HTTPError:
            continue
    return running


def merge_discovered_models(engines: list[Any] | None = None) -> list[dict[str, Any]]:
    """Combine catalog specs with live engine model listings."""
    register_builtin_models()
    by_id: dict[str, dict[str, Any]] = {}
    for mid in ModelRegistry.keys():
        spec: ModelSpec = ModelRegistry.get(mid)
        by_id[mid] = {
            "id": spec.model_id,
            "provider": spec.provider,
            "engine": spec.engine,
            "parameter_count_b": spec.parameter_count_b,
            "context_window": spec.context_window,
            "supports_tools": spec.supports_tools,
            "supports_vision": spec.supports_vision,
            "installed": False,
        }

    for eng in engines or []:
        eid = getattr(eng, "engine_id", "unknown")
        if eid != "ollama":
            continue
        for mname in eng.list_models():
            if mname in by_id:
                by_id[mname]["installed"] = True
            else:
                by_id[mname] = {
                    "id": mname,
                    "provider": eid,
                    "engine": eid,
                    "parameter_count_b": 0.0,
                    "context_window": 8192,
                    "supports_tools": True,
                    "supports_vision": False,
                    "installed": True,
                }
    return list(by_id.values())


def get_engine_instance(engine_key: str, **kwargs: Any) -> Any:
    """Instantiate a registered engine by key."""
    ensure_builtin_engines()
    cls = EngineRegistry.get(engine_key)
    return cls(**kwargs)


def fetch_hf_model_info(model_id: str, *, token: str = "") -> dict[str, Any]:
    """Query Hugging Face REST metadata for model verification (`jarvis mine inspect-artifact`)."""
    encoded = urllib.parse.quote(model_id, safe="/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = httpx.get(f"https://huggingface.co/api/models/{encoded}", headers=headers, timeout=10.0)
    resp.raise_for_status()
    return json.loads(resp.text)


def estimate_model_ram_gb(model_id: str) -> float:
    """Estimate memory footprint in GB from catalog metadata or parameter tag (e.g. ':3b', ':7b')."""
    if ModelRegistry.contains(model_id):
        spec: ModelSpec = ModelRegistry.get(model_id)
        if spec.estimated_vram_gb > 0:
            return spec.estimated_vram_gb
    low = model_id.lower()
    if ":1.5b" in low or ":2b" in low:
        return 2.0
    if ":3b" in low:
        return 2.4
    if ":4b" in low:
        return 4.1
    if ":7b" in low or ":8b" in low or ":9b" in low:
        return 6.5
    if ":14b" in low:
        return 10.5
    if ":27b" in low or ":31b" in low or ":32b" in low:
        return 20.0
    return 2.5


def check_models_health(
    *,
    config: Any,
    hardware: Any,
    connectivity: Any = None,
    credentials: Any = None,
    ollama_engine: Any = None,
) -> dict[str, Any]:
    """Detect local Ollama availability, loaded VRAM models, hardware fit & cloud readiness."""
    from jarvis.core.hardware import detect_live_resources

    register_builtin_models()
    ollama = ollama_engine or get_engine_instance("ollama", host=config.engine.host, timeout_seconds=1.2)
    ollama_online = bool(ollama.health())
    installed_list: list[str] = list(ollama.list_models()) if ollama_online else []
    running_list: list[dict[str, Any]] = (
        list(ollama.running_models()) if ollama_online and hasattr(ollama, "running_models") else []
    )
    loaded_names = {str(m.get("name") or "") for m in running_list if isinstance(m, dict)}

    live_hw = detect_live_resources(
        include_gpu=bool(hardware.gpu and getattr(hardware.gpu, "vendor", "") == "nvidia")
    )
    vram_total = float(hardware.gpu.vram_gb) if getattr(hardware, "gpu", None) else 0.0
    has_gpu = bool(getattr(hardware, "gpu", None) and vram_total > 0)

    roles = {
        "assistant": config.intelligence.default_model,
        "coding": config.intelligence.task_routes.get("coding", "qwen2.5-coder:3b"),
        "fallback": config.intelligence.fallback_model,
    }
    configured_health: dict[str, dict[str, Any]] = {}
    for role_name, mid in roles.items():
        req_gb = estimate_model_ram_gb(mid)
        is_local = "/" not in mid
        installed = any(m == mid or m.startswith(f"{mid}:") for m in installed_list) if is_local else False
        fits_ram = float(getattr(hardware, "ram_gb", 8.0)) >= max(3.5, req_gb + 1.5)
        fits_vram = has_gpu and vram_total >= req_gb
        if not is_local:
            device = "cloud"
        elif not has_gpu:
            device = "cpu"
        elif fits_vram:
            device = "gpu"
        else:
            device = "hybrid_cpu"

        configured_health[role_name] = {
            "model": mid,
            "local": is_local,
            "installed": installed,
            "loaded": mid in loaded_names,
            "estimated_ram_gb": req_gb,
            "fits_ram": fits_ram,
            "fits_vram": fits_vram,
            "recommended_device": device,
        }

    key_status = credentials.cloud_key_status() if credentials is not None else {}
    snap = connectivity.status_snapshot() if connectivity is not None else {}
    offline_only = bool(snap.get("offline_only", config.intelligence.offline_only))
    internet_ok = bool(snap.get("internet_reachable", not offline_only))

    return {
        "ollama": {
            "host": config.engine.host,
            "running": ollama_online,
            "installed_models": installed_list,
            "loaded_models": running_list,
            "single_model_guard": bool(getattr(config.engine, "single_large_model_guard", True)),
            "max_concurrent_local": int(getattr(config.engine, "max_concurrent_local", 1)),
            "cpu_fallback_enabled": bool(getattr(config.engine, "allow_cpu_fallback", True)),
        },
        "hardware": {
            "platform": hardware.platform,
            "cpu_cores": hardware.cpu_count,
            "ram_gb": hardware.ram_gb,
            "ram_available_gb": live_hw.get("ram_available_gb"),
            "memory_load_pct": live_hw.get("memory_load_pct"),
            "cpu_load_pct": live_hw.get("cpu_load_pct"),
            "gpu_name": hardware.gpu.name if hardware.gpu else None,
            "vram_gb": vram_total,
            "gpu_vram_used_gb": live_hw.get("gpu_vram_used_gb"),
            "gpu_utilization_pct": live_hw.get("gpu_utilization_pct"),
            "recommended_local_model": roles["assistant"],
        },
        "configured_models": configured_health,
        "cloud_providers": {
            "google": {
                "enabled": bool(config.intelligence.enabled_providers.get("google", True)),
                "has_api_key": bool(key_status.get("google", False)),
                "available_now": bool(
                    not offline_only
                    and internet_ok
                    and config.intelligence.enabled_providers.get("google", True)
                    and key_status.get("google", False)
                ),
                "note": (
                    "Official GEMINI_API_KEY required "
                    "(consumer Gemini subscription does not grant API access)."
                ),
            },
            "openai": {
                "enabled": bool(config.intelligence.enabled_providers.get("openai", True)),
                "has_api_key": bool(key_status.get("openai", False)),
                "available_now": bool(
                    not offline_only
                    and internet_ok
                    and config.intelligence.enabled_providers.get("openai", True)
                    and key_status.get("openai", False)
                ),
                "note": "Official OPENAI_API_KEY & funded API billing required.",
            },
            "anthropic": {
                "enabled": bool(config.intelligence.enabled_providers.get("anthropic", False)),
                "has_api_key": bool(key_status.get("anthropic", False)),
                "available_now": bool(
                    not offline_only
                    and internet_ok
                    and config.intelligence.enabled_providers.get("anthropic", False)
                    and key_status.get("anthropic", False)
                ),
                "optional_future": True,
                "note": (
                    "Official ANTHROPIC_API_KEY required "
                    "(consumer Claude subscription does not grant API access)."
                ),
            },
        },
    }
