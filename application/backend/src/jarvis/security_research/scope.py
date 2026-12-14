"""Fail-closed authorization scope enforcement for Jarvis Security programs and targets."""

from __future__ import annotations

import fnmatch
import ipaddress
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class ScopeViolationError(PermissionError):
    """Raised whenever a security target falls outside explicit authorized program scope."""


@dataclass(frozen=True, slots=True)
class ScopeDecision:
    """Result returned by `ScopeEnforcer.evaluate`."""

    allowed: bool
    target: str
    matched_rule: str
    reason: str


_ALWAYS_BLOCKED_IPS = {
    ipaddress.ip_address("169.254.169.254"),  # Cloud IMDS
    ipaddress.ip_address("100.100.100.200"),  # Alibaba metadata
}


def _extract_host_or_ip(target: str) -> str:
    raw = target.strip()
    if not raw:
        return ""
    if "://" in raw:
        parsed = urlparse(raw)
        return (parsed.hostname or "").strip().lower()
    if "/" in raw and not raw.startswith(("/", "\\")) and ":" not in raw:
        # Handle domain/path without scheme cleanly vs CIDR
        try:
            ipaddress.ip_network(raw, strict=False)
            return raw.split("/", 1)[0]
        except ValueError:
            return raw.split("/", 1)[0].split(":", 1)[0].strip().lower()
    if ":" in raw and raw.count(":") == 1:
        return raw.split(":", 1)[0].strip().lower()
    return raw.strip().lower()


def _matches_domain_rule(host: str, rule: str) -> bool:
    r = rule.strip().lower()
    if not host or not r:
        return False
    if r.startswith("*."):
        suffix = r[1:]  # .example.com
        return host.endswith(suffix) and len(host) > len(suffix)
    return host == r or fnmatch.fnmatch(host, r)


class ScopeEnforcer:
    """Strictly fail-closed validator guaranteeing research never touches unauthorized targets."""

    @staticmethod
    def evaluate(
        program: dict[str, Any] | None,
        target: str,
        *,
        domain_category: str = "web_api",
    ) -> ScopeDecision:
        clean_target = target.strip()
        if not program:
            return ScopeDecision(False, clean_target, "", "No active security program specified.")
        if not program.get("active", True):
            return ScopeDecision(False, clean_target, "", f"Program '{program.get('name')}' is inactive.")
        if not clean_target:
            return ScopeDecision(False, clean_target, "", "Target identifier cannot be empty.")

        excluded: list[str] = [
            str(x).strip() for x in (program.get("excluded_targets") or []) if str(x).strip()
        ]
        domains_in: list[str] = [str(x).strip() for x in (program.get("domains") or []) if str(x).strip()]
        cidrs_in: list[str] = [str(x).strip() for x in (program.get("cidr_ranges") or []) if str(x).strip()]
        repos_in: list[str] = [str(x).strip() for x in (program.get("repo_paths") or []) if str(x).strip()]

        if domain_category == "source_code":
            target_path = Path(clean_target).resolve()
            for ex in excluded:
                ex_path = Path(ex).resolve()
                if target_path == ex_path or target_path.is_relative_to(ex_path):
                    return ScopeDecision(False, clean_target, ex, f"Path excluded by program rule '{ex}'.")
            for rp in repos_in:
                rp_path = Path(rp).resolve()
                if target_path == rp_path or target_path.is_relative_to(rp_path):
                    return ScopeDecision(
                        True, clean_target, rp, "Source path inside authorized repository scope."
                    )
            return ScopeDecision(
                False, clean_target, "", "Source path is outside authorized program repo_paths."
            )

        host = _extract_host_or_ip(clean_target)
        # Always refuse cloud instance metadata endpoints even if wildcard exists
        try:
            ip_obj = ipaddress.ip_address(host)
            if ip_obj in _ALWAYS_BLOCKED_IPS:
                return ScopeDecision(
                    False, clean_target, "metadata_block", "Cloud metadata IP is always blocked."
                )
        except ValueError:
            ip_obj = None

        # Exclusions ALWAYS win over inclusions
        for ex in excluded:
            if clean_target.lower().startswith(ex.lower()) or _matches_domain_rule(host, ex):
                return ScopeDecision(False, clean_target, ex, f"Target matched exclusion rule '{ex}'.")
            try:
                if ip_obj is not None and ip_obj in ipaddress.ip_network(ex, strict=False):
                    return ScopeDecision(False, clean_target, ex, f"IP matched excluded CIDR '{ex}'.")
            except ValueError:
                pass

        for rule in domains_in:
            if "://" in rule:
                if clean_target.lower().startswith(rule.lower()):
                    return ScopeDecision(
                        True, clean_target, rule, f"Target matched URL prefix scope '{rule}'."
                    )
            elif _matches_domain_rule(host, rule):
                return ScopeDecision(True, clean_target, rule, f"Target matched domain scope '{rule}'.")

        if ip_obj is not None:
            for cidr in cidrs_in:
                try:
                    if ip_obj in ipaddress.ip_network(cidr, strict=False):
                        return ScopeDecision(
                            True, clean_target, cidr, f"IP matched authorized CIDR '{cidr}'."
                        )
                except ValueError:
                    continue

        prog_name = program.get("name")
        return ScopeDecision(
            False,
            clean_target,
            "",
            f"Target '{clean_target}' does not match any authorized scope rule in program '{prog_name}'.",
        )

    @classmethod
    def require_in_scope(
        cls,
        program: dict[str, Any] | None,
        target: str,
        *,
        domain_category: str = "web_api",
    ) -> ScopeDecision:
        decision = cls.evaluate(program, target, domain_category=domain_category)
        if not decision.allowed:
            raise ScopeViolationError(decision.reason)
        return decision
