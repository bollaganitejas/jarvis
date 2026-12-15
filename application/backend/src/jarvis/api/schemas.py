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
    task_type: str | None = None
    model_override: bool = False
    response_style: str | None = None
    background: bool = False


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


class RuntimeModeRequest(BaseModel):
    offline_only: bool | None = None
    auto_fallback_local: bool | None = None
    fallback_model: str | None = None
    cloud_consent: dict[str, bool] | None = None


class RouterUpdateRequest(BaseModel):
    task_routes: dict[str, str] | None = None
    per_agent_models: dict[str, str] | None = None
    route_fallbacks: dict[str, list[str]] | None = None
    route_reasoning: dict[str, str] | None = None
    provider_priority: list[str] | None = None
    routing_mode: str | None = None
    short_response_mode: bool | None = None
    response_style: str | None = None
    fast_response_mode: bool | None = None
    context_max_tokens: int | None = None
    reasoning_effort: str | None = None


class ProviderTestRequest(BaseModel):
    test_model: str | None = None


class RoutePreviewRequest(BaseModel):
    prompt: str = ""
    model: str | None = None
    engine: str | None = None
    agent: str | None = None
    task_type: str | None = None
    model_override: bool = False


class ProviderToggleRequest(BaseModel):
    enabled: bool


class ProviderCredentialRequest(BaseModel):
    api_key: str


class VoiceWakeRequest(BaseModel):
    phrase: str = "hey jarvis"


class VoiceCommandRequest(BaseModel):
    transcript: str
    require_wake: bool = False
    speak: bool | None = None


class VoiceSettingsUpdateRequest(BaseModel):
    voice_enabled: bool | None = None
    wake_word_enabled: bool | None = None
    wake_phrases: list[str] | None = None
    wake_sensitivity: float | None = None
    stt_backend: str | None = None
    tts_backend: str | None = None
    voice: str | None = None
    speed: float | None = None
    volume: float | None = None
    pause_seconds: float | None = None
    input_device: str | None = None
    output_device: str | None = None
    push_to_talk: bool | None = None
    vad_enabled: bool | None = None
    vad_threshold: float | None = None
    noise_floor_rms: float | None = None
    follow_up_window_seconds: float | None = None
    barge_in_enabled: bool | None = None
    speak_responses: bool | None = None
    speak_notifications: bool | None = None
    continuous_recording: bool | None = None
    store_conversations: bool | None = None


class VoiceServiceControlRequest(BaseModel):
    action: str = "status"


class PluginInstallRequest(BaseModel):
    manifest: dict[str, Any]
    enabled: bool = True


