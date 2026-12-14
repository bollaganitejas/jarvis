# OpenJarvis Architecture & Independent Implementation Blueprint

**Analyzed Repository**: `https://github.com/open-jarvis/OpenJarvis.git` (`main`)  
**Scope**: Verified runtime topology, data stores, API/auth/data flows, external integrations, and a clean-room independent architecture recommendation for `D:\jarvis`.

---

## 1. Overall Architecture

OpenJarvis follows a **layered, registry-driven, local-first hybrid architecture** spanning Python, Rust (PyO3), TypeScript/React, and Tauri 2:

1. **Presentation & Client Surfaces**:
   - **CLI (`jarvis`, `openjarvis-eval`)**: Terminal workflows via Click + Rich (`src/openjarvis/cli/`).
   - **Web SPA (`frontend/src/`)**: React 19 + TypeScript + Vite 8 + Zustand 5 app compiled into `src/openjarvis/server/static/` and served statically by `jarvis serve`.
   - **Desktop Shell (`frontend/src-tauri/`)**: Tauri 2 native host supervising Ollama & Python backend processes, storing cloud secrets in OS `keyring`, managing auto-updates, and exposing a global-hotkey `overlay.html` window.
   - **Messaging Channels (`channels/`, `daemon/gateway.py`)**: 30 external chat integrations (Slack, Telegram, Discord, WhatsApp, Sendblue, SMS, Email, etc.).
   - **Programmatic SDK (`sdk.py`)**: `Jarvis` Python class backed by `SystemBuilder`.
2. **Transport & API Gateway (`src/openjarvis/server/`)**:
   - FastAPI + Uvicorn HTTP/SSE/WebSocket server protected by `AuthMiddleware`, `SecurityHeadersMiddleware`, `TimezoneMiddleware`, and strict `CORSMiddleware`.
   - Separate unmounted `A2AServer` (`a2a/server.py`) and optional `MCPServer` / `MCPClient` (`mcp/`).
3. **Orchestration & Cognitive Layer**:
   - Five composable primitives decoupled through **16 typed registries** (`core/registry.py`) and a synchronous in-process **`EventBus`** (`core/events.py`):
     `Intelligence` -> `Engine` -> `Agent` -> `Tools` + `Learning`.
   - Persistent `AgentManager` + `AgentExecutor` + `AgentScheduler` running scheduled/triggered background ticks (`agents.db`).
4. **Native Acceleration & Storage Layer (`rust/`, `$OPENJARVIS_HOME`)**:
   - 17-crate Rust workspace compiled into `openjarvis_rust` PyO3 cdylib (`openjarvis-python`) supplying mandatory FTS5 `SQLiteMemory` (`memory.db`), SSRF filtering, security scanners, telemetry cores, sessions, and workflow graphs.
   - Multiple domain-partitioned SQLite databases (plus `memory_facts.jsonl` and TOML config/recipe/skill files) stored under `$OPENJARVIS_HOME` (`~/.openjarvis` by default).

```mermaid
flowchart TD
    subgraph Clients["Client & Integration Surfaces"]
        CLI["CLI (jarvis / openjarvis-eval)"]
        WebSPA["React 19 Web SPA (Vite 8)"]
        Desktop["Tauri 2 Desktop + Spotlight Overlay"]
        SDK["Python SDK (Jarvis)"]
        Channels["30 Channel Adapters (Telegram/Slack/SMS/WhatsApp)"]
    end

    subgraph Transport["Server & Gateway Layer"]
        FastAPI["FastAPI Server (jarvis serve)"]
        MW["SecurityHeaders + Timezone + Auth + CORS Middleware"]
        Webhooks["Webhook Routes (/webhooks/*)"]
        SSE_WS["SSE Streams & WebSockets (/v1/chat/stream, /v1/agents/events)"]
        MCP["MCP Client / Server"]
    end

    subgraph Runtime["Five Primitives + Registries + EventBus"]
        Intel["Intelligence (ModelCatalog & Routing Policies)"]
        Engine["Engine Registry (Ollama, OpenAI-Compat, Cloud, AFM, Multi)"]
        Agents["Agents (ReAct, Orchestrator, RLM, DeepResearch, Digest, Managed, Hybrid)"]
        Tools["37 Built-in Tools + 10 Template Tools + Sandbox"]
        Learning["Learning (Traces, Miner, Evolver, Optimize, Spec Search)"]
        Security["Security (Guardrails, Capabilities, SSRF, Merkle Audit, Approvals)"]
    end

    subgraph Data["Native Layer & Local Persistence ($OPENJARVIS_HOME)"]
        Rust["openjarvis_rust (PyO3 cdylib, Tokio + rusqlite)"]
        SQLite["SQLite Stores (memory.db, knowledge.db, telemetry.db, traces.db, agents.db, sessions.db, audit.db, ...)"]
        Files["Files (config.toml, credentials.toml 0600, memory_facts.jsonl, SOUL/MEMORY/USER.md)"]
    end

    Clients --> FastAPI
    Channels --> Webhooks --> FastAPI
    Desktop -->|"30 Tauri Commands + OS Keyring"| FastAPI
    SDK --> Runtime
    FastAPI --> MW --> SSE_WS --> Runtime
    Agents --> Tools
    Agents --> Engine
    Tools --> MCP
    Tools --> Security
    Engine -->|"Wrapped in SDK/Agents"| Security
    Learning --> Traces["TraceCollector / Telemetry"]
    Runtime --> Rust
    Runtime --> SQLite
    Runtime --> Files
    Rust --> SQLite
```

