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
    SUPPORTED_CLOUD_PROVIDERS,
    SUPPORTED_PROVIDERS,
    check_models_health,
    discover_running_engines,
    ensure_builtin_engines,
    fetch_hf_model_info,
    get_engine_instance,
    merge_discovered_models,
    register_builtin_models,
)
from jarvis.engines.cloud import (
    AppleFMEngine,
    CloudEngine,
    CloudProviderError,
    NIMEngine,
    resolve_cloud_provider,
)
from jarvis.engines.connectivity import ConnectivityService
from jarvis.engines.ollama import OllamaEngine, strip_qwen_think_tags
from jarvis.engines.openai_compat import OpenAICompatEngine
from jarvis.engines.pipeline import BudgetExceededError, InferencePipeline
from jarvis.engines.provider_discovery import (
    PROVIDER_HEALTH,
    PROVIDER_METADATA,
    check_provider_connection,
    discover_gemini_models,
    discover_provider_models,
    provider_usage_breakdown,
)
from jarvis.engines.resource_guard import LocalInferenceGuard, is_gpu_oom_error
from jarvis.engines.routing import (
    BanditRouterPolicy,
    HeuristicRouter,
    MultiEngine,
    OfflineModeError,
    RouterPolicy,
    TaskRouterPolicy,
    TraceDrivenRouterPolicy,
    analyze_query_complexity,
    ensure_builtin_policies,
)

__all__ = [
    "BUILTIN_MODELS",
    "LOCAL_PROBE_URLS",
    "PROVIDER_HEALTH",
    "PROVIDER_METADATA",
    "SUPPORTED_CLOUD_PROVIDERS",
    "SUPPORTED_PROVIDERS",
    "AppleFMEngine",
    "BanditRouterPolicy",
    "BudgetExceededError",
    "CloudEngine",
    "CloudProviderError",
    "ConnectivityService",
    "EngineConnectionError",
    "EngineContextLengthError",
    "HeuristicRouter",
    "InferenceEngine",
    "InferencePipeline",
    "LocalInferenceGuard",
    "MissingCredentialError",
    "MultiEngine",
    "NIMEngine",
    "OfflineModeError",
    "OllamaEngine",
    "OpenAICompatEngine",
    "PROVIDER_METADATA",
    "RouterPolicy",
    "TaskRouterPolicy",
    "TraceDrivenRouterPolicy",
    "analyze_query_complexity",
    "discover_gemini_models",
    "discover_provider_models",
    "discover_running_engines",
    "ensure_builtin_engines",
    "ensure_builtin_policies",
    "fetch_hf_model_info",
    "get_engine_instance",
    "merge_discovered_models",
    "messages_to_openai_dicts",
    "provider_usage_breakdown",
    "register_builtin_models",
    "resolve_cloud_provider",
    "strip_qwen_think_tags",
    "check_models_health",
    "check_provider_connection",
    "is_gpu_oom_error",
]
