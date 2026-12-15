"""Local hardware resource guard: single large model eviction, concurrency limit & CPU fallback."""

from __future__ import annotations

import asyncio
import threading
import time
import weakref
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from jarvis.core.hardware import detect_hardware, detect_live_resources
from jarvis.core.types import HardwareInfo
from jarvis.engines.base import EngineConnectionError

_GPU_OOM_MARKERS = (
    "out of memory",
    "cuda",
    "vram",
    "unable to allocate",
    "ggml_backend_cuda",
    "requires more system memory",
    "metal",
)


def is_gpu_oom_error(exc: Exception) -> bool:
    """Return True if an Ollama failure looks like a GPU/VRAM memory exhaustion fault."""
    msg = str(exc).lower()
    return any(marker in msg for marker in _GPU_OOM_MARKERS)


class LocalInferenceGuard:
    """Enforces safe inference concurrency and single-model residency on constrained hardware."""

    def __init__(
        self,
        *,
        hardware: HardwareInfo | None = None,
        max_concurrent: int = 1,
        single_model_guard: bool = True,
        allow_cpu_fallback: bool = True,
        acquire_timeout: float = 30.0,
    ) -> None:
        self._hardware = hardware or detect_hardware()
        self._max_concurrent = max(1, int(max_concurrent))
        self._single_model_guard = bool(single_model_guard)
        self._allow_cpu_fallback = bool(allow_cpu_fallback)
        self._acquire_timeout = max(0.5, float(acquire_timeout))
        self._sync_sem = threading.BoundedSemaphore(self._max_concurrent)
        self._state_lock = threading.Lock()
        self._active_model: str = ""
        self._last_used_at: float = 0.0
        self._in_use: bool = False
        self._async_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent

    @property
    def active_model(self) -> str:
        with self._state_lock:
            return self._active_model

    def decide_compute_device(self) -> tuple[bool, str]:
        """Return `(force_cpu, reason)` based on host GPU hardware & live VRAM saturation."""
        gpu = self._hardware.gpu
        if gpu is None or gpu.vram_gb <= 0:
            return True, "no_gpu"
        if self._allow_cpu_fallback and gpu.vendor == "nvidia":
            live = detect_live_resources(include_gpu=True)
            used = live.get("gpu_vram_used_gb")
            if used is not None and (gpu.vram_gb - float(used)) < 0.7:
                return True, "vram_exhausted"
        return False, "gpu"

    def prepare_model(self, engine: Any, target_model: str) -> list[str]:
        """Evict previously loaded local models before switching on 8 GB RAM / 4 GB VRAM systems."""
        if not self._single_model_guard:
            with self._state_lock:
                self._active_model = target_model
            return []

        evicted: list[str] = []
        to_unload: set[str] = set()
        with self._state_lock:
            if self._active_model and self._active_model != target_model:
                to_unload.add(self._active_model)
            self._active_model = target_model
            self._last_used_at = time.monotonic()

        running_fn = getattr(engine, "running_models", None)
        if callable(running_fn):
            try:
                for item in running_fn():
                    name = str(item.get("name") or "") if isinstance(item, dict) else ""
                    if name and name != target_model:
                        to_unload.add(name)
            except Exception:  # noqa: BLE001
                pass

        unload_fn = getattr(engine, "unload_model", None)
        if callable(unload_fn):
            for prev in sorted(to_unload):
                try:
                    if unload_fn(prev):
                        evicted.append(prev)
                except Exception:  # noqa: BLE001
                    pass
        return evicted

    @contextmanager
    def acquire_sync(self) -> Iterator[None]:
        """Acquire a synchronous local inference concurrency slot cleanly with timeout."""
        acquired = self._sync_sem.acquire(timeout=self._acquire_timeout)
        if not acquired:
            raise EngineConnectionError(
                f"Local inference busy (max_concurrent={self._max_concurrent}); "
                f"timed out after {self._acquire_timeout}s."
            )
        with self._state_lock:
            self._in_use = True
            self._last_used_at = time.monotonic()
        try:
            yield
        finally:
            with self._state_lock:
                self._in_use = False
                self._last_used_at = time.monotonic()
            self._sync_sem.release()

    @asynccontextmanager
    async def acquire_async(self) -> AsyncIterator[None]:
        """Acquire an async local inference concurrency slot cleanly without blocking the event loop."""
        loop = asyncio.get_running_loop()
        with self._state_lock:
            sem = self._async_locks.get(loop)
            if sem is None:
                sem = asyncio.Semaphore(self._max_concurrent)
                self._async_locks[loop] = sem
        try:
            await asyncio.wait_for(sem.acquire(), timeout=self._acquire_timeout)
        except TimeoutError as exc:
            raise EngineConnectionError(
                f"Local inference queue busy (max_concurrent={self._max_concurrent}); "
                f"timed out after {self._acquire_timeout}s."
            ) from exc
        with self._state_lock:
            self._in_use = True
            self._last_used_at = time.monotonic()
        try:
            yield
        finally:
            with self._state_lock:
                self._in_use = False
                self._last_used_at = time.monotonic()
            sem.release()

    def reclaim_if_needed(
        self,
        engine: Any,
        *,
        idle_seconds: float = 120.0,
        min_free_ram_gb: float = 1.1,
    ) -> list[str]:
        """Unload idle local models after idle timeout or under critical RAM pressure."""
        if engine is None:
            return []
        with self._state_lock:
            if self._in_use:
                return []
            last_used = self._last_used_at
        live = detect_live_resources(include_gpu=False)
        ram_avail = live.get("ram_available_gb")
        low_ram = isinstance(ram_avail, (int, float)) and float(ram_avail) < float(min_free_ram_gb)
        idle_expired = last_used > 0 and (time.monotonic() - last_used) >= max(5.0, float(idle_seconds))
        if not (low_ram or idle_expired):
            return []

        unloaded: list[str] = []
        running_fn = getattr(engine, "running_models", None)
        unload_fn = getattr(engine, "unload_model", None)
        if not (callable(running_fn) and callable(unload_fn)):
            return []
        try:
            for item in running_fn() or []:
                name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
                if name and unload_fn(name):
                    unloaded.append(name)
        except Exception:  # noqa: BLE001
            return unloaded
        if unloaded:
            with self._state_lock:
                if self._active_model in unloaded:
                    self._active_model = ""
        return unloaded
