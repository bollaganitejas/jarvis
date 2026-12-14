"""Security domain types, threat taxonomy, capabilities, and scan models."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum


class ThreatLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RedactionMode(StrEnum):
    WARN = "warn"
    REDACT = "redact"
    BLOCK = "block"


class SecurityEventType(StrEnum):
    SCAN = "security_scan"
    ALERT = "security_alert"
    BLOCK = "security_block"
    CAPABILITY_DENIED = "capability_denied"
    RATE_LIMITED = "rate_limited"
    TOOL_EXECUTION = "tool_execution"


class Capability(StrEnum):
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    SHELL_EXEC = "shell_exec"
    NETWORK = "network"
    BROWSER = "browser"
    CODE_EXEC = "code_exec"
    MEMORY_WRITE = "memory_write"
    CHANNEL_SEND = "channel_send"
    SYSTEM_MODIFY = "system_modify"
    PROACTIVE_ACTION = "proactive_action"


@dataclass(slots=True)
class ScanFinding:
    pattern_name: str
    matched_text: str
    threat_level: ThreatLevel
    start: int
    end: int
    description: str


@dataclass(slots=True)
class ScanResult:
    findings: list[ScanFinding] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return len(self.findings) == 0


@dataclass(slots=True)
class SecurityEvent:
    event_type: SecurityEventType
    findings: list[ScanFinding] = field(default_factory=list)
    content_preview: str = ""
    action_taken: str = ""
    timestamp: float = field(default_factory=time.time)
