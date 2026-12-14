"""Inference engines, catalog discovery, adaptive routing, and unified pipeline (F002-F007, F042)."""

from jarvis.engines.base import (
    EngineConnectionError,
    EngineContextLengthError,
    InferenceEngine,
    MissingCredentialError,
    messages_to_openai_dicts,
)
from jarvis.engines.catalog import (
    BUILTIN_MODELS,
    LOCAL_PROBE_URLS,
    discover_running_engines,
    ensure_builtin_engines,
    fetch_hf_model_info,
    get_engine_instance,
    merge_discovered_models,
    register_builtin_models,
)
from jarvis.engines.cloud import AppleFMEngine, CloudEngine, NIMEngine, resolve_cloud_provider
from jarvis.engines.ollama import OllamaEngine, strip_qwen_think_tags
from jarvis.engines.openai_compat import OpenAICompatEngine
from jarvis.engines.pipeline import BudgetExceededError, InferencePipeline
from jarvis.engines.routing import (
    BanditRouterPolicy,
    HeuristicRouter,
    MultiEngine,
    RouterPolicy,
    TraceDrivenRouterPolicy,
    analyze_query_complexity,
    ensure_builtin_policies,
)

__all__ = [
    "BUILTIN_MODELS",
    "LOCAL_PROBE_URLS",
    "AppleFMEngine",
    "BanditRouterPolicy",
    "BudgetExceededError",
    "CloudEngine",
    "EngineConnectionError",
    "EngineContextLengthError",
    "HeuristicRouter",
    "InferenceEngine",
    "InferencePipeline",
    "MissingCredentialError",
    "MultiEngine",
    "NIMEngine",
    "OllamaEngine",
    "OpenAICompatEngine",
    "RouterPolicy",
    "TraceDrivenRouterPolicy",
    "analyze_query_complexity",
    "discover_running_engines",
    "ensure_builtin_engines",
    "ensure_builtin_policies",
    "fetch_hf_model_info",
    "get_engine_instance",
    "merge_discovered_models",
    "messages_to_openai_dicts",
    "register_builtin_models",
    "resolve_cloud_provider",
    "strip_qwen_think_tags",
]
