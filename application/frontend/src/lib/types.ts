export interface TelemetryStats {
  model?: string;
  engine?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  latency_seconds?: number;
  ttft?: number;
  throughput_tok_per_sec?: number;
  cost_usd?: number;
  estimated_savings_usd?: number;
  energy_joules?: number;
  energy_method?: string;
}

export interface ChatToolCall {
  id: string;
  name: string;
  rawArguments: string;
  parsedArguments: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  images?: string[];
  toolCalls?: ChatToolCall[];
  telemetry?: TelemetryStats;
  timestamp: number;
}

export interface ModelItem {
  id: string;
  owned_by: string;
  engine: string;
  parameter_count_b?: number;
  context_length?: number;
  supports_tools?: boolean;
  supports_vision?: boolean;
  ram_required_gb?: number;
  tags?: string[];
}

export interface SystemInfo {
  name: string;
  version: string;
  default_model: string;
  default_engine: string;
  default_agent: string;
  security_profile: string;
  guardrail_mode: string;
  analytics_enabled: boolean;
  a2a_enabled: boolean;
  hardware: {
    platform: string;
    cpu_brand: string;
    cpu_cores: number;
    ram_gb: number;
    gpu_name: string | null;
    vram_gb: number;
  };
  running_engines: string[];
  available_engines: string[];
  agents: string[];
  skills_count: number;
}

export interface ResearchHit {
  doc_id?: string;
  source?: string;
  title?: string;
  content?: string;
  author?: string;
  score?: number;
  timestamp?: string;
  thread_context?: Array<{ author?: string; timestamp?: string; content?: string }>;
}

export interface ResearchEvent {
  type: "search_call" | "search_result" | "clarify_call" | "final_answer" | "done" | "error";
  query?: string;
  hits?: ResearchHit[];
  count?: number;
  question?: string;
  content?: string;
  citations?: ResearchHit[];
  searches?: number;
  awaiting_clarification?: boolean;
  message?: string;
}

export interface ConnectorItem {
  id: string;
  name: string;
  category: string;
  auth_type: string;
  description: string;
  config_fields: Array<{ name: string; label: string; type: string; required?: string }>;
  oauth_provider: string | null;
  platform_requirement: string | null;
  supports_live_sync: boolean;
  configured: boolean;
  os_supported: boolean;
  sync_status: string;
  items_synced: number;
  last_sync: string | null;
  error: string | null;
}

export interface ToolItem {
  name: string;
  description: string;
  category: string;
  capabilities: string[];
  requires_approval: boolean;
  is_template: boolean;
  external_credentials: string[];
  configured: boolean;
}

export interface ManagedAgent {
  id: string;
  name: string;
  agent_type: string;
  status: string;
  model: string;
  engine: string;
  schedule_type: string;
  schedule_value: string;
  tools: string[];
  skills: string[];
  system_prompt: string;
  learning_enabled: boolean;
  budget_usd: number;
  spent_usd: number;
  last_run_at: number | null;
  last_error: string;
  summary_memory: string;
}

export interface ApprovalAction {
  id: string;
  action_type: string;
  description: string;
  payload: Record<string, unknown>;
  permission_key: string;
  tier: string;
  status: string;
  created_at: string;
  expires_at: string;
}

export interface BoundaryReport {
  verdict: "ok" | "warn" | "fail";
  summary: { fail: number; warn: number; info: number };
  findings: Array<{
    title: string;
    status: "fail" | "warn" | "info";
    potential_data_path: string;
    recommendation: string;
    location: string;
  }>;
}

export interface TelemetrySummary {
  total_calls: number;
  local_calls: number;
  cloud_calls: number;
  local_ratio: number;
  total_tokens: number;
  total_cost_usd: number;
  estimated_savings_usd: number;
  total_energy_joules: number;
  avg_latency_seconds: number;
  avg_ttft: number;
  avg_throughput_tok_per_sec: number;
  by_model: Record<string, { calls: number; tokens: number; cost_usd: number; avg_latency: number }>;
  by_engine: Record<string, { calls: number; tokens: number }>;
}

export interface SavingsSummary {
  local_calls: number;
  cloud_calls: number;
  local_ratio: number;
  actual_spend_usd: number;
  monthly_spend_usd: number;
  monthly_budget_usd: number;
  budget_utilization_pct: number;
  budget_exceeded: boolean;
  estimated_savings_usd: number;
}

export interface DigestItem {
  id?: number;
  date_key?: string;
  text: string;
  sections: string[];
  sources_used: string[];
  quality_score: number;
  evaluator_feedback: string;
  generated_at?: string;
}

export interface BusEventItem {
  event_type: string;
  payload: Record<string, unknown>;
  timestamp: number;
}