---

## 2. Frontend Architecture

The frontend (`frontend/`) serves dual targets from a single codebase (`npm run build` outputs directly to `src/openjarvis/server/static/` for web/PyPI packaging; `npm run build:tauri` builds `dist/` for Tauri bundling):

1. **Routing & Layout (`frontend/src/App.tsx`, `Layout.tsx`, `Sidebar.tsx`)**:
   - Uses `react-router` v8 with 7 top-level routes: `/` (`ChatArea`), `/dashboard` (`DashboardPage`), `/settings` (`SettingsPage`), `/get-started` (`GetStartedPage`), `/data-sources` (`DataSourcesPage`), `/agents` (`AgentsPage`), `/logs` (`LogsPage`), wrapped inside `ErrorBoundary`.
   - Note: `frontend/src/components/Desktop/` also contains self-contained desktop-themed (Catppuccin Mocha) panels (`AgentsPanel`, `SavingsDashboard`, `EnergyDashboard`, `LearningCurve`, `TraceDebugger`, `MemoryBrowser`, `SettingsPanel`, `AdminPanel`, `UpdateChecker`) that call Tauri `invoke()` commands directly, alongside web views that call REST APIs (`api.ts`).
2. **State Management (`frontend/src/lib/store.ts`)**:
   - Single **Zustand** store holding conversations, active model/agent settings, per-message streaming states with stream ownership tokens (`store.stream-ownership.test.ts`), malformed tool-call JSON repair (`store.tool-call-repair.test.ts`), and X-Ray telemetry metadata (`XRayFooter.tsx`).
3. **API, Streaming & Auth Clients**:
   - `lib/api.ts`: Injects Bearer keys (`authHeaders()`), timezone (`X-OpenJarvis-Timezone` from `lib/timezone.ts`), and handles REST calls for models, agents, templates, memory, learning, telemetry, and tools.
   - `lib/sse.ts`: Async generator `streamChat()` (parses SSE chunks for `/v1/chat/completions`) and `streamResearch()` (parses `ResearchEvent` objects for `/api/research` timeline & clarify cards).
   - `lib/useAgentEvents.ts`: Connects to `WS /v1/agents/events` using `Sec-WebSocket-Protocol` subprotocol auth (`openjarvis.auth.v1` + `openjarvis.key.b64url.<...>`).
   - `lib/connectors-api.ts`: Manages OAuth start windows, filesystem connection requests, and sync polling for `SetupWizard` / `DataSourcesPage`.
   - `lib/authenticated-audio.ts` & `tts.ts`: Fetches TTS audio blobs via `fetch()` + Bearer auth instead of exposing auth tokens in media URLs.
4. **Desktop Host (`frontend/src-tauri/src/lib.rs`, `tauri.conf.json`)**:
   - Supervises `ollama` (bundled/downloaded on macOS/Windows ARM64+x64) and `uv run jarvis serve` child processes using explicit consent gating (`InferenceSourceSetup.tsx` -> `stageInferenceSource` -> `start_backend`).
   - Persists cloud LLM API keys inside OS credential stores via `keyring` (`save_cloud_key` / `get_cloud_key_status`).
   - Runs an independent HTML/JS floating overlay (`overlay.html`) toggled via global shortcut (`toggle_overlay` / `hide_overlay`), communicating directly over HTTP `/v1/chat/completions`.

---

