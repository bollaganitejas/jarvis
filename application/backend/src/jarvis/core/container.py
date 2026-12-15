"""Unified single composition root (RuntimeContainer) for Jarvis."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from jarvis.core.config import JarvisConfig, load_config
from jarvis.core.credentials import CredentialStore
from jarvis.core.events import EventBus
from jarvis.core.hardware import detect_hardware
from jarvis.core.paths import ensure_home_structure, get_jarvis_home
from jarvis.core.types import HardwareInfo

logger = logging.getLogger(__name__)


class RuntimeContainer:
    """Central runtime dependency container shared across API, CLI, and workers.

    Eliminates upstream's split between `SystemBuilder` and `jarvis serve` so
    guardrails, telemetry, sessions, tools, and persistence share one lifecycle.
    """

    def __init__(
        self,
        *,
        config: JarvisConfig | None = None,
        home: Path | None = None,
        record_event_history: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self.home = Path(home) if home is not None else get_jarvis_home(create=True)
        ensure_home_structure(self.home)
        self.config = config if config is not None else load_config()
        self.bus = EventBus(record_history=record_event_history)
        self.credentials = CredentialStore(self.home / "credentials.json")
        self._hardware: HardwareInfo | None = None
        self._close_callbacks: list[Any] = []

        # Populated as subsystems wire into the container
        self.db_manager: Any = None
        self.audit_logger: Any = None
        self.guardrails: Any = None
        self.capability_policy: Any = None
        self.rate_limiter: Any = None
        self.approval_store: Any = None
        self.telemetry_store: Any = None
        self.trace_store: Any = None
        self.memory_store: Any = None
        self.fact_store: Any = None
        self.knowledge_store: Any = None
        self.ingestion_pipeline: Any = None
        self.sync_engine: Any = None
        self.hybrid_search: Any = None
        self.knowledge_service: Any = None
        self.project_cache: Any = None
        self.desktop_service: Any = None
        self.session_store: Any = None
        self.tool_executor: Any = None
        self.skill_manager: Any = None
        self.prompt_builder: Any = None
        self.connectivity: Any = None
        self.model_router: Any = None
        self.voice_controller: Any = None
        self.plugin_manager: Any = None
        self.notification_service: Any = None
        self.proactive_service: Any = None
        self.diagnostics_service: Any = None
        self.digital_twin: Any = None
        self.research_service: Any = None
        self.security_research: Any = None
        self.pipeline: Any = None
        self.agent_manager: Any = None
        self.specialist_coordinator: Any = None
        self.agent_executor: Any = None
        self.agent_scheduler: Any = None
        self.task_scheduler: Any = None
        self.orchestrator: Any = None
        self.channel_gateway: Any = None
        self.learning_orchestrator: Any = None
        self.optimizer_store: Any = None
        self.personal_synthesizer: Any = None
        self.eval_runner: Any = None
        self.mining_sidecar: Any = None
        self.digest_store: Any = None
        self.analytics_service: Any = None
        self.agent_factory: Any = None

    @property
    def hardware(self) -> HardwareInfo:
        if self._hardware is None:
            self._hardware = detect_hardware()
        return self._hardware

    def register_cleanup(self, fn: Any) -> None:
        with self._lock:
            self._close_callbacks.append(fn)

    def close(self) -> None:
        """Close registered databases, schedulers, and background workers cleanly."""
        with self._lock:
            callbacks = list(reversed(self._close_callbacks))
            self._close_callbacks.clear()
        for fn in callbacks:
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Cleanup callback failed cleanly: %s", exc)
