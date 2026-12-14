"""Jarvis Security Research Service: scope enforcement, HITL approvals, audit logging & notifications."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.security import (
    ApprovalStore,
    AuditLogger,
    Capability,
    CapabilityPolicy,
    SecurityEvent,
    SecurityEventType,
)
from jarvis.security_research.scope import ScopeDecision, ScopeEnforcer, ScopeViolationError
from jarvis.security_research.store import SecurityDatabase, SecurityResearchStore

SECURITY_DOMAINS: tuple[str, ...] = (
    "web_api",
    "ai_llm",
    "source_code",
    "smart_contract",
    "mobile",
    "cloud",
    "iot",
)


class SecurityApprovalRequiredError(RuntimeError):
    """Raised when an authorized security engagement requires explicit HITL approval before running."""

    def __init__(self, message: str, *, action: dict[str, Any]) -> None:
        super().__init__(message)
        self.action = action


class SecurityResearchService:
    """Isolated security research foundation reusing Jarvis Security, Audit, Approvals & Pipeline."""

    AGENT_ID = "jarvis_security_research"

    def __init__(
        self,
        *,
        home: Path,
        approval_store: ApprovalStore,
        audit_logger: AuditLogger,
        capability_policy: CapabilityPolicy | None = None,
        bus: EventBus | None = None,
        pipeline: Any = None,
        tool_executor: Any = None,
        notification_service: Any = None,
    ) -> None:
        self._home = Path(home)
        self.db = SecurityDatabase(self._home / "security.db")
        self.store = SecurityResearchStore(self.db)
        self._approvals = approval_store
        self._audit = audit_logger
        self._policy = capability_policy
        self._bus = bus
        self._pipeline = pipeline
        self._tool_executor = tool_executor
        self._notifications = notification_service

        # Grant dedicated security agent least-privilege defaults without unrestricted SHELL_EXEC!
        if self._policy is not None and hasattr(self._policy, "_per_agent"):
            self._policy._per_agent.setdefault(
                self.AGENT_ID,
                {
                    Capability.FILE_READ,
                    Capability.MEMORY_WRITE,
                    Capability.NETWORK,
                    Capability.PROACTIVE_ACTION,
                },
            )

    def close(self) -> None:
        self.db.close()

    def register_program(
        self,
        *,
        name: str,
        program_type: str = "local_lab",
        authorized_by: str = "owner",
        domains: list[str] | None = None,
        cidr_ranges: list[str] | None = None,
        repo_paths: list[str] | None = None,
        excluded_targets: list[str] | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        prog = self.store.create_program(
            name=name,
            program_type=program_type,
            authorized_by=authorized_by,
            domains=domains,
            cidr_ranges=cidr_ranges,
            repo_paths=repo_paths,
            excluded_targets=excluded_targets,
            notes=notes,
        )
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTION,
                content_preview=f"sec.program.register:{prog['id']}:{prog['name']}",
                action_taken="registered",
            )
        )
        return prog

    def check_scope(self, program_id: str, target: str, *, domain_category: str = "web_api") -> ScopeDecision:
        program = self.store.get_program(program_id)
        decision = ScopeEnforcer.evaluate(program, target, domain_category=domain_category)
        if not decision.allowed:
            self._audit.log(
                SecurityEvent(
                    event_type=SecurityEventType.BLOCK,
                    content_preview=f"sec.scope.denied:{program_id}:{target[:60]}",
                    action_taken="scope_denied",
                )
            )
            raise ScopeViolationError(decision.reason)
        return decision

    def _is_approved(self, approved_id: str | None) -> bool:
        if not approved_id:
            return False
        if hasattr(self._approvals, "_db"):
            row = self._approvals._db.fetchone(
                "SELECT status FROM pending_actions WHERE id = ?",
                (approved_id,),
            )
            return bool(row and row["status"] == "approved")
        return False

    def start_engagement(
        self,
        *,
        program_id: str,
        domain: str,
        target: str,
        title: str = "",
        approved_id: str | None = None,
        require_approval: bool = True,
    ) -> dict[str, Any]:
        if domain not in SECURITY_DOMAINS:
            raise ValueError(f"Unsupported security domain '{domain}'. Expected one of {SECURITY_DOMAINS}.")

        # Fail closed on unauthorized targets BEFORE creating engagement or requesting approval
        decision = self.check_scope(program_id, target, domain_category=domain)

        if require_approval and not self._is_approved(approved_id):
            perm_key = f"sec:engagement:{program_id}:{domain}:{datetime.now(UTC).timestamp()}"
            desc = f"Start authorized {domain} research on '{target}' (rule: {decision.matched_rule})."
            req = self._approvals.request_approval(
                action_type="security_engagement",
                description=desc,
                payload={"program_id": program_id, "domain": domain, "target": target},
                permission_key=perm_key,
            )
            self._audit.log(
                SecurityEvent(
                    event_type=SecurityEventType.ALERT,
                    content_preview=f"sec.engagement.approval_required:{program_id}:{domain}",
                    action_taken="approval_required",
                )
            )
            raise SecurityApprovalRequiredError(
                f"Approval required to launch '{domain}' engagement against '{target}'.",
                action=req,
            )

        eng = self.store.create_engagement(
            program_id=program_id,
            domain=domain,
            target=target,
            title=title or f"{domain} engagement ({target})",
            approved_id=approved_id or "",
            status="running",
            metadata={"matched_rule": decision.matched_rule},
        )
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTION,
                content_preview=f"sec.engagement.start:{eng['id']}:{domain}",
                action_taken="started",
            )
        )
        return eng

    def record_finding(
        self,
        *,
        engagement_id: str,
        severity: str,
        title: str,
        description: str,
        evidence: str = "",
        remediation: str = "",
    ) -> dict[str, Any]:
        eng = self.store.get_engagement(engagement_id)
        if eng is None:
            raise KeyError(f"Engagement '{engagement_id}' not found.")

        finding = self.store.add_finding(
            engagement_id=engagement_id,
            program_id=eng["program_id"],
            domain=eng["domain"],
            severity=severity,
            title=title,
            description=description,
            evidence=evidence,
            target=eng["target"],
            remediation=remediation,
            confidential=True,
        )
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.ALERT,
                content_preview=f"sec.finding:{finding['id']}:{severity}",
                action_taken="recorded",
            )
        )
        if self._bus is not None:
            self._bus.publish(
                EventType.SECURITY_FINDING,
                {
                    "finding_id": finding["id"],
                    "engagement_id": engagement_id,
                    "severity": severity,
                    "title": title,
                    "summary": description[:200],
                    "confidential": True,
                },
            )
        return finding

    def generate_markdown_report(self, *, engagement_id: str, title: str = "") -> dict[str, Any]:
        eng = self.store.get_engagement(engagement_id)
        if eng is None:
            raise KeyError(f"Engagement '{engagement_id}' not found.")
        prog = self.store.get_program(eng["program_id"]) or {}
        findings = self.store.list_findings(engagement_id=engagement_id)

        lines = [
            f"# {title or eng['title']} — Security Research Report",
            "",
            f"- **Program:** {prog.get('name', eng['program_id'])}",
            f"- **Domain:** {eng['domain']}",
            f"- **Target:** `{eng['target']}`",
            f"- **Engagement Status:** {eng['status']}",
            f"- **Generated:** {datetime.now(UTC).isoformat()}",
            "",
            f"## Findings Summary ({len(findings)})",
            "",
        ]
        if not findings:
            lines.append("No vulnerabilities recorded.")
        else:
            for idx, f in enumerate(findings, start=1):
                lines.extend(
                    [
                        f"### {idx}. [{f['severity'].upper()}] {f['title']}",
                        f"- **Target:** `{f['target']}`",
                        f"- **Status:** {f['status']}",
                        "",
                        f["description"],
                        "",
                    ]
                )
                if f["evidence"]:
                    lines.extend(["**Evidence:**", "```", f["evidence"], "```", ""])
                if f["remediation"]:
                    lines.extend([f"**Remediation:** {f['remediation']}", ""])

        report = self.store.save_report(
            engagement_id=engagement_id,
            program_id=eng["program_id"],
            title=title or f"{eng['title']} Report",
            content="\n".join(lines),
            fmt="markdown",
        )
        if self._notifications is not None:
            self._notifications.notify(
                "report_generated",
                f"Security Report Ready: {report['title']}",
                f"Generated report '{report['title']}' locally in security.db.",
                confidential=True,
                metadata={"report_id": report["id"], "engagement_id": engagement_id},
            )
        return report

    def run_domain_analysis(
        self,
        *,
        program_id: str,
        domain: str,
        target: str,
        artifact: str = "",
        metadata: dict[str, Any] | None = None,
        use_llm: bool = False,
        approved_id: str | None = None,
        require_approval: bool = True,
    ) -> dict[str, Any]:
        """Run a scope-enforced domain analyzer and persist confidential findings cleanly."""
        from jarvis.security_research.analyzers import analyze_security_domain

        eng = self.start_engagement(
            program_id=program_id,
            domain=domain,
            target=target,
            title=f"{domain} analysis: {target}",
            approved_id=approved_id,
            require_approval=require_approval,
        )
        analysis = analyze_security_domain(
            domain=domain,
            target=target,
            artifact=artifact,
            metadata=metadata,
            pipeline=self._pipeline,
            use_llm=use_llm,
        )
        saved_findings = []
        for item in analysis["findings"]:
            saved_findings.append(
                self.record_finding(
                    engagement_id=eng["id"],
                    severity=item["severity"],
                    title=item["title"],
                    description=item["description"],
                    evidence=item.get("evidence", ""),
                    remediation=item.get("remediation", ""),
                )
            )
        summary_msg = f"Completed {domain} analysis ({len(saved_findings)} finding(s))."
        self.store.complete_engagement(eng["id"], status="completed", summary=summary_msg)
        return {
            "engagement": self.store.get_engagement(eng["id"]),
            "findings": saved_findings,
            "finding_count": len(saved_findings),
            "ai_notes": analysis["ai_notes"],
        }