## 3. Backend Architecture

### Dual Assembly Paths (Architectural Finding)
OpenJarvis constructs its backend via two distinct composition paths:
1. **`SystemBuilder` (`src/openjarvis/system/builder.py`)** -> **`OpenJarvisSystem`** (used by SDK / workflows / tests): fluently assembles Engine, Security (`GuardrailsEngine`, `AuditLogger`, `CapabilityPolicy`, `RateLimiter`), Telemetry (`InstrumentedEngine`), Memory, Channels, internal `MCPServer` + external `MCPClient`, `SkillManager`, `ContainerRunner` sandbox, `TaskScheduler`, `WorkflowEngine`, `SessionStore`, `TraceStore`, `LearningOrchestrator`, `AgentManager`/`Executor`/`Scheduler`, and Speech.
2. **`jarvis serve` + `create_app()` (`src/openjarvis/cli/serve.py` & `server/app.py`)**: initializes FastAPI routes, channel bridge (`channel_bridge.py`), `AgentManager` + `AgentScheduler`, `TelemetryStore`, `TraceStore`, `ApprovalStore`, and lazy connectors/memory directly inside FastAPI `app.state` rather than delegating to `SystemBuilder.build()`.

### Core Execution Subsystems
- **Engine Layer (`engine/`)**: `EngineRegistry` maps engine IDs (`ollama`, `cloud`, `afm`, `nim`, `litellm`, `gemma_cpp`, `multi`, 10 OpenAI-compat classes) to `InferenceEngine` implementations. `InstrumentedEngine` wraps engines for token/latency/energy/FLOPs telemetry; `GuardrailsEngine` wraps engines for pre-inference input and post-inference output secret/PII scanning.
- **Agent Layer (`agents/`)**:
  - **Synchronous/Turn Agents**: Inherit `BaseAgent`/`ToolUsingAgent` (`simple`, `orchestrator`, `native_react`, `native_openhands`, `rlm`, `deep_research`, `morning_digest`, `claude_code`, `opencode`, `hybrid/*`), protected by `LoopGuard`.
  - **Deep Research Loop (`research_loop.py`)**: Standalone lightweight `ResearchAgent` driving `HybridSearch` (`search` + `clarify` tools) strictly over `OllamaEngine`.
  - **Managed Autonomous Agents (`manager.py`, `executor.py`, `scheduler.py`)**: Persistent state machines stored in `agents.db`. `AgentScheduler` triggers scheduled or queued ticks executed by `AgentExecutor`, updating `agent_tasks`, checkpoints, and message queues.
- **Rust PyO3 Bridge (`_rust_bridge.py`, `rust/crates/openjarvis-python/src/lib.rs`)**:
  - Exposes ~50 Rust structs/functions via a shared `tokio::runtime::Runtime`.
  - Used mandatorily by `tools/storage/sqlite.py` (`SQLiteMemory`) and optionally as an acceleration layer for SSRF/security (`security/ssrf.py`, `security/runtime.py`), sessions/workflows/schedulers.

---

## 4. Database Architecture

OpenJarvis uses **database-per-subsystem SQLite files** plus a locked JSONL file under `$OPENJARVIS_HOME`, rather than a single relational database. Most SQLite stores enable WAL mode or `threading.RLock` + `check_same_thread=False` with schema migrations via `ALTER TABLE`.

