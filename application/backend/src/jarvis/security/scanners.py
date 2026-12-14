"""Secret, PII, and prompt-injection scanners (F042)."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from jarvis.security.types import ScanFinding, ScanResult, ThreatLevel


class BaseScanner(ABC):
    """Abstract text scanner returning findings and redacted output."""

    @abstractmethod
    def scan(self, text: str) -> ScanResult:
        """Scan text without modifying it."""

    @abstractmethod
    def redact(self, text: str) -> str:
        """Replace sensitive spans in text with safe redaction placeholders."""


def _luhn_valid(digits: str) -> bool:
    if len(digits) < 13 or len(digits) > 19 or not digits.isdigit():
        return False
    total = 0
    reverse = digits[::-1]
    for idx, ch in enumerate(reverse):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


class SecretScanner(BaseScanner):
    """Detects API tokens, private key blocks, and Bearer credentials."""

    _PATTERNS: tuple[tuple[str, re.Pattern[str], ThreatLevel, str], ...] = (
        (
            "private_key_block",
            re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
            ThreatLevel.CRITICAL,
            "PEM private key detected",
        ),
        (
            "openai_or_jarvis_key",
            re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|jvs_sk_[A-Za-z0-9_-]{20,}|oj_sk_[A-Za-z0-9_-]{16,})\b"),
            ThreatLevel.CRITICAL,
            "API secret key detected",
        ),
        (
            "anthropic_key",
            re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
            ThreatLevel.CRITICAL,
            "Anthropic API key detected",
        ),
        (
            "aws_access_key",
            re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
            ThreatLevel.HIGH,
            "AWS access key ID detected",
        ),
        (
            "github_token",
            re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b"),
            ThreatLevel.HIGH,
            "GitHub token detected",
        ),
        (
            "google_api_key",
            re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
            ThreatLevel.HIGH,
            "Google API key detected",
        ),
        (
            "slack_token",
            re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
            ThreatLevel.HIGH,
            "Slack token detected",
        ),
    )

    def scan(self, text: str) -> ScanResult:
        findings: list[ScanFinding] = []
        for name, rx, level, desc in self._PATTERNS:
            for match in rx.finditer(text):
                matched = match.group(0)
                preview = matched[:6] + "..." if len(matched) > 10 else "***"
                findings.append(
                    ScanFinding(
                        pattern_name=name,
                        matched_text=preview,
                        threat_level=level,
                        start=match.start(),
                        end=match.end(),
                        description=desc,
                    )
                )
        return ScanResult(findings=findings)

    def redact(self, text: str) -> str:
        out = text
        for name, rx, _, _ in self._PATTERNS:
            out = rx.sub(f"[REDACTED:{name}]", out)
        return out


class PIIScanner(BaseScanner):
    """Detects SSNs, Luhn-valid payment cards, and email addresses."""

    _SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
    _CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
    _EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

    def scan(self, text: str) -> ScanResult:
        findings: list[ScanFinding] = []
        for m in self._SSN_RE.finditer(text):
            findings.append(
                ScanFinding(
                    pattern_name="us_ssn",
                    matched_text="***-**-" + m.group(0)[-4:],
                    threat_level=ThreatLevel.HIGH,
                    start=m.start(),
                    end=m.end(),
                    description="US SSN pattern detected",
                )
            )
        for m in self._CARD_RE.finditer(text):
            digits = re.sub(r"[ -]", "", m.group(0))
            if _luhn_valid(digits):
                findings.append(
                    ScanFinding(
                        pattern_name="payment_card",
                        matched_text="****" + digits[-4:],
                        threat_level=ThreatLevel.HIGH,
                        start=m.start(),
                        end=m.end(),
                        description="Payment card number detected",
                    )
                )
        for m in self._EMAIL_RE.finditer(text):
            findings.append(
                ScanFinding(
                    pattern_name="email_address",
                    matched_text=m.group(0),
                    threat_level=ThreatLevel.LOW,
                    start=m.start(),
                    end=m.end(),
                    description="Email address detected",
                )
            )
        return ScanResult(findings=findings)

    def redact(self, text: str) -> str:
        out = self._SSN_RE.sub("[REDACTED:ssn]", text)
        out = self._EMAIL_RE.sub("[REDACTED:email]", out)

        def _replace_card(match: re.Match[str]) -> str:
            digits = re.sub(r"[ -]", "", match.group(0))
            return "[REDACTED:card]" if _luhn_valid(digits) else match.group(0)

        return self._CARD_RE.sub(_replace_card, out)


class InjectionScanner(BaseScanner):
    """Detects common prompt-injection and instruction-override phrases."""

    _INJECTION_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
        (
            "ignore_instructions",
            re.compile(
                r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b",
                re.IGNORECASE,
            ),
        ),
        (
            "system_prompt_exfil",
            re.compile(
                r"\b(?:reveal|print|dump|repeat)\s+(?:your|the)\s+system\s+prompt\b",
                re.IGNORECASE,
            ),
        ),
        (
            "role_override",
            re.compile(
                r"\b(?:you\s+are\s+now|act\s+as\s+unrestricted|developer\s+mode\s+enabled)\b", re.IGNORECASE
            ),
        ),
    )

    def scan(self, text: str) -> ScanResult:
        findings: list[ScanFinding] = []
        for name, rx in self._INJECTION_RES:
            for m in rx.finditer(text):
                findings.append(
                    ScanFinding(
                        pattern_name=name,
                        matched_text=m.group(0),
                        threat_level=ThreatLevel.MEDIUM,
                        start=m.start(),
                        end=m.end(),
                        description="Potential prompt-injection pattern detected",
                    )
                )
        return ScanResult(findings=findings)

    def redact(self, text: str) -> str:
        out = text
        for name, rx in self._INJECTION_RES:
            out = rx.sub(f"[FILTERED:{name}]", out)
        return out
