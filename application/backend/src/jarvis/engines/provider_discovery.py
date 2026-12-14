"""Official provider model discovery (Google Gemini, Ollama, OpenAI-compat), connection test & usage."""

from __future__ import annotations

from typing import Any

import httpx

from jarvis.core.credentials import CLOUD_KEY_ENV_MAP, CredentialStore
from jarvis.core.registry import ModelRegistry
from jarvis.core.types import ModelSpec
from jarvis.engines.base import EngineConnectionError, MissingCredentialError
from jarvis.engines.catalog import get_engine_instance
from jarvis.engines.cloud import CLOUD_PROVIDER_BASE_URLS, resolve_cloud_provider

PROVIDER_METADATA: dict[str, dict[str, Any]] = {
    "ollama": {
        "name": "Ollama (Local Default)",
        "auth_method": "local_daemon",
        "auth_note": "Runs locally with zero internet access or API keys required.",
        "local_only": True,
    },
    "google": {
        "name": "Google Gemini (Official API)",
        "auth_method": "official_api_key",
        "auth_note": (
            "Requires an official Google Gemini API key (GEMINI_API_KEY). "
            "A consumer Gemini web subscription does not include Gemini API access."
        ),
        "local_only": False,
    },
    "anthropic": {
        "name": "Anthropic Claude (Optional)",
        "auth_method": "official_api_key",
        "auth_note": (
            "Optional future provider. Requires an Anthropic API key (ANTHROPIC_API_KEY); "
            "disabled unless configured and enabled."
        ),
        "local_only": False,
    },
    "openai": {
        "name": "OpenAI",
        "auth_method": "official_api_key",
        "auth_note": "Requires an official OpenAI API key (OPENAI_API_KEY).",
        "local_only": False,
    },
    "openrouter": {
        "name": "OpenRouter",
        "auth_method": "official_api_key",
        "auth_note": "Compatible cloud router requiring an OPENROUTER_API_KEY.",
        "local_only": False,
    },
    "deepseek": {
        "name": "DeepSeek",
        "auth_method": "official_api_key",
        "auth_note": "Requires a DEEPSEEK_API_KEY.",
        "local_only": False,
    },
    "minimax": {
        "name": "MiniMax",
        "auth_method": "official_api_key",
        "auth_note": "Requires a MINIMAX_API_KEY.",
        "local_only": False,
    },
    "nim": {
        "name": "NVIDIA NIM",
        "auth_method": "official_api_key",
        "auth_note": "Requires a NIM_API_KEY.",
        "local_only": False,
    },
}


def discover_gemini_models(
    credentials: CredentialStore,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 10.0,
    register: bool = True,
) -> list[dict[str, Any]]:
    """Query the official Google Gemini v1beta models endpoint and normalize specs cleanly."""
    api_key = credentials.get_cloud_key("google")
    if not api_key:
        raise MissingCredentialError(
            "Missing official Google Gemini API key (GEMINI_API_KEY). "
            "Note: consumer Gemini subscriptions do not grant Gemini API access."
        )

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            resp = client.get(url, params={"key": api_key})
    except httpx.HTTPError as exc:
        raise EngineConnectionError(f"Failed contacting Google Gemini API: {exc}") from exc

    if resp.status_code in {401, 403}:
        raise EngineConnectionError(
            f"Google Gemini API authentication failed (HTTP {resp.status_code}). "
            "Verify an official Gemini API key (consumer Gemini subscriptions alone are not API keys)."
        )
    if resp.status_code >= 400:
        raise EngineConnectionError(
            f"Google Gemini models discovery failed ({resp.status_code}): {resp.text[:250]}"
        )

    payload = resp.json()
    discovered: list[dict[str, Any]] = []
    for raw in payload.get("models") or []:
        if not isinstance(raw, dict):
            continue
        methods = raw.get("supportedGenerationMethods") or []
        if methods and "generateContent" not in methods:
            continue
        raw_name = str(raw.get("name") or "")
        short = raw_name.removeprefix("models/").strip()
        if not short:
            continue
        canonical = f"google/{short}"
        ctx_len = int(raw.get("inputTokenLimit") or 128000)
        display_name = str(raw.get("displayName") or short)
        entry = {
            "id": canonical,
            "short_id": short,
            "display_name": display_name,
            "provider": "google",
            "engine": "cloud",
            "context_window": ctx_len,
            "supports_tools": True,
            "offline_capable": False,
        }
        discovered.append(entry)
        if register and not ModelRegistry.contains(canonical):
            ModelRegistry.register_value(
                canonical,
                ModelSpec(
                    model_id=canonical,
                    provider="google",
                    engine="cloud",
                    context_window=ctx_len,
                    supports_tools=True,
                    supports_vision="gemini-2" in short or "vision" in short,
                    tags=["cloud", "gemini", "discovered"],
                ),
            )
    return discovered