| File / Store | Subsystems Served | Tables & Indexes | Concurrency / Special Mechanisms |
|---|---|---|---|
| `memory.db` | Agent Vector/FTS Memory (`openjarvis-tools/sqlite.rs`) | `documents`, `documents_fts` (`porter unicode61`) | Rust `parking_lot::Mutex`, WAL, 10s `busy_timeout`, atomic `replace_source`. |
| `knowledge.db` | Deep Research & Connectors (`connectors/store.py`) | `knowledge_chunks` (22 cols incl. `embedding` BLOB & `content_hash`), `knowledge_fts`, AI/AD/AU triggers, 9 indexes incl. `idx_kc_natural_key` | Pure Python `sqlite3`, deduplicates chunks via `content_hash` & unique partial index. |
| `sync_state.db` | Connector Checkpointing (`connectors/sync_engine.py`) | `sync_state` (`connector_id` PK, `items_synced`, `cursor`, `last_sync`, `error`) | WAL mode; `COALESCE` ensures failed/cancelled syncs never advance `last_sync`. |
| `memory_facts.jsonl` | User Fact Store (`memory/store.py`) | Append/atomic-rewrite JSONL lines (`trust`: `auto`/`trusted`/`untrusted`) | Cross-process OS locks (`fcntl.flock` / `msvcrt`). |
| `telemetry.db` | Performance & Energy Metrics (`telemetry/store.py`) | `telemetry` (44 cols incl. 5 energy rails `cpu/gpu/dram/ane/soc` & ITL percentiles), `mining_stats` | `token_counting_version` tracks leaderboard-clean v2 records (`NULL` ignored). |
| `traces.db` | Interaction Traces (`traces/store.py`) | `traces`, `trace_steps`, `traces_fts` (external content + AI/AD/AU triggers) | Thread `RLock`; stores binary fields (e.g., Gemini `thought_signature`) in base64. |
| `agents.db` | Managed Persistent Agents (`agents/manager.py`) | `managed_agents`, `agent_tasks`, `channel_bindings`, `agent_checkpoints`, `agent_messages`, `agent_learning_log` | Normalized FK links to `managed_agents.id`. |
| `sessions.db` *(3 schemas!)* | 1) Channel Gateway (`server/session_store.py`)<br>2) Core Sessions (`sessions/session.py`)<br>3) Rust `openjarvis-sessions` | 1) `channel_sessions`<br>2) `sessions`, `session_messages`<br>3) `sessions`, `session_messages`, `channel_links`, `session_checkpoints` | Python gateway caps at 20 turns inside `BEGIN IMMEDIATE`; Python `SessionStore` consolidates >100 msgs; Rust adds `rewind`. |
| `audit.db` | Security Audit Log (`security/audit.py`) | `security_events` (`id`, `timestamp`, `event_type`, `findings_json`, `content_preview`, `action_taken`, `row_hash`, `prev_hash`) | Created `0o600`; SHA-256 Merkle chain linking rows; 30s `busy_timeout`. |
| `approvals.db` | Human-in-the-Loop Approvals (`approval_store.py`) | `pending_actions`, `permission_memory` | Tracks action expiry and historical approve/deny counts. |
| `optimize.db` | Config & Spec Search (`learning/optimize/store.py`) | `optimization_runs`, `trial_results` | WAL mode; stores per-sample scores, feedback, Pareto frontier IDs. |
| `scheduler.db` | Scheduled Prompts (`scheduler/store.py`) | `scheduled_tasks`, `task_run_logs` | Tracks active `next_run` timestamps and execution outcomes. |
| `digest.db` | Morning Briefings (`agents/digest_store.py`) | `digests` | WAL mode; stores narrative text + TTS MP3/WAV file paths. |
| `knowledge_graph.db` | Entity-Relation Graph (`knowledge_graph.py`) | `entities`, `relations` | SQLite graph pattern matching (`neighbors`, `query_pattern`). |

```mermaid
erDiagram
    managed_agents ||--o{ agent_tasks : "owns"
    managed_agents ||--o{ channel_bindings : "binds_to"
    managed_agents ||--o{ agent_checkpoints : "checkpoints"
    managed_agents ||--o{ agent_messages : "queues"
    managed_agents ||--o{ agent_learning_log : "logs_learning"

    traces ||--o{ trace_steps : "contains"
    traces ||--|| traces_fts : "indexed_by"

    knowledge_chunks ||--|| knowledge_fts : "indexed_by"
    sync_state ||--o{ knowledge_chunks : "tracks_source_sync"

    optimization_runs ||--o{ trial_results : "evaluates"
    scheduled_tasks ||--o{ task_run_logs : "records"

    sessions ||--o{ session_messages : "stores"
    sessions ||--o{ channel_links : "rust_links"
    sessions ||--o{ session_checkpoints : "rust_rewind"

    security_events {
        int id PK
        text row_hash
        text prev_hash
    }
```

---

## 5. Component Relationships & Communication Patterns

