"""Bounded background voice processing worker protecting 8 GB Windows RAM from audio spikes."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any


class VoiceResourceLimitError(RuntimeError):
    """Raised when incoming audio exceeds memory or queue limits safely."""


class BackgroundVoiceWorker:
    """Daemon worker handling speech jobs in a bounded queue with strict byte & concurrency limits."""

    def __init__(
        self,
        *,
        max_queue_size: int = 4,
        max_audio_bytes: int = 2 * 1024 * 1024,
    ) -> None:
        self._max_queue_size = max(1, int(max_queue_size))
        self._max_audio_bytes = max(16 * 1024, int(max_audio_bytes))
        self._queue: queue.Queue[tuple[Callable[[], dict[str, Any]], Future[dict[str, Any]]] | None] = (
            queue.Queue(maxsize=self._max_queue_size)
        )
        self._exec_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.Lock()
        self._processed = 0
        self._dropped = 0
        self._last_error = ""

    def start(self) -> None:
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="jarvis-voice-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._state_lock:
            th = self._thread
        if th is not None and th.is_alive():
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            th.join(timeout=timeout)
        with self._state_lock:
            self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                self._queue.task_done()
                break
            fn, fut = item
            try:
                with self._exec_lock:
                    result = fn()
                if not fut.done():
                    fut.set_result(result)
                with self._state_lock:
                    self._processed += 1
            except Exception as exc:  # noqa: BLE001
                with self._state_lock:
                    self._last_error = str(exc)
                if not fut.done():
                    fut.set_exception(exc)
            finally:
                self._queue.task_done()

    def validate_audio_size(self, audio_bytes: bytes) -> None:
        if len(audio_bytes) > self._max_audio_bytes:
            with self._state_lock:
                self._dropped += 1
            raise VoiceResourceLimitError(
                f"Audio clip ({len(audio_bytes)} bytes) exceeds max safe buffer "
                f"limit ({self._max_audio_bytes} bytes)."
            )

    def submit(
        self,
        task_fn: Callable[[], dict[str, Any]],
        *,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """Run a voice audio task through the resource-bounded background worker."""
        self.start()
        fut: Future[dict[str, Any]] = Future()
        try:
            self._queue.put_nowait((task_fn, fut))
        except queue.Full as exc:
            with self._state_lock:
                self._dropped += 1
            raise VoiceResourceLimitError(
                f"Voice background queue is full (max_queue={self._max_queue_size}); "
                "try again after active speech recognition completes."
            ) from exc
        return fut.result(timeout=timeout)

    def stats(self) -> dict[str, Any]:
        with self._state_lock:
            running = self._thread is not None and self._thread.is_alive()
            return {
                "running": running,
                "queued": self._queue.qsize(),
                "max_queue_size": self._max_queue_size,
                "max_audio_bytes": self._max_audio_bytes,
                "max_concurrent_jobs": 1,
                "processed_count": self._processed,
                "dropped_count": self._dropped,
                "last_error": self._last_error,
            }
