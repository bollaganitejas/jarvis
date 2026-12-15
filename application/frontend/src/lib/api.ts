import { consumeSSE } from "./sse";
import type {
  ApprovalAction,
  AudioDevicesResponse,
  AutonomousTask,
  BookmarkItem,
  BoundaryReport,
  CollaborationRun,
  ConnectorItem,
  DesktopFileMatch,
  DesktopMetrics,
  DesktopProcessItem,
  DesktopStatus,
  DesktopWindowItem,
  DiagnosticsReport,
  DigestItem,
  DigitalTwinSnapshot,
  IndexedDirectoryItem,
  IndexedDocumentItem,
  KnowledgeOverview,
  KnowledgeSearchResponse,
  ManagedAgent,
  ModelItem,
  ModelsHealthReport,
  NotificationItem,
  NotificationSettings,
  OrchestratorControls,
  PersonalMemoryItem,
  PersonalSkill,
  PersonalSkillStep,
  PluginActivityItem,
  PluginItem,
  ProactiveReminder,
  ProviderInfo,
  ResearchEvent,
  ResearchProjectItem,
  RuntimeStatus,
  SavingsSummary,
  ScheduledTaskItem,
  SecurityEngagement,
  SecurityFinding,
  SecurityProgram,
  SecurityReportItem,
  SessionDetail,
  SessionSummary,
  SkillItem,
  SpecialistAgentItem,
  SystemInfo,
  TelemetryStats,
  TelemetrySummary,
  ToolItem,
  VoiceStatus,
} from "./types";
import { getClientTimezone } from "./utils";

const STORAGE_BASE_URL = "jarvis.apiBaseUrl";
const STORAGE_API_KEY = "jarvis.apiKey";

export function getApiConfig(): { baseUrl: string; apiKey: string } {
  try {
    return {
      baseUrl: (localStorage.getItem(STORAGE_BASE_URL) ?? "").replace(/\/$/, ""),
      apiKey: localStorage.getItem(STORAGE_API_KEY) ?? "",
    };
  } catch {
    return { baseUrl: "", apiKey: "" };
  }
}

export function saveApiConfig(baseUrl: string, apiKey: string): void {
  try {
    localStorage.setItem(STORAGE_BASE_URL, baseUrl.trim().replace(/\/$/, ""));
    localStorage.setItem(STORAGE_API_KEY, apiKey.trim());
  } catch {
    // Ignore storage unavailability cleanly
  }
}

export function buildHeaders(extra?: HeadersInit): Headers {
  const { apiKey } = getApiConfig();
  const headers = new Headers(extra);
  headers.set("X-Timezone", getClientTimezone());
  if (apiKey) {
    headers.set("Authorization", `Bearer ${apiKey}`);
  }
  return headers;
}

