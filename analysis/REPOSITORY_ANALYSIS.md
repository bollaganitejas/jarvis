# OpenJarvis Repository Analysis

**Analyzed Repository**: `https://github.com/open-jarvis/OpenJarvis.git` (default branch: `main`)  
**Homepage**: `https://openjarvis.stanford.edu/`  
**License**: `Apache-2.0` (`LICENSE`)  
**Analysis Method**: Static remote inspection via GitHub REST API (`api.github.com`) and raw file endpoints (`raw.githubusercontent.com`) without cloning, forking, or downloading archives.  
**Repository Snapshot Scale**: `2,503` git tree objects (`263` directories, `2,240` blob files; GitHub API `size: 91476`, `21,604` stars, `5,344` forks at inspection time).

---

## 1. Project Overview

OpenJarvis is a local-first personal AI framework originating from research at Stanford (Stanford SAIL / Hazy Research / Scaling Intelligence Lab / "Intelligence Per Watt", arXiv `2605.17172`, cited in `README.md` and `pyproject.toml`). It combines:

1. **A Python 3.11–3.13 core runtime (`src/openjarvis/`)** built around five primary architectural abstractions — **Intelligence** (model catalog and routing), **Engine** (local and cloud inference adapters), **Agent** (single-turn, multi-turn ReAct/Code/RLM/research/digest agents, plus external coding harnesses and hybrid cloud+local paradigms), **Tools** (function tools, MCP client/server, sandboxed execution), and **Learning** (telemetry/trace mining, bandit/policy routing, DSPy/GEPA prompt and skill optimization, Spec Search) — exposed through a Click CLI (`jarvis`), an evaluation CLI (`openjarvis-eval`), a programmatic Python SDK (`openjarvis.sdk.Jarvis`), and a FastAPI HTTP/WebSocket server (`jarvis serve`).
2. **A Rust workspace (`rust/`)** providing 17 crates compiled via Maturin/PyO3 into a native Python extension module (`openjarvis_rust`, package `openjarvis-rust`) as well as standalone Rust implementations of core types, SQLite/FTS5/BM25/FAISS/ColBERT/hybrid/graph storage, security scanners, SSRF filters, sessions, workflow DAGs, A2A protocol, and scheduler primitives.
3. **A React + TypeScript Single-Page Application (`frontend/`)** built with Vite 8 and Tailwind CSS v4, served statically by `jarvis serve` and also wrapped in a **Tauri 2 cross-platform desktop application (`frontend/src-tauri/`)** with bundled/managed Ollama bootstrapping, OS keychain credential storage, global-hotkey spotlight overlay (`overlay.html`), and signed auto-updates.
4. **A personal data ingestion & hybrid search subsystem (`src/openjarvis/connectors/`)** and **multi-platform messaging gateway (`src/openjarvis/channels/`, `src/openjarvis/daemon/`)** targeting persistent, scheduled "operator" / managed agents alongside interactive chat and Deep Research workflows.

### Language Composition (Verified via GitHub `/languages` API)

| Language | Bytes | Share Notes |
|---|---:|---|
| Python | 11,700,320 | Core framework, server, CLI, evals, connectors, channels, tests |
| Rust | 1,045,348 | `rust/crates/*`, PyO3 `openjarvis_rust` extension, Tauri backend, `examples/cross_device_travel` |
| TypeScript | 962,012 | React SPA (`frontend/src/`) + WhatsApp Baileys Node bridge |
| Shell | 103,775 | Installers (`scripts/install/install.sh`), PostHog Hetzner provisioning, CI/test scripts |
| CSS | 38,511 | Frontend stylesheets |
| HTML | 35,710 | `frontend/index.html`, desktop `overlay.html`, MkDocs overrides |
| PowerShell | 34,865 | Native Windows installer (`deploy/windows/install.ps1`) and scheduled-task service (`jarvis-service.ps1`) |
| JavaScript | 9,416 | `claude_code_runner/index.mjs`, OpenClaw eval runner `.mjs`, build/audit helper scripts |
| Dockerfile | 3,943 | `deploy/docker/Dockerfile*` variants (API server, CUDA GPU, ROCm GPU, sandbox) |
| Makefile | 486 | Task shortcuts (`Makefile`) |

---

## 2. Technology Stack

| Layer | Verified Technologies & Versions | Source Citations |
|---|---|---|
| **Python Runtime & Packaging** | Python `>=3.11,<3.14`; `hatchling` + `hatch-vcs` dynamic versioning (`0.0.0+unknown` fallback); `uv` (`uv.lock` pinned dependencies) | `pyproject.toml`, `uv.lock`, `.github/workflows/ci.yml` |
| **Web API & Realtime** | FastAPI `>=0.135.2`, Uvicorn, Starlette, Pydantic `>=2.10`, `httpx >=0.27`, SSE streaming, Starlette WebSockets | `pyproject.toml`, `src/openjarvis/server/app.py`, `src/openjarvis/server/routes.py` |
| **CLI & TUI** | `click >=8.1`, `rich >=13.7` | `pyproject.toml`, `src/openjarvis/cli/__init__.py` |
| **Native Acceleration / Bridge** | Rust 1.89 workspace (`edition` per crate, `pyo3 = 0.29`, `maturin >=1.12.6,<2`, `tokio = 1`, `rusqlite = 0.43` with bundled SQLite, `reqwest = 0.12`, `ed25519-dalek = 3`, `rig-core = 0.31`, `schemars = 1`) | `rust/Cargo.toml`, `rust/crates/openjarvis-python/Cargo.toml`, `src/openjarvis/_rust_bridge.py` |
| **Frontend Web UI** | React `^19.3.1`, React Router `^8.5.2`, TypeScript `~7.0.2`, Vite `^8.3.8`, Tailwind CSS `^4.3.3` + `@tailwindcss/vite`, Zustand `^5.1.0`, Recharts `^3.11.0`, `lucide-react`, `motion`, `@base-ui/react`, `react-markdown`, `remark-gfm`, `remark-math`, `rehype-katex`, `rehype-highlight`, `katex`, `sonner`, `vite-plugin-pwa`, `posthog-js` | `frontend/package.json`, `frontend/vite.config.ts`, `frontend/src/App.tsx` |
| **Desktop Wrapper** | Tauri v2 (`@tauri-apps/api ^2.12.5`, `@tauri-apps/cli ^2.12.6`, `autostart`, `dialog`, `global-shortcut`, `notification`, `process`, `shell`, `updater`), OS credential storage via `keyring` (`zbus` v5 stack on Linux) | `frontend/package.json`, `frontend/src-tauri/Cargo.toml`, `frontend/src-tauri/tauri.conf.json`, `frontend/src-tauri/src/lib.rs`, `.github/security/advisory-exceptions.json` |
| **Node.js Sidecar Bridges** | Node.js `>=22` (for `ClaudeCodeAgent` using `@anthropic-ai/claude-agent-sdk` and WhatsApp Baileys bridge) | `src/openjarvis/agents/claude_code.py`, `src/openjarvis/channels/whatsapp_baileys_bridge/src/bridge.ts`, `CONTRIBUTING.md` |
| **Databases / Local Storage** | SQLite 3 (including FTS5 `porter unicode61` virtual tables + WAL mode), local JSONL fact store, TOML configuration/recipes/skills/templates | `src/openjarvis/connectors/store.py`, `rust/crates/openjarvis-tools/src/storage/sqlite.rs`, `src/openjarvis/memory/store.py` |
| **Documentation** | MkDocs (`mkdocs.yml`, `docs/`) | `mkdocs.yml`, `.github/workflows/docs.yml` |
| **Optional Telemetry / External Backends** | Self-hosted PostHog analytics (opt-in, default false), Supabase (optional savings leaderboard when `VITE_SUPABASE_ANON_KEY` is injected at build time), Prometheus metrics endpoint (`/metrics`), Weights & Biases / Google Sheets eval trackers | `src/openjarvis/core/config.py`, `src/openjarvis/analytics/events.py`, `frontend/src/lib/supabase.ts`, `src/openjarvis/evals/trackers/` |

