"""GuardrailsEngine enforcing WARN, REDACT, or BLOCK uniformly across all paths (F042)."""

from __future__ import annotations

from collections.abc import Sequence

from jarvis.core.events import EventBus, EventType
from jarvis.core.types import Message
from jarvis.security.scanners import BaseScanner, InjectionScanner, PIIScanner, SecretScanner
from jarvis.security.types import RedactionMode, ScanResult


class SecurityBlockError(RuntimeError):
    """Raised when GuardrailsEngine runs in BLOCK mode and finds prohibited content."""


class GuardrailsEngine:
    """Scans and optionally redacts/blocks messages before and after inference."""

    def __init__(
        self,
        *,
        scanners: list[BaseScanner] | None = None,
        mode: RedactionMode = RedactionMode.REDACT,
        scan_input: bool = True,
        scan_output: bool = True,
        bus: EventBus | None = None,
    ) -> None:
        self._scanners: list[BaseScanner] = (
            list(scanners) if scanners is not None else [SecretScanner(), PIIScanner(), InjectionScanner()]
        )
        self._mode = mode
        self._scan_input = scan_input
        self._scan_output = scan_output
        self._bus = bus

    @property
    def mode(self) -> RedactionMode:
        return self._mode

    def scan_text(self, text: str) -> ScanResult:
        merged = ScanResult()
        for scanner in self._scanners:
            res = scanner.scan(text)
            merged.findings.extend(res.findings)
        return merged

    def redact_text(self, text: str) -> str:
        out = text
        for scanner in self._scanners:
            out = scanner.redact(out)
        return out

    def check_text(self, text: str, *, direction: str = "input") -> str:
        if not text:
            return text
        result = self.scan_text(text)
        if result.clean:
            if self._bus:
                self._bus.publish(
                    EventType.SECURITY_SCAN,
                    {"direction": direction, "clean": True, "findings": []},
                )
            return text

        finding_dicts = [
            {
                "pattern": f.pattern_name,
                "threat": f.threat_level.value,
                "description": f.description,
            }
            for f in result.findings
        ]
        if self._mode == RedactionMode.BLOCK:
            if self._bus:
                self._bus.publish(
                    EventType.SECURITY_BLOCK,
                    {"direction": direction, "findings": finding_dicts, "mode": "block"},
                )
            raise SecurityBlockError(
                f"Security guardrail blocked {direction}: {len(result.findings)} finding(s)"
            )

        if self._bus:
            self._bus.publish(
                EventType.SECURITY_ALERT,
                {"direction": direction, "findings": finding_dicts, "mode": self._mode.value},
            )
        if self._mode == RedactionMode.REDACT:
            return self.redact_text(text)
        return text

    def prepare_messages(self, messages: Sequence[Message]) -> list[Message]:
        """Scan inputs while preserving `images`, `tool_calls`, and `metadata` intact."""
        if not self._scan_input:
            return list(messages)
        prepared: list[Message] = []
        for msg in messages:
            new_content = self.check_text(msg.content, direction="input") if msg.content else msg.content
            prepared.append(
                Message(
                    role=msg.role,
                    content=new_content,
                    name=msg.name,
                    tool_calls=list(msg.tool_calls),
                    tool_call_id=msg.tool_call_id,
                    metadata=dict(msg.metadata),
                    images=list(msg.images),
                )
            )
        return prepared

    def inspect_output(self, content: str) -> str:
        if not self._scan_output or not content:
            return content
        return self.check_text(content, direction="output")