1. **Registry Decoupling (`core/registry.py`)**: Every major extension point (engines, agents, tools, connectors, channels, memory backends, router policies, benchmarks, skills, speech, TTS, compression, miners) registers via `@<Domain>Registry.register("key")` at module import time. Tests clear all registries between runs (`tests/conftest.py`).
2. **Event-Driven Side Effects (`core/events.py`)**: Components publish lifecycle events (`TRACE_COMPLETE`, `MEMORY_STORE`, `SECURITY_SCAN`, `SECURITY_ALERT`, `SECURITY_BLOCK`, `CAPABILITY_DENIED`, `RATE_LIMITED`, `TOOL_CALL_*`) onto `EventBus`. `TraceStore`, `AuditLogger`, and `ws_bridge` subscribe asynchronously/in-process without coupling callers to storage loggers.
3. **API Transport Protocols**:
   - **REST + JSON**: Standard CRUD & config endpoints (`/v1/models`, `/v1/agents`, `/v1/managed-agents`, `/v1/connectors`, `/v1/memory`, `/v1/telemetry`, `/v1/learning`, `/v1/optimize`, `/v1/approvals`, `/v1/tools`, `/v1/skills`).
   - **Server-Sent Events (SSE)**: Streaming tokens, complexity metadata, and tool/research events on `POST /v1/chat/completions`, `POST /api/research`, and `POST /v1/managed-agents/{id}/messages` (`stream: true`).
   - **WebSockets**: Full-duplex streaming chat on `WS /v1/chat/stream` and live agent event broadcasting on `WS /v1/agents/events`.
   - **Webhooks**: Provider-signed callbacks on `/webhooks/{twilio,bluebubbles,whatsapp,sendblue}`.
   - **Desktop IPC**: 30 strongly typed Tauri commands between React TypeScript (`invoke()`) and Rust (`frontend/src-tauri/src/lib.rs`).
   - **JSON-RPC 2.0**: MCP stdio/SSE/HTTP tools (`mcp/`) and standalone A2A agent card/task server (`a2a/server.py`).

---

## 6. Key Data & Control Flows

### A. Interactive Chat Completion Flow (`POST /v1/chat/completions`) — Showing Guardrail Bypass Divergence
Notice that OpenJarvis splits non-agent streaming vs agent/SDK execution at the router level (`server/routes.py`):

```mermaid
sequenceDiagram
    actor User as "Web UI / Desktop / CLI Client"
    participant API as "FastAPI routes.py"
    participant Direct as "cloud_router (stream_cloud / stream_local)"
    participant Agent as "Agent / Engine (Guardrails + Instrumented)"
    participant Store as "TraceStore + TelemetryStore + Memory"

    User->>API: "POST /v1/chat/completions (Authorization: Bearer)"
    alt "Direct streaming mode (cloud or local without tools/agent)"
        API->>Direct: "stream_cloud() / stream_local()"
        Direct-->>User: "Raw httpx SSE token chunks (Bypasses GuardrailsEngine)"
        Note over Direct,API: "API routes still record complexity/usage metrics post-stream"
    else "Agentic / Tool / SDK execution path"
        API->>Agent: "Wrap Engine with GuardrailsEngine + InstrumentedEngine"
        Agent->>Agent: "Guardrails scan input + Inject memory/persona context"
        Agent->>Agent: "Execute LLM + ToolExecutor (Capability + SSRF + Taint + Approval)"
        Agent-->>User: "Return response or SSE tool/content stream"
        Agent->>Store: "Publish TRACE_COMPLETE & record 5-rail energy + tokens"
    end
```

### B. Deep Research & Personal Connector Sync Flow
1. **Ingestion (`connectors_router.py` -> `SyncEngine` -> `IngestionPipeline` -> `KnowledgeStore`)**:
   - External source authenticated via OAuth2 (`oauth.py` -> `0o600` `credentials.toml`) or local disk/DB reader -> yields `Document` stream.
   - `SyncEngine` groups batches of 100 docs, tracks cursor in `sync_state.db` (`last_sync` preserved via `COALESCE` until full completion).
   - `IngestionPipeline` splits content via `SemanticChunker` (512 tokens), skips unchanged chunks matching SHA-256 `content_hash` + current `embedding_model_version`, embeds optionally via `OllamaEmbedder` (`nomic-embed-text`), extracts attachment text (`pdfplumber` / CSV / MD / TXT), and stores in `knowledge.db` (`knowledge_chunks` + FTS5 `knowledge_fts`).
2. **Research Loop (`POST /api/research` -> `research_loop.py` -> `HybridSearch`)**:
   - Instantiates `OllamaEngine()` with configured planner model (default fallback `gemma4:31b`).
   - Loop calls `search` (`HybridSearch`: structured SQL WHERE filter + FTS5 BM25 + float32 cosine vector recall -> RRF fusion + thread context hydration) or `clarify` (runtime-blocked unless `>= 1` search already ran) up to `max_iterations`.
   - Emits real-time SSE progress events (`search_call`, `search_result`, `clarify_call`, `final_answer`, `done`) rendered by `ResearchTimeline.tsx`.