export function apiUrl(path: string): string {
  const { baseUrl } = getApiConfig();
  return baseUrl ? `${baseUrl}${path}` : path;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = buildHeaders(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(apiUrl(path), { ...init, headers });
  if (!resp.ok) {
    const errText = await resp.text().catch(() => resp.statusText);
    throw new Error(errText || `Request failed (${resp.status})`);
  }
  return (await resp.json()) as T;
}

async function requestText(path: string, init: RequestInit = {}): Promise<string> {
  const headers = buildHeaders(init.headers);
  const resp = await fetch(apiUrl(path), { ...init, headers });
  if (!resp.ok) {
    const errText = await resp.text().catch(() => resp.statusText);
    throw new Error(errText || `Request failed (${resp.status})`);
  }
  return await resp.text();
}

export const jarvisApi = {
  health: () => requestJson<{ status: string; version: string }>("/health"),
  info: () => requestJson<SystemInfo>("/v1/info"),
  models: () => requestJson<{ data: ModelItem[] }>("/v1/models"),
  modelsHealth: () => requestJson<ModelsHealthReport>("/v1/models/health"),
  pullModel: (model: string, engine = "ollama") =>
    requestJson<Record<string, unknown>>("/v1/models/pull", {
      method: "POST",
      body: JSON.stringify({ model, engine }),
    }),
  deleteModel: (model: string, engine = "ollama") =>
    requestJson<Record<string, unknown>>(`/v1/models/${encodeURIComponent(model)}?engine=${encodeURIComponent(engine)}`, {
      method: "DELETE",
    }),
  savings: () => requestJson<SavingsSummary>("/v1/savings"),

  // Runtime mode, routing & providers
  runtimeStatus: (refresh = false) =>
    requestJson<RuntimeStatus>(`/v1/runtime/status?refresh=${refresh ? "true" : "false"}`),
  setRuntimeMode: (body: {
    offline_only?: boolean;
    auto_fallback_local?: boolean;
    fallback_model?: string;
    cloud_consent?: Record<string, boolean>;
  }) => requestJson<RuntimeStatus>("/v1/runtime/mode", { method: "POST", body: JSON.stringify(body) }),
  updateRouter: (body: {
    task_routes?: Record<string, string>;
    per_agent_models?: Record<string, string>;
    route_fallbacks?: Record<string, string[]>;
    route_reasoning?: Record<string, string>;
    provider_priority?: string[];
    routing_mode?: "auto" | "manual";
    short_response_mode?: boolean;
    response_style?: "brief" | "normal" | "detailed";
    fast_response_mode?: boolean;
    context_max_tokens?: number;
    reasoning_effort?: string;
  }) => requestJson<RuntimeStatus>("/v1/runtime/router", { method: "POST", body: JSON.stringify(body) }),
  performanceStats: () =>
    requestJson<{
      pipeline: Record<string, number>;
      usage: Record<string, unknown>;
      project_cache?: Record<string, number>;
    }>("/v1/performance"),
  previewRoute: (body: {
    prompt: string;
    model?: string;
    agent?: string;
    task_type?: string;
    model_override?: boolean;
  }) =>
    requestJson<{
      engine: string;
      model: string;
      provider: string;
      reason: string;
      fallback_used: boolean;
      blocked: boolean;
    }>("/v1/runtime/route-preview", { method: "POST", body: JSON.stringify(body) }),

  providers: () =>
    requestJson<{
      providers: ProviderInfo[];
      runtime_status: RuntimeStatus;
      usage_summary: Record<string, unknown>;
    }>("/v1/providers"),
  toggleProvider: (id: string, enabled: boolean) =>
    requestJson<{ provider_id: string; enabled: boolean }>(`/v1/providers/${id}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  setProviderCredentials: (id: string, apiKey: string) =>
    requestJson<{ provider_id: string; configured: boolean }>(`/v1/providers/${id}/credentials`, {
      method: "POST",
      body: JSON.stringify({ api_key: apiKey }),
    }),
  testProvider: (id: string, testModel?: string) =>
    requestJson<{
      ok: boolean;
      provider_id: string;
      blocked_offline: boolean;
      models: string[];
      model_verified?: boolean | null;
      verified_model?: string;
      message: string;
    }>(`/v1/providers/${id}/test`, {
      method: "POST",
      ...(testModel ? { body: JSON.stringify({ test_model: testModel }) } : {}),
    }),
  discoverProvider: (id: string) =>
    requestJson<{ provider_id: string; models: Array<Record<string, unknown>>; count: number }>(
      `/v1/providers/${id}/discover`,
      { method: "POST" }
    ),

  // Plugins Marketplace & execution
  plugins: (offlineOnly?: boolean) =>
    requestJson<{ plugins: PluginItem[]; count: number }>(
      offlineOnly === undefined ? "/v1/plugins" : `/v1/plugins?offline_only=${offlineOnly ? "true" : "false"}`
    ),
  installPlugin: (manifest: Record<string, unknown>, enabled = true) =>
    requestJson<PluginItem>("/v1/plugins/install", {
      method: "POST",
      body: JSON.stringify({ manifest, enabled }),
    }),
  uninstallPlugin: (id: string) =>
    requestJson<{ deleted: boolean }>(`/v1/plugins/${id}`, { method: "DELETE" }),
  enablePlugin: (id: string) => requestJson<PluginItem>(`/v1/plugins/${id}/enable`, { method: "POST" }),
  disablePlugin: (id: string) => requestJson<PluginItem>(`/v1/plugins/${id}/disable`, { method: "POST" }),
  configurePlugin: (id: string, config: Record<string, unknown>) =>
    requestJson<PluginItem>(`/v1/plugins/${id}/config`, {
      method: "POST",
      body: JSON.stringify({ config }),
    }),
  executePlugin: (id: string, argumentsObj: Record<string, unknown>, approvedId?: string) =>
    requestJson<{
      plugin_id?: string;
      ok: boolean;
      result?: Record<string, unknown>;
      approval_required?: boolean;
      approval_id?: string;
      detail?: string;
    }>(`/v1/plugins/${id}/execute`, {
      method: "POST",
      body: JSON.stringify({ arguments: argumentsObj, approved_id: approvedId }),
    }),
  pluginActivity: (id: string, limit = 15) =>
    requestJson<{ plugin_id: string; activity: PluginActivityItem[] }>(
      `/v1/plugins/${encodeURIComponent(id)}/activity?limit=${limit}`
    ),
  setToolCredential: (toolName: string, key: string, value: string) =>
    requestJson<{ tool: string; key: string; configured: boolean }>(
      `/v1/tools/${encodeURIComponent(toolName)}/credentials`,
      { method: "POST", body: JSON.stringify({ key, value }) }
    ),

  // Offline voice control
  voiceStatus: () => requestJson<VoiceStatus>("/v1/voice/status"),
  voiceWake: (phrase = "hey jarvis") =>
    requestJson<{ detected: boolean; phrase: string; state: string }>("/v1/voice/wake", {
      method: "POST",
      body: JSON.stringify({ phrase }),
    }),
  voiceInterrupt: () => requestJson<{ interrupted: boolean; state: string }>("/v1/voice/interrupt", { method: "POST" }),
  async voiceAudio(
    blob: Blob,
    requireWake = false,
    speak = true
  ): Promise<{
    ok: boolean;
    ignored: boolean;
    transcript?: string;
    intent: string;
    sensitive: boolean;
    requires_confirmation: boolean;
    response: string;
    ui_action?: { type: string; route?: string };
    data?: Record<string, unknown>;
    audio?: { audio_base64?: string; backend?: string };
  }> {
    const form = new FormData();
    form.append("file", blob, "voice.wav");
    return requestJson(`/v1/voice/audio?require_wake=${requireWake ? "true" : "false"}&speak=${speak ? "true" : "false"}`, {
      method: "POST",
      body: form,
    });
  },
  voiceCommand: (transcript: string, requireWake = false, speak = true) =>
    requestJson<{
      ok: boolean;
      ignored: boolean;
      intent: string;
      sensitive: boolean;
      requires_confirmation: boolean;
      response: string;
      ui_action?: { type: string; route?: string };
      data?: Record<string, unknown>;
      audio?: { audio_base64?: string; backend?: string };
    }>("/v1/voice/command", {
      method: "POST",
      body: JSON.stringify({ transcript, require_wake: requireWake, speak }),
    }),
  voiceDevices: () => requestJson<AudioDevicesResponse>("/v1/voice/devices"),
  async voiceCalibrate(blob: Blob): Promise<{
    noise_floor_rms: number;
    noise_floor_db: number;
    recommended_vad_threshold: number;
  }> {
    const form = new FormData();
    form.append("file", blob, "calibration.wav");
    return requestJson("/v1/voice/calibrate", { method: "POST", body: form });
  },
  voiceServiceControl: (action: "start" | "stop" | "status") =>
    requestJson<{ ok: boolean; worker: NonNullable<VoiceStatus["worker"]> }>("/v1/voice/service", {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  updateVoiceSettings: (body: Record<string, unknown>) =>
    requestJson<VoiceStatus>("/v1/voice/settings", { method: "POST", body: JSON.stringify(body) }),

  // Notifications
  notifications: (unreadOnly = false, limit = 50) =>
    requestJson<{ notifications: NotificationItem[]; unread_count: number }>(
      `/v1/notifications?unread_only=${unreadOnly ? "true" : "false"}&limit=${limit}`
    ),
  markNotificationRead: (id: string) =>
    requestJson<{ id: string; read: boolean; unread_count: number }>(`/v1/notifications/${id}/read`, {
      method: "POST",
    }),
  markAllNotificationsRead: () =>
    requestJson<{ marked_read: number; unread_count: number }>("/v1/notifications/read-all", {
      method: "POST",
    }),
  notificationSettings: () => requestJson<NotificationSettings>("/v1/notifications/settings"),
  updateNotificationSettings: (body: Partial<NotificationSettings>) =>
    requestJson<NotificationSettings>("/v1/notifications/settings", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  sendTestNotification: (body: { event_type?: string; title: string; message: string; priority?: string; confidential?: boolean }) =>
    requestJson<NotificationItem>("/v1/notifications/test", { method: "POST", body: JSON.stringify(body) }),

  // Prompt 9 Proactive Assistant
  proactiveReminders: (status?: string) =>
    requestJson<{ reminders: ProactiveReminder[] }>(
      status ? `/v1/proactive/reminders?status=${encodeURIComponent(status)}` : "/v1/proactive/reminders"
    ),
  createProactiveReminder: (body: {
    title: string;
    message?: string;
    kind?: string;
    project?: string;
    due_at?: string;
    priority?: string;
    repeat_interval_s?: number;
  }) =>
    requestJson<ProactiveReminder>("/v1/proactive/reminders", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  dismissProactiveReminder: (id: string) =>
    requestJson<ProactiveReminder>(`/v1/proactive/reminders/${encodeURIComponent(id)}/dismiss`, {
      method: "POST",
    }),
  deleteProactiveReminder: (id: string) =>
    requestJson<{ deleted: boolean }>(`/v1/proactive/reminders/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  checkProactiveReminders: () =>
    requestJson<{ triggered_count: number; triggered: unknown[] }>("/v1/proactive/check-reminders", {
      method: "POST",
    }),
  runProactiveHealthCheck: () =>
    requestJson<{ healthy: boolean; alerts: string[] }>("/v1/proactive/health-check", {
      method: "POST",
    }),
  runProactiveDailySummary: () =>
    requestJson<{ summary: string }>("/v1/proactive/daily-summary", {
      method: "POST",
    }),

  async streamChat(
    body: {
      model?: string;
      messages: Array<{ role: string; content: string; images?: string[] }>;
      engine?: string;
      agent?: string;
      session_id?: string;
      temperature?: number;
      max_tokens?: number;
      task_type?: string;
      model_override?: boolean;
      response_style?: "brief" | "normal" | "detailed";
      background?: boolean;
    },
    handlers: {
      onToken: (delta: string) => void;
      onToolCall?: (tc: unknown) => void;
      onTelemetry?: (t: TelemetryStats) => void;
      onError?: (msg: string) => void;
    },
    signal?: AbortSignal
  ): Promise<void> {
    const headers = buildHeaders({ "Content-Type": "application/json" });
    await consumeSSE<{
      choices?: Array<{ delta?: { content?: string; tool_calls?: unknown[] }; finish_reason?: string | null }>;
      telemetry?: TelemetryStats;
      error?: { message?: string };
    }>(
      apiUrl("/v1/chat/completions"),
      {
        method: "POST",
        headers,
        body: JSON.stringify({ ...body, stream: true }),
        signal,
      },
      (frame) => {
        if (frame.error?.message) {
          handlers.onError?.(frame.error.message);
          return;
        }
        const delta = frame.choices?.[0]?.delta;
        if (delta?.content) handlers.onToken(delta.content);
        if (delta?.tool_calls && handlers.onToolCall) {
          for (const tc of delta.tool_calls) handlers.onToolCall(tc);
        }
        if (frame.telemetry && handlers.onTelemetry) {
          handlers.onTelemetry(frame.telemetry);
        }
      }
    );
  },

  async streamResearch(
    body: { query: string; model?: string; clarification_answer?: string },
    onEvent: (ev: ResearchEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const headers = buildHeaders({ "Content-Type": "application/json" });
    await consumeSSE<ResearchEvent>(
      apiUrl("/api/research"),
      {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal,
      },
      onEvent
    );
  },

  connectors: () => requestJson<{ connectors: ConnectorItem[] }>("/v1/connectors"),
  connectorsCatalog: () => requestJson<{ connectors: ConnectorItem[] }>("/v1/connectors"),
  connectConnector: (id: string, body: Record<string, unknown>) =>
    requestJson<{ connector_id: string; configured: boolean }>(`/v1/connectors/${id}/connect`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  syncConnector: (id: string, config?: Record<string, string>) =>
    requestJson<Record<string, unknown>>(`/v1/connectors/${id}/sync`, {
      method: "POST",
      body: JSON.stringify({ config: config ?? {} }),
    }),
  uploadedFiles: () => requestJson<{ files: Array<Record<string, unknown>> }>("/v1/connectors/upload/files"),
  pasteNote: (title: string, content: string) =>
    requestJson<Record<string, unknown>>("/v1/connectors/paste", {
      method: "POST",
      body: JSON.stringify({ title, content }),
    }),
  ingestPaste: (title: string, content: string) =>
    requestJson<Record<string, unknown>>("/v1/connectors/paste", {
      method: "POST",
      body: JSON.stringify({ title, content }),
    }),
  async uploadFile(file: File): Promise<Record<string, unknown>> {
    const form = new FormData();
    form.append("file", file);
    return requestJson<Record<string, unknown>>("/v1/connectors/upload/ingest", { method: "POST", body: form });
  },

  toolsCatalog: () => requestJson<{ tools: ToolItem[] }>("/v1/tools/catalog"),
  managedAgents: () => requestJson<{ agents: ManagedAgent[] }>("/v1/managed-agents"),
  createManagedAgent: (body: {
    name: string;
    agent_type: string;
    schedule_type: string;
    schedule_value?: string;
    tools: string[];
    model?: string;
  }) =>
    requestJson<ManagedAgent>("/v1/managed-agents", { method: "POST", body: JSON.stringify(body) }),
  pauseAgent: (id: string) => requestJson<ManagedAgent>(`/v1/managed-agents/${id}/pause`, { method: "POST" }),
  resumeAgent: (id: string) => requestJson<ManagedAgent>(`/v1/managed-agents/${id}/resume`, { method: "POST" }),
  agentAction: (id: string, action: "pause" | "resume" | "recover" | "run") =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/${action}`, { method: "POST" }),
  runAgentNow: (id: string, prompt: string) =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/run`, {
      method: "POST",
      body: JSON.stringify({ prompt }),
    }),
  agentState: (id: string) =>
    requestJson<{ agent: ManagedAgent; checkpoints: Array<Record<string, unknown>> }>(
      `/v1/managed-agents/${id}/state`
    ),
  agentTasks: (id: string) =>
    requestJson<{ tasks: Array<Record<string, unknown>> }>(`/v1/managed-agents/${id}/tasks`),

  sessions: (activeOnly = false, limit = 50) =>
    requestJson<{ sessions: SessionSummary[] }>(
      `/v1/sessions?active_only=${activeOnly ? "true" : "false"}&limit=${limit}`
    ),
  createSession: (userId = "local_user", displayName = "Command Session") =>
    requestJson<{ session_id: string; user_id: string; created_at: number }>("/v1/sessions", {
      method: "POST",
      body: JSON.stringify({ user_id: userId, channel: "web", display_name: displayName }),
    }),
  getSession: (id: string) => requestJson<SessionDetail>(`/v1/sessions/${id}`),

  skills: () => requestJson<{ skills: SkillItem[] }>("/v1/skills"),
  importSkill: (body: { url?: string; manifest?: Record<string, unknown> }) =>
    requestJson<{ imported: string; description: string }>("/v1/skills/import", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  personalSkills: () => requestJson<{ skills: PersonalSkill[] }>("/v1/skills/personal"),
  createPersonalSkill: (body: {
    name?: string;
    description?: string;
    trigger_phrase?: string;
    steps?: PersonalSkillStep[];
    instruction?: string;
    enabled?: boolean;
  }) =>
    requestJson<PersonalSkill>("/v1/skills/personal", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updatePersonalSkill: (
    id: string,
    body: Partial<Pick<PersonalSkill, "name" | "description" | "trigger_phrase" | "steps" | "enabled">>
  ) =>
    requestJson<PersonalSkill>(`/v1/skills/personal/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  enablePersonalSkill: (id: string) =>
    requestJson<PersonalSkill>(`/v1/skills/personal/${encodeURIComponent(id)}/enable`, { method: "POST" }),
  disablePersonalSkill: (id: string) =>
    requestJson<PersonalSkill>(`/v1/skills/personal/${encodeURIComponent(id)}/disable`, { method: "POST" }),
  deletePersonalSkill: (id: string) =>
    requestJson<{ deleted: boolean }>(`/v1/skills/personal/${encodeURIComponent(id)}`, { method: "DELETE" }),
  runPersonalSkill: (id: string, approvedId = "") =>
    requestJson<{
      ok: boolean;
      approval_required?: boolean;
      approval_id?: string;
      detail?: string;
      results?: unknown[];
      error?: string;
    }>(`/v1/skills/personal/${encodeURIComponent(id)}/run`, {
      method: "POST",
      body: JSON.stringify({ approved_id: approvedId }),
    }),
  agentMessages: (id: string) =>
    requestJson<{ messages: Array<Record<string, unknown>> }>(`/v1/managed-agents/${id}/messages`),
  sendAgentMessage: (id: string, message: string) =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/messages`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),

  scheduledTasks: () => requestJson<{ tasks: ScheduledTaskItem[] }>("/v1/scheduler/tasks"),
  createScheduledTask: (body: { name: string; prompt: string; schedule?: string; agent?: string; tools?: string[] }) =>
    requestJson<ScheduledTaskItem>("/v1/scheduler/tasks", { method: "POST", body: JSON.stringify(body) }),
  runDueTasks: () => requestJson<{ task_runs: unknown[]; agent_runs: unknown[] }>("/v1/scheduler/run-due", { method: "POST" }),

  telemetrySummary: () => requestJson<TelemetrySummary>("/v1/telemetry/summary"),
  telemetryRecent: (limit = 40) =>
    requestJson<{ records: Array<Record<string, unknown>> }>(`/v1/telemetry/recent?limit=${limit}`),
  traces: (q = "") =>
    requestJson<{ traces: Array<Record<string, unknown>> }>(
      q ? `/v1/traces/search?q=${encodeURIComponent(q)}` : "/v1/traces"
    ),
  traceDetail: (id: string) => requestJson<Record<string, unknown>>(`/v1/traces/${id}`),

  memorySearch: (params: { q: string; sources?: string; person?: string; chronological?: boolean }) => {
    const qs = new URLSearchParams({
      q: params.q,
      sources: params.sources ?? "",
      person: params.person ?? "",
      chronological: String(Boolean(params.chronological)),
    });
    return requestJson<{ hits: Array<Record<string, unknown>>; facts: Array<Record<string, unknown>> }>(
      `/v1/memory/search?${qs.toString()}`
    );
  },
  facts: () => requestJson<{ facts: Array<Record<string, unknown>> }>("/v1/memory/facts"),
  addFact: (fact: string, category: string, trust: string) =>
    requestJson<Record<string, unknown>>("/v1/memory/facts", {
      method: "POST",
      body: JSON.stringify({ fact, category, trust }),
    }),
  deleteFact: (id: string) => requestJson<{ deleted: boolean }>(`/v1/memory/facts/${id}`, { method: "DELETE" }),
  memoryGraph: () =>
    requestJson<{ entities: Array<Record<string, unknown>>; relations: Array<Record<string, unknown>> }>(
      "/v1/memory/graph"
    ),

  pendingApprovals: () => requestJson<{ pending: ApprovalAction[] }>("/v1/approvals/pending"),
  resolveApproval: (id: string, approve: boolean, remember = false) =>
    requestJson<ApprovalAction>(`/v1/approvals/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ approve, remember }),
    }),

  securityScan: () => requestJson<BoundaryReport>("/v1/security/scan"),
  securityAudit: () => requestJson<{ events: Array<Record<string, unknown>> }>("/v1/security/audit"),
  verifyAuditChain: () => requestJson<{ valid: boolean; checked_or_failed_id: number }>("/v1/security/audit/verify"),

  digests: () => requestJson<{ digests: DigestItem[] }>("/api/digest"),
  generateDigest: (sections?: string[]) =>
    requestJson<DigestItem>("/api/digest/generate", {
      method: "POST",
      body: JSON.stringify({ sections }),
    }),

  learningHistory: () => requestJson<{ history: Array<Record<string, unknown>> }>("/v1/learning/history"),
  runLearningCycle: () => requestJson<Record<string, unknown>>("/v1/learning/run", { method: "POST" }),
  runPersonalOptimize: (workflowId = "default") =>
    requestJson<Record<string, unknown>>("/v1/optimize/personal", {
      method: "POST",
      body: JSON.stringify({ workflow_id: workflowId, max_trials: 4 }),
    }),

  analyticsStatus: () =>
    requestJson<{ enabled: boolean; leaderboard_enabled: boolean; allowlisted_fields: string[] }>(
      "/v1/analytics/status"
    ),
  setAnalyticsConsent: (enabled: boolean, leaderboardEnabled?: boolean) =>
    requestJson<Record<string, unknown>>("/v1/analytics/consent", {
      method: "POST",
      body: JSON.stringify({ enabled, leaderboard_enabled: leaderboardEnabled }),
    }),
  checkUpdates: () =>
    requestJson<{
      status: string;
      current_version: string;
      latest_version: string;
      update_available: boolean;
      verified: boolean;
      error?: string;
    }>("/v1/updates/check"),

  settingsKeys: () => requestJson<{ cloud: Record<string, boolean>; credentials_path: string }>("/v1/settings/keys"),
  saveCloudKeys: (keys: Record<string, string>) =>
    requestJson<{ cloud: Record<string, boolean>; updated: boolean }>("/v1/settings/keys", {
      method: "POST",
      body: JSON.stringify({ keys }),
    }),

  async transcribeAudio(blob: Blob): Promise<{ text: string; backend?: string }> {
    const form = new FormData();
    form.append("file", blob, "recording.wav");
    return requestJson<{ text: string; backend?: string }>("/v1/speech/stt", { method: "POST", body: form });
  },
  async synthesizeSpeech(text: string, backend = "local"): Promise<Blob> {
    const headers = buildHeaders({ "Content-Type": "application/json" });
    const resp = await fetch(apiUrl("/v1/speech/tts"), {
      method: "POST",
      headers,
      body: JSON.stringify({ text, backend }),
    });
    if (!resp.ok) throw new Error(await resp.text());
    return await resp.blob();
  },

  // Jarvis Security Research Platform (isolated under /v1/security/research/*)
  securityOverview: () =>
    requestJson<{
      summary: {
        programs: number;
        engagements: number;
        findings: number;
        reports: number;
        by_severity: Record<string, number>;
      };
      domains: string[];
    }>("/v1/security/research/overview"),
  securityPrograms: () => requestJson<{ programs: SecurityProgram[] }>("/v1/security/research/programs"),
  createSecurityProgram: (body: {
    name: string;
    program_type: string;
    authorized_by: string;
    domains: string[];
    cidr_ranges?: string[];
    repo_paths?: string[];
    excluded_targets?: string[];
    notes?: string;
  }) =>
    requestJson<SecurityProgram>("/v1/security/research/programs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  checkSecurityScope: (body: { program_id: string; target: string; domain: string }) =>
    requestJson<{ allowed: boolean; target: string; matched_rule: string; reason: string }>(
      "/v1/security/research/scope-check",
      { method: "POST", body: JSON.stringify(body) }
    ),
  securityEngagements: (programId?: string) =>
    requestJson<{ engagements: SecurityEngagement[] }>(
      programId ? `/v1/security/research/engagements?program_id=${encodeURIComponent(programId)}` : "/v1/security/research/engagements"
    ),
  startSecurityEngagement: (body: {
    program_id: string;
    domain: string;
    target: string;
    title?: string;
    approved_id?: string;
  }) =>
    requestJson<
      SecurityEngagement & { approval_required?: boolean; approval_id?: string; detail?: string }
    >("/v1/security/research/engagements", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  securityFindings: () => requestJson<{ findings: SecurityFinding[] }>("/v1/security/research/findings"),
  createSecurityFinding: (body: {
    engagement_id: string;
    severity: string;
    title: string;
    description: string;
    evidence?: string;
    remediation?: string;
  }) =>
    requestJson<SecurityFinding>("/v1/security/research/findings", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  triageSecurityFinding: (findingId: string, status: string) =>
    requestJson<SecurityFinding>(`/v1/security/research/findings/${findingId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  securityReports: () => requestJson<{ reports: SecurityReportItem[] }>("/v1/security/research/reports"),
  generateSecurityReport: (engagementId: string, title?: string) =>
    requestJson<SecurityReportItem>("/v1/security/research/reports", {
      method: "POST",
      body: JSON.stringify({ engagement_id: engagementId, title: title ?? "" }),
    }),
  analyzeSecurityDomain: (body: {
    program_id: string;
    domain: string;
    target: string;
    artifact?: string;
    use_llm?: boolean;
    approved_id?: string;
  }) =>
    requestJson<{
      approval_required?: boolean;
      approval_id?: string;
      engagement?: SecurityEngagement;
      findings?: SecurityFinding[];
      finding_count?: number;
      ai_notes?: string;
    }>("/v1/security/research/analyze", { method: "POST", body: JSON.stringify(body) }),

  // Unified Personal Memory, Knowledge Library & Hyperlink Engine
  knowledgeOverview: () => requestJson<KnowledgeOverview>("/v1/knowledge/overview"),
  knowledgeSearch: (params: {
    q?: string;
    mode?: string;
    domain?: string;
    collection?: string;
    tag?: string;
    project?: string;
    doc_type?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.mode) sp.set("mode", params.mode);
    if (params.domain) sp.set("domain", params.domain);
    if (params.collection) sp.set("collection", params.collection);
    if (params.tag) sp.set("tag", params.tag);
    if (params.project) sp.set("project", params.project);
    if (params.doc_type) sp.set("doc_type", params.doc_type);
    if (params.limit) sp.set("limit", String(params.limit));
    return requestJson<KnowledgeSearchResponse>(`/v1/knowledge/search?${sp.toString()}`);
  },
  knowledgeAsk: (question: string) =>
    requestJson<KnowledgeSearchResponse>("/v1/knowledge/ask", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  knowledgeMemories: (params?: { category?: string; project?: string; include_pending?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.category) sp.set("category", params.category);
    if (params?.project) sp.set("project", params.project);
    if (params?.include_pending !== undefined) sp.set("include_pending", String(params.include_pending));
    return requestJson<{ memories: PersonalMemoryItem[] }>(`/v1/knowledge/memories?${sp.toString()}`);
  },
  createKnowledgeMemory: (body: {
    content: string;
    category?: string;
    title?: string;
    project?: string;
    tags?: string[];
    require_approval?: boolean;
  }) =>
    requestJson<PersonalMemoryItem>("/v1/knowledge/memories", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateKnowledgeMemory: (
    id: string,
    body: { content?: string; title?: string; category?: string; project?: string; tags?: string[] }
  ) =>
    requestJson<PersonalMemoryItem>(`/v1/knowledge/memories/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  approveKnowledgeMemory: (id: string) =>
    requestJson<PersonalMemoryItem>(`/v1/knowledge/memories/${id}/approve`, { method: "POST" }),
  deleteKnowledgeMemory: (id: string) =>
    requestJson<{ deleted: boolean; id: string }>(`/v1/knowledge/memories/${id}`, { method: "DELETE" }),
  knowledgeDocuments: () => requestJson<{ documents: IndexedDocumentItem[] }>("/v1/knowledge/documents"),
  deleteKnowledgeDocument: (docId: string) =>
    requestJson<{ doc_id: string; deleted: boolean; chunks_removed: number }>(
      `/v1/knowledge/documents/${encodeURIComponent(docId)}`,
      { method: "DELETE" }
    ),
  knowledgeDirectories: () => requestJson<{ directories: IndexedDirectoryItem[] }>("/v1/knowledge/directories"),
  indexKnowledgeDirectory: (body: { path: string; project?: string; approved: boolean }) =>
    requestJson<Record<string, unknown>>("/v1/knowledge/directories/index", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  knowledgeBookmarks: (params?: {
    domain?: string;
    collection?: string;
    tag?: string;
    project?: string;
    status?: string;
    sort_by?: string;
  }) => {
    const sp = new URLSearchParams();
    if (params?.domain) sp.set("domain", params.domain);
    if (params?.collection) sp.set("collection", params.collection);
    if (params?.tag) sp.set("tag", params.tag);
    if (params?.project) sp.set("project", params.project);
    if (params?.status) sp.set("status", params.status);
    if (params?.sort_by) sp.set("sort_by", params.sort_by);
    return requestJson<{ bookmarks: BookmarkItem[] }>(`/v1/knowledge/bookmarks?${sp.toString()}`);
  },
  saveBookmark: (body: {
    url: string;
    title?: string;
    description?: string;
    tags?: string[];
    collection?: string;
    project?: string;
    user_notes?: string;
    fetch?: boolean;
  }) =>
    requestJson<{
      duplicate: boolean;
      created: boolean;
      offline_skipped?: boolean;
      bookmark: BookmarkItem;
    }>("/v1/knowledge/bookmarks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateBookmark: (
    id: string,
    body: {
      title?: string;
      description?: string;
      tags?: string[];
      collection?: string;
      project?: string;
      user_notes?: string;
      mark_visited?: boolean;
    }
  ) =>
    requestJson<BookmarkItem>(`/v1/knowledge/bookmarks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  refreshBookmark: (id: string, markOutdated = false) =>
    requestJson<BookmarkItem>(
      `/v1/knowledge/bookmarks/${id}/refresh?mark_outdated=${markOutdated ? "true" : "false"}`,
      { method: "POST" }
    ),
  deleteBookmark: (id: string) =>
    requestJson<{ deleted: boolean; id: string }>(`/v1/knowledge/bookmarks/${id}`, { method: "DELETE" }),
  importBookmarks: (body: {
    raw_content: string;
    collection?: string;
    project?: string;
    authorized: boolean;
  }) =>
    requestJson<{ imported: number; duplicates: number; rejected_unsafe: number }>(
      "/v1/knowledge/bookmarks/import",
      { method: "POST", body: JSON.stringify(body) }
    ),
  exportBookmarks: (fmt: "json" | "html" = "json") =>
    requestText(`/v1/knowledge/bookmarks/export?fmt=${fmt}`),
  addKnowledgeRelation: (body: { source_node: string; target_node: string; relation_type?: string }) =>
    requestJson<{ linked: boolean }>("/v1/knowledge/relations", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Windows 11 Desktop Intelligence Layer (`/v1/desktop/*`)
  desktopStatus: () => requestJson<DesktopStatus>("/v1/desktop/status"),
  updateDesktopPolicy: (body: {
    authorized_dirs?: string[];
    allow_clipboard?: boolean;
    allow_screenshots?: boolean;
    add_website_alias?: string;
    add_website_url?: string;
  }) =>
    requestJson<DesktopStatus>("/v1/desktop/policy", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  desktopEmergencyStop: (reason = "Manual emergency stop from UI") =>
    requestJson<{ emergency_stop: boolean; reason: string; terminated_pids: number[] }>(
      "/v1/desktop/emergency-stop",
      { method: "POST", body: JSON.stringify({ reason }) }
    ),
  resetDesktopEmergencyStop: () =>
    requestJson<{ emergency_stop: boolean; reset: boolean }>("/v1/desktop/emergency-stop/reset", {
      method: "POST",
    }),
  desktopMetrics: () => requestJson<DesktopMetrics>("/v1/desktop/metrics"),
  openDesktopApp: (app: string, dryRun = false) =>
    requestJson<{ app: string; launched: boolean; pid?: number }>("/v1/desktop/apps/open", {
      method: "POST",
      body: JSON.stringify({ app, dry_run: dryRun }),
    }),
  openDesktopPath: (path: string) =>
    requestJson<{ path: string; opened: boolean }>("/v1/desktop/files/open", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  searchDesktopFiles: (q = "", extension = "") => {
    const sp = new URLSearchParams();
    if (q) sp.set("q", q);
    if (extension) sp.set("extension", extension);
    return requestJson<{ matches: DesktopFileMatch[] }>(`/v1/desktop/files/search?${sp.toString()}`);
  },
  desktopClipboard: (action: "read" | "write" | "clear", text = "", approved = false) =>
    requestJson<Record<string, unknown>>("/v1/desktop/clipboard", {
      method: "POST",
      body: JSON.stringify({ action, text, approved }),
    }),
  desktopScreenshot: (filename = "", approved = false) =>
    requestJson<Record<string, unknown>>("/v1/desktop/screenshot", {
      method: "POST",
      body: JSON.stringify({ filename, approved }),
    }),
  desktopProcesses: (filterName = "") =>
    requestJson<{ processes: DesktopProcessItem[] }>(
      `/v1/desktop/processes?filter_name=${encodeURIComponent(filterName)}`
    ),
  stopDesktopProcess: (pid: number, approved = false) =>
    requestJson<Record<string, unknown>>("/v1/desktop/processes/stop", {
      method: "POST",
      body: JSON.stringify({ pid, approved }),
    }),
  desktopWindows: () => requestJson<{ windows: DesktopWindowItem[] }>("/v1/desktop/windows"),
  controlDesktopWindow: (window: string | number, action: string, approved = false) =>
    requestJson<Record<string, unknown>>("/v1/desktop/windows/control", {
      method: "POST",
      body: JSON.stringify({ window, action, approved }),
    }),
  openDesktopWebsite: (site: string) =>
    requestJson<{ url: string; opened: boolean }>("/v1/desktop/websites/open", {
      method: "POST",
      body: JSON.stringify({ site }),
    }),
  runDesktopWorkflow: (workflowId: string, projectPath = "", approved = false) =>
    requestJson<Record<string, unknown>>("/v1/desktop/workflows/run", {
      method: "POST",
      body: JSON.stringify({ workflow_id: workflowId, project_path: projectPath, approved }),
    }),
  desktopNotifications: () =>
    requestJson<{ notifications: Array<Record<string, unknown>>; windows_source_status: string }>(
      "/v1/desktop/notifications"
    ),

  // Prompt 7 Autonomous Task Orchestrator
  orchestratorStatus: () => requestJson<OrchestratorControls>("/v1/orchestrator/status"),
  orchestratorControls: (body: {
    action?: "status" | "global_pause" | "global_resume" | "emergency_stop" | "reset_emergency_stop";
    reason?: string;
    notes?: string;
    max_concurrent_tasks?: number;
  }) =>
    requestJson<OrchestratorControls>("/v1/orchestrator/controls", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  orchestratorTasks: (status?: string) => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson<{ tasks: AutonomousTask[]; controls: OrchestratorControls }>(
      `/v1/orchestrator/tasks${qs}`
    );
  },
  createAutonomousTask: (body: {
    goal: string;
    preferred_agent?: string;
    preferred_model?: string;
    max_retries?: number;
    require_approval?: boolean;
    auto_run?: boolean;
    background?: boolean;
  }) =>
    requestJson<AutonomousTask>("/v1/orchestrator/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  runAutonomousTask: (taskId: string) =>
    requestJson<AutonomousTask>(`/v1/orchestrator/tasks/${encodeURIComponent(taskId)}/run`, {
      method: "POST",
    }),
  planAutonomousTask: (taskId: string) =>
    requestJson<AutonomousTask>(`/v1/orchestrator/tasks/${encodeURIComponent(taskId)}/plan`, {
      method: "POST",
    }),
  approveAutonomousTask: (taskId: string, approve: boolean, notes = "") =>
    requestJson<AutonomousTask>(`/v1/orchestrator/tasks/${encodeURIComponent(taskId)}/approve`, {
      method: "POST",
      body: JSON.stringify({ approve, notes, resume_execution: true }),
    }),
  cancelAutonomousTask: (taskId: string, reason = "Cancelled by user") =>
    requestJson<AutonomousTask>(`/v1/orchestrator/tasks/${encodeURIComponent(taskId)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  diagnostics: () => requestJson<DiagnosticsReport>("/v1/diagnostics"),
  diagnosticsUnloadModels: (model = "") =>
    requestJson<{ ok: boolean; attempted: string[]; unloaded: string[] }>("/v1/diagnostics/unload-models", {
      method: "POST",
      body: JSON.stringify({ model }),
    }),
  diagnosticsRecover: (action: string, target = "", approvedId = "") =>
    requestJson<Record<string, unknown>>("/v1/diagnostics/recover", {
      method: "POST",
      body: JSON.stringify({ action, target, approved_id: approvedId }),
    }),
  specialists: () =>
    requestJson<{
      specialists: SpecialistAgentItem[];
      total: number;
      categories: Record<string, number>;
    }>("/v1/specialists"),
  updateSpecialistAssignment: (
    agentId: string,
    body: { model?: string; provider?: string; fallback_models?: string[] }
  ) =>
    requestJson<SpecialistAgentItem>(`/v1/specialists/${encodeURIComponent(agentId)}/assignment`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  collaborations: () => requestJson<{ runs: CollaborationRun[] }>("/v1/agents/collaborate"),
  runCollaboration: (body: {
    goal: string;
    workflow?: string;
    agent_ids?: string[];
    max_parallel?: number;
    use_cache?: boolean;
  }) =>
    requestJson<CollaborationRun>("/v1/agents/collaborate", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Prompt 12: Strictly Read-Only JARVIS Digital Twin
  digitalTwinSnapshot: (refreshGpu = false) =>
    requestJson<DigitalTwinSnapshot>(
      `/v1/digital-twin/snapshot?refresh_gpu=${refreshGpu ? "true" : "false"}`
    ),
  digitalTwinHistory: (limit = 60) =>
    requestJson<{ read_only: boolean; history: DigitalTwinSnapshot["history"] }>(
      `/v1/digital-twin/history?limit=${limit}`
    ),

  // Prompt 13: Dedicated JARVIS Research Department (`/v1/research/*`)
  researchProjects: (limit = 50) =>
    requestJson<{ projects: ResearchProjectItem[] }>(`/v1/research/projects?limit=${limit}`),
  createResearchProject: (body: {
    topic: string;
    title?: string;
    notes?: string;
    web_urls?: string[];
    local_paths?: string[];
    use_web?: boolean;
    run_now?: boolean;
  }) =>
    requestJson<ResearchProjectItem>("/v1/research/projects", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getResearchProject: (projectId: string) =>
    requestJson<ResearchProjectItem>(`/v1/research/projects/${encodeURIComponent(projectId)}`),
  updateResearchProjectNotes: (projectId: string, body: { title?: string; notes?: string }) =>
    requestJson<ResearchProjectItem>(`/v1/research/projects/${encodeURIComponent(projectId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteResearchProject: (projectId: string) =>
    requestJson<{ deleted: boolean; id: string }>(
      `/v1/research/projects/${encodeURIComponent(projectId)}`,
      { method: "DELETE" }
    ),
  runResearchProject: (
    projectId: string,
    body?: { web_urls?: string[]; local_paths?: string[]; use_web?: boolean }
  ) =>
    requestJson<ResearchProjectItem>(
      `/v1/research/projects/${encodeURIComponent(projectId)}/run`,
      { method: "POST", body: JSON.stringify(body ?? {}) }
    ),
  exportResearchText: (projectId: string, fmt: "markdown" | "text" | "sources") =>
    requestText(`/v1/research/projects/${encodeURIComponent(projectId)}/export?fmt=${fmt}`),
  async exportResearchBlob(projectId: string, fmt: "markdown" | "text" | "sources" | "pdf"): Promise<Blob> {
    const headers = buildHeaders();
    const resp = await fetch(
      apiUrl(`/v1/research/projects/${encodeURIComponent(projectId)}/export?fmt=${fmt}`),
      { headers }
    );
    if (!resp.ok) {
      throw new Error(`Export failed (${resp.status})`);
    }
    return await resp.blob();
  },
  saveResearchToKnowledge: (projectId: string) =>
    requestJson<{ saved: boolean; memory: PersonalMemoryItem }>(
      `/v1/research/projects/${encodeURIComponent(projectId)}/save-knowledge`,
      { method: "POST" }
    ),
};
