"""Host privacy and non-invasive application data-boundary diagnostics (F046)."""

from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.credentials import CLOUD_KEY_ENV_MAP
from jarvis.security.auth import is_loopback_host


@dataclass(slots=True)
class BoundaryFinding:
    title: str
    status: str  # fail | warn | info
    potential_data_path: str
    recommendation: str
    location: str = ""


@dataclass(slots=True)
class DataBoundaryReport:
    verdict: str
    findings: list[BoundaryFinding] = field(default_factory=list)

    def summary(self) -> dict[str, int]:
        counts = {"fail": 0, "warn": 0, "info": 0}
        for f in self.findings:
            if f.status in counts:
                counts[f.status] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "summary": self.summary(),
            "findings": [
                {
                    "title": f.title,
                    "status": f.status,
                    "potential_data_path": f.potential_data_path,
                    "recommendation": f.recommendation,
                    "location": f.location,
                }
                for f in self.findings
            ],
        }


def build_data_boundary_report(config: JarvisConfig, home: Path) -> DataBoundaryReport:
    """Audit config/network/credential boundary posture without reading private user files."""
    findings: list[BoundaryFinding] = []

    if not is_loopback_host(config.server.host) and not config.server.auth.api_key:
        findings.append(
            BoundaryFinding(
                title="Unauthenticated non-loopback server bind",
                status="fail",
                potential_data_path=f"{config.server.host}:{config.server.port}",
                recommendation="Set JARVIS_API_KEY or bind 127.0.0.1.",
                location="[server].host",
            )
        )
    elif is_loopback_host(config.server.host):
        findings.append(
            BoundaryFinding(
                title="Server bound to loopback",
                status="info",
                potential_data_path=f"{config.server.host}:{config.server.port}",
                recommendation="Local-only listener preserved.",
                location="[server].host",
            )
        )

    for provider, envs in CLOUD_KEY_ENV_MAP.items():
        if any(os.environ.get(e, "").strip() for e in envs):
            findings.append(
                BoundaryFinding(
                    title=f"Cloud provider key active ({provider})",
                    status="info",
                    potential_data_path="External HTTPS inference API",
                    recommendation="Ensure guardrails remain in redact/block mode for sensitive prompts.",
                    location=", ".join(envs),
                )
            )

    if config.security.guardrail_mode == "warn" and config.intelligence.provider != "ollama":
        findings.append(
            BoundaryFinding(
                title="Non-blocking guardrails with non-local provider",
                status="warn",
                potential_data_path="Cloud prompts/outputs",
                recommendation="Set [security].guardrail_mode = 'redact' or 'block'.",
                location="[security].guardrail_mode",
            )
        )

    cred_path = home / "credentials.json"
    if cred_path.exists() and os.name != "nt":
        mode = cred_path.stat().st_mode & 0o777
        if mode & 0o077:
            findings.append(
                BoundaryFinding(
                    title="Overly permissive credentials file",
                    status="fail",
                    potential_data_path="~/.jarvis/credentials.json",
                    recommendation="Restrict permissions with `chmod 600`.",
                    location=f"mode={mode:03o}",
                )
            )

    verdict = (
        "fail"
        if any(f.status == "fail" for f in findings)
        else ("warn" if any(f.status == "warn" for f in findings) else "ok")
    )
    return DataBoundaryReport(verdict=verdict, findings=findings)


class PrivacyScanner:
    """Host posture checks mirroring `jarvis scan`."""

    def run_all(self, home: Path) -> list[dict[str, str]]:
        results: list[dict[str, str]] = []
        results.append(self._check_home_sync_risk(home))
        results.append(self._check_encryption_posture())
        return results

    @staticmethod
    def _check_home_sync_risk(home: Path) -> dict[str, str]:
        resolved = str(home.expanduser().resolve()).lower()
        for cloud_dir in ("onedrive", "dropbox", "google drive", "icloud"):
            if cloud_dir in resolved:
                return {
                    "name": "Cloud Sync Scope",
                    "status": "warn",
                    "message": f"JARVIS_HOME sits inside {cloud_dir}; private SQLite DBs may sync to cloud.",
                    "platform": "all",
                }
        return {
            "name": "Cloud Sync Scope",
            "status": "ok",
            "message": "JARVIS_HOME is outside detected cloud-sync folders.",
            "platform": "all",
        }

    @staticmethod
    def _check_encryption_posture() -> dict[str, str]:
        sys_name = platform.system().lower()
        if sys_name == "darwin":
            try:
                proc = subprocess.run(["fdesetup", "status"], capture_output=True, text=True, timeout=5)
                ok = "On" in proc.stdout
                return {
                    "name": "FileVault",
                    "status": "ok" if ok else "fail",
                    "message": "FileVault enabled." if ok else "FileVault is OFF.",
                    "platform": "darwin",
                }
            except Exception:
                return {"name": "FileVault", "status": "skip", "message": "Unavailable", "platform": "darwin"}
        return {
            "name": "Host Encryption Check",
            "status": "info",
            "message": f"Verify BitLocker/LUKS full-disk encryption is active on {sys_name}.",
            "platform": sys_name,
        }
