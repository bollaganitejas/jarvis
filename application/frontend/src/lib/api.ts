import { consumeSSE } from "./sse";
import type {
  ApprovalAction,
  AudioDevicesResponse,
  BoundaryReport,
  ConnectorItem,
  DigestItem,
  ManagedAgent,
  ModelItem,
  ModelsHealthReport,
  NotificationItem,
  NotificationSettings,
  PluginItem,
  ProviderInfo,
  ResearchEvent,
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
  updateRouter: (body: { task_routes?: Record<string, string>; per_agent_models?: Record<string, string> }) =>
    requestJson<RuntimeStatus>("/v1/runtime/router", { method: "POST", body: JSON.stringify(body) }),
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
  testProvider: (id: string) =>
    requestJson<{
      ok: boolean;
      provider_id: string;
      blocked_offline: boolean;
      models: string[];
      message: string;
    }>(`/v1/providers/${id}/test`, { method: "POST" }),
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
  sendTestNotification: (body: { event_type?: string; title: string; message: string; confidential?: boolean }) =>
    requestJson<NotificationItem>("/v1/notifications/test", { method: "POST", body: JSON.stringify(body) }),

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
};
