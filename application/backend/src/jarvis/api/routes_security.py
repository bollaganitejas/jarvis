"""Dedicated Jarvis Security Research REST endpoints isolated under `/v1/security/research/*`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from jarvis.api.schemas import (
    SecurityAnalyzeRequest,
    SecurityEngagementStartRequest,
    SecurityFindingCreateRequest,
    SecurityFindingStatusRequest,
    SecurityProgramCreateRequest,
    SecurityReportGenerateRequest,
    SecurityScopeCheckRequest,
)
from jarvis.core.container import RuntimeContainer
from jarvis.security_research import (
    SECURITY_DOMAINS,
    ScopeEnforcer,
    ScopeViolationError,
    SecurityApprovalRequiredError,
)


def create_security_research_router(container: RuntimeContainer) -> APIRouter:
    """Mount `/v1/security/research/*` program, scope, engagement, finding & report routes."""
    router = APIRouter(tags=["security_research"])

    @router.get("/v1/security/research/overview")
    def research_overview() -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        return {
            "summary": container.security_research.store.summary(),
            "domains": list(SECURITY_DOMAINS),
        }

    @router.get("/v1/security/research/programs")
    def list_programs() -> dict[str, Any]:
        if container.security_research is None:
            return {"programs": []}
        return {"programs": container.security_research.store.list_programs()}

    @router.post("/v1/security/research/programs", status_code=201)
    def create_program(req: SecurityProgramCreateRequest) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="Program name is required.")
        return container.security_research.register_program(
            name=req.name,
            program_type=req.program_type,
            authorized_by=req.authorized_by,
            domains=req.domains,
            cidr_ranges=req.cidr_ranges,
            repo_paths=req.repo_paths,
            excluded_targets=req.excluded_targets,
            notes=req.notes,
        )

    @router.post("/v1/security/research/programs/{program_id}/toggle")
    def toggle_program(program_id: str, active: bool = True) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        prog = container.security_research.store.set_program_active(program_id, active)
        if prog is None:
            raise HTTPException(status_code=404, detail=f"Program '{program_id}' not found.")
        return prog

    @router.post("/v1/security/research/scope-check")
    def check_program_scope(req: SecurityScopeCheckRequest) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        prog = container.security_research.store.get_program(req.program_id)
        decision = ScopeEnforcer.evaluate(prog, req.target, domain_category=req.domain)
        return {
            "allowed": decision.allowed,
            "target": decision.target,
            "matched_rule": decision.matched_rule,
            "reason": decision.reason,
        }

    @router.get("/v1/security/research/engagements")
    def list_engagements(program_id: str | None = None) -> dict[str, Any]:
        if container.security_research is None:
            return {"engagements": []}
        return {"engagements": container.security_research.store.list_engagements(program_id=program_id)}

    @router.post("/v1/security/research/engagements", status_code=201)
    def start_engagement(req: SecurityEngagementStartRequest) -> Any:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        try:
            return container.security_research.start_engagement(
                program_id=req.program_id,
                domain=req.domain,
                target=req.target,
                title=req.title,
                approved_id=req.approved_id,
                require_approval=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ScopeViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except SecurityApprovalRequiredError as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "approval_required": True,
                    "approval_id": exc.action.get("id"),
                    "action": exc.action,
                    "detail": str(exc),
                },
            )

    @router.get("/v1/security/research/findings")
    def list_findings(
        program_id: str | None = None,
        engagement_id: str | None = None,
        severity: str | None = None,
    ) -> dict[str, Any]:
        if container.security_research is None:
            return {"findings": []}
        return {
            "findings": container.security_research.store.list_findings(
                program_id=program_id,
                engagement_id=engagement_id,
                severity=severity,
            )
        }

    @router.post("/v1/security/research/findings", status_code=201)
    def create_finding(req: SecurityFindingCreateRequest) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        try:
            return container.security_research.record_finding(
                engagement_id=req.engagement_id,
                severity=req.severity,
                title=req.title,
                description=req.description,
                evidence=req.evidence,
                remediation=req.remediation,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.patch("/v1/security/research/findings/{finding_id}")
    def update_finding(finding_id: str, req: SecurityFindingStatusRequest) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        updated = container.security_research.store.update_finding_status(finding_id, req.status)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Finding '{finding_id}' not found.")
        return updated

    @router.get("/v1/security/research/reports")
    def list_reports(program_id: str | None = None) -> dict[str, Any]:
        if container.security_research is None:
            return {"reports": []}
        return {"reports": container.security_research.store.list_reports(program_id=program_id)}

    @router.post("/v1/security/research/reports", status_code=201)
    def generate_report(req: SecurityReportGenerateRequest) -> dict[str, Any]:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        try:
            return container.security_research.generate_markdown_report(
                engagement_id=req.engagement_id,
                title=req.title,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/v1/security/research/analyze", status_code=201)
    def run_domain_analyze(req: SecurityAnalyzeRequest) -> Any:
        if container.security_research is None:
            raise HTTPException(status_code=503, detail="Security research subsystem unavailable.")
        try:
            return container.security_research.run_domain_analysis(
                program_id=req.program_id,
                domain=req.domain,
                target=req.target,
                artifact=req.artifact,
                metadata=req.metadata,
                use_llm=req.use_llm,
                approved_id=req.approved_id,
                require_approval=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ScopeViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except SecurityApprovalRequiredError as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "approval_required": True,
                    "approval_id": exc.action.get("id"),
                    "action": exc.action,
                    "detail": str(exc),
                },
            )

    return router