### C. Closed-Loop Learning & Optimization Flow
```mermaid
flowchart LR
    Exec["Agent Execution & Traces"] -->|"EventBus TRACE_COMPLETE"| Traces["traces.db (FTS5)"]
    Exec -->|"InstrumentedEngine"| Telem["telemetry.db (Energy / ITL / Tokens)"]
    Traces -->|"min_quality >= 0.7"| Miner["TrainingDataMiner (SFT / Routing / Agent pairs)"]
    Traces -->|"skill metadata"| SkillOpt["SkillOptimizer (DSPy / GEPA -> Overlays)"]
    Miner --> Evolver["AgentConfigEvolver (Agent TOMLs)"]
    Miner -->|">= min_sft_pairs + torch"| LoRA["LoRATrainer (Optional PEFT)"]
    Traces --> Opt["OptimizationEngine / Spec Search (optimize.db)"]
    Evolver --> EvalGate{"Baseline vs Post Eval Gain >= 0.02?"}
    EvalGate -->|"Accept"| ActiveCfg["Updated Agent/Skill Configs"]
    EvalGate -->|"Reject"| Rollback["Discard Candidate"]
```

---

## 7. Authentication & Security Flow

```mermaid
sequenceDiagram
    participant Client as "Browser / CLI / Desktop"
    participant MW as "AuthMiddleware"
    participant Server as "FastAPI / WebSocket Handler"
    participant ToolSec as "ToolExecutor + Security Layer"
    participant Audit as "AuditLogger (audit.db)"

    Note over Server: "Startup check_bind_safety(): Abort if non-loopback & no API key"

    alt "HTTP /v1/* or /api/* Request"
        Client->>MW: "Request + Authorization: Bearer oj_sk_..."
        alt "Loopback bind (127.0.0.1) & no key configured"
            MW->>Server: "Allow keyless local request"
        else "Valid key matches"
            MW->>Server: "Allow authenticated request"
        else "Missing/invalid key on non-loopback or protected server"
            MW-->>Client: "401/403 Unauthorized"
        end
    else "WebSocket (/v1/chat/stream, /v1/agents/events)"
        Client->>MW: "Upgrade + Sec-WebSocket-Protocol: openjarvis.auth.v1, openjarvis.key.b64url.<...>"
        Note over MW: "Rejects deprecated ?token= query param"
        MW->>Server: "Accept & echo openjarvis.auth.v1 subprotocol"
    else "Webhook (/webhooks/*)"
        Client->>Server: "External provider POST + Signature/HMAC"
        Server->>Server: "Verify HMAC/secret (fail closed if unconfigured)"
    end

    Server->>ToolSec: "Execute tool call"
    ToolSec->>ToolSec: "CapabilityPolicy -> RateLimiter -> SSRF -> Taint -> ApprovalStore"
    ToolSec->>Audit: "Log EventType + SHA-256 Merkle row_hash -> prev_hash"
```

---

## 8. External Integrations

| Category | Integrations | Auth / Transport |
|---|---|---|
| **Cloud LLMs** | OpenAI, Anthropic, Google Gemini, OpenRouter, Atlas Cloud, MiniMax, DeepSeek, Codex, NVIDIA NIM | Provider API keys (`env`, `cloud-keys.env`, Desktop OS `keyring`), HTTPS / SDKs |
| **Local Inference** | Ollama, vLLM, SGLang, llama.cpp, MLX, LM Studio, Exo, Nexa, Uzu, Lemonade, gemma.cpp, Apple AFM 3 | Local HTTP (`localhost` ports) or in-process Swift/C++ bindings |
| **Coding Subprocesses** | Claude Code (`@anthropic-ai/claude-agent-sdk`), OpenCode (`opencode serve`) | Node 22+ stdio / local headless HTTP V1 & V2 |
| **27 Data Connectors** | Gmail (OAuth + IMAP), Google Drive/Calendar/Contacts/Tasks, Outlook, Dropbox, Slack, Notion, Granola, Obsidian, IMAP, WhatsApp, iMessage, Apple Notes/Contacts/Calendar/Music/Health, Oura, Strava, Spotify, GitHub Notifications, Hacker News, Weather, News RSS | OAuth2 (`oauth.py`), API tokens (`credentials.toml` `0o600`), local macOS SQLite DBs |
| **30 Messaging Channels** | Telegram, Discord, Slack (Webhook + SocketMode), WhatsApp (Cloud + Baileys Node), Sendblue, BlueBubbles, iMessage daemon, Twilio SMS, Signal, Matrix, Teams, Mattermost, Feishu, Google Chat, IRC, XMPP, Zulip, RocketChat, LINE, Viber, Messenger, Reddit, Mastodon, Twitter/X, Twitch, Nostr, Gmail, Email, Webhook, WebChat | Webhooks + HMAC secrets, bot tokens, SocketMode/WebSocket, Node Baileys bridge |
| **Telemetry & Cloud Services** | Opt-in Self-Hosted PostHog, Optional Supabase Leaderboard, Cartesia & ElevenLabs TTS, Hugging Face Hub, GitHub Releases (desktop auto-update), PyPI update check, Pearl Compute Network, W&B & Google Sheets (evals) | Opt-in flags, build-time `VITE_SUPABASE_ANON_KEY`, provider API keys, Minisign public key |

