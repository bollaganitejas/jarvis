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
  context_tokens?: number;
  compressed_turns?: number;
  response_style?: string;
  thinking_level?: string;
  fast_path?: boolean;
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
  display_name?: string;
  owned_by: string;
  engine: string;
  parameter_count_b?: number;
  context_length?: number;
  supports_tools?: boolean;
  supports_vision?: boolean;
  supports_reasoning_effort?: boolean;
  reasoning_efforts?: string[];
  legacy?: boolean;
  recommended_roles?: string[];
  status_note?: string;
  availability_status?: string;
  has_credential?: boolean;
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
  routing_mode?: "auto" | "manual";
  short_response_mode?: boolean;
  response_style?: "brief" | "normal" | "detailed";
  fast_response_mode?: boolean;
  context_max_tokens?: number;
  reasoning_effort?: string;
  provider_priority?: string[];
  cloud_consent?: {
    history: boolean;
    documents: boolean;
    source_code: boolean;
  };
  enabled_providers?: Record<string, boolean>;
  task_routes?: Record<string, string>;
  route_fallbacks?: Record<string, string[]>;
  route_reasoning?: Record<string, string>;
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
  priority?: number;
  connection_status?: string;
  connection_label?: string;
  last_success_at?: string | null;
  last_success_model?: string | null;
  last_error?: string | null;
  last_error_at?: string | null;
  last_error_type?: string | null;
  verified_models?: string[];
  discovered_models?: string[];
  failed_models?: Record<string, string>;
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
  activity_summary?: {
    total_runs: number;
    error_count: number;
    last_status: string;
    last_error: string;
    last_run_at: string;
  };
  recent_activity?: PluginActivityItem[];
  connection_status?: {
    status: string;
    configured: boolean;
    verified: boolean;
    official_api?: string;
  };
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
  whatsapp_enabled?: boolean;
  whatsapp_to?: string;
  quiet_hours_enabled?: boolean;
  quiet_hours_start?: string;
  quiet_hours_end?: string;
  quiet_hours_allow_critical?: boolean;
  min_priority_external?: string;
  dedup_window_seconds?: number;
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

export interface PersonalMemoryItem {
  id: string;
  category: string;
  title: string;
  content: string;
  project: string;
  tags: string[];
  source: string;
  approved: boolean;
  approval_id: string;
  chunk_doc_id: string;
  created_at: number;
  updated_at: number;
}

export interface BookmarkItem {
  id: string;
  original_url: string;
  normalized_url: string;
  canonical_url: string;
  domain: string;
  title: string;
  description: string;
  tags: string[];
  collection: string;
  project: string;
  user_notes: string;
  headings: string[];
  published_at: string;
  extracted_text: string;
  status: string;
  last_error: string;
  content_hash: string;
  chunk_doc_id: string;
  saved_at: string;
  last_metadata_update: string;
  last_visited_at: string;
}

export interface IndexedDocumentItem {
  doc_id: string;
  title: string;
  doc_type: string;
  source: string;
  url: string;
  metadata: Record<string, unknown>;
  chunk_count: number;
  updated_at: number;
  created_at: number;
}

export interface IndexedDirectoryItem {
  id: string;
  path: string;
  project: string;
  approved: boolean;
  file_count: number;
  last_indexed_at: string;
  last_status: string;
}

export interface KnowledgeOverview {
  online: boolean;
  offline_only: boolean;
  counts: {
    memories: number;
    approved_memories: number;
    pending_memories: number;
    bookmarks: number;
    bookmarks_indexed: number;
    documents: number;
    directories: number;
  };
  collections: string[];
  tags: string[];
  projects: string[];
  recent_bookmarks: BookmarkItem[];
  recent_memories: PersonalMemoryItem[];
}

export interface KnowledgeSearchResponse {
  query: string;
  mode: string;
  hits: Array<Record<string, unknown>>;
  bookmarks: BookmarkItem[];
  memories: PersonalMemoryItem[];
  answer_type?: string;
  keywords?: string[];
  graph_matches?: Array<Record<string, unknown>>;
}

export interface DesktopStatus {
  platform: string;
  emergency_stop: boolean;
  emergency_reason: string;
  emergency_triggered_at: string;
  authorized_dirs: string[];
  allowed_apps: Record<string, string[]>;
  configured_websites: Record<string, string>;
  selected_processes: string[];
  allow_clipboard: boolean;
  allow_screenshots: boolean;
  workflows: Array<{
    id: string;
    name: string;
    description: string;
    cwd: string;
    requires_approval?: boolean;
  }>;
}

export interface DesktopMetrics {
  platform: string;
  cpu_brand: string;
  cpu_cores: number;
  cpu_load_pct: number | null;
  ram_total_gb: number;
  ram_available_gb: number | null;
  memory_load_pct: number | null;
  gpu: {
    vendor: string;
    name: string;
    vram_total_gb: number;
    vram_used_gb: number | null;
    utilization_pct: number | null;
  } | null;
  disks: Array<{
    drive: string;
    total_gb: number;
    used_gb: number;
    free_gb: number;
    used_pct: number;
  }>;
  offline_capable: boolean;
}

