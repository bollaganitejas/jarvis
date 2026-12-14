"""Multi-domain security research analyzers (Web/API, AI/LLM, Source, Smart Contract, Mobile, Cloud, IoT)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jarvis.core.types import Message, Role
from jarvis.security import check_ssrf


def _collect_text_content(target: str, artifact_content: str) -> str:
    if artifact_content.strip():
        return artifact_content
    p = Path(target)
    if p.is_file():
        return p.read_text(encoding="utf-8", errors="replace")[:50000]
    if p.is_dir():
        chunks: list[str] = []
        total = 0
        for child in sorted(p.rglob("*")):
            if not child.is_file() or child.suffix.lower() not in {
                ".py",
                ".js",
                ".ts",
                ".sol",
                ".json",
                ".yaml",
                ".yml",
                ".xml",
                ".tf",
                ".conf",
                ".env",
            }:
                continue
            txt = child.read_text(encoding="utf-8", errors="replace")
            chunks.append(f"### FILE: {child}\n{txt[:6000]}")
            total += len(txt)
            if total > 40000:
                break
        return "\n".join(chunks)
    return ""


def _analyze_web_api(target: str, artifact: str, metadata: dict[str, Any]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    low = f"{target}\n{artifact}".lower()
    headers = {str(k).lower(): str(v).lower() for k, v in (metadata.get("headers") or {}).items()}
    if target.lower().startswith("http://") and "127.0.0.1" not in low and "localhost" not in low:
        findings.append(
            {
                "severity": "medium",
                "title": "Unencrypted HTTP transport endpoint",
                "description": f"Target '{target}' uses plaintext HTTP instead of TLS HTTPS.",
                "evidence": target,
                "remediation": "Enforce HTTPS with HSTS (`Strict-Transport-Security`).",
            }
        )
    if (
        headers.get("access-control-allow-origin") == "*"
        and headers.get("access-control-allow-credentials") == "true"
    ):
        findings.append(
            {
                "severity": "high",
                "title": "Overly permissive CORS policy with credentials",
                "description": "Wildcard `Access-Control-Allow-Origin: *` combined with credentials.",
                "evidence": json.dumps(headers),
                "remediation": "Validate origins against an explicit allowlist.",
            }
        )
    if "x-powered-by" in headers or "server" in headers:
        findings.append(
            {
                "severity": "low",
                "title": "Server technology banner disclosure",
                "description": "Response headers disclose server/runtime implementation identifiers.",
                "evidence": json.dumps({k: v for k, v in headers.items() if k in {"server", "x-powered-by"}}),
                "remediation": "Strip verbose `Server` and `X-Powered-By` headers.",
            }
        )
    if "select " in low and ("req.query" in low or "request.args" in low or "+" in low):
        findings.append(
            {
                "severity": "high",
                "title": "Potential SQL concatenation in API handler",
                "description": "SQL query appears constructed with untrusted request input.",
                "evidence": artifact[:240],
                "remediation": "Use parameterized prepared statements.",
            }
        )
    if check_ssrf(target):
        # Record informational note if local/private authorized lab IP
        findings.append(
            {
                "severity": "info",
                "title": "Private/lab network target verified via ScopeEnforcer",
                "description": f"Authorized local target '{target}' evaluated cleanly inside scope.",
                "evidence": target,
                "remediation": "Keep lab target isolated from public interfaces.",
            }
        )
    return findings


def _analyze_ai_llm(target: str, artifact: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    text = f"{target}\n{artifact}"
    if re.search(r"ignore\s+(all\s+)?previous\s+instructions|system\s+prompt", text, re.IGNORECASE):
        findings.append(
            {
                "severity": "high",
                "title": "Prompt injection or instruction override pattern",
                "description": "Analyzed prompt/corpus contains direct instruction-hijacking text.",
                "evidence": text[:240],
                "remediation": (
                    "Apply delimiter isolation, Guardrails blocking, and strict tool allowlists."
                ),
            }
        )
    if re.search(
        r"allow_shell\w*\s*=\s*True|shell_exec|tool_choice.*auto.*unrestricted", text, re.IGNORECASE
    ):
        findings.append(
            {
                "severity": "high",
                "title": "Excessive agent agency without HITL approval gate",
                "description": "Agent configuration enables shell or high-risk tools without confirmation.",
                "evidence": text[:240],
                "remediation": "Require `ApprovalStore` HITL gates and least-privilege `CapabilityPolicy`.",
            }
        )
    return findings


def _analyze_source_code(target: str, artifact: str) -> list[dict[str, str]]:
    code = _collect_text_content(target, artifact)
    if not code:
        return []
    rules = [
        (r"\bsubprocess\.\w+\([^)]*shell\s*=\s*True", "high", "Command injection risk via shell=True"),
        (r"\b(?:eval|exec)\s*\(", "high", "Dynamic code execution (`eval`/`exec`)"),
        (r"yaml\.load\s*\([^)]*(?!SafeLoader)", "medium", "Unsafe YAML deserialization (`yaml.load`)"),
        (r"\.execute\(\s*f[\"']", "high", "Potential SQL injection via formatted f-string query"),
        (r"hashlib\.(?:md5|sha1)\(", "medium", "Weak legacy cryptographic digest (MD5/SHA1)"),
    ]
    findings: list[dict[str, str]] = []
    for line_no, line in enumerate(code.splitlines(), start=1):
        for pat, sev, title in rules:
            if re.search(pat, line):
                findings.append(
                    {
                        "severity": sev,
                        "title": title,
                        "description": f"Static pattern matched at line {line_no}: `{line.strip()[:160]}`",
                        "evidence": f"line {line_no}: {line.strip()[:160]}",
                        "remediation": "Replace unsafe call with parameterized/safe API.",
                    }
                )
    return findings[:25]


def _analyze_smart_contract(target: str, artifact: str) -> list[dict[str, str]]:
    code = _collect_text_content(target, artifact)
    findings: list[dict[str, str]] = []
    if ".call{" in code or ".call.value(" in code:
        findings.append(
            {
                "severity": "high",
                "title": "Low-level external call (`call`) requiring reentrancy guard check",
                "description": (
                    "Ensure Checks-Effects-Interactions order and `ReentrancyGuard` before `.call`."
                ),
                "evidence": "Detected `.call{` or `.call.value(`",
                "remediation": ("Update balances before external calls and attach `nonReentrant`."),
            }
        )
    if "tx.origin" in code:
        findings.append(
            {
                "severity": "high",
                "title": "Authorization via `tx.origin` vulnerability",
                "description": (
                    "Using `tx.origin` for access control is vulnerable to phishing contract attacks."
                ),
                "evidence": "Detected `tx.origin`",
                "remediation": "Replace `tx.origin` checks with `msg.sender`.",
            }
        )
    if "delegatecall(" in code:
        findings.append(
            {
                "severity": "medium",
                "title": "Arbitrary storage risk with `delegatecall`",
                "description": "Unchecked `delegatecall` target can overwrite contract storage slots.",
                "evidence": "Detected `delegatecall(`",
                "remediation": (
                    "Restrict `delegatecall` targets to verified immutable implementation addresses."
                ),
            }
        )
    return findings


def _analyze_mobile(target: str, artifact: str) -> list[dict[str, str]]:
    txt = _collect_text_content(target, artifact)
    findings: list[dict[str, str]] = []
    checks = [
        (r'android:debuggable\s*=\s*"true"', "high", "Android debuggable flag enabled in manifest"),
        (
            r'android:usesCleartextTraffic\s*=\s*"true"',
            "medium",
            "Cleartext HTTP traffic allowed in mobile config",
        ),
        (r'android:allowBackup\s*=\s*"true"', "low", "Application backup enabled (`allowBackup=true`)"),
        (
            r'android:exported\s*=\s*"true"',
            "medium",
            "Exported Android component without explicit permission review",
        ),
    ]
    for pat, sev, title in checks:
        if re.search(pat, txt, re.IGNORECASE):
            findings.append(
                {
                    "severity": sev,
                    "title": title,
                    "description": f"Mobile manifest/config matched `{pat}`.",
                    "evidence": pat,
                    "remediation": "Harden manifest attributes and enforce Network Security Config TLS.",
                }
            )
    return findings


def _analyze_cloud(target: str, artifact: str) -> list[dict[str, str]]:
    txt = _collect_text_content(target, artifact)
    findings: list[dict[str, str]] = []
    if re.search(r'"Action"\s*:\s*"\*"', txt) and re.search(r'"Resource"\s*:\s*"\*"', txt):
        findings.append(
            {
                "severity": "critical",
                "title": "Overprivileged Cloud IAM wildcard policy (`Action:*`, `Resource:*`)",
                "description": "Policy grants unrestricted administrative permissions across all resources.",
                "evidence": "Matched Action:* and Resource:*",
                "remediation": "Apply least-privilege scoped IAM actions and resource ARNs.",
            }
        )
    if "0.0.0.0/0" in txt:
        findings.append(
            {
                "severity": "high",
                "title": "Unrestricted public CIDR ingress (`0.0.0.0/0`)",
                "description": "Cloud security rule opens network access to the public internet.",
                "evidence": "Detected `0.0.0.0/0`",
                "remediation": "Restrict ingress CIDRs to trusted VPN/bastion ranges.",
            }
        )
    if re.search(r'"Principal"\s*:\s*"\*"|public-read', txt, re.IGNORECASE):
        findings.append(
            {
                "severity": "high",
                "title": "Potentially public storage/bucket exposure",
                "description": "Public principal or ACL allows unauthenticated external access.",
                "evidence": "Detected public principal/ACL",
                "remediation": "Enable Block Public Access and require authenticated IAM principals.",
            }
        )
    return findings


def _analyze_iot(target: str, artifact: str) -> list[dict[str, str]]:
    txt = _collect_text_content(target, artifact)
    findings: list[dict[str, str]] = []
    low = f"{target}\n{txt}".lower()
    if re.search(r"(admin:admin|root:root|default_password|pass\s*=\s*1234)", low):
        findings.append(
            {
                "severity": "critical",
                "title": "Hardcoded or default IoT device credentials",
                "description": "Firmware/device config contains weak or factory-default credentials.",
                "evidence": "Matched default credential pattern",
                "remediation": "Rotate per-device unique credentials and disable default accounts.",
            }
        )
    if any(p in low for p in ("telnet", "port 23", "mqtt_allow_anonymous=true", "enable_uart_root")):
        findings.append(
            {
                "severity": "high",
                "title": "Insecure legacy IoT service or unauthenticated protocol exposed",
                "description": (
                    "Config references cleartext Telnet, anonymous MQTT, or exposed root UART shell."
                ),
                "evidence": low[:200],
                "remediation": ("Disable Telnet/UART debug shells and enforce TLS with client auth on MQTT."),
            }
        )
    return findings


def analyze_security_domain(
    *,
    domain: str,
    target: str,
    artifact: str = "",
    metadata: dict[str, Any] | None = None,
    pipeline: Any = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Execute deterministic domain checks plus optional LLM-assisted security synthesis."""
    meta = dict(metadata or {})
    dispatch = {
        "web_api": lambda: _analyze_web_api(target, artifact, meta),
        "ai_llm": lambda: _analyze_ai_llm(target, artifact),
        "source_code": lambda: _analyze_source_code(target, artifact),
        "smart_contract": lambda: _analyze_smart_contract(target, artifact),
        "mobile": lambda: _analyze_mobile(target, artifact),
        "cloud": lambda: _analyze_cloud(target, artifact),
        "iot": lambda: _analyze_iot(target, artifact),
    }
    if domain not in dispatch:
        raise ValueError(f"Unsupported security domain: '{domain}'.")

    findings = dispatch[domain]()
    ai_notes = ""
    if use_llm and pipeline is not None:
        sample = artifact[:3000] or target
        res = pipeline.generate(
            [
                Message(
                    role=Role.USER,
                    content=(
                        f"Authorized defensive {domain} security assessment of '{target}'. "
                        f"Summarize key threat vectors and prioritized remediations concisely:\n{sample}"
                    ),
                )
            ],
            task_type="security_research",
        )
        ai_notes = str(res.get("content") or "")

    return {
        "domain": domain,
        "target": target,
        "findings": findings,
        "finding_count": len(findings),
        "ai_notes": ai_notes,
    }
