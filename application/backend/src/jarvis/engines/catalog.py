"""Model catalog, local port discovery, and Hugging Face metadata lookup (F007)."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import httpx

from jarvis.core.registry import EngineRegistry, ModelRegistry
from jarvis.core.types import ModelSpec

BUILTIN_MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        "qwen2.5:3b",
        "ollama",
        "ollama",
        3.0,
        32768,
        True,
        False,
        2.4,
        tags=["assistant", "local-default"],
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
        tags=["coding"],
    ),
    ModelSpec("qwen3.5:2b", "ollama", "ollama", 2.0, 32768, True, False, 2.2),
    ModelSpec("qwen3.5:4b", "ollama", "ollama", 4.0, 32768, True, False, 4.1),
    ModelSpec("qwen3.5:9b", "ollama", "ollama", 9.0, 32768, True, False, 7.2),
    ModelSpec("qwen3.5:27b", "ollama", "ollama", 27.0, 32768, True, False, 19.5),
    ModelSpec("gemma3:4b", "ollama", "ollama", 4.0, 16384, True, True, 4.3, tags=["vision"]),
    ModelSpec("gemma4:31b", "ollama", "ollama", 31.0, 32768, True, True, 21.0, tags=["research"]),
    ModelSpec("nomic-embed-text", "ollama", "ollama", 0.14, 8192, False, False, 0.5, tags=["embed"]),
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
    ),
    ModelSpec(
        "google/gemini-2.5-flash",
        "google",
        "cloud",
        0.0,
        1000000,
        True,
        True,
        0.0,
        tags=["free-tier"],
    ),
    ModelSpec(
        "openrouter/openrouter/free",
        "openrouter",
        "cloud",
        0.0,
        128000,
        True,
        False,
        0.0,
        tags=["free-tier"],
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
    ),
)

LOCAL_PROBE_URLS: dict[str, str] = {
    "ollama": "http://127.0.0.1:11434/api/tags",
    "vllm": "http://127.0.0.1:8000/v1/models",
    "sglang": "http://127.0.0.1:30000/v1/models",
    "llamacpp": "http://127.0.0.1:8080/v1/models",
    "lmstudio": "http://127.0.0.1:1234/v1/models",
    "exo": "http://127.0.0.1:52415/v1/models",
    "nexa": "http://127.0.0.1:18181/v1/models",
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
            "anthropic": {
                "enabled": bool(config.intelligence.enabled_providers.get("anthropic", False)),
                "has_api_key": bool(key_status.get("anthropic", False)),
                "optional_future": True,
            },
        },
    }
