"""Built-in, hybrid local+cloud, research, digest, and persistent managed agents (F017-F023)."""

from jarvis.agents.base import BaseAgent, LoopGuard
from jarvis.agents.builtin import (
    ClaudeCodeAgent,
    DeepResearchAgent,
    MorningDigestAgent,
    NativeReActAgent,
    OpenCodeAgent,
    OrchestratorAgent,
    ProactiveAgent,
    ResearchLoopAgent,
    RLMAgent,
    SimpleAgent,
)
from jarvis.agents.digest_evaluator import DigestEvaluation, DigestEvaluator
from jarvis.agents.hybrid import (
    AdvisorsAgent,
    ArchonAgent,
    ConductorAgent,
    MinionsAgent,
    SkillOrchestraAgent,
    ToolOrchestraAgent,
)
from jarvis.agents.manager import AgentExecutor, AgentManager, AgentScheduler, ensure_builtin_agents
from jarvis.agents.specialists import (
    SPECIALIST_SPECS,
    SPECIALISTS_BY_ID,
    SpecialistAgent,
    SpecialistCoordinator,
    SpecialistSpec,
    register_specialist_agents,
)

__all__ = [
    "SPECIALIST_SPECS",
    "SPECIALISTS_BY_ID",
    "AdvisorsAgent",
    "AgentExecutor",
    "AgentManager",
    "AgentScheduler",
    "ArchonAgent",
    "BaseAgent",
    "ClaudeCodeAgent",
    "ConductorAgent",
    "DeepResearchAgent",
    "DigestEvaluation",
    "DigestEvaluator",
    "LoopGuard",
    "MinionsAgent",
    "MorningDigestAgent",
    "NativeReActAgent",
    "OpenCodeAgent",
    "OrchestratorAgent",
    "ProactiveAgent",
    "RLMAgent",
    "ResearchLoopAgent",
    "SimpleAgent",
    "SkillOrchestraAgent",
    "SpecialistAgent",
    "SpecialistCoordinator",
    "SpecialistSpec",
    "ToolOrchestraAgent",
    "ensure_builtin_agents",
    "register_specialist_agents",
]
