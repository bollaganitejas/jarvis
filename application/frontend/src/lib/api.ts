import { consumeSSE } from "./sse";
import type {
  ApprovalAction,
  BoundaryReport,
  ConnectorItem,
  DigestItem,
  ManagedAgent,
  ModelItem,
  ResearchEvent,
  SavingsSummary,
  SystemInfo,
  TelemetryStats,
  TelemetrySummary,
  ToolItem,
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
  savings: () => requestJson<SavingsSummary>("/v1/savings"),

  async streamChat(
    body: {
      model?: string;
      messages: Array<{ role: string; content: string; images?: string[] }>;
      engine?: string;
      agent?: string;
      session_id?: string;
      temperature?: number;
      max_tokens?: number;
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
      (chunk) => {
        if (chunk.error?.message) {
          handlers.onError?.(chunk.error.message);
          return;
        }
        const delta = chunk.choices?.[0]?.delta;
        if (delta?.content) handlers.onToken(delta.content);
        if (delta?.tool_calls?.length) {
          delta.tool_calls.forEach((tc) => handlers.onToolCall?.(tc));
        }
        if (chunk.telemetry) handlers.onTelemetry?.(chunk.telemetry);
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
      { method: "POST", headers, body: JSON.stringify(body), signal },
      onEvent
    );
  },

  connectorsCatalog: () => requestJson<{ connectors: ConnectorItem[] }>("/v1/connectors/catalog"),
  connectConnector: (id: string, body: { config?: Record<string, unknown>; tokens?: Record<string, unknown> }) =>
    requestJson<{ connector_id: string; configured: boolean }>(`/v1/connectors/${id}/connect`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  syncConnector: (id: string, config?: Record<string, unknown>) =>
    requestJson<Record<string, unknown>>(`/v1/connectors/${id}/sync`, {
      method: "POST",
      body: JSON.stringify({ config: config ?? {} }),
    }),
  async uploadFile(file: File): Promise<Record<string, unknown>> {
    const form = new FormData();
    form.append("file", file);
    return requestJson<Record<string, unknown>>("/v1/connectors/upload/ingest", {
      method: "POST",
      body: form,
    });
  },
  uploadedFiles: () => requestJson<{ files: Array<Record<string, unknown>> }>("/v1/connectors/upload/files"),
  pasteNote: (title: string, content: string) =>
    requestJson<Record<string, unknown>>("/v1/connectors/paste", {
      method: "POST",
      body: JSON.stringify({ title, content }),
    }),

  toolsCatalog: () => requestJson<{ tools: ToolItem[] }>("/v1/tools/catalog"),
  managedAgents: () => requestJson<{ agents: ManagedAgent[] }>("/v1/managed-agents"),
  createManagedAgent: (body: Record<string, unknown>) =>
    requestJson<ManagedAgent>("/v1/managed-agents", { method: "POST", body: JSON.stringify(body) }),
  agentAction: (id: string, action: "pause" | "resume" | "recover" | "run") =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/${action}`, { method: "POST" }),
  agentState: (id: string) =>
    requestJson<{ agent: ManagedAgent; checkpoints: Array<Record<string, unknown>> }>(`/v1/managed-agents/${id}/state`),
  agentTasks: (id: string) => requestJson<{ tasks: Array<Record<string, unknown>> }>(`/v1/managed-agents/${id}/tasks`),
  createAgentTask: (id: string, title: string, description: string) =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/tasks`, {
      method: "POST",
      body: JSON.stringify({ title, description }),
    }),
  agentMessages: (id: string) =>
    requestJson<{ messages: Array<Record<string, unknown>> }>(`/v1/managed-agents/${id}/messages`),
  sendAgentMessage: (id: string, content: string) =>
    requestJson<Record<string, unknown>>(`/v1/managed-agents/${id}/messages`, {
      method: "POST",
      body: JSON.stringify({ content, stream: false }),
    }),

  telemetrySummary: () => requestJson<TelemetrySummary>("/v1/telemetry/summary"),
  telemetryRecent: (limit = 25) =>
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

  async transcribeAudio(blob: Blob): Promise<{ text: string; provider: string }> {
    const form = new FormData();
    form.append("file", blob, "recording.wav");
    return requestJson<{ text: string; provider: string }>("/v1/speech/stt", { method: "POST", body: form });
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
};