---

## 9. Recommended Independent Implementation Architecture (`D:\jarvis`)

When building an **independent** personal AI platform in `D:\jarvis` inspired by OpenJarvis's domain model, adopt its strongest design choices (local-first privacy, typed registries, cache-stable prompt prefixes, Merkle audit logging, RRF hybrid retrieval, fail-closed non-loopback security) while **eliminating the verified structural debts** discovered in the upstream codebase:

### Architectural Improvements Over OpenJarvis
1. **Unify Composition Root & Eliminate Streaming Bypass**:
   - Build a single application container (`RuntimeContainer`) shared cleanly across CLI, HTTP/WS server, Desktop host, and background worker scheduler — eliminating the split between `SystemBuilder` and `jarvis serve`.
   - Route **all** completions (direct chat, streaming, cloud, local, and Deep Research) through one `InferencePipeline` supporting pluggable streaming middleware (`GuardrailsMiddleware` + `TelemetryMiddleware` + `AuditMiddleware`), closing OpenJarvis's `cloud_router.py` security bypass and removing the `OllamaEngine`-only lock in `research_loop.py`.
2. **Consolidate Storage Schemas (4 Clean Databases Instead of 14 Overlapping Files)**:
   - Unify `sessions.db` (`channel_sessions` vs Python `sessions` vs Rust `channel_links`/`checkpoints`) into one canonical `sessions` schema supporting cross-channel identity links, turn history, checkpoints, and history summarization.
   - Separate storage into cleanly bounded domains (or one SQLite WAL DB per lock-contention domain if lightweight, or PostgreSQL/SQLite clean schemas):
     1. `core.db`: sessions, checkpoints, managed agents, tasks, schedules, approvals (`agents`, `sessions`, `schedules`, `approvals`).
     2. `knowledge.db`: unified connector chunks + agent memory documents + vector embeddings + FTS5 + `sync_state` + knowledge graph (`memory` & `knowledge` unified with source provenance/trust tags).
     3. `observability.db`: traces, trace steps, multi-rail telemetry, and Merkle-chained security audit events (or isolate `audit.db` on strict `0o600` append-only storage).
     4. `learning.db`: optimization runs, trials, mined feedback pairs, skill overlays.
3. **Avoid Mandatory Native Build Coupling Until Proven Bottleneck**:
   - Unlike OpenJarvis (where `SQLiteMemory` crashes without `openjarvis_rust` compiled via Rust + MSVC/Maturin, complicating Windows setup and dual-maintaining Python + 17 Rust crates), implement a clean pure-Python SQLite FTS5 + numpy/vector layer first behind storage interfaces, introducing optional Rust/PyO3 accelerators only behind strict parity contracts for CPU-bound hotspots (e.g., SSRF/vector quantization).
