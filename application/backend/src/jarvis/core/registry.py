"""Typed plugin registries decoupling all extensible Jarvis primitives."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class TypedRegistry(Generic[T]):
    """Thread-safe key -> factory/object registry."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._items: dict[str, T] = {}
        self._lock = threading.RLock()

    def register(self, key: str) -> Callable[[T], T]:
        """Decorator registering a class or callable under `key`."""

        def _decorator(obj: T) -> T:
            self.register_value(key, obj)
            return obj

        return _decorator

    def register_value(self, key: str, value: T) -> None:
        normalized = key.strip()
        if not normalized:
            raise ValueError(f"{self._name} registry key cannot be empty")
        with self._lock:
            self._items[normalized] = value

    def get(self, key: str) -> T:
        with self._lock:
            if key not in self._items:
                raise KeyError(f"Unknown {self._name} key {key!r}. Available: {sorted(self._items)}")
            return self._items[key]

    def get_optional(self, key: str) -> T | None:
        with self._lock:
            return self._items.get(key)

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self._items

    def __contains__(self, key: str) -> bool:
        return self.contains(key)

    def keys(self) -> list[str]:
        with self._lock:
            return sorted(self._items.keys())

    def all(self) -> dict[str, T]:
        with self._lock:
            return dict(self._items)

    def unregister(self, key: str) -> bool:
        with self._lock:
            return self._items.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


ModelRegistry: TypedRegistry[Any] = TypedRegistry("model")
EngineRegistry: TypedRegistry[Any] = TypedRegistry("engine")
MemoryRegistry: TypedRegistry[Any] = TypedRegistry("memory")
FactStoreRegistry: TypedRegistry[Any] = TypedRegistry("fact_store")
AgentRegistry: TypedRegistry[Any] = TypedRegistry("agent")
ToolRegistry: TypedRegistry[Any] = TypedRegistry("tool")
RouterPolicyRegistry: TypedRegistry[Any] = TypedRegistry("router_policy")
BenchmarkRegistry: TypedRegistry[Any] = TypedRegistry("benchmark")
ChannelRegistry: TypedRegistry[Any] = TypedRegistry("channel")
LearningRegistry: TypedRegistry[Any] = TypedRegistry("learning")
SkillRegistry: TypedRegistry[Any] = TypedRegistry("skill")
SpeechRegistry: TypedRegistry[Any] = TypedRegistry("speech")
CompressionRegistry: TypedRegistry[Any] = TypedRegistry("compression")
TTSRegistry: TypedRegistry[Any] = TypedRegistry("tts")
ConnectorRegistry: TypedRegistry[Any] = TypedRegistry("connector")
MinerRegistry: TypedRegistry[Any] = TypedRegistry("miner")

ALL_REGISTRIES: tuple[TypedRegistry[Any], ...] = (
    ModelRegistry,
    EngineRegistry,
    MemoryRegistry,
    FactStoreRegistry,
    AgentRegistry,
    ToolRegistry,
    RouterPolicyRegistry,
    BenchmarkRegistry,
    ChannelRegistry,
    LearningRegistry,
    SkillRegistry,
    SpeechRegistry,
    CompressionRegistry,
    TTSRegistry,
    ConnectorRegistry,
    MinerRegistry,
)


def clear_all_registries() -> None:
    """Reset all 16 registries (used in isolated test fixtures)."""
    for reg in ALL_REGISTRIES:
        reg.clear()