---

## 3. Repository Structure

### Top-Level Directory Breakdown (2,240 Total Files Across 263 Directories)

| Top-Level Path | File Count | Primary Responsibility | Inspection Status |
|---|---:|---|---|
| `/` (root) | 13 | Project metadata, build/lint config, docs, Render blueprint, lockfile | `Fully inspected` (root files + programmatic parse of `uv.lock` `408` packages) |
| `src/` | 959 | Core `openjarvis` Python package across 32 functional subpackages + root modules (`__init__.py`, `_rust_bridge.py`, `sdk.py`) | `Fully inspected` (`959/959` files incl. all 27 connectors, 30 channels, 40 hybrid files, 319 eval files, 68 tools, 117 learning/ops/mining files) |
| `tests/` | 758 | Python & shell/BATS unit, integration, hardware, install, deploy, and agent tests across 40+ domain folders | `Fully inspected` (`758/758` files parsing `8,186` `test_*` functions + bash stubs/BATS/fixtures) |
| `rust/` | 147 | Cargo workspace with 17 crates (`openjarvis-core` .. `openjarvis-workflow` + PyO3 `openjarvis-python`) | `Fully inspected` (`144/144` crate files across 17 crates, `27,743` LOC, `0` unsafe blocks + `Cargo.lock` `329` crates) |
| `frontend/` | 144 | React/TypeScript SPA (`src/`), Vitest suite, Vite/PWA config, Tauri 2 Rust host (`src-tauri/`) | `Fully inspected` (`110` SPA files, `12` Tauri files, `package-lock.json` `667` pkgs, `Cargo.lock` `586` crates) |
| `docs/` | 99 | Architecture specs (11 docs), user guides (26), getting-started (9), deployment (6), tutorials (6), showcase (7), design docs (5), assets (8) | `Fully inspected` (all 26 `docs/user-guide/*.md`, 11 `architecture/*.md`, showcase/guides; showcase PNGs verified as placeholder stubs) |
| `examples/` | 43 | End-to-end sample applications & recipes, including standalone Rust `cross_device_travel` (13 files), `scheduled_ops`, `code_companion`, `twitter_bot`, `deep_research`, etc. | `Fully inspected` (`43/43` files across all 10 example apps incl. `Cargo.lock`) |
| `.github/` | 27 | GitHub Actions workflows (13), issue/PR templates, `CODEOWNERS`, Dependabot, security exception & branch rulesets | `Fully inspected` (`27/27` workflow/template/security files) |
| `scripts/` | 18 | Installers (`install.sh`, `bg-orchestrator.sh`, `jarvis-uninstall.sh`), security dependency auditor (`audit_dependencies.py`), Pearl converters, quickstart | `Fully inspected` (`18/18` files) |
| `deploy/` | 14 | CPU/GPU/ROCm/sandbox Dockerfiles, Compose files, `systemd`, `launchd`, PostHog Hetzner prep, native Windows installer & task script | `Fully inspected` (`14/14` files) |
| `configs/` | 12 | Default `config.toml`, 9 example starter presets (`configs/openjarvis/examples/*.toml`), persona prompts (`jarvis.md`, `neutral.md`) | `Fully inspected` (`12/12` files) |
| `assets/` | 4 | Logos, Slack icon, demo WebP animation | `Binary metadata inspected` (`4/4` pixel dims, formats, sizes & source references) |
| `desktop/` | 2 | Legacy/duplicate desktop directory containing 77 MB macOS ARM Ollama binary (`ollama-aarch64-apple-darwin`) and `overlay.html` | `overlay.html` inspected; binary Mach-O (`cafebabe`) header verified via HTTP Range |

### `src/openjarvis/` Subpackage Inventory (959 Files)

| Subpackage | Files | Responsibility |
|---|---:|---|
| `evals/` | 319 | 42 dataset loaders, 39 scorers, execution environments, comparison suite, 171 benchmark TOML configs, trackers, `openjarvis-eval` CLI, 13 internal test files |
| `learning/` | 83 | Heuristic/bandit/SFT/GRPO routing policies, trace-driven/ICL/advisor agent updaters, skill optimization, prompt optimizer, Spec Search, LoRA training |
| `agents/` | 73 | Core/built-in agents, hybrid local+cloud paradigms (`hybrid/` + `skillorchestra/`), persistent `AgentManager`/`Executor`/`Scheduler`, `MonitorOperative`, `ProactiveAgent`, `ResearchAgent`, `MorningDigestAgent`, 4 TOML templates |
| `tools/` | 68 | 37 built-in tool modules, 10 built-in TOML template tools, storage backends (`tools/storage/`), `ApprovalStore`, `ToolExecutor` |
| `cli/` | 59 | Click CLI entrypoint (`jarvis`), 44 registered commands/aliases/optional commands |
| `connectors/` | 41 | 27 personal/external data connectors, OAuth manager, `IngestionPipeline`, `SemanticChunker`, `OllamaEmbedder`, `KnowledgeStore`, `HybridSearch`, `SyncEngine`, `AttachmentStore` |
| `channels/` | 38 | 30 messaging platform channel adapters + Node.js WhatsApp Baileys TypeScript bridge |
| `skills/` | 38 | 20 built-in TOML skills, `SKILL.md`/TOML parser/loader, `SkillManager`, dependency cycle pruning, GitHub/Hermes/OpenClaw skill importers, DSPy/GEPA overlays |
| `server/` | 27 | FastAPI app factory, OpenAI-compat chat routes, REST routers (agents, memory, traces, telemetry, skills, sessions, budget, metrics, learning, speech, feedback, optimize, connectors, upload, approvals, analytics, digest, research), WS bridge, webhooks, auth & timezone middlewares |
| `recipes/` | 23 | Composable 5-primitive TOML recipes (8 discrete + 8 operator recipes + Markdown operator prompts) |
| `security/` | 20 | Secret/PII/injection scanners, `GuardrailsEngine`, `CapabilityPolicy`, Merkle-chained `AuditLogger`, `RateLimiter`, `ssrf`, taint tracking, Ed25519 `signing`, `data_boundary_audit`, `RuntimeSecurity` |
| `telemetry/` | 19 | `TelemetryStore` (`telemetry.db`), `InstrumentedEngine`, hardware energy monitors (NVML/Zeus/Apple IOReport/RAPL), ITL & FLOPs estimators |
| `engine/` | 18 | Local & cloud inference engines (`Ollama`, 10 OpenAI-compat engines, `NIM`, `CloudEngine`, `LiteLLM`, `gemma.cpp`, `AFM` SDK, `MultiEngine`, auto-discovery) |
| `templates/` | 18 | 16 built-in agent TOML templates (`assistant`, `architect`, `code-reviewer`, etc.) + `AgentTemplate` discovery loader |
| `mining/` | 16 | Pearl mining providers (`vllm-pearl`, `cpu-pearl`, `apple-mps-pearl`), Docker launcher, sidecar state, metrics parser, HF artifact validation |
| `speech/` | 13 | STT (Whisper) and TTS (Cartesia, ElevenLabs, local backends) providers & audio playback |
| `core/` | 10 | `config.py` (2,586 lines), 16 typed `Registry` classes, `EventBus`, `types.py`, `credentials.py`, `paths.py`, `_network.py` |
| `operators/` | 8 | Operator lifecycle definitions (`knowledge_curator`, `news_digest`, `researcher`, `system_monitor`), `OperatorManager` |
| `analytics/` | 7 | Opt-in PostHog event client (`analytics/events.py`), strict event allowlist, PII redaction, identity/preference helpers |
| `system/` | 7 | `SystemBuilder` fluent assembler, `OpenJarvisSystem`, `SystemOrchestrator` |
| `bench/` | 6 | Benchmarking runner and energy setup integration (`jarvis bench`) |
| `mcp/` | 6 | Internal `MCPServer` exposing local tools, and external `MCPClient` consuming stdio/SSE/HTTP MCP servers |
| `workflow/` | 6 | DAG workflow builder & execution engine (`WorkflowGraph`, `WorkflowEngine`) |
| `a2a/` | 5 | Standalone JSON-RPC 2.0 Agent-to-Agent server (`/.well-known/agent.json`, `/a2a/tasks`, task store) |
| `daemon/` | 4 | Channel gateway daemon (`Gateway`) and OS background service controller |
| `memory/` | 4 | Auto-fact extractor/service and JSONL `LocalFactStore` with trust tiers |
| `sandbox/` | 4 | Docker container sandbox runner (`--network none`) and `WasmRunner` |
| `scheduler/` | 4 | SQLite-backed cron/interval task scheduler (`SchedulerStore`, `TaskScheduler`, agent scheduler tools) |
| `traces/` | 4 | Execution `Trace`, `TraceCollector`, `TraceAnalyzer`, FTS5 `TraceStore` (`traces.db`) |
| Root `src/openjarvis/` | 3 | Package version (`__init__.py`), Rust PyO3 loader (`_rust_bridge.py`), high-level `Jarvis` SDK (`sdk.py`) |
| `prompt/` | 3 | Cache-stable `SystemPromptBuilder` (frozen prefix vs dynamic suffix) and timezone context |
| `sessions/` | 3 | Cross-channel `SessionStore` and history consolidation/decay |
| `intelligence/` | 2 | `model_catalog.py` (known model specs/VRAM/context metadata) + package init |

