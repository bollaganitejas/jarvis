# Jarvis Independent Implementation — Development Plan

**Project Root**: `D:\jarvis`  
**Application Root**: `D:\jarvis\application`  
**Reference Analysis**: [REPOSITORY_ANALYSIS.md](file:///D:/jarvis/analysis/REPOSITORY_ANALYSIS.md), [FEATURE_INVENTORY.md](file:///D:/jarvis/analysis/FEATURE_INVENTORY.md), [ARCHITECTURE.md](file:///D:/jarvis/analysis/ARCHITECTURE.md)  
**Feature Scope**: Complete clean-room architectural reimplementation covering all 54 documented features (`F001`–`F054`), resolving the structural debts identified in [ARCHITECTURE.md Section 9](file:///D:/jarvis/analysis/ARCHITECTURE.md#L291-L352).

---

## 1. System Synthesis & Clean-Room Design Goals

After reviewing all three analysis documents in full, the upstream OpenJarvis system combines five core primitives (**Intelligence -> Engine -> Agent -> Tools -> Learning**) across CLI, FastAPI/SSE/WebSocket API, personal knowledge connectors, autonomous persistent agents, security governance, observability/energy tracking, and a React UI.

Our independent application in `D:\jarvis\application\` implements this domain cleanly from scratch while fixing the six major upstream architectural flaws identified during Stage 1:

1. **Single Composition Root (`RuntimeContainer`)**: Replaces OpenJarvis's split between `SystemBuilder` and `jarvis serve` with one unified dependency container shared across the FastAPI server, CLI, background scheduler, and SDK.
2. **No Guardrail Bypass on Streaming**: Routes *every* completion request (direct chat, SSE streaming, cloud, local, WebSocket, and Deep Research) through a unified `InferencePipeline` applying input/output `GuardrailsEngine`, telemetry instrumentation, and trace capture uniformly.
3. **Consolidated 5-Database Storage Architecture**: Replaces 14 overlapping SQLite/JSONL stores (including the 3-way `sessions.db` divergence) with 5 clean domain-isolated SQLite WAL databases (`core.db`, `knowledge.db`, `observability.db`, `audit.db`, `learning.db`) under `$JARVIS_HOME`:
   - `core.db`: unified `sessions`, `session_messages`, `channel_links`, `session_checkpoints`, `managed_agents`, `agent_tasks`, `channel_bindings`, `agent_messages`, `agent_learning_log`, `scheduled_tasks`, `task_run_logs`, `pending_actions`, `permission_memory`, `digests`.
   - `knowledge.db`: unified memory documents & ingested connector chunks (`knowledge_chunks` + FTS5 `knowledge_fts`), float32 vector embeddings, `sync_state`, `attachments`, user facts (`user_facts`), and entity/relation graph (`entities`, `relations`).
   - `observability.db`: `traces`, `trace_steps`, `traces_fts`, `telemetry`, `mining_stats`.
   - `audit.db` (`0o600` restricted): tamper-evident SHA-256 Merkle chain `security_events`.
   - `learning.db`: `optimization_runs`, `trial_results`, `routing_feedback`, `learning_history`.
4. **Pure Python Core with Zero Native Compilation Blocker**: Uses Python 3.11 + `sqlite3` (FTS5 `porter unicode61` + WAL) + standard-library vector/cosine fallbacks so every deployment works immediately on Windows, Linux, and macOS without requiring Rust/MSVC/Maturin compilation (`ARCHITECTURE.md` Section 9.3).
5. **Dynamic Backend-Driven Catalogs**: Exposes `/v1/connectors/catalog` and `/v1/tools/catalog` from live registries so the frontend UI never drifts out of sync with registered backend plugins.
6. **Modular Bounded Files**: Splits routes, core services, configuration, and React pages cleanly into single-responsibility modules without committed multi-megabyte platform binaries.

---

## 2. Technology Stack Decisions & Rationale

| Layer | Chosen Technology | Rationale & Tradeoffs |
|---|---|---|
| **Backend Language & Env** | **Python 3.11** (managed via installed `uv 0.11.6`, verified `cpython-3.11.15` present on host) | Host `PATH` defaults to Python 3.14.3, which lacks prebuilt wheels for several scientific/web binary packages, whereas `cpython-3.11.15` is already installed via `uv` and matches upstream's verified 3.11–3.13 support window while allowing fast pure-Python builds. |
| **API Framework** | **FastAPI + Uvicorn + Pydantic v2 + `httpx`** | Delivers automatic OpenAPI contracts, native async SSE (`StreamingResponse`) and Starlette WebSockets, strict request validation, dependency injection, and fast HTTP/ASGI integration testing without live network calls. |
| **Databases & Retrieval** | **SQLite 3 (WAL + FTS5 `porter unicode61`) + JSON embeddings** | Zero external DB daemon required (`local-first`), ACID transactions, full-text BM25 ranking in C via SQLite FTS5, and Reciprocal Rank Fusion (`RRF`) combining keyword and dense embedding cosine similarity. |
| **CLI** | **Click + Rich** | Clean nested command groups, Windows UTF-8 safe terminal formatting, rich diagnostic tables, and isolated CLI runner testing (`CliRunner`). |
| **Security & Crypto** | **`cryptography` (or `PyNaCl` / stdlib `hmac` + `hashlib` + Ed25519 via `cryptography`)** | Real Ed25519 manifest signatures (`F045`), HMAC webhook verification (`F038`), `0o600` credential storage, SSRF IP/DNS validation, and SHA-256 Merkle audit chains (`F044`). |
| **Frontend SPA** | **React 19 + TypeScript + Vite + Tailwind CSS v4 + Zustand** | Matches upstream UX paradigm (`F008`–`F016`) with responsive layouts, strict TypeScript type safety (`tsc --noEmit`), fast builds (`vite build`), lightweight Zustand state management, and bundled `dist/` served directly by FastAPI on `/` or via Vite dev proxy. |
| **Charts, Icons & Markdown** | **`lucide-react`, lightweight SVG/Canvas charts (or `recharts`), `react-markdown`** | Ensures crisp energy/cost/learning visualizations and Markdown + `[n]` citation rendering cleanly across desktop and mobile viewports. |
| **Testing Stack** | **`pytest` + `httpx` ASGI testing + Node `vitest` / `node:test`** | Every backend service, database query, HTTP/SSE/WS endpoint, security rule, CLI command, and frontend state/component is verified deterministically via executable tests. |

---

## 3. Identified Dependencies & Technical Risks

### Runtime & Package Dependencies
- **Python (`pyproject.toml`)**: `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings`, `httpx`, `click`, `rich`, `python-multipart`, `cryptography`, `websockets`, `pypdf` (for PDF extraction, already vetted on system), plus `pytest` / `ruff` for test/lint.
- **Frontend (`package.json`)**: `react`, `react-dom`, `react-router-dom`, `zustand`, `lucide-react`, `react-markdown`, `remark-gfm`, `tailwindcss`, `@tailwindcss/vite`, `typescript`, `vite`, `vitest`.
- **Host / External Services Required for Live External Calls (Not Pre-Installed / No Keys Present)**:
  - **Local Inference Daemon**: `ollama`, `cargo`, and `docker` are not installed on this Windows host. Real HTTP clients (`OllamaEngine`, `OpenAICompatEngine`, `ContainerRunner`) will be built and validated with protocol tests, while live local inference/Docker calls depend on installing Ollama or Docker locally.
  - **Cloud LLM API Keys**: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, etc.
  - **External Channels / Connectors / Speech**: OAuth2 client IDs/secrets (Google, Notion, Slack, Spotify, etc.), Telegram/Discord/Twilio/Sendblue tokens, Cartesia/ElevenLabs TTS keys, optional PostHog/Supabase credentials.
  - **Desktop Native Wrapper (Tauri 2)**: `cargo` / Rust toolchain is absent on this host, so we implement clean Tauri-ready configuration/API bridges plus a **Web Spotlight Quick-Chat Overlay** (`Ctrl/Cmd+K` / overlay drawer) accessible immediately in browsers, while documenting Cargo/Tauri build instructions cleanly.

### Project Risks & Mitigations
1. **Sandbox File Access Boundary on `D:\jarvis`**: `D:\jarvis` is outside the IDE sandbox workspace root; shell package installs (`uv`, `npm`) require network access (`BypassSandbox: true`). *Mitigation*: Keep application code edits/writes via `write_file`/`edit_file` and request explicit minimal elevation only for package installation and test execution if sandbox blocks `D:\jarvis`.
2. **Scope Breadth Across 54 Features (`F001`–`F054`)**: Attempting all features superficially causes hollow stubs. *Mitigation*: Build strictly module by module from core -> DB -> security/auth -> inference/knowledge -> tools/agents -> API/CLI -> React UI, testing each module thoroughly before advancing.
3. **External Service Unavailability**: Never fake cloud responses or fabricate API keys. *Mitigation*: Build genuine HTTP/OAuth/SDK protocol clients that surface explicit configuration errors (`MissingCredentialError`, `EngineConnectionError`) in API/UI while testing HTTP payloads, SSE framing, auth signatures, and error branches deterministically in `tests/`.

---

## 4. Application Directory Architecture (`D:\jarvis\application`)

```text
D:\jarvis\application\
├── backend\
│   ├── pyproject.toml
│   └── src\jarvis\
│       ├── core\          # Config, hardware detection, 16 registries, EventBus, RuntimeContainer
│       ├── db\            # 4 consolidated SQLite WAL/FTS5 databases + migrations
│       ├── security\      # Bearer/WS Auth, Guardrails, Capabilities, RateLimiter, SSRF, Taint, Merkle Audit, Approvals, Ed25519
│       ├── engines\       # InferenceEngine, Ollama, OpenAI-Compat (10 profiles), Cloud, Multi-Model Router, Pipeline
│       ├── memory\        # Vector/BM25/RRF/Graph memory, Trusted Facts, 27 Connectors catalog, SyncEngine, HybridSearch, Sessions
│       ├── tools\         # 37 built-in tools + TOML templates, Skills manager, Recipes, MCP client/server, Sandbox, PromptBuilder
│       ├── agents\        # ReAct, Orchestrator, DeepResearch, MorningDigest, Proactive, Managed Agents, Hybrid, Workflow, Scheduler, Speech, Mining, Learning, Evals
│       ├── channels\      # 30 channel adapter catalog + Gateway + Webhooks
│       ├── services\      # Application use-case services bridging API/CLI & core domain
│       ├── api\           # FastAPI app, middlewares, REST routers, SSE endpoints, WebSockets, A2A server
│       └── cli\           # Click + Rich CLI commands (`jarvis init/ask/chat/serve/scan/...`)
├── frontend\              # React 19 + TypeScript + Vite + Tailwind v4 SPA
├── components\            # Shared declarative presets, built-in TOML skills, template tools, recipes & agent templates
├── services\              # Dockerfile, docker-compose.yml, systemd unit, Windows scheduled-task deployment scripts
├── api\                   # OpenAPI & protocol contract artifacts
├── db\                    # Canonical SQL DDL schema references & migration notes
├── config\                # Default config files (`jarvis.toml.example`, `.env.example`, starter presets)
├── tests\                 # Backend unit/API/CLI/security/DB tests (`pytest`) & integration tests
└── docs\                  # SETUP.md, TESTING.md, DEPLOYMENT.md, ENV_VARS.md
```

---

## 5. Phased Implementation Sequence & Feature Mapping

| Phase | Modules Built | Covered Feature IDs | Verification Gate |
|---|---|---|---|
| **Phase 1: Project Init & Core Architecture** | `application/` scaffolding, `pyproject.toml`, `core/` (config, paths, hardware detect, 16 registries, EventBus, credentials, `RuntimeContainer`), declarative assets in `components/` & `config/` | `F001`, `F020` (foundation), `F040` (`EventBus`), `F053` (CLI entry) | `uv sync`, `pytest tests/test_core.py` |
| **Phase 2: Consolidated Database & Storage Layer** | `db/` (`core.db`, `knowledge.db`, `observability.db`, `audit.db`), `memory/` (FTS5 BM25 + dense vector + RRF hybrid, `LocalFactStore`, `KnowledgeGraph`, unified `SessionStore` with checkpoints & rewind) | `F025`, `F026`, `F029`, `F030`, `F047` (stores) | `pytest tests/test_db_and_memory.py` |
| **Phase 3: Authentication & Security Layer** | `security/` (Bearer `oj_sk_` + WS subprotocol auth + loopback bind-safety guard, `GuardrailsEngine`, `CapabilityPolicy`, `RateLimiter`, SSRF checker, Taint policy, Merkle `AuditLogger`, Ed25519 signing, `ApprovalStore`, privacy/boundary scanner) | `F041`, `F042`, `F043`, `F044`, `F045`, `F046`, `F021` (approvals) | `pytest tests/test_security_and_auth.py` |
| **Phase 4: Inference Engines & Unified Pipeline** | `engines/` (Ollama, 10 OpenAI-compat profiles, Cloud OpenAI/Anthropic/Gemini/OpenRouter/DeepSeek/etc., AFM capability detection, `MultiEngine` heuristic/bandit router, `InferencePipeline` wrapping guardrails/telemetry/traces, Model Catalog & vision attachment support) | `F002`, `F003`, `F004`, `F005`, `F006`, `F007` | `pytest tests/test_engines_pipeline.py` (with `httpx.MockTransport`) |
| **Phase 5: Tools, Skills, Connectors, MCP & Sandboxing** | `tools/` (built-in tool suite, TOML template tool loader, `ToolExecutor`, `SystemPromptBuilder`, `SkillManager` + cycle pruning + importers, `MCPClient`/`MCPServer`, `SandboxRunner`), `connectors/` (27-connector catalog, OAuth2 state/callback, `IngestionPipeline` + PDF/CSV/MD upload, `SyncEngine`) | `F024`, `F027`, `F028`, `F031`, `F032`, `F033`, `F036` | `pytest tests/test_tools_skills_connectors.py` |
| **Phase 6: Agents, Channels, Workflow, Scheduler, Speech, Learning, Evals, Mining** | `agents/` (ReAct, Orchestrator, RLM/REPL, DeepResearch `search`/`clarify`, MorningDigest + working evaluator, Proactive, Managed Agents + `AgentScheduler`, Hybrid paradigms, Code agent bridges), `workflow/`, `scheduler/`, `channels/` (30-adapter gateway + HMAC webhooks), `speech/`, `learning/` (miner, evolver, optimize, Spec Search, skill opt), `evals/`, `mining/` | `F017`–`F023`, `F034`, `F035`, `F037`–`F039`, `F047`–`F052` | `pytest tests/test_agents_learning_evals.py` |
| **Phase 7: FastAPI Server, WebSockets & Full CLI** | `services/`, `api/` (unified REST routers, SSE `/v1/chat/completions`, SSE `/api/research`, `WS /v1/chat/stream`, `WS /v1/agents/events`, `/webhooks/*`, dynamic `/catalog` routes, standalone `a2a`), `cli/` (full `jarvis` commands + daemon PID safety + `doctor`) | All server/CLI bindings across `F001`–`F053` | `pytest tests/test_api_and_cli.py` |
| **Phase 8: React Frontend SPA & Integration** | `frontend/` (React 19 + TS + Tailwind v4 SPA: responsive `Layout`/`Sidebar`, `CommandPalette` spotlight overlay, `ChatPage` w/ SSE + tool-call repair + citations + voice UI, `ResearchPage` timeline + clarify flow, `DataSourcesPage` + dynamic 4-step Setup Wizard, `AgentsPage` + dynamic Launch Wizard + approval bell, `DashboardPage` cost/energy + `LearningPage` + `MemoryPage` + `LogsAuditPage` + `SettingsPage` + `OnboardingPage` + opt-in modal) | `F008`–`F016`, all UI workflows | `npm test` (Vitest), `npx tsc --noEmit`, `vite build`, FastAPI SPA serving check |
| **Phase 9: Deployment Configs, Documentation & Full Verification** | `services/` Docker/Compose/systemd/Windows scripts, `docs/` (`SETUP.md`, `TESTING.md`, `DEPLOYMENT.md`, `ENV_VARS.md`), `api/` OpenAPI export, end-to-end backend + frontend test execution & final audit | `F054` + complete verification | Full `pytest` + `vitest` + `vite build` + CLI smoke run |
