"""Base tool definitions, runtime context, and OpenAI JSON schema converter (F031)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.types import ToolResult


@dataclass(slots=True)
class ToolDefinition:
    """Metadata describing a registered tool for discovery, UI wizards, and LLM tool calling."""

    name: str
    description: str
    category: str
    parameters: dict[str, Any]
    capabilities: list[str] = field(default_factory=list)
    requires_approval: bool = False
    is_template: bool = False
    taints_session: str | None = None
    external_credentials: list[str] = field(default_factory=list)

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def to_catalog_entry(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "parameters": self.parameters,
            "capabilities": self.capabilities,
            "requires_approval": self.requires_approval,
            "is_template": self.is_template,
            "external_credentials": self.external_credentials,
        }


@dataclass(slots=True)
class ToolExecutionContext:
    """Dependencies injected into tool runs by ToolExecutor."""

    agent_id: str = "_default"
    session_id: str = ""
    working_dir: Path | None = None
    allowed_dirs: list[str] = field(default_factory=list)
    memory_store: Any = None
    fact_store: Any = None
    knowledge_graph: Any = None
    hybrid_search: Any = None
    skill_manager: Any = None
    scheduler: Any = None
    sandbox: Any = None
    credentials: Any = None
    http_transport: Any = None
    hardware: Any = None
    desktop_service: Any = None


class BaseTool(ABC):
    """Contract implemented by built-in Python tools and declarative TOML tools."""

    definition: ToolDefinition

    @abstractmethod
    def execute(self, args: dict[str, Any], ctx: ToolExecutionContext) -> ToolResult:
        """Execute the tool using validated arguments and execution context."""
