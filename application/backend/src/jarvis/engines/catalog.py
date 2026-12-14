"""Model catalog, local port discovery, and Hugging Face metadata lookup (F007)."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import httpx

from jarvis.core.registry import EngineRegistry, ModelRegistry
from jarvis.core.types import ModelSpec

BUILTIN_MODELS: tuple[ModelSpec, ...] = (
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