class PluginConfigRequest(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


class PluginExecuteRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    agent_id: str = "user"
    approved_id: str | None = None


class NotificationSettingsRequest(BaseModel):
    in_app_enabled: bool | None = None
    desktop_enabled: bool | None = None
    telegram_enabled: bool | None = None
    telegram_chat_id: str | None = None
    email_enabled: bool | None = None
    email_to: str | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_user: str | None = None
    smtp_use_tls: bool | None = None
    tts_announce: bool | None = None
    whatsapp_enabled: bool | None = None
    whatsapp_to: str | None = None
    quiet_hours_enabled: bool | None = None
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    quiet_hours_allow_critical: bool | None = None
    min_priority_external: str | None = None
    dedup_window_seconds: int | None = Field(default=None, ge=0, le=86400)


class NotificationCreateRequest(BaseModel):
    event_type: str = "task_finished"
    title: str
    message: str
    severity: str = "info"
    priority: str | None = None
    dedup_key: str = ""
    quiet_hhmm_override: str | None = None
    confidential: bool = False
    announce: bool | None = None


class ProactiveReminderCreateRequest(BaseModel):
    title: str = Field(..., min_length=1)
    message: str = ""
    kind: str = "task"
    project: str = ""
    due_at: str = ""
    priority: str = "normal"
    repeat_interval_s: int = Field(default=0, ge=0)


class PersonalSkillCreateRequest(BaseModel):
    name: str = ""
    description: str = ""
    trigger_phrase: str = ""
    steps: list[dict[str, Any]] | None = None
    instruction: str = ""
    enabled: bool = True


class PersonalSkillUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    trigger_phrase: str | None = None
    steps: list[dict[str, Any]] | None = None
    enabled: bool | None = None


class PersonalSkillRunRequest(BaseModel):
    approved_id: str = ""


class DiagnosticsRecoveryRequest(BaseModel):
    action: str = Field(..., min_length=1)
    target: str = ""
    approved_id: str = ""


class DiagnosticsUnloadRequest(BaseModel):
    model: str = ""


class SecurityProgramCreateRequest(BaseModel):
    name: str
    program_type: str = "local_lab"
    authorized_by: str = "owner"
    domains: list[str] = Field(default_factory=list)
    cidr_ranges: list[str] = Field(default_factory=list)
    repo_paths: list[str] = Field(default_factory=list)
    excluded_targets: list[str] = Field(default_factory=list)
    notes: str = ""


class SecurityScopeCheckRequest(BaseModel):
    program_id: str
    target: str
    domain: str = "web_api"


class SecurityEngagementStartRequest(BaseModel):
    program_id: str
    domain: str
    target: str
    title: str = ""
    approved_id: str | None = None


class SecurityFindingCreateRequest(BaseModel):
    engagement_id: str
    severity: str = "medium"
    title: str
    description: str
    evidence: str = ""
    remediation: str = ""


class SecurityFindingStatusRequest(BaseModel):
    status: str


class SecurityReportGenerateRequest(BaseModel):
    engagement_id: str
    title: str = ""


class SecurityAnalyzeRequest(BaseModel):
    program_id: str
    domain: str
    target: str
    artifact: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    use_llm: bool = False
    approved_id: str | None = None


class PersonalMemoryCreateRequest(BaseModel):
    content: str
    category: str = "note"
    title: str = ""
    project: str = ""
    tags: list[str] = Field(default_factory=list)
    require_approval: bool = False
    source: str = "user"


class PersonalMemoryUpdateRequest(BaseModel):
    content: str | None = None
    title: str | None = None
    category: str | None = None
    project: str | None = None
    tags: list[str] | None = None


class DirectoryIndexRequest(BaseModel):
    path: str
    project: str = ""
    approved: bool = False
    max_files: int = 400


class BookmarkCreateRequest(BaseModel):
    url: str
    title: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    collection: str = "general"
    project: str = ""
    user_notes: str = ""
    fetch: bool = False
    related_doc_ids: list[str] = Field(default_factory=list)


class BookmarkUpdateRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    collection: str | None = None
    project: str | None = None
    user_notes: str | None = None
    mark_visited: bool = False


class BookmarkImportRequest(BaseModel):
    raw_content: str
    collection: str = "imported"
    project: str = ""
    authorized: bool = False


class RelationCreateRequest(BaseModel):
    source_node: str
    target_node: str
    relation_type: str = "related_to"


class KnowledgeAskRequest(BaseModel):
    question: str


class DesktopPolicyUpdateRequest(BaseModel):
    authorized_dirs: list[str] | None = None
    allow_clipboard: bool | None = None
    allow_screenshots: bool | None = None
    add_website_alias: str | None = None
    add_website_url: str | None = None
    add_app_id: str | None = None
    add_app_command: list[str] | None = None


class DesktopAppOpenRequest(BaseModel):
    app: str
    dry_run: bool = False


class DesktopPathRequest(BaseModel):
    path: str
    max_chars: int = 20000


class DesktopClipboardRequest(BaseModel):
    action: str = "read"
    text: str = ""
    approved: bool = False
    approval_id: str = ""


class DesktopScreenshotRequest(BaseModel):
    filename: str = ""
    approved: bool = False
    approval_id: str = ""


class DesktopProcessStopRequest(BaseModel):
    pid: int
    approved: bool = False
    approval_id: str = ""


class DesktopWebsiteOpenRequest(BaseModel):
    site: str


class DesktopWindowControlRequest(BaseModel):
    window: str | int
    action: str = "focus"
    approved: bool = False
    approval_id: str = ""


class DesktopWorkflowRunRequest(BaseModel):
    workflow_id: str = "project_tests"
    project_path: str = ""
    approved: bool = False
    approval_id: str = ""


class DesktopEmergencyStopRequest(BaseModel):
    reason: str = "User triggered emergency stop"


class OrchestratorTaskCreateRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    preferred_agent: str = ""
    preferred_model: str = ""
    preferred_tools: list[str] = Field(default_factory=list)
    max_retries: int = Field(default=1, ge=0, le=5)
    require_approval: bool = False
    auto_run: bool = False
    background: bool = False


class OrchestratorTaskApproveRequest(BaseModel):
    approve: bool = True
    remember: bool = False
    notes: str = ""
    resume_execution: bool = True


class OrchestratorTaskCancelRequest(BaseModel):
    reason: str = "Cancelled by user"


class OrchestratorControlsRequest(BaseModel):
    action: str = "status"
    reason: str = ""
    notes: str = ""
    max_concurrent_tasks: int | None = Field(default=None, ge=1, le=4)


class SpecialistAssignmentRequest(BaseModel):
    model: str | None = None
    provider: str | None = None
    fallback_models: list[str] | None = None


class CollaborateRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    workflow: str = "auto"
    agent_ids: list[str] | None = None
    max_parallel: int = Field(default=2, ge=1, le=2)
    use_cache: bool = True


class ResearchProjectCreateRequest(BaseModel):
    topic: str = Field(..., min_length=1)
    title: str = ""
    notes: str = ""
    web_urls: list[str] = Field(default_factory=list)
    local_paths: list[str] = Field(default_factory=list)
    use_web: bool = True
    run_now: bool = True


class ResearchProjectNotesRequest(BaseModel):
    title: str | None = None
    notes: str | None = None


class ResearchProjectRunRequest(BaseModel):
    web_urls: list[str] = Field(default_factory=list)
    local_paths: list[str] = Field(default_factory=list)
    use_web: bool = True
