"""Pydantic request and response schemas for the Jarvis REST/SSE API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatMessageIn(BaseModel):
    role: str = "user"
    content: str = ""
    images: list[str] = Field(default_factory=list)


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessageIn]
    stream: bool = False
    temperature: float = 0.7
    max_tokens: int = 1024
    engine: str | None = None
    agent: str = "simple"
    session_id: str | None = None
    tools: list[str] | None = None


class ModelActionRequest(BaseModel):
    model: str
    engine: str = "ollama"


class ResearchRequest(BaseModel):
    query: str
    model: str | None = None
    clarification_answer: str = ""


class ManagedAgentCreateRequest(BaseModel):
    name: str
    agent_type: str = "native_react"
    template_id: str = ""
    model: str = "qwen3.5:2b"
    engine: str = "ollama"
    schedule_type: str = "manual"
    schedule_value: str = ""
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    system_prompt: str = ""
    learning_enabled: bool = False
    budget_usd: float = 0.0


class ManagedAgentUpdateRequest(BaseModel):
    name: str | None = None
    model: str | None = None
    engine: str | None = None
    schedule_type: str | None = None
    schedule_value: str | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    system_prompt: str | None = None
    learning_enabled: bool | None = None
    budget_usd: float | None = None


class TaskCreateRequest(BaseModel):
    title: str
    description: str = ""


class TaskUpdateRequest(BaseModel):
    status: str | None = None
    findings: list[str] | None = None


class ChannelBindRequest(BaseModel):
    channel: str
    peer_id: str = "*"
    mode: str = "dedicated"
    session_id: str | None = None


class AgentMessageRequest(BaseModel):
    content: str
    role: str = "user"
    stream: bool = False


class ConnectorConnectRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    tokens: dict[str, Any] = Field(default_factory=dict)
    verify_slack: bool = False


class OAuthExchangeRequest(BaseModel):
    code: str
    client_id: str
    client_secret: str
    redirect_uri: str


class ConnectorSyncRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    full: bool = False


class PasteIngestRequest(BaseModel):
    title: str = "Pasted Note"
    content: str
    source: str = "paste"


class MemoryStoreRequest(BaseModel):
    content: str
    source: str = "memory"
    metadata: dict[str, Any] = Field(default_factory=dict)


class FactCreateRequest(BaseModel):
    fact: str
    category: str = "general"
    trust: str = "trusted"


class ApprovalResolveRequest(BaseModel):
    approve: bool
    remember: bool = False
    notes: str = ""


class TraceFeedbackRequest(BaseModel):
    feedback: float
    outcome: str | None = None


class SessionCreateRequest(BaseModel):
    user_id: str
    channel: str = "web"
    channel_user_id: str = ""
    display_name: str = ""


class SessionCheckpointRequest(BaseModel):
    label: str = "manual"


class SessionRewindRequest(BaseModel):
    checkpoint_id: str


class SkillImportRequest(BaseModel):
    url: str | None = None
    manifest: dict[str, Any] | None = None


class PersonalOptimizeRequest(BaseModel):
    workflow_id: str = "default"
    max_trials: int = 4


class DigestGenerateRequest(BaseModel):
    sections: list[str] | None = None


class TTSRequest(BaseModel):
    text: str
    backend: str = "local"
    voice: str = "default"
    speed: float = 1.0


class AnalyticsConsentRequest(BaseModel):
    enabled: bool
    leaderboard_enabled: bool | None = None


class CloudKeysUpdateRequest(BaseModel):
    keys: dict[str, str] = Field(default_factory=dict)


class ToolCredentialRequest(BaseModel):
    key: str
    value: str


class SchedulerCreateRequest(BaseModel):
    name: str
    prompt: str
    schedule: str = "1h"
    agent: str = "native_react"
    tools: list[str] = Field(default_factory=list)


class EvalRunRequest(BaseModel):
    benchmark: str = "math_basic"
    model: str | None = None
    engine: str | None = None
