"""Built-in Security Plugins (#13 Security Research Tools and #14 Research Report Generator)."""

from __future__ import annotations

from typing import Any

from jarvis.plugins.manager import PluginContext, PluginManager
from jarvis.plugins.manifest import PluginDefinition, PluginManifest, PluginValidationError
from jarvis.security import Capability
from jarvis.security_research import SECURITY_DOMAINS, ScopeViolationError


def _handle_security_research_tools(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    if ctx.security_research is None:
        raise RuntimeError("SecurityResearchService unavailable.")
    program_id = str(args.get("program_id") or "").strip()
    domain = str(args.get("domain") or "web_api").strip()
    target = str(args.get("target") or "").strip()
    if not program_id or not target:
        raise PluginValidationError("'program_id' and 'target' are required for security research tools.")

    # Bypass second approval loop inside service ONLY if plugin_manager already verified approval
    approved_id = args.get("_approved_id")
    if ctx.approved_action:
        res = ctx.security_research.run_domain_analysis(
            program_id=program_id,
            domain=domain,
            target=target,
            artifact=str(args.get("artifact") or ""),
            metadata=dict(args.get("metadata") or {}),
            use_llm=bool(args.get("use_llm", False)),
            approved_id=approved_id,
            require_approval=False,
        )
        return res
    return ctx.security_research.run_domain_analysis(
        program_id=program_id,
        domain=domain,
        target=target,
        artifact=str(args.get("artifact") or ""),
        metadata=dict(args.get("metadata") or {}),
        use_llm=bool(args.get("use_llm", False)),
        approved_id=approved_id,
        require_approval=True,
    )


def _handle_report_generator(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    if ctx.security_research is None:
        raise RuntimeError("SecurityResearchService unavailable.")
    eng_id = str(args.get("engagement_id") or "").strip()
    if not eng_id:
        raise PluginValidationError("'engagement_id' is required to generate a security research report.")
    return ctx.security_research.generate_markdown_report(
        engagement_id=eng_id,
        title=str(args.get("title") or ""),
    )


def ensure_builtin_security_plugins(manager: PluginManager) -> None:
    """Register #13 Security Research Tools and #14 Research Report Generator on PluginManager."""
    definitions = [
        PluginDefinition(
            manifest=PluginManifest(
                id="security_research_tools",
                name="Security Research Tools",
                description=(
                    "Scope-enforced security analyzers across Web/API, AI/LLM, Source Code, "
                    "Smart Contracts, Mobile, Cloud, and IoT."
                ),
                category="security",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "Inspect authorized in-scope program targets (fail-closed ScopeEnforcer)",
                    "Record confidential findings into isolated security.db",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                destructive=False,
                requires_approval=True,
                input_schema={
                    "type": "object",
                    "required": ["program_id", "domain", "target"],
                    "properties": {
                        "program_id": {"type": "string"},
                        "domain": {"type": "string", "enum": list(SECURITY_DOMAINS)},
                        "target": {"type": "string"},
                        "artifact": {"type": "string"},
                        "metadata": {"type": "object"},
                        "use_llm": {"type": "boolean"},
                    },
                },
            ),
            handler=_handle_security_research_tools,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="research_report_generator",
                name="Research Report Generator",
                description="Generate structured Markdown vulnerability reports cleanly from security.db.",
                category="security",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read security.db engagements/findings & save confidential reports"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["engagement_id"],
                    "properties": {
                        "engagement_id": {"type": "string"},
                        "title": {"type": "string"},
                    },
                },
            ),
            handler=_handle_report_generator,
        ),
    ]
    for d in definitions:
        try:
            manager.register(d)
        except ScopeViolationError:
            raise