---

## 4. Important File Explanations

| File Path | Role & Key Details |
|---|---|
| `pyproject.toml` | Defines `requires-python = ">=3.11,<3.14"`, Hatchling build + `hatch-vcs` versioning, core deps (`click`, `rich`, `httpx`), 35+ optional dependency extras (e.g., `server`, `evals`, `desktop`, `afm`, `energy-nvidia`, `energy-apple`, `inference-*`, `memory-*`, `learning`, `security-signing`, `whatsapp`, `claude-code`, `mining`), `jarvis` & `openjarvis-eval` CLI scripts, and `[dependency-groups] desktop-native` pointing at editable `openjarvis-rust`. |
| `src/openjarvis/core/config.py` | 2,586-line configuration engine: resolves OS hardware (NVIDIA via `nvidia-smi`, AMD via `rocm-smi`, Apple Silicon via `system_profiler`, Windows RAM via `GlobalMemoryStatusEx`), recommends engine/model tiers (`qwen3.5` sizes, etc.), defines 30+ config dataclasses (`IntelligenceConfig`, `EngineConfig`, `AgentConfig`, `ToolsConfig`, `SecurityConfig`, `TelemetryConfig`, `LearningConfig`, `MemoryFilesConfig`, `SystemPromptConfig`, `ServerConfig`, `DeepResearchConfig`, `AnalyticsConfig`, `A2AConfig`, etc.), security profiles (`personal`, `shared`, `server`), `@lru_cache` `load_config()`, and TOML generators/migrations. |
| `src/openjarvis/core/registry.py` | Defines 16 typed plugin registries (`ModelRegistry`, `EngineRegistry`, `MemoryRegistry`, `FactStoreRegistry`, `AgentRegistry`, `ToolRegistry`, `RouterPolicyRegistry`, `BenchmarkRegistry`, `ChannelRegistry`, `LearningRegistry`, `SkillRegistry`, `SpeechRegistry`, `CompressionRegistry`, `TTSRegistry`, `ConnectorRegistry`, `MinerRegistry`). |
| `src/openjarvis/core/paths.py` | Resolves runtime data root (`$OPENJARVIS_HOME` > `$XDG_DATA_HOME/openjarvis` > `~/.openjarvis`) and throws `ConfigurationError` if it resolves inside the repository source tree. |
| `src/openjarvis/sdk.py` | Exposes high-level `Jarvis` Python SDK (`ask`, `ask_full`, `ask_stream`, `ask_full_stream`, `MemoryHandle`), lazy-initializing `InferenceEngine`, `GuardrailsEngine`, `InstrumentedEngine`, `TraceCollector`, `RouterPolicy`, and executing agents or direct engine calls. |
| `src/openjarvis/system/builder.py` | Implements fluent `SystemBuilder` wiring security, telemetry, memory, channels, internal MCP tools + external `MCPClient`, `SkillManager`, Docker sandbox, `TaskScheduler`, `WorkflowEngine`, `SessionStore`, `TraceStore`, `LearningOrchestrator`, `AgentManager`/`AgentExecutor`/`AgentScheduler`, and speech. *Important*: used by programmatic SDK/workflows, whereas `jarvis serve` wires FastAPI routes more directly (`cli/serve.py`, `server/app.py`). |
| `src/openjarvis/server/app.py` | FastAPI application factory (`create_app`), configures `SecurityHeadersMiddleware`, `TimezoneMiddleware`, `AuthMiddleware`, strict `CORSMiddleware` (allowing localhost, `tauri://localhost`, `http(s)://tauri.localhost`, `OPENJARVIS_CORS_ORIGINS`; stripping `*`), restores persistent Sendblue channel bindings, enforces bounded runtime cleanup on shutdown, mounts all API/webhook/dashboard routers, and serves the Vite SPA from `src/openjarvis/server/static/`. |
| `src/openjarvis/server/routes.py` | Core OpenAI-compatible `POST /v1/chat/completions` (supporting direct, agentic, agent-streaming, tool-streaming, direct `stream_cloud`/`stream_local` paths), `/v1/models`, `/v1/models/pull`, `/v1/savings`, `/v1/info`, `/health`, `/v1/channels/*`, and `/v1/security/scan`. |
| `src/openjarvis/server/agent_manager_routes.py` | 101 KB router powering the desktop & web Agents UI (`/v1/managed-agents/*` lifecycle, tasks, channel bindings, messages with SSE streaming, state, learning logs, traces, templates, global agent health/errors, tool credential vault status, and Sendblue webhook setup). |
| `src/openjarvis/agents/manager.py` & `executor.py` | SQLite-backed persistent managed-agent registry and autonomous tick loop (`AgentExecutor` defaults `_AGENT_TICK_DEFAULT_MODEL = "gemma4:31b"`), checkpointing conversation state and queuing inbound/outbound messages. |
| `src/openjarvis/connectors/store.py`, `pipeline.py`, `sync_engine.py`, `hybrid_search.py` | Personal knowledge corpus stack: `KnowledgeStore` (`knowledge.db` FTS5 + `embedding` float32 BLOB), `IngestionPipeline` (dedup via SHA-256 content hashes + PDF/text attachment extraction + `OllamaEmbedder`), `SyncEngine` (checkpointed batch sync with cursor/watermark safety), and `HybridSearch` (BM25 + brute-force cosine similarity fused with RRF + thread context expansion + chronological calendar timeline handling). |
| `src/openjarvis/agents/research_loop.py` | Planner-executor Deep Research agent loop exposing `search` (`HybridSearch`) and `clarify` tools over `OllamaEngine`, enforcing "search before clarify", trimming hits, synthesizing inline `[1]`, `[2]` citations. |
| `src/openjarvis/security/data_boundary_audit.py` | 72 KB static config/env/filesystem privacy auditor invoked by `jarvis scan --data-boundaries`; evaluates local vs cloud inference targets, channel secrets, tool credentials, permission modes, and non-loopback bindings without reading user content. |
| `rust/crates/openjarvis-python/src/lib.rs` | PyO3 `cdylib` (`openjarvis_rust`) exporting ~50 Rust classes and helper functions across all core primitives into Python using a shared `tokio::runtime::Runtime`. |
| `frontend/src-tauri/src/lib.rs` | 167 KB Tauri 2 Rust host exposing 30 `#[tauri::command]` endpoints: manages bundled/system Ollama and Python `jarvis serve` subprocesses, checks RAM for model recommendations, stores cloud API keys in OS `keyring`, controls spotlight overlay window/shortcuts, and bootstraps Python environment via `uv sync`. |
| `frontend/src/lib/store.ts` & `api.ts` | Central Zustand store (conversations, streaming ownership, tool-call repair, telemetry footer state) and typed HTTP/SSE/Tauri client wrapper (`authHeaders`, `X-OpenJarvis-Timezone`, dynamic base URL resolution). |

