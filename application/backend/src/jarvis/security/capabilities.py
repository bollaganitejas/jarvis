"""Tool capabilities, rate limiting, taint sink policies, and sensitive file allowlists (F043)."""

from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path

from jarvis.core.events import EventBus, EventType
from jarvis.security.types import Capability

TOOL_CAPABILITY_FLOOR: dict[str, set[Capability]] = {
    "file_read": {Capability.FILE_READ},
    "file_write": {Capability.FILE_WRITE},
    "apply_patch": {Capability.FILE_WRITE},
    "shell_exec": {Capability.SHELL_EXEC},
    "docker_shell_exec": {Capability.SHELL_EXEC, Capability.CODE_EXEC},
    "code_interpreter": {Capability.CODE_EXEC},
    "code_interpreter_docker": {Capability.CODE_EXEC},
    "repl": {Capability.CODE_EXEC},
    "web_search": {Capability.NETWORK},
    "http_request": {Capability.NETWORK},
    "browser": {Capability.BROWSER, Capability.NETWORK},
    "browser_axtree": {Capability.BROWSER, Capability.NETWORK},
    "memory_manage": {Capability.MEMORY_WRITE},
    "user_profile_manage": {Capability.MEMORY_WRITE},
    "channel_tools": {Capability.CHANNEL_SEND},
    "skill_manage": {Capability.SYSTEM_MODIFY},
    "proactive_tools": {Capability.PROACTIVE_ACTION},
}

_SENSITIVE_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    "credentials.json",
    "credentials.toml",
    "id_rsa",
    "id_ed25519",
    "shadow",
    "passwd",
}
_SENSITIVE_DIR_MARKERS = (".ssh", ".aws", ".gnupg", ".kube")


def is_sensitive_file(path: str | Path) -> bool:
    """Detect paths referencing private credentials or system auth secrets."""
    resolved = str(Path(path)).lower().replace("\\", "/")
    name = Path(path).name.lower()
    if name in _SENSITIVE_FILENAMES or name.endswith(".pem") or name.endswith(".key"):
        return True
    return any(
        f"/{marker}/" in f"/{resolved}/" or resolved.endswith(f"/{marker}")
        for marker in _SENSITIVE_DIR_MARKERS
    )


def validate_allowed_path(path: str | Path, allowed_dirs: list[str] | None = None) -> tuple[bool, str]:
    """Ensure target path is non-sensitive and within configured `allowed_dirs` if non-empty."""
    if is_sensitive_file(path):
        return False, f"Access denied to sensitive credential path: {path}"
    if not allowed_dirs:
        return True, ""
    target = Path(path).expanduser().resolve()
    for d in allowed_dirs:
        root = Path(d).expanduser().resolve()
        if target == root or root in target.parents:
            return True, ""
    return False, f"Path {path} is outside configured allowed_dirs"


class CapabilityPolicy:
    """Enforces canonical per-tool capabilities and agent grants."""

    def __init__(
        self,
        *,
        allowed_capabilities: set[Capability] | None = None,
        per_agent_grants: dict[str, set[Capability]] | None = None,
        bus: EventBus | None = None,
    ) -> None:
        self._allowed = set(allowed_capabilities) if allowed_capabilities is not None else set(Capability)
        self._per_agent = {k: set(v) for k, v in (per_agent_grants or {}).items()}
        self._bus = bus

    def required_capabilities(self, tool_name: str) -> set[Capability]:
        return set(TOOL_CAPABILITY_FLOOR.get(tool_name, set()))

    def check(self, tool_name: str, *, agent_id: str = "_default") -> tuple[bool, str]:
        required = self.required_capabilities(tool_name)
        grant = self._per_agent.get(agent_id, self._allowed)
        missing = required - grant
        if missing:
            missing_names = sorted(c.value for c in missing)
            msg = f"Capability denied for tool {tool_name!r}: missing {missing_names}"
            if self._bus:
                self._bus.publish(
                    EventType.CAPABILITY_DENIED,
                    {"tool": tool_name, "agent_id": agent_id, "missing": missing_names},
                )
            return False, msg
        return True, ""


class RateLimiter:
    """Thread-safe sliding-window per-key rate limiter."""

    def __init__(
        self,
        *,
        max_calls: int = 120,
        window_seconds: float = 60.0,
        bus: EventBus | None = None,
    ) -> None:
        self._max_calls = max(1, max_calls)
        self._window = max(1.0, window_seconds)
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.RLock()
        self._bus = bus

    def allow(self, key: str = "global") -> bool:
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            q = self._buckets.setdefault(key, deque())
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self._max_calls:
                if self._bus:
                    self._bus.publish(
                        EventType.RATE_LIMITED,
                        {"key": key, "limit": self._max_calls, "window_seconds": self._window},
                    )
                return False
            q.append(now)
            return True


SINK_POLICY: dict[str, set[str]] = {
    "shell_exec": {"untrusted_web", "external_webhook", "external_connector"},
    "file_write": {"untrusted_web"},
    "http_request": {"secret_vault"},
}


class TaintTracker:
    """Tracks untrusted or sensitive data labels against dangerous tool sinks."""

    def __init__(self) -> None:
        self._labels: set[str] = set()

    def mark(self, label: str) -> None:
        self._labels.add(label)

    def has_taint(self) -> bool:
        return bool(self._labels)

    def check_sink(self, tool_name: str) -> tuple[bool, str]:
        blocked_labels = SINK_POLICY.get(tool_name, set()) & self._labels
        if blocked_labels:
            return (
                False,
                f"Taint policy blocked tool {tool_name!r} due to labels {sorted(blocked_labels)}",
            )
        return True, ""

    def clear(self) -> None:
        self._labels.clear()
