"""Opt-in anonymous telemetry & leaderboard submission with strict PII allowlisting (F012)."""

from __future__ import annotations

import json
import platform
import time
from pathlib import Path
from typing import Any

import httpx

from jarvis.core.config import AnalyticsConfig
from jarvis.security.scanners import SecretScanner
from jarvis.security.ssrf import SSRFError, safe_http_request

ANALYTICS_ALLOWLIST = frozenset(
    {
        "event",
        "version",
        "os",
        "arch",
        "hardware_tier",
        "local_ratio",
        "benchmark",
        "accuracy",
        "throughput_tok_per_sec",
        "timestamp",
    }
)


def _scrub_value(val: Any) -> Any:
    if isinstance(val, (int, float, bool)) or val is None:
        return val
    text = str(val)
    result = SecretScanner().scan(text)
    if result.findings:
        return "[REDACTED]"
    return text[:120]


def sanitize_analytics_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep strictly allowlisted non-PII scalar keys and scrub secret/PII substrings."""
    cleaned: dict[str, Any] = {}
    for k, v in payload.items():
        if k in ANALYTICS_ALLOWLIST:
            cleaned[k] = _scrub_value(v)
    cleaned.setdefault("os", platform.system())
    cleaned.setdefault("arch", platform.machine())
    cleaned.setdefault("timestamp", int(time.time()))
    return cleaned


class AnalyticsService:
    """Manages opt-in anonymous analytics & leaderboard state cleanly (disabled by default)."""

    def __init__(
        self,
        *,
        home: Path,
        config: AnalyticsConfig,
        connectivity: Any = None,
    ) -> None:
        self._home = home
        self._config = config
        self._connectivity = connectivity
        self._state_path = home / "analytics_state.json"

    def _read_state(self) -> dict[str, Any]:
        default = {
            "enabled": bool(self._config.enabled),
            "leaderboard_enabled": bool(self._config.leaderboard_enabled),
            "updated_at": None,
        }
        if not self._state_path.is_file():
            return default
        try:
            loaded = json.loads(self._state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                default.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
        return default

    def status(self) -> dict[str, Any]:
        st = self._read_state()
        return {
            "enabled": bool(st["enabled"]),
            "leaderboard_enabled": bool(st["leaderboard_enabled"]),
            "remote_configured": bool(self._config.host and self._config.key),
            "updated_at": st.get("updated_at"),
            "allowlisted_fields": sorted(ANALYTICS_ALLOWLIST),
        }

    def set_consent(self, *, enabled: bool, leaderboard_enabled: bool | None = None) -> dict[str, Any]:
        st = self._read_state()
        st["enabled"] = bool(enabled)
        if leaderboard_enabled is not None:
            st["leaderboard_enabled"] = bool(leaderboard_enabled)
        st["updated_at"] = time.time()
        self._state_path.write_text(json.dumps(st, indent=2), encoding="utf-8")
        return self.status()

    def submit_event(
        self,
        event: str,
        payload: dict[str, Any] | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        if self._connectivity is not None and self._connectivity.offline_only:
            return {"sent": False, "reason": "offline_mode"}
        st = self.status()
        if not st["enabled"]:
            return {"sent": False, "reason": "disabled_opt_out"}

        sanitized = sanitize_analytics_payload({"event": event, **(payload or {})})
        if not self._config.host or not self._config.key:
            return {"sent": False, "reason": "remote_endpoint_unconfigured", "payload": sanitized}

        url = self._config.host.rstrip("/") + "/capture/"
        try:
            resp = safe_http_request(
                "POST",
                url,
                headers={"Content-Type": "application/json"},
                json={"api_key": self._config.key, "event": event, "properties": sanitized},
                transport=transport,
                timeout=8.0,
            )
            resp.raise_for_status()
            return {"sent": True, "payload": sanitized}
        except (SSRFError, httpx.HTTPError) as exc:
            return {"sent": False, "reason": str(exc), "payload": sanitized}
