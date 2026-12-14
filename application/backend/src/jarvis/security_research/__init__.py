"""Isolated Jarvis Security Research subsystem: fail-closed scope, security.db & service."""

from jarvis.security_research.analyzers import analyze_security_domain
from jarvis.security_research.scope import ScopeDecision, ScopeEnforcer, ScopeViolationError
from jarvis.security_research.service import (
    SECURITY_DOMAINS,
    SecurityApprovalRequiredError,
    SecurityResearchService,
)
from jarvis.security_research.store import SecurityDatabase, SecurityResearchStore

__all__ = [
    "SECURITY_DOMAINS",
    "ScopeDecision",
    "ScopeEnforcer",
    "ScopeViolationError",
    "SecurityApprovalRequiredError",
    "SecurityDatabase",
    "SecurityResearchService",
    "SecurityResearchStore",
    "analyze_security_domain",
]