---

## 5. Dependencies

### Python (`pyproject.toml` & `uv.lock`)
- **Mandatory Core**: `click>=8.1`, `rich>=13.7`, `httpx>=0.27` (`tomli` on `<3.11`, though `requires-python` is `>=3.11`).
- **Mandatory Native Extension in Practice**: `openjarvis_rust` (`rust/crates/openjarvis-python`, via `uv` `[dependency-groups] desktop-native` or `maturin` wheel in Docker/Windows installers). Specifically, `src/openjarvis/tools/storage/sqlite.py` raises `MemoryBackendUnavailable` if `openjarvis_rust` is not installed (no Python fallback for `memory.db`), while SSRF/other helpers do have Python fallbacks.
- **Key Extras**:
  - `server`: `fastapi`, `uvicorn[standard]`, `websockets`, `python-multipart`
  - `desktop`: `server` + `speech-whisper` + `cartesia` + `elevenlabs` + cloud SDK extras + Windows/macOS helpers
  - `inference-cloud` / `inference-openai` / `inference-anthropic` / `inference-google`: `openai`, `anthropic`, `google-genai`, `litellm`
  - `afm`: `apple-fm-sdk>=0.2.1` (macOS 26+ Apple Silicon, requires Xcode Swift build)
  - `energy-nvidia` (`nvidia-ml-py`, replacing deprecated `pynvml` #389) & `energy-apple` (`zeus-apple-silicon`, #557/#changelog)
  - `memory-dense` / `memory-faiss` / `memory-colbert`: `numpy`, `sentence-transformers`, `faiss-cpu`, `ragatouille`
  - `evals` / `learning`: `datasets`, `dspy`, `peft`, `transformers`, `torch`, `wandb`, `gspread`
  - `security-signing`: `cryptography` (Ed25519 signing/verification)
  - *Suspended Extra*: `openhands` integration noted in `docs/architecture/agents.md` as suspended due to an upstream `orjson` vulnerability advisory.

### Rust (`rust/Cargo.toml` & `frontend/src-tauri/Cargo.toml`)
- **Backend Workspace (17 crates, Rust >= 1.89)**: `pyo3 0.29`, `tokio 1`, `rusqlite 0.43` (bundled SQLite), `reqwest 0.12` (`rustls-tls`), `serde` / `serde_json`, `toml 1.1`, `sha2 0.11`, `ed25519-dalek 3`, `meval 0.2`, `rig-core 0.31`, `schemars 1`, `fnmatch-regex 0.2`, `url 2.5.9`, `parking_lot 0.12`, `thiserror 2`, `tracing 0.1`.
- **Cargo Deny Policy Exceptions (`.github/security/advisory-exceptions.json`)**: Explicitly tracked, time-limited (`expires: 2026-12-16`) exceptions exist for `glib 0.18.5` (Linux GTK3 Tauri), `proc-macro-error 1.0.4`, `zbus`/`zvariant 5.12.0`/`zbus_names 4.3.2` (Linux OS credential store via `keyring`), `pin-utils 0.1.0`, and PyPI `setuptools 80.10.2` (pinned by `vllm 0.32.0`).

### Frontend & Node.js (`frontend/package.json` & Bridges)
- **Web / Tauri UI**: React 19.3.1, React Router 8.5.2, Vite 8.3.8, TypeScript ~7.0.2, Tailwind CSS v4.3.3, Zustand 5.1.0, Recharts 3.11.0, `posthog-js ^1.453.2`, `katex`, `@tauri-apps/* ^2`, `vitest ^5.1.1`.
- **Subprocess Bridges**: `src/openjarvis/agents/claude_code_runner/package.json` (`@anthropic-ai/claude-agent-sdk`) and `src/openjarvis/channels/whatsapp_baileys_bridge/package.json` (`@whiskeysockets/baileys` verified in `bridge.ts`).

---

## 6. Main Modules

1. **Core & Configuration (`src/openjarvis/core/`)**: 16 global typed `Registry` singletons (`core/registry.py`), pub/sub synchronous `EventBus` (`core/events.py`), `OpenJarvis` home isolation (`core/paths.py`), hardware profiler & TOML config manager (`core/config.py`), `0o600` credential storage (`core/credentials.py`).
2. **Engines (`src/openjarvis/engine/`)**: Abstracts inference behind `InferenceEngine` (`generate`, `stream`, `stream_full`, `list_models`, `health`). Built-in registrations cover `ollama`, 10 OpenAI-compatible HTTP shims (`vllm`, `sglang`, `llamacpp`, `mlx`, `lmstudio`, `exo`, `nexa`, `uzu`, `apple_fm`, `lemonade`), `nim`, `cloud` (`CloudEngine`: OpenAI, Anthropic, Google, OpenRouter, Atlas Cloud, MiniMax, DeepSeek, Codex), `litellm`, `gemma_cpp`, in-process Apple Intelligence `afm`, routing `MultiEngine`, and dynamic `vllm-pearl-mining` sidecar discovery.
3. **Agents & Hybrid Paradigms (`src/openjarvis/agents/`)**:
   - Interactive/Built-in: `simple`, `orchestrator`, `native_react` (alias `react`), `native_openhands`, `openhands`, `rlm` (Recursive Language Model with REPL `rlm_repl.py`), `claude_code` (Node.js subprocess), `opencode` (spawns `opencode serve` HTTP V1/V2 server), `operative`, `monitor`, `monitor_operative`, `deep_research`, `research_loop`, `morning_digest`, `proactive`.
   - Hybrid Local+Cloud Research Ports (`agents/hybrid/`): `minions`, `conductor`, `archon`, `advisors`, `skillorchestra`, `toolorchestra` (plus baseline runners & `mini_swe_agent`).
   - Persistent Agent Orchestration: `AgentManager`, `AgentExecutor`, `AgentScheduler`, `ChannelAgent`, `LoopGuard`.
4. **Tools & Sandboxing (`src/openjarvis/tools/`, `src/openjarvis/sandbox/`)**: 37 built-in tool modules (`shell_exec`, `docker_shell_exec`, `file_read`, `file_write`, `apply_patch`, `git_tool`, `browser`, `browser_axtree`, `code_interpreter`, `code_interpreter_docker`, `repl`, `knowledge_search`, `knowledge_sql`, `scan_chunks`, `digest_collect`, `memory_manage`, `user_profile_manage`, `skill_manage`, `web_search`, `weather`, `fx_macro`, `pdf_tool`, `image_tool`, `audio_tool`, `text_to_speech`, `mcp_adapter`, `proactive_tools`, etc.), 10 zero-code TOML template tools (`tools/templates/builtin/*.toml`), Docker `--network none` container sandbox (`sandbox/runner.py`), and `WasmRunner` (`sandbox/wasm_runner.py`).
5. **Memory, Knowledge & Connectors (`src/openjarvis/tools/storage/`, `memory/`, `connectors/`)**:
   - Vector/FTS memory backends: `sqlite` (Rust FTS5 `memory.db`), `bm25`, `dense`, `faiss`, `colbert`, `hybrid` (RRF fusion), `knowledge_graph`.
   - Personal fact extraction: `MemoryService` -> `LocalFactStore` (`memory_facts.jsonl`) with `auto`/`trusted`/`untrusted` provenance tiers.
   - Deep Research / Personal Data Corpus: `KnowledgeStore` (`knowledge.db`), 27 connector modules (Gmail API, Gmail IMAP, IMAP, Outlook, Google Drive/Calendar/Contacts/Tasks, Dropbox, Notion, Obsidian, Granola, Slack, iMessage, WhatsApp, Apple Notes/Contacts/Calendar/Music/Health, Oura, Strava, Spotify, GitHub Notifications, Hacker News, Weather, News RSS), OAuth manager, `SyncEngine`, `IngestionPipeline`, `HybridSearch`, `AttachmentStore`.
6. **Skills, Recipes, Templates & Operators (`skills/`, `recipes/`, `templates/`, `operators/`, `prompt/`)**:
   - 20 built-in TOML skills + `SKILL.md` / TOML discovery, cycle pruning (`SkillManager`), GitHub/OpenClaw/Hermes importers, overlay optimization.
   - 16 discrete & operator recipes composing the 5 primitives, 16+4 agent TOML templates, 4 scheduled operators (`OperatorsConfig` / `OperatorManager`), cache-stable `SystemPromptBuilder` separating frozen prefix (`SOUL.md`/`MEMORY.md`/`USER.md`/template/skills) from dynamic suffix (time/session/state).
7. **Channels & Daemon Gateway (`channels/`, `daemon/`, `sessions/`)**: 30 messaging channel adapters (Telegram, Discord, Slack HTTP + SocketMode daemon, WhatsApp Cloud API + Baileys Node bridge, Twilio SMS, Sendblue iMessage/SMS, BlueBubbles, iMessage daemon, Signal, Matrix, Mattermost, Teams, Google Chat, Feishu, IRC, XMPP, Zulip, RocketChat, LINE, Viber, Messenger, Reddit, Mastodon, Twitter/X, Twitch, Nostr, Gmail, Email IMAP/SMTP, Webhook, WebChat), `Gateway` orchestrator, and two session managers (`server/session_store.py` and `sessions/session.py`).
8. **Security (`security/`, `tools/approval_store.py`)**: `SecretScanner`, `PIIScanner`, `InjectionScanner`, `GuardrailsEngine` (`WARN`/`REDACT`/`BLOCK`), `CapabilityPolicy` (10 granular capabilities + canonical floor + `_default` wildcard), `AuditLogger` (SHA-256 Merkle hash chain), `RateLimiter`, SSRF checker (Rust + Python fallback, fail-closed DNS), taint propagation (`SINK_POLICY`), Ed25519 manifest signing (`signing.py`), human-in-the-loop `ApprovalStore`, `data_boundary_audit.py`.
9. **Telemetry, Traces, Learning & Evals (`telemetry/`, `traces/`, `learning/`, `evals/`)**:
   - Energy/token/latency instrumentation (`InstrumentedEngine`, NVML/Zeus/Apple IOReport/RAPL monitors, ANE & SoC rails, FLOPs estimator, ITL distributions, `TOKEN_COUNTING_VERSION=2` savings calculator).
   - Trace capture (`TraceCollector`, `TraceAnalyzer`, FTS5 `TraceStore`) feeding `LearningOrchestrator` (SFT/routing/agent pair mining, `AgentConfigEvolver`, optional `LoRATrainer`, `SkillOptimizer`, multi-objective LLM `OptimizationEngine` & Spec Search).
   - Comprehensive evaluation harness (`42` datasets, `39` scorers, `171` configs, multi-turn `TaskEnvironment`s, external agent runners for Hermes & OpenClaw & TerminalBench Harbor/Docker, `table_gen` framework comparison).
10. **Mining (`mining/`) & Speech (`speech/`)**: Pearl decentralized compute mining sidecar lifecycle + STT (`whisper`) / TTS (`cartesia`, `elevenlabs`, local) backends powering voice chat and `MorningDigestAgent`.

---

## 7. APIs and Integrations

### HTTP, SSE & WebSocket Server (`src/openjarvis/server/`)
All routes are served by FastAPI via `jarvis serve` (`app.py`):
- **Core & Chat (`routes.py`)**: `POST /v1/chat/completions` (OpenAI schema + agent/tool/model extensions + SSE), `GET /v1/models`, `POST /v1/models/pull`, `DELETE /v1/models/{model_name:path}`, `POST /v1/cloud/reload`, `GET /v1/savings`, `POST /v1/telemetry/reset`, `GET /v1/info`, `GET /health`, `GET /v1/channels`, `POST /v1/channels/send`, `GET /v1/channels/status`, `GET /v1/security/scan`.
- **Agents, Memory, Telemetry, Learning, Speech, Optimize (`api_routes.py`)**:
  - Legacy agent admin: `/v1/agents` (`GET`, `POST`, `DELETE /{id}`, `POST /{id}/message`), plus `WS /v1/agents/events` (`ws_bridge.py`).
  - Memory: `/v1/memory` (`POST /store`, `POST /search`, `GET /stats`, `GET /config`, `POST /index`).
  - Traces & Telemetry: `/v1/traces` (`GET`, `GET /{trace_id}`), `/v1/telemetry` (`GET /stats`, `GET /energy`), `/v1/budget` (`GET`, `PUT /limits`), `GET /metrics` (Prometheus text).
  - Skills & Sessions: `/v1/skills` (`GET`, `POST`, `DELETE /{skill_name}`), `/v1/sessions` (`GET`, `GET /{session_id}`).
  - Learning & Optimize & Feedback: `/v1/learning` (`GET /stats`, `GET /policy`), `/v1/feedback` (`POST`, `GET /stats`), `/v1/optimize` (`GET /runs`, `GET /runs/{run_id}`, `POST /runs`).
  - Speech: `/v1/speech` (`POST /transcribe`, `GET /health`, `POST /synthesize`, `GET /tts/health`).
  - Chat WebSocket: `WS /v1/chat/stream`.
- **Managed Agents & Tools (`agent_manager_routes.py`)**:
  - `/v1/managed-agents` (`GET`, `POST`, `GET/PATCH/DELETE /{agent_id}`, `POST /{agent_id}/pause|resume|run|recover`, `/{agent_id}/tasks` CRUD, `/{agent_id}/channels` `GET|POST|DELETE`, `/{agent_id}/messages` `GET|POST` with SSE stream, `GET /{agent_id}/state`, `/{agent_id}/learning` `GET` & `POST /run`, `/{agent_id}/traces` `GET` & `GET /{trace_id}`).
  - `/v1/templates` (`GET`, `POST /{template_id}/instantiate`), `/v1/agents/errors`, `/v1/agents/health`, `/v1/recommended-model`.
  - `/v1/tools` (`GET`, `/{tool_name}/credentials` `POST|DELETE|GET status`), `/v1/channels/sendblue` (`POST /verify|register-webhook|test`, `GET /health`).
- **Connectors, Upload, Research, Digest, Approvals, Analytics, Comparison**:
  - `/v1/connectors` (`GET`, `GET /{id}`, `POST /{id}/connect|disconnect`, `GET /{id}/oauth/start|callback`, `POST|GET /{id}/sync`) (`connectors_router.py`), plus `POST /v1/connectors/upload/ingest|ingest/files` (`upload_router.py`).
  - `POST /api/research` SSE (`research_router.py`), `/api/digest/*` (`digest_routes.py`), `/v1/approvals/pending` & `/{action_id}/approve|deny` (`approval_routes.py`), `/v1/analytics/identity|preference` (`analytics_routes.py`), `/dashboard` (`dashboard.py`), `/comparison` (`comparison.py`).
- **Webhooks (`webhook_routes.py`)**: `/webhooks/twilio`, `/webhooks/bluebubbles`, `GET|POST /webhooks/whatsapp`, `/webhooks/sendblue` (verified via inspected decorator extraction; channel gateway handles additional webhook paths internally).
- **Standalone A2A Server (`a2a/server.py`)**: Exposes `GET /.well-known/agent.json` and JSON-RPC 2.0 `POST /a2a/tasks` (`tasks/send`, `tasks/get`, `tasks/cancel`). Explicitly **not** mounted inside `jarvis serve` (verified in `core/config.py` `A2AConfig`).
- **MCP (`mcp/`)**: Bidirectional — `MCPServer` exposes local tools over JSON-RPC; `MCPClient` connects to external stdio/SSE/HTTP MCP servers.
- **Tauri Desktop IPC (`frontend/src-tauri/src/lib.rs`)**: 30 `#[tauri::command]` Rust commands bridging React UI to local keychain, Ollama process control, Python sidecar lifecycle, overlay toggling, speech, and backend API proxies.

### External Services
- **Inference & Models**: Ollama local daemon, OpenAI, Anthropic, Google Gemini, OpenRouter, Atlas Cloud, MiniMax, DeepSeek, Codex, NVIDIA NIM, Hugging Face Hub (`hf_download`, Pearl model inspection).
- **Personal Connectors**: Google Workspace (Gmail/Drive/Calendar/Contacts/Tasks via OAuth2), Microsoft Outlook, Dropbox, Slack, Notion, Granola, Oura, Strava, Spotify, GitHub, OpenWeatherMap / Weather APIs, Hacker News, RSS feeds, local macOS Apple DBs.
- **Speech & Messaging**: Cartesia TTS, ElevenLabs TTS, Twilio, Sendblue, Meta WhatsApp Cloud API, Telegram, Discord, Slack SocketMode, Matrix, IRC, etc.
- **Telemetry / Leaderboard / Updates**: Opt-in self-hosted PostHog (`https://34.231.106.201.sslip.io` default in `AnalyticsConfig`), optional Supabase public leaderboard (`https://mtbtgpwzrbostweaanpr.supabase.co` gated by build-time `VITE_SUPABASE_ANON_KEY`), PyPI update checks, GitHub Releases desktop auto-updater (`desktop-latest/latest.json`).

---

## 8. Authentication

1. **HTTP API Auth (`server/auth_middleware.py`)**:
   - Checks `OPENJARVIS_API_KEY` or `[server.auth].api_key` (`oj_sk_...` prefix generated via `jarvis auth generate-key`).
   - Enforces `Authorization: Bearer <key>` on `/v1/*`, `/api/*`, `/metrics*`, `/openapi.json`, `/docs*`, `/redoc*`.
   - **Loopback Keyless Exception**: Binding `127.0.0.1` / `localhost` without an API key permits unauthenticated local requests; `check_bind_safety()` aborts server startup if configured for non-loopback (`0.0.0.0`, etc.) without an API key (enforced in CLI, systemd `EnvironmentFile`, Compose, and Windows `jarvis-service.ps1`).
2. **WebSocket Subprotocol Auth (`server/auth_middleware.py`, `frontend/src/lib/useAgentEvents.ts`)**:
   - Rejects legacy `?token=<key>` query parameters to prevent credential leakage in access logs/URLs (verified in `CHANGELOG.md`).
   - Browser clients authenticate via `Sec-WebSocket-Protocol` sending `openjarvis.auth.v1` + `openjarvis.key.b64url.<base64url(key)>`; non-browser clients may still send `Authorization: Bearer <key>` in upgrade headers.
3. **Webhook & Channel Auth (`server/webhook_routes.py`)**: Exempt from global API bearer auth so third-party callbacks reach `/webhooks/*`; handlers perform provider signature/HMAC/verify-token verification and fail closed when secrets are unconfigured.
4. **Connector & Tool Credentials (`connectors/oauth.py`, `core/credentials.py`, `frontend/src-tauri/src/lib.rs`)**:
   - Web/CLI connector OAuth flows run via `/v1/connectors/{id}/oauth/start` and `/oauth/callback`, storing tokens locally in `$OPENJARVIS_HOME/credentials.toml` created with POSIX `0o600` permissions (`secure_create`).
   - Desktop app stores cloud LLM API keys inside OS native keychain via Rust `keyring` and passes them when spawning `jarvis serve`.

---

## 9. Database & Persistence Inventory

OpenJarvis uses multiple single-purpose SQLite databases and structured files under `$OPENJARVIS_HOME` (`~/.openjarvis/` by default):

| Database / Store | Defining Module(s) | Tables / Format | Notes & Ownership |
|---|---|---|---|
| `memory.db` | `rust/crates/openjarvis-tools/src/storage/sqlite.rs` wrapped by `tools/storage/sqlite.py` | `documents`, `documents_fts` (FTS5 `porter unicode61`) | WAL mode + 10s `busy_timeout`. Rust extension mandatory; Python `_create_tables` is legacy unused code. |
| `knowledge.db` | `src/openjarvis/connectors/store.py` (`KnowledgeStore`) | `knowledge_chunks`, `knowledge_fts` (FTS5 `porter unicode61` + AI/AD/AU sync triggers), 9 indexes (`idx_kc_natural_key` unique partial index) | Pure Python `sqlite3`. Stores connector documents, attachment chunks, and float32 `embedding` BLOBs + `embedding_model_version`. |
| `sync_state.db` | `src/openjarvis/connectors/sync_engine.py` (`SyncEngine`) | `sync_state` (`connector_id`, `items_synced`, `cursor`, `last_sync`, `error`) | WAL mode; `last_sync` only advances upon completed sync (`COALESCE` preserves watermark across errors/cancellations). |
| `memory_facts.jsonl` | `src/openjarvis/memory/store.py` (`LocalFactStore`) | Append/atomic-rewrite JSONL lines | Stores auto-extracted user/conversation facts with `trust` tier (`auto`/`trusted`/`untrusted`) and `fcntl.flock` / `msvcrt` lock. |
| `telemetry.db` | `src/openjarvis/telemetry/store.py` (`TelemetryStore`) | `telemetry` (44 metrics columns incl. `cpu/gpu/dram/ane/soc_energy_joules`, `energy_basis`, ITL percentiles, `token_counting_version`, `mining_session_id`), `mining_stats` | Schema migrations via `ALTER TABLE`; `NULL` `token_counting_version` excluded from leaderboard efficiency ratios. |
| `traces.db` | `src/openjarvis/traces/store.py` (`TraceStore`) | `traces`, `trace_steps`, `traces_fts` (FTS5 external-content + AI/AD/AU triggers) | Thread-locked SQLite store recording agent turns, messages (`base64` byte support), outcomes, and user feedback scores. |
| `audit.db` | `src/openjarvis/security/audit.py` (`AuditLogger`) | `security_events` (`id`, `timestamp`, `event_type`, `findings_json`, `content_preview`, `action_taken`, `row_hash`, `prev_hash`) | Append-only tamper-evident SHA-256 Merkle chain (`0o600` file, 30s `busy_timeout`); subscribes to security/tool `EventBus` events. |
| `agents.db` | `src/openjarvis/agents/manager.py` (`AgentManager`) | `managed_agents`, `agent_tasks`, `channel_bindings`, `agent_checkpoints`, `agent_messages`, `agent_learning_log` | Powers persistent autonomous agents (`AgentExecutor`), task tracking, channel routing bindings, and tick checkpoints. |
| `sessions.db` *(shared path, 3 schemas!)* | `server/session_store.py`; `sessions/session.py`; `rust/crates/openjarvis-sessions/src/lib.rs` | 1) `channel_sessions`; 2) Python `sessions`, `session_messages`; 3) Rust `sessions`, `session_messages`, `channel_links`, `session_checkpoints` | **Notable divergence**: gateway channel bridge writes `channel_sessions`, standalone `SessionStore` writes `sessions`/`session_messages`, and Rust crate adds `channel_links` + checkpoint `rewind`. |
| `approvals.db` | `src/openjarvis/tools/approval_store.py` | `pending_actions`, `permission_memory` | Stores human-in-the-loop approval prompts, expiry timestamps, and remembered allow/deny policies. |
| `optimize.db` | `src/openjarvis/learning/optimize/store.py` | `optimization_runs`, `trial_results` | WAL mode; tracks search space, trial configs, per-sample scores, Pareto frontier IDs, multi-benchmark breakdowns. |
| `scheduler.db` | `src/openjarvis/scheduler/store.py` | `scheduled_tasks`, `task_run_logs` | Stores cron/interval tasks and execution logs. |
| `digest.db` | `src/openjarvis/agents/digest_store.py` | `digests` (`text`, `audio_path`, `sections`, `sources_used`, `generated_at`, `model_used`, `voice_used`, `quality_score`, `evaluator_feedback`) | WAL mode; stores generated briefings and referenced TTS audio files. |
| `knowledge_graph.db` | `src/openjarvis/tools/storage/knowledge_graph.py` | `entities`, `relations` | SQLite entity-relation graph store for `MemoryRegistry` (`"knowledge_graph"`). |