export interface DesktopProcessItem {
  name: string;
  pid: number;
  session: string;
  memory_kb: number;
  protected: boolean;
}

export interface DesktopWindowItem {
  hwnd: number;
  title: string;
  pid: number;
}

export interface DesktopFileMatch {
  name: string;
  path: string;
  extension: string;
  size_bytes: number;
  modified_at: string;
}

export type AutonomousTaskStatus =
  | "pending"
  | "planning"
  | "running"
  | "waiting_for_approval"
  | "completed"
  | "failed"
  | "cancelled";

export interface AutonomousTaskStep {
  step_index: number;
  id: string;
  title: string;
  description: string;
  agent: string;
  tools: string[];
  requires_approval: boolean;
  approved: boolean;
  status: string;
  attempt: number;
  max_retries: number;
  output: string;
  verified: boolean;
  verification_note: string;
  error: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface OrchestratorControls {
  global_paused: boolean;
  emergency_stop: boolean;
  emergency_reason: string;
  max_concurrent_tasks: number;
  active_tasks: number;
  active_task_ids: string[];
  sequential_mode: boolean;
  updated_at: string;
  cancelled_tasks?: string[];
}

export interface AutonomousTask {
  id: string;
  goal: string;
  plan: {
    summary?: string;
    strategy?: string;
    constraints?: {
      max_concurrent_tasks?: number;
      sequential?: boolean;
      offline_safe?: boolean;
    };
    steps?: Array<{ id: string; title: string; requires_approval: boolean }>;
  };
  steps: AutonomousTaskStep[];
  status: AutonomousTaskStatus;
  selected_agent: string;
  selected_model: string;
  selected_tools: string[];
  progress: number;
  total_steps: number;
  completed_steps: number;
  current_step: number;
  retries_used: number;
  max_retries: number;
  approval_id: string;
  started_at: string | null;
  completed_at: string | null;
  errors: Array<{ step_id: string; step_title?: string; attempt: number; error: string; timestamp: string }>;
  result: string;
  completion_summary: string;
  verification: {
    verified?: boolean;
    checks?: string[];
    reason?: string;
  };
  created_at: string;
  updated_at: string;
}

export interface PluginActivityItem {
  id: number;
  plugin_id: string;
  status: string;
  summary: string;
  error: string;
  created_at: string;
}

export interface ProactiveReminder {
  id: string;
  kind: "task" | "project" | "scheduled" | string;
  title: string;
  message: string;
  project: string;
  due_at: string;
  priority: string;
  repeat_interval_s: number;
  status: string;
  last_triggered_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PersonalSkillStep {
  type: string;
  label: string;
  app?: string;
  path?: string;
  query?: string;
  plugin_id?: string;
  workflow_id?: string;
  message?: string;
  requires_approval?: boolean;
}

export interface PersonalSkill {
  id: string;
  name: string;
  description: string;
  trigger_phrase: string;
  steps: PersonalSkillStep[];
  enabled: boolean;
  requires_approval: boolean;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DiagnosticsReport {
  overall_status: string;
  checked_at: string;
  offline_status: {
    status: string;
    offline_only: boolean;
    internet_reachable?: boolean;
  };
  resource_constrained: boolean;
  warnings: string[];
  suggested_fixes: Array<{
    id: string;
    title: string;
    description: string;
    action: string;
    requires_approval: boolean;
    manual_only: boolean;
  }>;
  recent_restarts: Array<Record<string, unknown>>;
  performance?: Record<string, number>;
  project_cache?: Record<string, number>;
  checks: Record<string, Record<string, unknown>>;
}

export interface SpecialistAgentItem {
  id: string;
  name: string;
  category: string;
  description: string;
  role: string;
  instructions: string;
  preferred_provider: string;
  preferred_model: string;
  default_provider: string;
  default_model: string;
  fallback_models: string[];
  task_route: string;
  is_overridden: boolean;
  allowed_tools: string[];
  permissions: Record<string, unknown>;
  reasoning_effort: string;
  error_handling: string;
  execution_status: string;
  task_history: Array<{
    goal: string;
    status: string;
    model_used: string;
    provider_used: string;
    duration_ms: number;
    error: string;
    timestamp: string;
  }>;
  last_error: string;
}

export interface CollaborationRun {
  run_id: string;
  status: string;
  goal: string;
  workflow: string;
  cache_hit: boolean;
  stages_executed?: number;
  handoffs: Array<{
    agent_id: string;
    agent_name: string;
    stage_role: string;
    content: string;
    model_used: string;
    provider_used: string;
    tokens: number;
    duration_ms: number;
    ttft_ms: number;
    fallback_used: boolean;
    status: string;
  }>;
  final_output: string;
  metrics: {
    duration_ms: number;
    ttft_ms: number;
    model_calls: number;
    agent_calls: number;
    tokens_consumed: number;
    cache_hits?: number;
    api_failures?: number;
    providers_used?: string[];
    models_used?: string[];
  };
}

export type DigitalTwinNodeState =
  | "healthy"
  | "idle"
  | "active"
  | "waiting"
  | "warning"
  | "failed"
  | "offline";

export interface DigitalTwinSnapshot {
  read_only: boolean;
  captured_at: string;
  ram_warning: boolean;
  hardware: {
    platform: string;
    cpu: { brand: string; cores: number | null; threads: number; load_pct: number | null };
    ram: { total_gb: number; used_gb: number | null; available_gb: number | null; load_pct: number | null };
    gpu: {
      available: boolean;
      vendor: string | null;
      name: string | null;
      vram_total_gb: number;
      vram_used_gb: number | null;
      utilization_pct: number | null;
      temperature_c: number | null;
    };
    disks: Array<{ drive: string; total_gb: number; used_gb: number; free_gb: number; used_pct: number }>;
  };
  network: { status: string; offline_only: boolean; internet_reachable?: boolean };
  processes: {
    relevant_count: number;
    relevant: Array<{ pid: number; name: string; session: string; memory_kb: number; memory_mb: number }>;
    top_ram: Array<{ pid: number; name: string; session: string; memory_kb: number; memory_mb: number }>;
  };
  ollama: {
    running: boolean;
    status: string;
    host: string | null;
    installed_count: number;
    installed_models: string[];
    loaded_models: string[];
  };
  models: {
    default_model: string;
    loaded_models: string[];
    task_routes: Record<string, string>;
    performance: Record<string, number>;
  };
  services: {
    backend: { state: DigitalTwinNodeState; uptime_seconds: number };
    frontend: { state: DigitalTwinNodeState; built: boolean };
    database: { state: DigitalTwinNodeState; connected: boolean; stores: Record<string, unknown> };
    voice: {
      state: DigitalTwinNodeState;
      engine_state: string;
      voice: string;
      stt_backend: string;
      tts_backend: string;
      voice_enabled: boolean;
    };
    plugins: {
      state: DigitalTwinNodeState;
      total: number;
      enabled: number;
      offline_count: number;
      online_count: number;
      error_count: number;
    };
  };
  agents: {
    managed_total: number;
    managed_active: number;
    specialists_total: number;
    specialists_active: number;
    error_count: number;
    managed: Array<{ id: string; name: string; status: string; model: string; agent_type: string }>;
    specialists: Array<{
      id: string;
      name: string;
      category: string;
      execution_status: string;
      preferred_model: string;
    }>;
    recent_collaborations: Array<Record<string, unknown>>;
  };
  tasks: {
    autonomous_total: number;
    running: number;
    waiting_for_approval: number;
    failed: number;
    scheduled_total: number;
    pending_approvals: number;
    unread_notifications: number;
    items: Array<{
      id: string;
      goal: string;
      status: string;
      progress: number;
      selected_agent: string;
      selected_model: string;
      updated_at: string;
    }>;
  };
  architecture_map: {
    nodes: Array<{ id: string; label: string; state: DigitalTwinNodeState; detail: string; metric: string }>;
    edges: Array<{ from: string; to: string; state: DigitalTwinNodeState }>;
    plugin_dependencies: Array<{
      id: string;
      name: string;
      category: string;
      enabled: boolean;
      offline_capable: boolean;
      requires_internet: boolean;
      blocked_offline: boolean;
      permissions: string[];
      error_count: number;
      state: DigitalTwinNodeState;
    }>;
  };
  history: Array<{
    timestamp: string;
    cpu_load_pct: number | null;
    memory_load_pct: number | null;
    ram_used_gb: number | null;
    ram_available_gb: number | null;
    gpu_utilization_pct: number | null;
    gpu_vram_used_gb: number | null;
    gpu_temp_c: number | null;
    active_tasks: number;
    active_agents: number;
    avg_latency_ms: number;
  }>;
  memory_diagnostics?: {
    total_ram_gb: number;
    available_ram_gb: number | null;
    memory_load_pct: number | null;
    backend_memory_mb: number;
    frontend_memory_mb: number;
    ollama_memory_mb: number;
    active_workers: number;
    active_agents: number;
    ram_constrained: boolean;
    low_ram_threshold_gb: number;
  };
}

export interface ResearchSourceItem {
  id: string;
  title: string;
  source_type: string;
  url: string;
  location: string;
  retrieved_at: string;
  excerpt: string;
  verified: boolean;
}

export interface ResearchProjectItem {
  id: string;
  topic: string;
  title: string;
  status: string;
  mode: "offline" | "online" | string;
  plan: Array<{ id: string; title: string; question: string; status: string }>;
  sources: ResearchSourceItem[];
  facts: Array<{ claim: string; citations: string[]; source_title: string; confidence: string }>;
  uncertain_claims: string[];
  comparisons: Array<{ topic: string; agree: string; differences: string; sources: string[] }>;
  report_markdown: string;
  summary_text: string;
  notes: string;
  model_used: string;
  error: string;
  created_at: string;
  updated_at: string;
}
