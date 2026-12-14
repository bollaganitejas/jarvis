"""Milestone 7 tests: isolated security.db, fail-closed ScopeEnforcer & research foundation."""

from __future__ import annotations

from pathlib import Path

import pytest
from jarvis.security import Capability
from jarvis.security_research import (
    SECURITY_DOMAINS,
    ScopeEnforcer,
    ScopeViolationError,
    SecurityApprovalRequiredError,
)
from jarvis.services import build_runtime


def test_scope_enforcer_fail_closed_domains_cidrs_exclusions_and_repos(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "authorized_repo"
    repo.mkdir()
    secret_sub = repo / "secrets"
    secret_sub.mkdir()
    outside_repo = tmp_path / "other_project"
    outside_repo.mkdir()

    program = {
        "id": "prg_lab",
        "name": "Local Authorized Lab",
        "active": True,
        "domains": ["*.lab.local", "https://api.example.com/v1/"],
        "cidr_ranges": ["192.168.56.0/24"],
        "repo_paths": [str(repo)],
        "excluded_targets": ["admin.lab.local", "192.168.56.250/32", str(secret_sub)],
    }

    # Wildcard domain, URL prefix, and CIDR subnet allowed
    assert (
        ScopeEnforcer.evaluate(program, "https://app.lab.local/login").allowed is True
    )
    assert (
        ScopeEnforcer.evaluate(program, "https://api.example.com/v1/users").allowed
        is True
    )
    assert ScopeEnforcer.evaluate(program, "192.168.56.10").allowed is True
    assert (
        ScopeEnforcer.evaluate(
            program, str(repo / "app.py"), domain_category="source_code"
        ).allowed
        is True
    )

    # Exclusions ALWAYS win over wildcard / CIDR / parent path!
    assert ScopeEnforcer.evaluate(program, "https://admin.lab.local").allowed is False
    assert ScopeEnforcer.evaluate(program, "192.168.56.250").allowed is False
    assert (
        ScopeEnforcer.evaluate(
            program, str(secret_sub / "keys.py"), domain_category="source_code"
        ).allowed
        is False
    )

    # Unauthorized targets, cloud metadata IMDS, different paths, or inactive program MUST fail closed!
    with pytest.raises(ScopeViolationError):
        ScopeEnforcer.require_in_scope(program, "https://unauthorized-bank.com")
    with pytest.raises(ScopeViolationError):
        ScopeEnforcer.require_in_scope(
            program, "http://169.254.169.254/latest/meta-data"
        )
    with pytest.raises(ScopeViolationError):
        ScopeEnforcer.require_in_scope(program, "https://api.example.com/v2/admin")
    with pytest.raises(ScopeViolationError):
        ScopeEnforcer.require_in_scope(
            program, str(outside_repo), domain_category="source_code"
        )
    assert (
        ScopeEnforcer.evaluate(
            {**program, "active": False}, "https://app.lab.local"
        ).allowed
        is False
    )
    assert ScopeEnforcer.evaluate(None, "https://app.lab.local").allowed is False


def test_security_research_service_db_approvals_redaction_and_voice(
    isolated_jarvis_env: Path,
) -> None:
    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        assert (isolated_jarvis_env / "security.db").is_file()
        assert len(SECURITY_DOMAINS) == 7

        # Dedicated agent does NOT get unrestricted shell_exec!
        grants = rt.security_research._policy._per_agent[rt.security_research.AGENT_ID]
        assert Capability.SHELL_EXEC not in grants

        # Configure external Telegram sender to prove confidential findings NEVER leak externally
        external_msgs: list[str] = []
        rt.notification_service._telegram_sender = lambda _cid, txt: (
            external_msgs.append(txt) or {"ok": True}
        )
        rt.notification_service.update_settings(
            telegram_enabled=True, telegram_chat_id="999"
        )

        prog = rt.security_research.register_program(
            name="Juice Shop Local Lab",
            program_type="local_lab",
            domains=["127.0.0.1", "localhost"],
            excluded_targets=["prod.external.com"],
        )

        # Out-of-scope target is rejected BEFORE even requesting HITL approval
        with pytest.raises(ScopeViolationError):
            rt.security_research.start_engagement(
                program_id=prog["id"],
                domain="web_api",
                target="https://prod.external.com/api",
            )

        # In-scope engagement requires explicit ApprovalStore HITL confirmation
        with pytest.raises(SecurityApprovalRequiredError) as exc_info:
            rt.security_research.start_engagement(
                program_id=prog["id"],
                domain="web_api",
                target="http://127.0.0.1:3000/rest/user/login",
            )
        approval_id = exc_info.value.action["id"]
        rt.approval_store.resolve(approval_id, approve=True)

        eng = rt.security_research.start_engagement(
            program_id=prog["id"],
            domain="web_api",
            target="http://127.0.0.1:3000/rest/user/login",
            approved_id=approval_id,
        )
        assert eng["status"] == "running"

        finding = rt.security_research.record_finding(
            engagement_id=eng["id"],
            severity="high",
            title="SQL Injection on /rest/user/login",
            description="Payload ' OR 1=1-- returns admin JWT cleanly.",
            remediation="Use parameterized SQL bindings.",
        )
        assert finding["confidential"] is True

        # External Telegram MUST NEVER contain endpoint or SQLi payload!
        assert external_msgs
        assert "/rest/user/login" not in external_msgs[-1]
        assert "OR 1=1" not in external_msgs[-1]

        # Generate report cleanly in security.db + inspect audit integrity
        report = rt.security_research.generate_markdown_report(engagement_id=eng["id"])
        assert "SQL Injection on /rest/user/login" in report["content"]
        assert rt.security_research.store.summary()["findings"] == 1

        valid, _ = rt.audit_logger.verify_chain()
        assert valid is True

        # VoiceController integration reports live finding counts cleanly
        voice = rt.voice_controller.process_transcript(
            "Hey Jarvis, show my security findings", speak=False
        )
        assert "1 recorded finding(s)" in voice["response"]
        assert voice["ui_action"] == {"type": "navigate", "route": "/security"}
    finally:
        rt.close()