---

## 10. Configuration

- **Home Directory (`core/paths.py`)**: `$OPENJARVIS_HOME` > `$XDG_DATA_HOME/openjarvis` > `~/.openjarvis`. Source-tree paths are rejected.
- **Primary File (`config.py`)**: `config.toml` (overridable via `OPENJARVIS_CONFIG`), cached with `@lru_cache(maxsize=1)`. Includes automated schema migration helpers and hardware-aware generators (`generate_minimal_toml`, `generate_default_toml`).
- **Config Sections**: `[intelligence]`, `[engine]`, `[agent]`, `[tools]`, `[security]` (with `personal`, `shared`, `server` profiles), `[telemetry]`, `[traces]`, `[learning]` / `[learning.skills]`, `[memory]`, `[memory_files]`, `[system_prompt]`, `[server]` / `[server.auth]`, `[mcp]`, `[deep_research]`, `[digest]` (including per-section `[digest.<name>]`), `[channels.*]`, `[a2a]`, `[analytics]`.
- **Starter Presets (`configs/openjarvis/examples/*.toml`)**: 9 presets (`chat-simple`, `code-assistant`, `deep-research`, `full-system-access`, `morning-digest-linux`, `morning-digest-mac`, `morning-digest-minimal`, `scheduled-monitor`, `spec-search-quickstart`).
- **Persona Markdown Files (`prompt/builder.py`)**: `SOUL.md`, `MEMORY.md`, `USER.md` globally or scoped per-persona under `~/.openjarvis/personas/<name>/`, plus `persona_name = "none"` opt-out and truncation strategies (`head_tail`, etc.).
- **Key Environment Variables**: `OPENJARVIS_HOME`, `OPENJARVIS_CONFIG`, `OPENJARVIS_API_KEY`, `OPENJARVIS_CORS_ORIGINS`, `OPENJARVIS_SSRF_FAIL_OPEN`, `OPENJARVIS_SKIP_SERVICE`, `OPENJARVIS_SERVICE`, `OPENJARVIS_FORCE`, `OPENJARVIS_NO_UPDATE_CHECK`, `OLLAMA_HOST`, `JARVIS_NUM_CTX`, `NIM_HOST`, `NIM_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `VITE_SUPABASE_ANON_KEY`.

---

## 11. Build and Deployment

| Target | Mechanism & Key Files | Verified Details |
|---|---|---|
| **Python Package / PyPI** | `pyproject.toml`, `.github/workflows/pypi-publish.yml` | Builds frontend SPA via Vite directly into `src/openjarvis/server/static/`, builds wheel + sdist via `uv build` (`hatchling` + `hatch-vcs`), enforces `< 20 MiB` upload size budget & `twine check --strict`, publishes `.dev` tags to TestPyPI and `vX.Y.Z` tags to PyPI via OIDC trusted publishing. |
| **Native Rust Extension** | `rust/Cargo.toml`, `rust/crates/openjarvis-python/Cargo.toml`, `maturin` | Compiled as `openjarvis_rust` cdylib via `maturin develop` / `maturin build --release` (Rust 1.89+, pinned `pyo3 0.29`). |
| **Docker (API Server & GPU)** | `deploy/docker/Dockerfile`, `Dockerfile.gpu` (CUDA 12.4), `Dockerfile.gpu.rocm`, `docker-compose*.yml` | Digest-pinned 3-stage builds (Node 22.23 SPA -> Python 3.12.16 + Rust 1.89 Maturin wheel from frozen `uv.lock` -> unprivileged UID/GID `10001` `openjarvis` user). Compose pairs `jarvis` (`0.0.0.0:8000`) with digest-pinned `ollama/ollama:0.30.10` and fails fast if `OPENJARVIS_API_KEY` is unset. Validation CI tests `--network none` startup & unprivileged UID. |
| **Container Sandbox** | `deploy/docker/Dockerfile.sandbox`, `src/openjarvis/sandbox/runner.py` | Digest-pinned Python 3.12.16 + Node.js 22.23 runtime with `openjarvis.sandbox=true` label; executed by `SandboxedAgent` with `--network none`. |
| **OS Services** | `deploy/systemd/openjarvis.service`, `deploy/launchd/com.openjarvis.plist`, `deploy/windows/jarvis-service.ps1` | **Linux (`systemd`)**: hardened unit (`ProtectSystem=strict`, `NoNewPrivileges=true`, `ProtectHome=true`, mandatory `EnvironmentFile=/etc/openjarvis/env`), binds `0.0.0.0:8000`. **macOS (`launchd`)** & **Windows (Scheduled Task)**: loopback `127.0.0.1:8000` defaults, refuse non-loopback binds without `OPENJARVIS_API_KEY`. |
| **One-Line Installers** | `scripts/install/install.sh` (Linux/macOS/WSL2), `deploy/windows/install.ps1` (native Windows >= 10 1809) | Both install `uv`, clone repo to `~/.openjarvis` or `%LOCALAPPDATA%\OpenJarvis`, sync dependencies + Rust extension, optionally install Ollama/pull `qwen3.5:2b`, install CLI wrappers, and optionally prompt for opt-in analytics / scheduled task. `install.sh` refuses Git Bash/MSYS2/Cygwin and root. |
| **Desktop App Releases** | `.github/workflows/desktop.yml`, `frontend/src-tauri/tauri.conf.json` | Builds signed macOS universal `.dmg`, Windows x64 + ARM64 NSIS `.exe` (with ARM64 Ollama PE checks), and Linux `.deb`/`.rpm`/`.AppImage`. Drafts release, validates minisign `.sig` against `latest.json`, publishes `desktop-v*` stable release, and copies manifest to `desktop-latest/latest.json` so auto-updaters never receive `desktop-edge` dev builds. |
| **Self-Hosted Analytics** | `deploy/posthog/posthog-hetzner-prep.sh` | Ubuntu 22.04+ provisioning script installing UFW (`22/80/443`), 4 GB swap, Docker, and PostHog Hobby stack with Let's Encrypt Caddy. |
| **PaaS** | `render.yaml` | Render web service blueprint (inspected in earlier session). |

---

## 12. Testing Infrastructure

- **Python Test Suite (`tests/` — 758 files across 40+ domain subdirectories + `src/openjarvis/evals/tests/` — 13 files)**:
  - Strongest test concentrations (`tests/`): `learning` (71), `cli` (70), `evals` (62), `agents` (57), `tools` (51), `connectors` (47), `server` (41), `install` (34), `channels` (33), `engine` (33), `security` (31).
  - `tests/conftest.py` isolates `OPENJARVIS_HOME` to a temporary directory before importing `core.config` (preventing import-time bindings from touching `~/.openjarvis`), disables update-check network threads (`OPENJARVIS_NO_UPDATE_CHECK=1`), clears all 15+ typed registries and `EventBus` between tests (`autouse`), and supplies mock engines, hardware profiles, and mining sidecar fixtures.
  - Pytest markers isolate unit/mocked CI tests (`-m "not live and not cloud and not hub"`) with `pytest-xdist` (`-n auto`) and enforces `--cov-fail-under=60` on Python 3.11 & 3.12 (`.github/workflows/ci.yml`).
  - Dedicated `test-windows` CI job (Python 3.12 & 3.13) verifies `GlobalMemoryStatusEx` RAM detection, UTF-8 console wrapping, Windows PyO3 `openjarvis_rust` compilation/import, GUI process ownership, shell/file policies, and digest playback.
- **Rust Tests**: `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test --workspace`, plus standalone checks for `examples/cross_device_travel`.
- **Frontend Tests**: Vitest (`npm test` -> `vitest run`, covering Zustand store streaming/tool repair, auth headers, connectors API, audio playback, timezone, markdown math, opt-in modal, agent event WS hook), `npx tsc --noEmit`, `npm run build`, and `node --test scripts/check-audit.node-test.mjs` (`frontend.yml`).
- **Installer & Container Integration**: `installer-integration.yml` runs `install.sh` + `jarvis doctor` + `jarvis-uninstall --yes` inside `ubuntu:22.04`, `ubuntu:24.04`, `fedora:40`, `macos-15-intel`, and `macos-15` using a stubbed `ollama-mock`. `docker-validation.yml` builds Dockerfiles from `git archive` and smoke-tests `--network none` containers.
- **Security & SAST Pipeline (`.github/workflows/security-sast.yml`)**: Blocks merges on Bandit (`-lll -iii`), OSV lockfile audit across all `uv.lock` extras (`scripts/security/audit_dependencies.py`), `cargo deny` advisories/sources on both `rust/Cargo.lock` and `frontend/src-tauri/Cargo.lock`, `npm audit` policy checks, and pinned-digest Semgrep rules (`p/python`, `p/security-audit`).

---

## 13. Technical Limitations, Divergences & Inaccessible Areas

### Verified Bugs, Divergences & Architectural Debt
1. **Direct Streaming Guardrail & Engine Bypass (`server/cloud_router.py` vs `sdk.py`/`routes.py`)**: `stream_cloud` and `stream_local` in `routes.py` issue raw `httpx` requests directly from `cloud_router.py`, bypassing `InferenceEngine`, `GuardrailsEngine` secret/PII scanning, and `InstrumentedEngine` wrappers.
2. **Duplicate Runtime Assembly (`system/builder.py` vs `cli/serve.py` & `app.py`)**: `SystemBuilder` and `jarvis serve` assemble subsystems through separate code paths, creating drift risk in tool/agent/security/memory wiring.
3. **Three-Way `sessions.db` Schema Fragmentation**: `server/session_store.py` (`channel_sessions`), `sessions/session.py` (`sessions`/`session_messages`), and Rust `openjarvis-sessions/src/lib.rs` (4 tables including `channel_links` and `session_checkpoints` + `rewind`) store mutually incompatible schemas/capabilities while Python and Rust both default to `sessions.db`.
4. **Legacy Unused Python DDL in `tools/storage/sqlite.py`**: `SQLiteMemory._create_tables()` remains dead code on the class even though `__init__` strictly requires `openjarvis_rust.SQLiteMemory` (`MemoryBackendUnavailable` without the Rust extension).
5. **Backend/Frontend Connector Catalog Mismatch**: `connectors/__init__.py` registers **27** data connectors, whereas `frontend/src/types/connectors.ts` `SOURCE_CATALOG` exposes only **16** onboarding cards (including `upload`), omitting connectors such as `gmail`, `apple_health`, `oura`, `apple_calendar`, `apple_music`, `strava`, `spotify`, `google_tasks`, `weather`, `github_notifications`, `hackernews`, and `news_rss` from the web/desktop onboarding wizard.
6. **Hardcoded `OllamaEngine()` & Default Model Assumptions in Research Mode**: Both `cli/ask.py` (`--research`) and `server/research_router.py` instantiate `OllamaEngine()` directly, locking Deep Research to Ollama's `/api/chat` tool-call semantics and defaulting planner models to `gemma4:31b` (also `_AGENT_TICK_DEFAULT_MODEL` in `agents/executor.py`).
7. **Incomplete / Stubbed Features in Active Surfaces**:
   - `jarvis optimize personal` (`cli/optimize_cmd.py`) explicitly prints `"is not yet fully implemented"`.
   - `MorningDigestAgent` (`agents/morning_digest.py`) tries to import `openjarvis.agents.digest_evaluator` (absent from `src/openjarvis/agents/`), silently swallowing `ImportError` inside `try/except Exception: pass` so quality self-evaluation never executes.
   - `GRPORouterPolicy` noted as a partial/stub implementation in `docs/architecture/learning.md`.
8. **Duplicate & Oversized Desktop Artifacts**: Both `desktop/src-tauri/` (containing a **77 MB checked-in binary** `ollama-aarch64-apple-darwin` + duplicate `overlay.html`) and `frontend/src-tauri/` exist in-repo, creating maintenance duplication and inflating git history (`desktop.yml` downloads Ollama binaries per-target instead).
9. **Monolithic Files**: High coupling inside `src/openjarvis/server/agent_manager_routes.py` (101 KB), `src/openjarvis/core/config.py` (2,586 lines), `src/openjarvis/evals/cli.py` (63 KB), `frontend/src/pages/AgentsPage.tsx` (165 KB), `frontend/src-tauri/src/lib.rs` (167 KB), and `src/openjarvis/agents/hybrid/toolorchestra.py` (81 KB).
10. **A2A Server Disconnected from Main Server**: `A2AServer` (`a2a/server.py`) is standalone and intentionally not mounted on `jarvis serve`.

### Gaps, Uninspected & Inaccessible Areas *(Updated Post-Second-Pass — See [SECOND_PASS_ANALYSIS.md](file:///D:/jarvis/analysis/SECOND_PASS_ANALYSIS.md) & [REMAINING_GAPS.md](file:///D:/jarvis/analysis/REMAINING_GAPS.md))*
- **Complete Source Text Inspection Achieved**: Following Second-Pass inspection, **all `2,210` source/config/doc/test files** and all **`7` generated lockfiles** (`408` Python packages in `uv.lock`, `329` crates in `rust/Cargo.lock`, `586` in `frontend/src-tauri/Cargo.lock`, `667` packages in `frontend/package-lock.json`) were inspected individually via `raw.githubusercontent.com`.
- **Newly Verified Findings Added in Second Pass**:
  - `connectors/gmail.py` (`417`), `dropbox.py` (`184`), and `slack_connector.py` (`328`) contain `client_id=""` placeholders, and `gmail.py`/`dropbox.py` `handle_callback` save raw auth `code` as `{"token": code}` instead of exchanging OAuth tokens (whereas `slack_connector.py` enforces `xoxp-` user tokens + live `auth.test`).
  - `docs/assets/showcase/*.png` (`5` PNGs) are identical `6,383`-byte placeholder stubs (SHA-256 `28a503e5cb589a69...`).
  - `learning/optimize/personal/` (`synthesizer.py`, `dataset.py`, `scorer.py`, `29` unit tests) IS implemented in library code even though `cli/optimize_cmd.py:419,428` still prints `"not yet fully implemented"`.
  - Rust workspace comprises `126` `.rs` files (`27,743` LOC, **`0` `unsafe` blocks**, `80` test modules); Rust `openjarvis-scheduler` cron parser only handles `*` and fixed integer fields; `openjarvis-learning/src/grpo.rs` and `learning/intelligence/grpo_trainer.py` implement functional GRPO updates despite older doc caveats.
- **Opaque Binary & Runtime Limits**: Only raw machine code inside the 77 MB Mach-O binary `desktop/src-tauri/binaries/ollama-aarch64-apple-darwin` (header `cafebabe` verified), unrendered raster pixel images across `22` media files, and live runtime execution (`Runtime verified: 0` due to Stage 1 non-execution rules) remain outside static text inspection.
