"""Local-first connectivity probe and persistent runtime mode/provider state."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.events import EventBus, EventType
from jarvis.core.paths import get_jarvis_home


def _default_internet_probe(timeout: float = 0.8) -> bool:
    """Fast non-blocking DNS/TCP reachability check failing closed without throwing."""
    try:
        with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=timeout):
            return True
    except OSError:
        return False


class ConnectivityService:
    """Tracks ONLINE/OFFLINE/OFFLINE_ONLY runtime state, provider toggles, and routing rules."""

    def __init__(
        self,
        *,
        config: JarvisConfig,
        home: Path | None = None,
        bus: EventBus | None = None,
        probe_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._config = config
        self._home = Path(home) if home is not None else get_jarvis_home(create=True)
        self._state_path = self._home / "runtime_state.json"
        self._bus = bus
        self._probe_fn = probe_fn or _default_internet_probe
        self._last_probe_at = 0.0
        self._cached_online: bool | None = None
        self._load_persisted_state()

    def _load_persisted_state(self) -> None:
        if not self._state_path.is_file():
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return

        intel = self._config.intelligence
        if "offline_only" in data:
            intel.offline_only = bool(data["offline_only"])
        if "auto_fallback_local" in data:
            intel.auto_fallback_local = bool(data["auto_fallback_local"])
        if isinstance(data.get("cloud_consent"), dict):
            consent = data["cloud_consent"]
            if "history" in consent:
                intel.cloud_consent_history = bool(consent["history"])
            if "documents" in consent:
                intel.cloud_consent_documents = bool(consent["documents"])
            if "source_code" in consent:
                intel.cloud_consent_source_code = bool(consent["source_code"])
        if "default_model" in data and str(data["default_model"]).strip():
            intel.default_model = str(data["default_model"]).strip()
        if "fallback_model" in data and str(data["fallback_model"]).strip():
            intel.fallback_model = str(data["fallback_model"]).strip()
        if "routing_mode" in data and str(data["routing_mode"]) in {"auto", "manual"}:
            intel.routing_mode = str(data["routing_mode"])  # type: ignore[assignment]
        if "short_response_mode" in data:
            intel.short_response_mode = bool(data["short_response_mode"])
        if "response_style" in data and str(data["response_style"]) in {"brief", "normal", "detailed"}:
            intel.response_style = str(data["response_style"])  # type: ignore[assignment]
        if "fast_response_mode" in data:
            intel.fast_response_mode = bool(data["fast_response_mode"])
        if "context_max_tokens" in data:
            intel.context_max_tokens = max(512, int(data["context_max_tokens"] or 6000))
        if "reasoning_effort" in data:
            intel.reasoning_effort = str(data["reasoning_effort"] or "").strip()
        if isinstance(data.get("provider_priority"), list):
            clean_prio = [
                str(p).strip().lower()
                for p in data["provider_priority"]
                if str(p).strip().lower() in {"google", "openai", "anthropic", "ollama"}
            ]
            if clean_prio:
                intel.provider_priority = clean_prio
        if isinstance(data.get("enabled_providers"), dict):
            intel.enabled_providers.update(
                {
                    str(k).lower(): bool(v)
                    for k, v in data["enabled_providers"].items()
                    if str(k).lower() in {"google", "openai", "anthropic", "ollama"}
                }
            )
        if isinstance(data.get("task_routes"), dict):
            intel.task_routes.update({str(k): str(v) for k, v in data["task_routes"].items()})
        if isinstance(data.get("route_fallbacks"), dict):
            intel.route_fallbacks.update(
                {
                    str(k): [str(m) for m in v if str(m).strip()]
                    for k, v in data["route_fallbacks"].items()
                    if isinstance(v, list)
                }
            )
        if isinstance(data.get("route_reasoning"), dict):
            intel.route_reasoning.update({str(k): str(v) for k, v in data["route_reasoning"].items()})
        if isinstance(data.get("per_agent_models"), dict):
            intel.per_agent_models.update({str(k): str(v) for k, v in data["per_agent_models"].items()})

    def _persist(self) -> None:
        intel = self._config.intelligence
        payload = {
            "offline_only": intel.offline_only,
            "auto_fallback_local": intel.auto_fallback_local,
            "default_model": intel.default_model,
            "fallback_model": intel.fallback_model,
            "routing_mode": intel.routing_mode,
            "short_response_mode": bool(intel.short_response_mode),
            "response_style": intel.response_style,
            "fast_response_mode": bool(intel.fast_response_mode),
            "context_max_tokens": int(intel.context_max_tokens),
            "reasoning_effort": intel.reasoning_effort,
            "provider_priority": list(intel.provider_priority),
            "cloud_consent": {
                "history": bool(intel.cloud_consent_history),
                "documents": bool(intel.cloud_consent_documents),
                "source_code": bool(intel.cloud_consent_source_code),
            },
            "enabled_providers": {
                k: bool(v)
                for k, v in intel.enabled_providers.items()
                if k in {"google", "openai", "anthropic", "ollama"}
            },
            "task_routes": dict(intel.task_routes),
            "route_fallbacks": {k: list(v) for k, v in intel.route_fallbacks.items()},
            "route_reasoning": dict(intel.route_reasoning),
            "per_agent_models": dict(intel.per_agent_models),
        }
        self._home.mkdir(parents=True, exist_ok=True)
        self._state_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    @property
    def offline_only(self) -> bool:
        with self._lock:
            return bool(self._config.intelligence.offline_only)

    def check_internet(self, *, force: bool = False) -> bool:
        """Return False immediately in offline-only mode (never emits outbound probes when offline_only)."""
        with self._lock:
            if self._config.intelligence.offline_only:
                self._cached_online = False
                return False
            now = time.monotonic()
            if not force and self._cached_online is not None and (now - self._last_probe_at) < 15.0:
                return self._cached_online
            try:
                ok = bool(self._probe_fn())
            except Exception:  # noqa: BLE001
                ok = False
            self._cached_online = ok
            self._last_probe_at = now
            return ok

    def effective_status(self, *, force_probe: bool = False) -> str:
        """Return `'offline_only'`, `'online'`, or `'offline'`."""
        if self.offline_only:
            return "offline_only"
        return "online" if self.check_internet(force=force_probe) else "offline"

    def is_provider_enabled(self, provider: str) -> bool:
        clean = provider.strip().lower()
        if clean in {
            "ollama",
            "vllm",
            "sglang",
            "llamacpp",
            "mlx",
            "lmstudio",
            "exo",
            "nexa",
            "uzu",
            "local",
        }:
            return self._config.intelligence.enabled_providers.get(clean, True)
        if self.offline_only:
            return False
        return bool(self._config.intelligence.enabled_providers.get(clean, False))

    def is_cloud_allowed(self, provider: str, *, force_probe: bool = False) -> tuple[bool, str]:
        if self.offline_only:
            return False, "offline_only"
        if not self.is_provider_enabled(provider):
            return False, f"provider_disabled:{provider}"
        if not self.check_internet(force=force_probe):
            return False, "internet_unavailable"
        return True, "ok"

    def set_offline_only(self, offline_only: bool) -> dict[str, Any]:
        with self._lock:
            self._config.intelligence.offline_only = bool(offline_only)
            if offline_only:
                self._cached_online = False
            self._persist()
            snap = self.status_snapshot()
        if self._bus is not None:
            self._bus.publish(EventType.RUNTIME_MODE_CHANGED, snap)
        return snap

    def update_mode_settings(
        self,
        *,
        offline_only: bool | None = None,
        auto_fallback_local: bool | None = None,
        default_model: str | None = None,
        fallback_model: str | None = None,
        cloud_consent: dict[str, bool] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            intel = self._config.intelligence
            if offline_only is not None:
                intel.offline_only = bool(offline_only)
                if offline_only:
                    self._cached_online = False
            if auto_fallback_local is not None:
                intel.auto_fallback_local = bool(auto_fallback_local)
            if default_model is not None and default_model.strip():
                intel.default_model = default_model.strip()
            if fallback_model is not None and fallback_model.strip():
                intel.fallback_model = fallback_model.strip()
            if cloud_consent is not None:
                if "history" in cloud_consent:
                    intel.cloud_consent_history = bool(cloud_consent["history"])
                if "documents" in cloud_consent:
                    intel.cloud_consent_documents = bool(cloud_consent["documents"])
                if "source_code" in cloud_consent:
                    intel.cloud_consent_source_code = bool(cloud_consent["source_code"])
            self._persist()
            snap = self.status_snapshot()
        if self._bus is not None:
            self._bus.publish(EventType.RUNTIME_MODE_CHANGED, snap)
        return snap

    def set_provider_enabled(self, provider: str, enabled: bool) -> dict[str, bool]:
        with self._lock:
            key = provider.strip().lower()
            if key not in {"google", "openai", "anthropic", "ollama"}:
                raise ValueError(
                    f"Unsupported provider '{provider}'. Only google, openai, anthropic, and ollama exist."
                )
            self._config.intelligence.enabled_providers[key] = bool(enabled)
            self._persist()
            return dict(self._config.intelligence.enabled_providers)

    def update_routing(
        self,
        *,
        task_routes: dict[str, str] | None = None,
        per_agent_models: dict[str, str] | None = None,
        route_fallbacks: dict[str, list[str]] | None = None,
        route_reasoning: dict[str, str] | None = None,
        provider_priority: list[str] | None = None,
        routing_mode: str | None = None,
        short_response_mode: bool | None = None,
        response_style: str | None = None,
        fast_response_mode: bool | None = None,
        context_max_tokens: int | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            intel = self._config.intelligence
            if task_routes is not None:
                for k, v in task_routes.items():
                    if v and str(v).strip():
                        intel.task_routes[str(k)] = str(v).strip()
            if route_fallbacks is not None:
                for k, v in route_fallbacks.items():
                    if isinstance(v, list):
                        intel.route_fallbacks[str(k)] = [str(m).strip() for m in v if str(m).strip()]
            if route_reasoning is not None:
                for k, v in route_reasoning.items():
                    val = str(v or "").strip().lower()
                    if val:
                        intel.route_reasoning[str(k)] = val
                    else:
                        intel.route_reasoning.pop(str(k), None)
            if provider_priority is not None:
                clean = [
                    str(p).strip().lower()
                    for p in provider_priority
                    if str(p).strip().lower() in {"google", "openai", "anthropic", "ollama"}
                ]
                if clean:
                    intel.provider_priority = clean
            if routing_mode in {"auto", "manual"}:
                intel.routing_mode = routing_mode  # type: ignore[assignment]
            if short_response_mode is not None:
                intel.short_response_mode = bool(short_response_mode)
            if response_style is not None:
                rs = str(response_style).strip().lower()
                if rs in {"brief", "normal", "detailed"}:
                    intel.response_style = rs  # type: ignore[assignment]
            if fast_response_mode is not None:
                intel.fast_response_mode = bool(fast_response_mode)
            if context_max_tokens is not None:
                intel.context_max_tokens = max(512, min(64000, int(context_max_tokens)))
            if reasoning_effort is not None:
                intel.reasoning_effort = str(reasoning_effort).strip().lower()
            if per_agent_models is not None:
                for k, v in per_agent_models.items():
                    if str(v).strip():
                        intel.per_agent_models[str(k)] = str(v).strip()
                    else:
                        intel.per_agent_models.pop(str(k), None)
            self._persist()
            return self.status_snapshot()

    def status_snapshot(self, *, force_probe: bool = False) -> dict[str, Any]:
        intel = self._config.intelligence
        status = self.effective_status(force_probe=force_probe)
        return {
            "status": status,
            "offline_only": bool(intel.offline_only),
            "internet_reachable": False if intel.offline_only else (status == "online"),
            "auto_fallback_local": bool(intel.auto_fallback_local),
            "default_model": intel.default_model,
            "fallback_model": intel.fallback_model,
            "routing_mode": intel.routing_mode,
            "short_response_mode": bool(intel.short_response_mode),
            "response_style": intel.response_style,
            "fast_response_mode": bool(intel.fast_response_mode),
            "context_max_tokens": int(intel.context_max_tokens),
            "reasoning_effort": intel.reasoning_effort,
            "provider_priority": list(intel.provider_priority),
            "cloud_consent": {
                "history": bool(intel.cloud_consent_history),
                "documents": bool(intel.cloud_consent_documents),
                "source_code": bool(intel.cloud_consent_source_code),
            },
            "enabled_providers": {
                k: bool(v)
                for k, v in intel.enabled_providers.items()
                if k in {"google", "openai", "anthropic", "ollama"}
            },
            "task_routes": dict(intel.task_routes),
            "route_fallbacks": {k: list(v) for k, v in intel.route_fallbacks.items()},
            "route_reasoning": dict(intel.route_reasoning),
            "per_agent_models": dict(intel.per_agent_models),
        }
