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
  fallback_used?: boolean;
  provider?: string;
  execution_device?: string;
  cpu_fallback_used?: boolean;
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
  offline_capable?: boolean;
  installed_local?: boolean;
  tags?: string[];
}

export interface RuntimeStatus {
  status: "online" | "offline" | "offline_only";
  offline_only: boolean;
  internet_reachable?: boolean;
  auto_fallback_local?: boolean;
  default_model?: string;
  fallback_model?: string;
  cloud_consent?: {
    history: boolean;
    documents: boolean;
    source_code: boolean;
  };
  enabled_providers?: Record<string, boolean>;
  task_routes?: Record<string, string>;
  per_agent_models?: Record<string, string>;
}

export interface ProviderInfo {
  id: string;
  name: string;
  local_only: boolean;
  enabled: boolean;
  has_credential: boolean;
  offline_blocked: boolean;
  auth_method: string;
  auth_note: string;
  usage?: { calls: number; tokens: number; cost_usd: number; models?: string[] };
}

export interface PluginItem {
  id: string;
  name: string;
  description: string;
  version: string;
  category: string;
  offline_capable: boolean;
  requires_internet: boolean;
  permissions: string[];
  required_capabilities: string[];
  destructive: boolean;
  requires_approval: boolean;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  config_schema: Record<string, unknown>;
  config: Record<string, unknown>;
  source: string;
  enabled: boolean;
  available_now: boolean;
  blocked_by_offline_mode: boolean;
}

export interface VoiceStatus {
  state: string;
  follow_up_active: boolean;
  follow_up_until: number;
  last_wake_at: number;
  last_transcript: string;
  last_response: string;
  pending_confirmations: string[];
  settings: {
    voice_enabled?: boolean;
    wake_word_enabled: boolean;
    wake_phrases: string[];
    wake_sensitivity: number;
    stt_backend: string;
    tts_backend: string;
    voice: string;
    speed: number;
    volume?: number;
    pause_seconds?: number;
    input_device?: string;
    output_device?: string;
    push_to_talk?: boolean;
    vad_enabled?: boolean;
    vad_threshold?: number;
    noise_floor_rms?: number;
    follow_up_window_seconds: number;
    barge_in_enabled: boolean;
    speak_responses: boolean;
    speak_notifications?: boolean;
    continuous_recording?: boolean;
    store_conversations?: boolean;
  };
  worker?: {
    running: boolean;
    queued: number;
    max_queue_size: number;
    max_audio_bytes: number;
    max_concurrent_jobs: number;
    processed_count: number;
    dropped_count: number;
    last_error: string;
  };
  readiness: {
    openwakeword: { installed: boolean; phrases: string[] };
    faster_whisper: { installed: boolean; model_size?: string; registered: boolean };
    piper: {
      binary_found: boolean;
      voices: string[];
      recommended_uk_male_voices?: string[];
      uk_male_installed?: string[];
      ready: boolean;
      registered: boolean;
    };
  };
}

export interface AudioDevicesResponse {
  platform: string;
  backend: string;
  microphones: Array<{ id: string; index: number; name: string; backend: string }>;
  speakers: Array<{ id: string; index: number; name: string; backend: string }>;
  selected_input_device: string;
  selected_output_device: string;
}

export interface NotificationItem {
  id: string;
  event_type: string;
  title: string;
  message: string;
  severity: string;
  confidential: boolean;
  read: boolean;
  channels: Record<string, string>;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface NotificationSettings {
  in_app_enabled: boolean;
  desktop_enabled: boolean;
  telegram_enabled: boolean;
  telegram_chat_id: string;
  email_enabled: boolean;
  email_to: string;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_use_tls: boolean;
  tts_announce: boolean;
}

export interface SystemInfo {
  name: string;
  version: string;
  default_model: string;
  default_engine: string;
  default_provider?: string;
  active_coding_model?: string;
  default_agent: string;
  security_profile: string;
  guardrail_mode: string;
  analytics_enabled: boolean;
  a2a_enabled: boolean;
  offline_only?: boolean;
  runtime_status?: RuntimeStatus;
  hardware: {
    platform: string;
    cpu_brand: string;
    cpu_cores: number;
    ram_gb: number;
    ram_available_gb?: number | null;
    memory_load_pct?: number | null;
    gpu_name: string | null;
    vram_gb: number;
    gpu_vram_used_gb?: number | null;
    gpu_utilization_pct?: number | null;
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

export interface ScheduledTaskItem {
  id: string;
  name: string;
  prompt: string;
  schedule: string;
  agent: string;
  tools: string[];
  next_run?: string;
  last_run?: string;
  enabled?: boolean;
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

export interface SecurityProgram {
  id: string;
  name: string;
  program_type: string;
  authorized_by: string;
  domains: string[];
  cidr_ranges: string[];
  repo_paths: string[];
  excluded_targets: string[];
  notes: string;
  active: boolean;
  created_at: string;
}

export interface SecurityEngagement {
  id: string;
  program_id: string;
  domain: string;
  target: string;
  title: string;
  status: string;
  summary: string;
  created_at: string;
  finished_at: string;
}

export interface SecurityFinding {
  id: string;
  engagement_id: string;
  program_id: string;
  domain: string;
  severity: string;
  title: string;
  description: string;
  evidence: string;
  target: string;
  status: string;
  remediation: string;
  confidential: boolean;
  created_at: string;
}

export interface SessionSummary {
  session_id: string;
  user_id: string;
  display_name: string;
  message_count: number;
  channels: string[];
  last_activity: number;
}

export interface SessionDetail {
  session_id: string;
  user_id: string;
  messages: Array<{
    id: string;
    role: string;
    content: string;
    channel: string;
    timestamp: number;
  }>;
  channels: string[];
}

export interface SkillItem {
  name: string;
  description: string;
  capabilities: string[];
  tools: string[];
  source_format: string;
}

export interface ModelsHealthReport {
  ollama: {
    host: string;
    running: boolean;
    installed_models: string[];
    loaded_models: Array<{ name?: string; size_vram?: number }>;
    single_model_guard: boolean;
    max_concurrent_local: number;
    cpu_fallback_enabled: boolean;
  };
  hardware: {
    platform: string;
    cpu_cores: number;
    ram_gb: number;
    ram_available_gb?: number | null;
    memory_load_pct?: number | null;
    gpu_name: string | null;
    vram_gb: number;
    gpu_vram_used_gb?: number | null;
    recommended_local_model: string;
  };
  configured_models: Record<
    string,
    {
      model: string;
      local: boolean;
      installed: boolean;
      loaded: boolean;
      estimated_ram_gb: number;
      fits_ram: boolean;
      fits_vram: boolean;
      recommended_device: string;
    }
  >;
  cloud_providers: {
    google: { enabled: boolean; has_api_key: boolean; available_now: boolean; note: string };
    anthropic: { enabled: boolean; has_api_key: boolean; optional_future: boolean };
  };
}

export interface SecurityReportItem {
  id: string;
  engagement_id: string;
  program_id: string;
  title: string;
  format: string;
  content: string;
  created_at: string;
}