def discover_provider_models(
    provider_id: str,
    *,
    credentials: CredentialStore,
    ollama_host: str = "http://127.0.0.1:11434",
    transport: httpx.BaseTransport | None = None,
    timeout: float = 8.0,
) -> list[dict[str, Any]]:
    """Discover available models for local Ollama or an officially configured cloud provider."""
    pid = provider_id.strip().lower()
    if pid == "ollama":
        ollama = get_engine_instance("ollama", host=ollama_host, timeout_seconds=timeout, transport=transport)
        return [
            {
                "id": m,
                "provider": "ollama",
                "engine": "ollama",
                "offline_capable": True,
                "installed_local": True,
            }
            for m in ollama.list_models()
        ]

    if pid == "google":
        return discover_gemini_models(credentials, transport=transport, timeout=timeout)

    if pid not in CLOUD_PROVIDER_BASE_URLS:
        raise ValueError(f"Unsupported provider: '{provider_id}'.")

    api_key = credentials.get_cloud_key(pid)
    if not api_key:
        envs = ", ".join(CLOUD_KEY_ENV_MAP.get(pid, ()))
        raise MissingCredentialError(f"Missing official API key for provider '{pid}' ({envs}).")

    base_url = CLOUD_PROVIDER_BASE_URLS[pid].rstrip("/")
    headers = (
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        if pid == "anthropic"
        else {"Authorization": f"Bearer {api_key}"}
    )
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            resp = client.get(f"{base_url}/models", headers=headers)
    except httpx.HTTPError as exc:
        raise EngineConnectionError(f"Connection failed for provider '{pid}': {exc}") from exc

    if resp.status_code in {401, 403}:
        raise EngineConnectionError(f"Authentication failed for '{pid}' (HTTP {resp.status_code}).")
    if resp.status_code >= 400:
        raise EngineConnectionError(f"Provider '{pid}' returned HTTP {resp.status_code}: {resp.text[:200]}")

    body = resp.json()
    raw_items = body.get("data") or body.get("models") or []
    out: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or item.get("name") or "").strip()
        if not mid:
            continue
        canonical = mid if mid.startswith(f"{pid}/") else f"{pid}/{mid}"
        out.append(
            {
                "id": canonical,
                "provider": pid,
                "engine": "cloud",
                "offline_capable": False,
            }
        )
    return out


def check_provider_connection(
    provider_id: str,
    *,
    credentials: CredentialStore,
    connectivity: Any = None,
    ollama_host: str = "http://127.0.0.1:11434",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify official credentials/reachability cleanly, never touching network when offline_only=True."""
    pid = provider_id.strip().lower()
    meta = PROVIDER_METADATA.get(
        pid, {"name": pid.capitalize(), "auth_method": "official_api_key", "local_only": False}
    )

    if pid != "ollama" and connectivity is not None and connectivity.offline_only:
        return {
            "ok": False,
            "provider_id": pid,
            "blocked_offline": True,
            "auth_method": meta["auth_method"],
            "models": [],
            "message": "Offline-only mode is active; cloud connection tests are blocked.",
        }

    if pid == "ollama":
        try:
            ollama = get_engine_instance("ollama", host=ollama_host, timeout_seconds=3.0, transport=transport)
            healthy = ollama.health()
            models = ollama.list_models() if healthy else []
            return {
                "ok": healthy,
                "provider_id": "ollama",
                "blocked_offline": False,
                "auth_method": "local_daemon",
                "models": [m for m in models],
                "message": (
                    f"Ollama local daemon reachable ({len(models)} installed model(s))."
                    if healthy
                    else "Ollama daemon is not running on configured host."
                ),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "provider_id": "ollama",
                "blocked_offline": False,
                "auth_method": "local_daemon",
                "models": [],
                "message": str(exc),
            }

    try:
        models = discover_provider_models(
            pid,
            credentials=credentials,
            ollama_host=ollama_host,
            transport=transport,
        )
        return {
            "ok": True,
            "provider_id": pid,
            "blocked_offline": False,
            "auth_method": meta["auth_method"],
            "models": [m["id"] for m in models],
            "discovered_count": len(models),
            "message": f"Connected cleanly via official API ({len(models)} model(s) discovered).",
        }
    except (MissingCredentialError, EngineConnectionError, ValueError) as exc:
        return {
            "ok": False,
            "provider_id": pid,
            "blocked_offline": False,
            "auth_method": meta["auth_method"],
            "models": [],
            "message": str(exc),
        }


def provider_usage_breakdown(telemetry_store: Any) -> dict[str, Any]:
    """Aggregate recorded telemetry calls, tokens, and spend per LLM provider."""
    summary = telemetry_store.summary()
    by_model = summary.get("by_model") or {}
    by_provider: dict[str, dict[str, Any]] = {}

    for model_id, stats in by_model.items():
        if "/" in model_id:
            provider, _ = resolve_cloud_provider(model_id)
        else:
            low = model_id.lower()
            if low.startswith("gemini"):
                provider = "google"
            elif low.startswith("claude"):
                provider = "anthropic"
            else:
                provider = "ollama"

        bucket = by_provider.setdefault(
            provider,
            {"provider": provider, "calls": 0, "tokens": 0, "cost_usd": 0.0, "models": []},
        )
        bucket["calls"] += int(stats.get("calls") or 0)
        bucket["tokens"] += int(stats.get("tokens") or 0)
        bucket["cost_usd"] = round(float(bucket["cost_usd"]) + float(stats.get("cost_usd") or 0.0), 6)
        bucket["models"].append(model_id)

    return {
        "by_provider": by_provider,
        "local_calls": int(summary.get("local_calls") or 0),
        "cloud_calls": int(summary.get("cloud_calls") or 0),
        "total_cost_usd": float(summary.get("total_cost_usd") or 0.0),
        "estimated_savings_usd": float(summary.get("estimated_savings_usd") or 0.0),
    }
