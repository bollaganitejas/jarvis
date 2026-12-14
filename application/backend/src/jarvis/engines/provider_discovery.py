"""Official provider model discovery (Google Gemini, Ollama, OpenAI-compat), connection test & usage."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

import httpx

from jarvis.core.credentials import CLOUD_KEY_ENV_MAP, CredentialStore
from jarvis.core.registry import ModelRegistry
from jarvis.core.types import ModelSpec
from jarvis.engines.base import EngineConnectionError, MissingCredentialError
from jarvis.engines.catalog import (
    SUPPORTED_CLOUD_PROVIDERS,
    SUPPORTED_PROVIDERS,
    get_engine_instance,
)
from jarvis.engines.cloud import CLOUD_PROVIDER_BASE_URLS, classify_cloud_error, resolve_cloud_provider

PROVIDER_METADATA: dict[str, dict[str, Any]] = {
    "google": {
        "name": "Google Gemini",
        "auth_method": "official_api_key",
        "auth_note": (
            "Preferred primary cloud provider. Requires an official GEMINI_API_KEY; "
            "consumer Gemini subscriptions do not automatically grant Gemini API quota."
        ),
        "local_only": False,
        "priority": 1,
    },
    "openai": {
        "name": "OpenAI",
        "auth_method": "official_api_key",
        "auth_note": (
            "Independent cloud provider. Requires an official OPENAI_API_KEY and active API billing credits."
        ),
        "local_only": False,
        "priority": 2,
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "auth_method": "official_api_key",
        "auth_note": (
            "Optional future provider. Requires an official ANTHROPIC_API_KEY; "
            "consumer Claude subscriptions do not grant API access. Disabled until configured and tested."
        ),
        "local_only": False,
        "priority": 3,
    },
    "ollama": {
        "name": "Ollama (Local)",
        "auth_method": "local_daemon",
        "auth_note": "Runs locally on this Windows computer with zero internet access or API keys required.",
        "local_only": True,
        "priority": 4,
    },
}


class ProviderHealthTracker:
    """Thread-safe tracker of honest provider/model test status, last success & errors."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._providers: dict[str, dict[str, Any]] = {}

    def _bucket(self, provider: str) -> dict[str, Any]:
        return self._providers.setdefault(
            provider.lower(),
            {
                "last_success_at": None,
                "last_success_model": None,
                "last_error": None,
                "last_error_at": None,
                "last_error_type": None,
                "last_connection_ok": None,
                "last_checked_at": None,
                "verified_models": set(),
                "discovered_models": set(),
                "failed_models": {},
            },
        )

    def record_success(self, provider: str, model_id: str | None = None) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            b = self._bucket(provider)
            b["last_success_at"] = now
            b["last_connection_ok"] = True
            b["last_checked_at"] = now
            b["last_error_type"] = None
            if model_id:
                b["last_success_model"] = model_id
                b["verified_models"].add(model_id)
                b["failed_models"].pop(model_id, None)

    def record_failure(
        self,
        provider: str,
        model_id: str | None,
        error_msg: str,
        *,
        status_code: int = 0,
        error_type: str = "error",
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            b = self._bucket(provider)
            b["last_error"] = str(error_msg)[:400]
            b["last_error_at"] = now
            b["last_error_type"] = error_type
            b["last_checked_at"] = now
            if status_code in {401, 403}:
                b["last_connection_ok"] = False
            if model_id:
                b["failed_models"][model_id] = error_type
                b["verified_models"].discard(model_id)

    def record_discovery(self, provider: str, model_ids: list[str], *, ok: bool = True) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            b = self._bucket(provider)
            b["last_checked_at"] = now
            b["last_connection_ok"] = ok
            b["discovered_models"].update(model_ids)
            if ok:
                b["last_error_type"] = None

    def snapshot(
        self,
        provider: str,
        *,
        has_credential: bool,
        enabled: bool,
        offline_only: bool,
    ) -> dict[str, Any]:
        pid = provider.lower()
        with self._lock:
            b = self._bucket(pid)
            err_type = b["last_error_type"]
            if pid == "ollama":
                if b["last_connection_ok"] is True or b["discovered_models"]:
                    conn_state = "ready"
                    conn_label = "Ready (Local)"
                elif b["last_connection_ok"] is False:
                    conn_state = "unavailable"
                    conn_label = "Ollama Stopped"
                else:
                    conn_state = "offline_ready"
                    conn_label = "Local Default"
            elif not has_credential:
                conn_state = "not_configured"
                conn_label = "Not configured — API credentials required"
            elif not enabled:
                conn_state = "disabled"
                conn_label = "Disabled"
            elif offline_only:
                conn_state = "blocked_offline"
                conn_label = "Blocked in Offline Mode"
            elif err_type == "quota_exceeded":
                conn_state = "quota_exceeded"
                conn_label = "Quota / Billing Exhausted"
            elif err_type == "auth_error":
                conn_state = "auth_error"
                conn_label = "Authentication Failed"
            elif b["verified_models"] or b["last_connection_ok"] is True:
                conn_state = "ready"
                conn_label = "Ready"
            else:
                conn_state = "credentials_saved"
                conn_label = "Configured (Run Connection Test)"

            return {
                "connection_status": conn_state,
                "connection_label": conn_label,
                "last_success_at": b["last_success_at"],
                "last_success_model": b["last_success_model"],
                "last_error": b["last_error"],
                "last_error_at": b["last_error_at"],
                "last_error_type": err_type,
                "last_checked_at": b["last_checked_at"],
                "verified_models": sorted(b["verified_models"]),
                "discovered_models": sorted(b["discovered_models"]),
                "failed_models": dict(b["failed_models"]),
            }

    def model_status(
        self, model_id: str, provider: str, *, has_credential: bool, local_installed: bool
    ) -> str:
        pid = provider.lower()
        if pid == "ollama":
            return "installed_local" if local_installed else "not_pulled"
        if not has_credential:
            return "credentials_required"
        with self._lock:
            b = self._bucket(pid)
            if model_id in b["verified_models"]:
                return "verified_ready"
            if model_id in b["failed_models"]:
                return str(b["failed_models"][model_id])
            if model_id in b["discovered_models"]:
                return "listed_in_api"
        return "unverified"

    def clear(self) -> None:
        with self._lock:
            self._providers.clear()


PROVIDER_HEALTH = ProviderHealthTracker()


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
        msg = (
            "Missing official Google Gemini API key (GEMINI_API_KEY). "
            "Note: consumer Gemini subscriptions do not grant Gemini API access."
        )
        PROVIDER_HEALTH.record_failure("google", None, msg, error_type="not_configured")
        raise MissingCredentialError(msg)

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            resp = client.get(url, params={"key": api_key})
    except httpx.HTTPError as exc:
        msg = f"Failed contacting Google Gemini API: {exc}"
        PROVIDER_HEALTH.record_failure("google", None, msg, error_type="network_error")
        raise EngineConnectionError(msg) from exc

    if resp.status_code in {401, 403}:
        msg = (
            f"Google Gemini API authentication failed (HTTP {resp.status_code}). "
            "Verify an official Gemini API key (consumer Gemini subscriptions alone are not API keys)."
        )
        PROVIDER_HEALTH.record_failure(
            "google", None, msg, status_code=resp.status_code, error_type="auth_error"
        )
        raise EngineConnectionError(msg)
    if resp.status_code >= 400:
        et = classify_cloud_error(resp.status_code, resp.text)
        msg = f"Google Gemini models discovery failed ({resp.status_code}): {resp.text[:250]}"
        PROVIDER_HEALTH.record_failure("google", None, msg, status_code=resp.status_code, error_type=et)
        raise EngineConnectionError(msg)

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
        discovered_g = discover_gemini_models(credentials, transport=transport, timeout=timeout)
        PROVIDER_HEALTH.record_discovery("google", [m["id"] for m in discovered_g], ok=True)
        return discovered_g

    if pid not in SUPPORTED_CLOUD_PROVIDERS:
        raise ValueError(
            f"Unsupported provider: '{provider_id}'. Supported providers: {', '.join(SUPPORTED_PROVIDERS)}."
        )

    api_key = credentials.get_cloud_key(pid)
    if not api_key:
        envs = ", ".join(CLOUD_KEY_ENV_MAP.get(pid, ()))
        msg = f"Not configured: API credentials required for provider '{pid}' ({envs})." + (
            " Consumer Claude subscriptions do not automatically grant Anthropic API access."
            if pid == "anthropic"
            else ""
        )
        PROVIDER_HEALTH.record_failure(pid, None, msg, error_type="not_configured")
        raise MissingCredentialError(msg)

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
        PROVIDER_HEALTH.record_failure(pid, None, str(exc), error_type="network_error")
        raise EngineConnectionError(f"Connection failed for provider '{pid}': {exc}") from exc

    if resp.status_code in {401, 403}:
        msg = f"Authentication failed for '{pid}' (HTTP {resp.status_code})."
        PROVIDER_HEALTH.record_failure(pid, None, msg, status_code=resp.status_code, error_type="auth_error")
        raise EngineConnectionError(msg)
    if resp.status_code >= 400:
        err_t = classify_cloud_error(resp.status_code, resp.text)
        msg = f"Provider '{pid}' returned HTTP {resp.status_code}: {resp.text[:200]}"
        PROVIDER_HEALTH.record_failure(pid, None, msg, status_code=resp.status_code, error_type=err_t)
        raise EngineConnectionError(msg)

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
    PROVIDER_HEALTH.record_discovery(pid, [m["id"] for m in out], ok=True)
    return out


def check_provider_connection(
    provider_id: str,
    *,
    credentials: CredentialStore,
    connectivity: Any = None,
    ollama_host: str = "http://127.0.0.1:11434",
    transport: httpx.BaseTransport | None = None,
    test_model: str | None = None,
) -> dict[str, Any]:
    """Verify official credentials/reachability cleanly, never touching network when offline_only=True."""
    from jarvis.core.types import Message, Role
    from jarvis.engines.cloud import CloudEngine

    pid = provider_id.strip().lower()
    meta = PROVIDER_METADATA.get(
        pid, {"name": pid.capitalize(), "auth_method": "official_api_key", "local_only": False}
    )
    if pid not in SUPPORTED_PROVIDERS:
        return {
            "ok": False,
            "provider_id": pid,
            "blocked_offline": False,
            "auth_method": meta.get("auth_method", "official_api_key"),
            "models": [],
            "message": (
                f"Provider '{pid}' is disabled. Jarvis strictly supports: google, openai, anthropic, ollama."
            ),
        }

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
            PROVIDER_HEALTH.record_discovery("ollama", [str(m) for m in models], ok=healthy)
            verified = False
            if healthy and test_model:
                res = ollama.generate(
                    [Message(role=Role.USER, content="Reply OK")],
                    model=test_model,
                    max_tokens=8,
                    temperature=0.0,
                )
                verified = bool(res is not None)
                if verified:
                    PROVIDER_HEALTH.record_success("ollama", test_model)
            return {
                "ok": healthy,
                "provider_id": "ollama",
                "blocked_offline": False,
                "auth_method": "local_daemon",
                "models": [m for m in models],
                "model_verified": verified if test_model else None,
                "message": (
                    f"Ollama local daemon reachable ({len(models)} installed model(s))."
                    if healthy
                    else "Ollama daemon is not running on configured host."
                ),
            }
        except Exception as exc:  # noqa: BLE001
            PROVIDER_HEALTH.record_failure("ollama", test_model, str(exc), error_type="unavailable")
            return {
                "ok": False,
                "provider_id": "ollama",
                "blocked_offline": False,
                "auth_method": "local_daemon",
                "models": [],
                "model_verified": False if test_model else None,
                "message": str(exc),
            }

    try:
        models = discover_provider_models(
            pid,
            credentials=credentials,
            ollama_host=ollama_host,
            transport=transport,
        )
        if test_model:
            ce = CloudEngine(credentials=credentials, timeout_seconds=25.0, transport=transport)
            ce.generate(
                [Message(role=Role.USER, content="Reply with one word: OK")],
                model=test_model,
                max_tokens=16,
                temperature=0.2,
            )
            return {
                "ok": True,
                "provider_id": pid,
                "blocked_offline": False,
                "auth_method": meta["auth_method"],
                "models": [m["id"] for m in models],
                "discovered_count": len(models),
                "model_verified": True,
                "verified_model": test_model,
                "message": f"Verified official API & inference for {test_model}.",
            }
        return {
            "ok": True,
            "provider_id": pid,
            "blocked_offline": False,
            "auth_method": meta["auth_method"],
            "models": [m["id"] for m in models],
            "discovered_count": len(models),
            "model_verified": None,
            "message": f"Connected cleanly via official API ({len(models)} model(s) discovered).",
        }
    except (MissingCredentialError, EngineConnectionError, ValueError) as exc:
        return {
            "ok": False,
            "provider_id": pid,
            "blocked_offline": False,
            "auth_method": meta["auth_method"],
            "models": [],
            "model_verified": False if test_model else None,
            "message": str(exc),
        }


def provider_usage_breakdown(telemetry_store: Any) -> dict[str, Any]:
    """Aggregate recorded telemetry calls, tokens, and spend per LLM provider."""
    summary = telemetry_store.summary()
    by_model = summary.get("by_model") or {}
    by_provider: dict[str, dict[str, Any]] = {}

    for model_id, stats in by_model.items():
        if "/" in model_id:
            try:
                provider, _ = resolve_cloud_provider(model_id)
            except EngineConnectionError:
                provider = "ollama"
        else:
            low = model_id.lower()
            if low.startswith("gemini"):
                provider = "google"
            elif low.startswith("claude"):
                provider = "anthropic"
            elif low.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
                provider = "openai"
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
