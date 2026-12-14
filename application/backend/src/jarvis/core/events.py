"""In-process publish/subscribe EventBus connecting runtime subsystems (F040)."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)


class EventType(StrEnum):
    """Canonical lifecycle events published onto the EventBus."""

    INFERENCE_START = "inference.start"
    INFERENCE_END = "inference.end"
    TRACE_COMPLETE = "trace.complete"
    MEMORY_STORE = "memory.store"
    MEMORY_RETRIEVE = "memory.retrieve"
    SECURITY_SCAN = "security.scan"
    SECURITY_ALERT = "security.alert"
    SECURITY_BLOCK = "security.block"
    CAPABILITY_DENIED = "security.capability_denied"
    RATE_LIMITED = "security.rate_limited"
    TOOL_CALL_START = "tool.call.start"
    TOOL_CALL_END = "tool.call.end"
    APPROVAL_REQUIRED = "approval.required"
    APPROVAL_RESOLVED = "approval.resolved"
    AGENT_STATUS = "agent.status"
    AGENT_TICK = "agent.tick"
    CONNECTOR_SYNC = "connector.sync"
    LEARNING_RUN = "learning.run"
    RUNTIME_MODE_CHANGED = "runtime.mode_changed"
    MODEL_ROUTED = "model.routed"
    VOICE_EVENT = "voice.event"
    PLUGIN_EXECUTED = "plugin.executed"
    NOTIFICATION = "notification.created"
    SECURITY_FINDING = "security.finding"


@dataclass(frozen=True, slots=True)
class Event:
    """Immutable event emitted via EventBus."""

    event_type: EventType
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


EventHandler = Callable[[Event], None]


class EventBus:
    """Thread-safe synchronous event bus with optional bounded history."""

    def __init__(self, *, record_history: bool = False, max_history: int = 500) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[EventType, list[EventHandler]] = {}
        self._wildcard_subscribers: list[EventHandler] = []
        self._record_history = record_history
        self._history: deque[Event] = deque(maxlen=max_history)
        self._tls = threading.local()

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers.setdefault(event_type, [])
            if handler not in handlers:
                handlers.append(handler)

    def subscribe_all(self, handler: EventHandler) -> None:
        with self._lock:
            if handler not in self._wildcard_subscribers:
                self._wildcard_subscribers.append(handler)

    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers.get(event_type)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def unsubscribe_all(self, handler: EventHandler) -> None:
        with self._lock:
            if handler in self._wildcard_subscribers:
                self._wildcard_subscribers.remove(handler)

    def publish(self, event_type: EventType, data: dict[str, Any] | None = None) -> Event:
        event = Event(event_type=event_type, data=dict(data or {}))
        with self._lock:
            if self._record_history:
                self._history.append(event)

        queue: deque[Event] | None = getattr(self._tls, "pending", None)
        if queue is None:
            queue = deque()
            self._tls.pending = queue

        if getattr(self._tls, "dispatching", False):
            # Enqueue re-entrant events breadth-first so causal event order is preserved.
            queue.append(event)
            return event

        self._tls.dispatching = True
        queue.append(event)
        try:
            while queue:
                current = queue.popleft()
                with self._lock:
                    targets = list(self._subscribers.get(current.event_type, [])) + list(
                        self._wildcard_subscribers
                    )
                for handler in targets:
                    try:
                        handler(current)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("EventBus listener failed for %s: %s", current.event_type.value, exc)
        finally:
            self._tls.dispatching = False
        return event

    def history(self, *, limit: int = 100) -> list[Event]:
        with self._lock:
            items = list(self._history)
        return items[-limit:]

    def clear(self) -> None:
        with self._lock:
            self._subscribers.clear()
            self._wildcard_subscribers.clear()
            self._history.clear()
