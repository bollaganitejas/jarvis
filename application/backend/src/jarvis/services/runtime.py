"""Single composition root factory assembling the complete Jarvis `RuntimeContainer`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.agents import (
    AgentExecutor,
    AgentManager,
    AgentScheduler,
    SpecialistCoordinator,
    ensure_builtin_agents,
)
from jarvis.agents.orchestrator import AutonomousTaskOrchestrator
from jarvis.channels import ChannelGateway, ChannelMessage, ensure_builtin_channels
from jarvis.core.config import JarvisConfig, load_config
from jarvis.core.container import RuntimeContainer
from jarvis.core.registry import AgentRegistry
from jarvis.db import DatabaseManager
from jarvis.desktop import WindowsDesktopService, register_desktop_plugin
from jarvis.engines import (
    ConnectivityService,
    InferencePipeline,
    TaskRouterPolicy,
    ensure_builtin_engines,
    register_builtin_models,
)
from jarvis.evals import EvalRunner
from jarvis.learning import (
    LearningOrchestrator,
    OptimizationEngine,
    PersonalBenchmarkSynthesizer,
    ensure_builtin_learning,
)
from jarvis.memory import (
    HybridSearch,
    IngestionPipeline,
    KnowledgeGraphMemory,
    KnowledgeIntelligenceService,
    LocalFactStore,
    ProjectIntelligenceCache,
    SQLiteFTSMemory,
    SyncEngine,
    UnifiedSessionStore,
    ensure_builtin_connectors,
)
from jarvis.mining import MiningSidecarManager, ensure_builtin_miners
from jarvis.observability import TelemetryStore, TraceStore
from jarvis.plugins import PluginManager, ensure_builtin_offline_plugins
from jarvis.plugins.online_plugins import ensure_builtin_online_plugins
from jarvis.plugins.security_plugins import ensure_builtin_security_plugins
from jarvis.prompts import SystemPromptBuilder
from jarvis.sandbox import SandboxRunner
from jarvis.scheduler import SchedulerStore, TaskScheduler
from jarvis.security import (
    ApprovalStore,
    AuditLogger,
    Capability,
    CapabilityPolicy,
    GuardrailsEngine,
    RateLimiter,
    RedactionMode,
)
from jarvis.security_research import SecurityResearchService
from jarvis.services.analytics import AnalyticsService
from jarvis.services.diagnostics import SelfDiagnosticsService
from jarvis.services.digital_twin import DigitalTwinService
from jarvis.services.notifications import NotificationService
from jarvis.services.proactive import ProactiveAssistantService
from jarvis.services.research import ResearchDepartmentService
from jarvis.skills import SkillManager
from jarvis.speech import VoiceController, ensure_builtin_speech
from jarvis.tools import ToolExecutionContext, ToolExecutor, ensure_builtin_tools


def build_runtime(
    *,
    config: JarvisConfig | None = None,
    home: Path | None = None,
    engines: dict[str, Any] | None = None,
    probe_fn: Any = None,
) -> RuntimeContainer:
    """Wire databases, security, engines, memory, tools, agents, channels, learning, evals & schedulers."""
    ensure_builtin_engines()
    register_builtin_models()
    ensure_builtin_connectors()
    ensure_builtin_tools()
    ensure_builtin_agents()
    ensure_builtin_channels()
    ensure_builtin_speech()
    ensure_builtin_learning()
    ensure_builtin_miners()

    resolved_cfg = config if config is not None else load_config()
    container = RuntimeContainer(config=resolved_cfg, home=home)

    db_manager = DatabaseManager(container.home)
    container.db_manager = db_manager
    container.register_cleanup(db_manager.close)

    # Security & Audit
    container.audit_logger = AuditLogger(db_manager.audit, bus=container.bus)
    container.guardrails = GuardrailsEngine(
        mode=RedactionMode(resolved_cfg.security.guardrail_mode),
        scan_input=resolved_cfg.security.scan_input,
        scan_output=resolved_cfg.security.scan_output,
        bus=container.bus,
    )
    allowed_caps = set(Capability)
    if not resolved_cfg.security.allow_shell_exec:
        allowed_caps.discard(Capability.SHELL_EXEC)
    container.capability_policy = CapabilityPolicy(allowed_capabilities=allowed_caps, bus=container.bus)
    container.rate_limiter = RateLimiter(
        max_calls=resolved_cfg.security.rate_limit_per_minute, bus=container.bus
    )
    container.approval_store = ApprovalStore(db_manager.core, bus=container.bus)

    # Observability
    container.telemetry_store = TelemetryStore(db_manager.observability)
    container.trace_store = TraceStore(db_manager.observability)

    # Knowledge & Memory
    container.memory_store = SQLiteFTSMemory(db_manager.knowledge, bus=container.bus)
    container.fact_store = LocalFactStore(db_manager.knowledge)
    container.knowledge_store = KnowledgeGraphMemory(db_manager.knowledge)
    container.ingestion_pipeline = IngestionPipeline(
        db_manager.knowledge, container.home / "attachments", bus=container.bus
    )
    container.sync_engine = SyncEngine(db_manager.knowledge, container.ingestion_pipeline, bus=container.bus)
    container.hybrid_search = HybridSearch(db_manager.knowledge)
    container.project_cache = ProjectIntelligenceCache(db_manager.knowledge)
    container.session_store = UnifiedSessionStore(db_manager.core)

    # Skills & Tools & Prompts
    container.skill_manager = SkillManager(user_dir=container.home / "skills")
    container.skill_manager.load_all()
    container.prompt_builder = SystemPromptBuilder(resolved_cfg)
    sandbox_runner = SandboxRunner(mode=resolved_cfg.tools.sandbox_mode)
    tool_ctx = ToolExecutionContext(
        working_dir=Path.cwd(),
        allowed_dirs=list(resolved_cfg.tools.allowed_dirs),
        memory_store=container.memory_store,
        fact_store=container.fact_store,
        knowledge_graph=container.knowledge_store,
        hybrid_search=container.hybrid_search,
        skill_manager=container.skill_manager,
        sandbox=sandbox_runner,
        credentials=container.credentials,
        hardware=container.hardware,
    )
    container.tool_executor = ToolExecutor(
        config=resolved_cfg,
        capability_policy=container.capability_policy,
        rate_limiter=container.rate_limiter,
        approval_store=container.approval_store,
        bus=container.bus,
        context=tool_ctx,
    )

    # Connectivity, Routing & Inference Pipeline
    container.connectivity = ConnectivityService(
        config=resolved_cfg,
        home=container.home,
        bus=container.bus,
        probe_fn=probe_fn,
    )
    container.model_router = TaskRouterPolicy(
        task_routes=resolved_cfg.intelligence.task_routes,
        per_agent_models=resolved_cfg.intelligence.per_agent_models,
        fallback_model=resolved_cfg.intelligence.fallback_model,
        offline_only=resolved_cfg.intelligence.offline_only,
        online=not resolved_cfg.intelligence.offline_only,
        enabled_providers=resolved_cfg.intelligence.enabled_providers,
    )
    container.pipeline = InferencePipeline(
        config=resolved_cfg,
        bus=container.bus,
        guardrails=container.guardrails,
        telemetry=container.telemetry_store,
        credentials=container.credentials,
        engines=engines,
        connectivity=container.connectivity,
        hardware=container.hardware,
    )
    container.register_cleanup(container.pipeline.close)

    # Agent Factory shared across managed agents, schedulers, channels, chat & A2A
    def _build_agent(agent_key: str) -> Any:
        key = agent_key if AgentRegistry.contains(agent_key) else resolved_cfg.agent.default
        if not AgentRegistry.contains(key):
            key = "simple"
        cls = AgentRegistry.get(key)
        common = {
            "pipeline": container.pipeline,
            "prompt_builder": container.prompt_builder,
            "tool_executor": container.tool_executor,
            "memory_store": container.memory_store,
            "trace_store": container.trace_store,
            "bus": container.bus,
        }
        if key == "morning_digest":
            return cls(
                core_db=db_manager.core,
                knowledge_db=db_manager.knowledge,
                **common,
            )
        return cls(**common)

    container.agent_factory = _build_agent

    # Agents, Specialists, Scheduler, Channels
    container.agent_manager = AgentManager(db_manager.core, bus=container.bus)
    container.specialist_coordinator = SpecialistCoordinator(
        config=resolved_cfg,
        pipeline=container.pipeline,
        connectivity=container.connectivity,
        agent_factory=_build_agent,
        project_cache=container.project_cache,
        bus=container.bus,
    )
    container.agent_executor = AgentExecutor(
        manager=container.agent_manager,
        agent_factory=_build_agent,
        bus=container.bus,
    )
    container.agent_scheduler = AgentScheduler(container.agent_manager, container.agent_executor)
    container.task_scheduler = TaskScheduler(
        SchedulerStore(db_manager.core),
        executor_fn=lambda ag_name, prompt: _build_agent(ag_name).run(prompt).content,
    )
    tool_ctx.scheduler = container.task_scheduler

    def _channel_reply(msg: ChannelMessage) -> str:
        ag = _build_agent(resolved_cfg.agent.default)
        return ag.run(msg.text).content

    container.channel_gateway = ChannelGateway(
        session_store=container.session_store,
        reply_fn=_channel_reply,
    )

    # Learning, Eval, Mining, Digest, Analytics
    container.learning_orchestrator = LearningOrchestrator(
        obs_db=db_manager.observability,
        learning_db=db_manager.learning,
        skill_manager=container.skill_manager,
        bus=container.bus,
    )
    container.optimizer_store = OptimizationEngine(db_manager.learning)
    container.personal_synthesizer = PersonalBenchmarkSynthesizer(
        db_manager.observability, db_manager.learning
    )
    container.eval_runner = EvalRunner(pipeline=container.pipeline)
    container.mining_sidecar = MiningSidecarManager(
        db_manager.observability, sidecar_path=container.home / "mining_sidecar.json"
    )
    container.digest_store = _build_agent("morning_digest")
    container.analytics_service = AnalyticsService(
        home=container.home,
        config=resolved_cfg.analytics,
        connectivity=container.connectivity,
    )
    container.plugin_manager = PluginManager(
        core_db=db_manager.core,
        config=resolved_cfg,
        home=container.home,
        tool_executor=container.tool_executor,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        bus=container.bus,
        connectivity=container.connectivity,
        hardware=container.hardware,
        pipeline=container.pipeline,
        memory_store=container.memory_store,
        fact_store=container.fact_store,
        credentials=container.credentials,
    )
    ensure_builtin_offline_plugins(container.plugin_manager)
    ensure_builtin_online_plugins(container.plugin_manager)
    container.notification_service = NotificationService(
        core_db=db_manager.core,
        home=container.home,
        bus=container.bus,
        connectivity=container.connectivity,
        credentials=container.credentials,
    )
    cap_policy = next(
        (v for v in vars(container.tool_executor).values() if isinstance(v, CapabilityPolicy)),
        None,
    )
    container.security_research = SecurityResearchService(
        home=container.home,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        capability_policy=cap_policy,
        bus=container.bus,
        pipeline=container.pipeline,
        tool_executor=container.tool_executor,
        notification_service=container.notification_service,
    )
    container.register_cleanup(container.security_research.close)
    container.plugin_manager._security_research = container.security_research
    ensure_builtin_security_plugins(container.plugin_manager)
    container.knowledge_service = KnowledgeIntelligenceService(
        db=db_manager.knowledge,
        memory_store=container.memory_store,
        fact_store=container.fact_store,
        graph_store=container.knowledge_store,
        ingestion=container.ingestion_pipeline,
        hybrid_search=container.hybrid_search,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        connectivity=container.connectivity,
        pipeline=container.pipeline,
        bus=container.bus,
    )
    container.desktop_service = WindowsDesktopService(
        home=container.home,
        config=resolved_cfg,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        bus=container.bus,
        notification_service=container.notification_service,
        knowledge_service=container.knowledge_service,
        hardware=container.hardware,
        working_dir=tool_ctx.working_dir,
    )
    tool_ctx.desktop_service = container.desktop_service
    container.plugin_manager._knowledge_service = container.knowledge_service
    container.plugin_manager._desktop_service = container.desktop_service
    register_desktop_plugin(container.plugin_manager, container.desktop_service)
    container.orchestrator = AutonomousTaskOrchestrator(
        db=db_manager.core,
        agent_factory=_build_agent,
        pipeline=container.pipeline,
        tool_executor=container.tool_executor,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        notification_service=container.notification_service,
        bus=container.bus,
        config=resolved_cfg,
        desktop_service=container.desktop_service,
        max_concurrent_tasks=1,
    )
    container.proactive_service = ProactiveAssistantService(
        db=db_manager.core,
        notification_service=container.notification_service,
        approval_store=container.approval_store,
        audit_logger=container.audit_logger,
        bus=container.bus,
        hardware=container.hardware,
        desktop_service=container.desktop_service,
        plugin_manager=container.plugin_manager,
        task_scheduler=container.task_scheduler,
        orchestrator=container.orchestrator,
        knowledge_service=container.knowledge_service,
        home=container.home,
    )
    container.voice_controller = VoiceController(
        home=container.home,
        bus=container.bus,
        connectivity=container.connectivity,
        pipeline=container.pipeline,
        approvals=container.approval_store,
        credentials=container.credentials,
        plugin_manager=container.plugin_manager,
        notification_service=container.notification_service,
        security_research=container.security_research,
        memory_store=container.memory_store,
        knowledge_service=container.knowledge_service,
        desktop_service=container.desktop_service,
        task_scheduler=container.task_scheduler,
        agent_manager=container.agent_manager,
        hardware=container.hardware,
        config=resolved_cfg,
    )
    container.voice_controller._proactive = container.proactive_service
    container.diagnostics_service = SelfDiagnosticsService(container)
    container.voice_controller._diagnostics = container.diagnostics_service
    container.digital_twin = DigitalTwinService(container)
    container.research_service = ResearchDepartmentService(
        db=db_manager.knowledge,
        pipeline=container.pipeline,
        hybrid_search=container.hybrid_search,
        knowledge_service=container.knowledge_service,
        connectivity=container.connectivity,
        desktop_service=container.desktop_service,
        notification_service=container.notification_service,
        bus=container.bus,
    )
    container.voice_controller._digital_twin = container.digital_twin
    container.voice_controller._research = container.research_service
    container.register_cleanup(container.voice_controller.shutdown)
    container.notification_service.attach_voice_controller(container.voice_controller)

    return container