4. **Data-Driven Connector & Tool Catalogs**:
   - Serve tool schemas and connector metadata (`SOURCE_CATALOG` equivalents) dynamically from a single backend registry API (`GET /v1/connectors/catalog`, `GET /v1/tools/catalog`) so the React UI never drifts behind backend registrations (preventing OpenJarvis's 16 UI vs 27 backend connector mismatch and hardcoded 6-tool UI wizard).
5. **Modularize Routers, Config, and UI Before Growth**:
   - Split large configuration models, 100 KB+ route handlers (`agent_manager_routes.py`), and 160 KB+ UI pages (`AgentsPage.tsx`) into cohesive bounded modules (`< 400` lines per module).
   - Keep desktop wrappers (`src-tauri`) strictly thin without committing 77 MB platform binaries to git; download or verify runtime binaries via signed CI release artifacts only.

### Proposed Clean-Room Target Architecture (`D:\jarvis`)

```mermaid
flowchart TD
    subgraph Surfaces["Unified Client Surfaces"]
        CLI["CLI (Click/Typer)"]
        WebUI["React + TS Web UI"]
        Desktop["Thin Desktop Shell (Tauri/Electron + OS Keyring)"]
        Gateway["Channel Gateway Adapters"]
    end

    subgraph Core["Unified RuntimeContainer & API"]
        API["FastAPI + AuthMiddleware (Loopback Guard + WS Subprotocol)"]
        Pipeline["Unified Inference & Agent Pipeline (Guardrails -> Context -> Execute -> Telemetry -> Trace)"]
        Adapters["Engine Adapters (Local Ollama/OpenAI-Compat + Cloud SDKs + Tool-Calling Research Adapter)"]
        Agents["Agent & Workflow Orchestrator (Sync Turns + Managed Tick Workers)"]
        Tools["Capability-Gated Tool Executor + Container Sandbox + MCP"]
    end

    subgraph Knowledge["Unified Knowledge, Memory & Sync"]
        Connectors["Dynamic Connector Registry + OAuth2 + SyncEngine"]
        Retriever["Hybrid Retriever (Metadata Filter + FTS5 BM25 + Vector RRF + Graph)"]
    end

    subgraph Storage["Clean Partitioned Persistence"]
        CoreDB["core.db (Sessions + Checkpoints + Agents + Schedules + Approvals)"]
        KnowDB["knowledge.db (Memory + Docs + FTS5 + Vectors + Sync State)"]
        ObsDB["observability.db (Traces + Telemetry) & audit.db (0600 Merkle Log)"]
    end

    Surfaces --> API --> Pipeline
    Pipeline --> Adapters
    Pipeline --> Agents --> Tools
    Agents --> Retriever
    Connectors --> KnowDB
    Retriever --> KnowDB
    Pipeline --> CoreDB
    Pipeline --> ObsDB
```

---

## 10. Second-Pass Architecture Verification & Design Constraints *(Added Post-Second-Pass)*

Deep source inspection across all `144` Rust crate files (`17` crates), `40` hybrid paradigm files, `41` connectors, `38` channels, and `319` evaluation files ([SECOND_PASS_ANALYSIS.md](file:///D:/jarvis/analysis/SECOND_PASS_ANALYSIS.md)) confirms five concrete constraints governing the `D:\jarvis` clean-room build:

1. **SSRF Socket Pinning Pattern (`connectors/imap.py`, `connectors/news_rss.py`)**: Upstream validates resolved DNS IPs *and* pins sockets inside `http.client`/`imaplib` subclasses to stop DNS rebinding (`TOCTOU`). Our independent implementation should pair `check_ssrf()` with resolved-IP connection pinning or `follow_redirects=False` re-validation on every hop.
2. **Rust Workspace Zero-`unsafe` Architecture (`27,743` LOC across `17` crates)**: Rust crates completely mirror Python abstractions across learning (`openjarvis-learning` 6,280 LOC incl. functional `grpo.rs`), security (2,624 LOC), tools (3,445 LOC), agents (`monitor_operative.rs` 4 strategy axes), telemetry, traces, MCP (`2025-11-25`), workflow (3-color DFS + Kahn), and sessions, bridged via `tokio::runtime::Runtime` in `openjarvis-python`. Notice Rust `openjarvis-scheduler` only parses `*` and exact integer cron fields — our Stage 2 Python scheduler should support full cron syntax (`*/n`, ranges, comma lists) cleanly.
3. **Channel Transport Split (`channels/`)**: Avoid inflating mandatory core dependencies with niche third-party chat SDKs; use clean HTTP/stdlib adapters (Telegram, Discord, Slack, Feishu, WhatsApp Cloud API, Email, Matrix, IRC) plus optional lazy-imported adapters and optional Node.js/stdio bridges.
4. **Personal Optimization Wiring (`F049`)**: Wire `PersonalBenchmarkSynthesizer` end-to-end into CLI (`jarvis optimize personal`), API, and UI rather than leaving dead `"not yet implemented"` CLI stubs over working library code.
5. **No Checked-In Large Binaries or Duplicate PNG Stubs**: Never commit 77 MB target executables (`desktop/src-tauri/binaries/`) or duplicate `6.3 KB` placeholder showcase PNGs; render genuine UI screens or clean vector SVG branding.

