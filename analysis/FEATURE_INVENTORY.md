# OpenJarvis Feature Inventory

**Analyzed Repository**: `https://github.com/open-jarvis/OpenJarvis.git` (`main`)  
**Total Verified Feature Entries**: `54` (`F001`–`F054`)  
**Verification Basis**: Two-pass complete static code, configuration, lockfile, and asset-metadata inspection across all `2,240` blobs in `open-jarvis/OpenJarvis` (incl. `src/openjarvis/`, `rust/`, `frontend/`, `deploy/`, `scripts/`, `examples/`, `docs/user-guide/`, `tests/`, `tests/`'s `8,186` `test_*` functions, and `171` eval configs). Runtime execution of upstream code was **not** performed (Stage 1 non-execution rule); see [SECOND_PASS_ANALYSIS.md](file:///D:/jarvis/analysis/SECOND_PASS_ANALYSIS.md) and [REMAINING_GAPS.md](file:///D:/jarvis/analysis/REMAINING_GAPS.md). All `54` features (`F001`–`F054`) are now `Verified` in source code.

---

## Summary Index

| Domain | Feature IDs | Count |
|---|---|---:|
| Inference & Core AI Runtime | `F001`–`F007` | 7 |
| Web UI & Tauri Desktop Application | `F008`–`F016` | 9 |
| Agents, Persistent Operators & Hybrid Paradigms | `F017`–`F024` | 8 |
| Personal Knowledge, Memory & Connectors | `F025`–`F030` | 6 |
| Tools, Skills, Workflows, MCP & Sandboxing | `F031`–`F037` | 7 |
| Channels, Gateway & Speech | `F038`–`F040` | 3 |
| Security, Privacy & Auditing | `F041`–`F046` | 6 |
| Telemetry, Learning, Evals, Mining & Ops | `F047`–`F054` | 8 |
| **Total** | **`F001`–`F054`** | **54** |

---

## 1. Inference & Core AI Runtime

### `F001`: Hardware-Aware Initialization & Model Recommendation
- **Description**: Probes local CPU, RAM, and GPU hardware to generate tailored `config.toml` configurations and recommend appropriately sized local models.
- **User Workflows**: Run `jarvis init` or `jarvis quickstart` (or bare `jarvis` on first run -> `_first_run.py`); choose full/minimal config or preset (`configs/openjarvis/examples/*.toml`); confirm optional model download and privacy scan.
- **Inputs & Outputs**: Inputs: `--engine`, `--host`, `--preset`, `--config`, `--full-config`, `--no-download`, `--enable-digest`. Outputs: `$OPENJARVIS_HOME/config.toml`, default `SOUL.md`/`MEMORY.md`/`USER.md`, hardware summary panel, next-steps guidance.
- **UI Components**: CLI Rich panels (`init_cmd.py`); Desktop equivalent probes RAM via `total_ram_gb` and computes `boot_plan` (`frontend/src-tauri/src/lib.rs`).
- **Backend Requirements**: `detect_hardware()`, `_total_ram_gb()`, `_available_memory_gb()`, `recommend_engine()`, `recommend_model()`, `generate_default_toml()`, `generate_minimal_toml()` (`src/openjarvis/core/config.py`).
- **Business Logic**: Inspects NVIDIA GPUs (`nvidia-smi`), AMD GPUs (`rocm-smi`), Apple Silicon (`system_profiler`), Windows RAM (`GlobalMemoryStatusEx`), and probes local engine ports (`11434`, `8000`, `30000`, `8080`, `1234`, `52415`, `18181`) via `httpx`.
- **Error Handling**: Falls back gracefully to CPU-only tier if GPU tools fail; warns cleanly if remote host probe fails while still writing config; warns if available memory cannot fit local models.
- **Edge Cases**: `OPENJARVIS_HOME` inside source tree raises `ConfigurationError`; Windows code pages require UTF-8 file read/write.
- **Dependencies**: `core/config.py`, `cli/_presets.py`, `cli/_analytics_consent.py`, `cli/model.py`.
- **Priority**: `P0`
- **Verification Status**: Verified (`core/config.py`, `cli/init_cmd.py`, `frontend/src-tauri/src/lib.rs`).

### `F002`: Multi-Engine Local Inference Adapters
- **Description**: Unified `InferenceEngine` interface supporting Ollama and 10+ OpenAI-compatible local/LAN inference servers plus NVIDIA NIM, LiteLLM, and `gemma.cpp`.
- **User Workflows**: Configure `[engine] default = "ollama"` (or `vllm`, `sglang`, `llamacpp`, `mlx`, `lmstudio`, `exo`, `nexa`, `uzu`, `lemonade`, `nim`, `gemma_cpp`) and execute `jarvis ask`, `jarvis chat`, SDK calls, or API chat completions.
- **Inputs & Outputs**: Inputs: normalized `Sequence[Message]`, `model`, `temperature`, `max_tokens`, `tools`, `num_ctx`. Outputs: response dict (`content`, `tool_calls`, `usage`, `finish_reason`) or async `StreamChunk` stream.
- **UI Components**: `InferenceSourceSetup.tsx` (custom OpenAI-compatible server setup for `lmstudio`, `vllm`, `sglang`, `llamacpp`, `mlx`), chat model selector (`InputArea.tsx`, `overlay.html`).
- **Backend Requirements**: `engine/ollama.py`, `engine/openai_compat_engines.py`, `engine/_openai_compat.py`, `engine/nim.py`, `engine/litellm.py`, `engine/gemma_cpp.py`, `engine/_discovery.py`.
- **Business Logic**: `EngineRegistry` resolves engine IDs; `OllamaEngine` converts OpenJarvis messages (including `images` base64) to `/api/chat` and strips Qwen3 `/think` / `/no_think` control tokens from malformed tool calls; OpenAI-compat engines target standard `/v1/chat/completions` & `/v1/models` endpoints.
- **Error Handling**: Typed `EngineConnectionError` and `EngineContextLengthError` trigger actionable CLI remediation hints (`hint_no_engine()`) rather than tracebacks.
- **Edge Cases**: Engine discovery probes running servers lazily; unlabelled custom endpoints can instantiate unregistered `OpenAICompatEngine`. `NIM_HOST` checks `endpoint_is_local_network()` before classifying NIM as local vs cloud.
- **Dependencies**: `httpx`, local engine daemons (`ollama`, `vllm`, `llama-server`, etc.).
- **Priority**: `P0`
- **Verification Status**: Verified (`engine/ollama.py`, `engine/openai_compat_engines.py`, `engine/__init__.py`).

### `F003`: Cloud Provider Inference & Direct Key Streaming
- **Description**: Supports cloud LLM inference via `CloudEngine` (`cloud`) for SDK/CLI/agent calls and direct `httpx` streaming (`stream_cloud`) for fast web chat bypass.
- **User Workflows**: Supply cloud API keys via env vars, `cloud-keys.env`, or Desktop Settings keychain modal; select cloud models (`gpt-*`, `claude-*`, `gemini-*`, `openrouter/*`, `deepseek/*`, `minimax/*`, `atlas/*`, `codex/*`).
- **Inputs & Outputs**: Inputs: provider/model prefix, messages, optional temperature/max_tokens, API keys. Outputs: completion response or OpenAI-format SSE stream (`data: {...}\n\n`).
- **UI Components**: `SettingsPage.tsx` (cloud API key config), model dropdowns in `InputArea.tsx` & `overlay.html`.
- **Backend Requirements**: `engine/cloud.py` (`CloudEngine`), `server/cloud_router.py` (`stream_cloud`, `stream_local`), `POST /v1/cloud/reload` (`routes.py`), Tauri `save_cloud_key` / `get_cloud_key_status`.
- **Business Logic**: Routes provider prefixes to OpenAI, Anthropic, Google GenAI, OpenRouter, Atlas Cloud, MiniMax, DeepSeek, or Codex APIs; `POST /v1/cloud/reload` refreshes `cloud-keys.env` at runtime without restarting `jarvis serve`.
- **Error Handling**: Returns structured HTTP/SSE error events on missing keys or upstream 4xx/5xx errors.
- **Edge Cases**: **Important Security Divergence**: `routes.py` streaming (`stream_cloud`/`stream_local`) bypasses `GuardrailsEngine` and `InferenceEngine` abstractions used by `sdk.py` and non-streaming agent flows.
- **Dependencies**: `openai`, `anthropic`, `google-genai`, `httpx`, OS `keyring` (desktop).
- **Priority**: `P0`
- **Verification Status**: Verified (`engine/cloud.py`, `server/cloud_router.py`, `server/routes.py`, `frontend/src-tauri/src/lib.rs`).

### `F004`: Apple Foundation Models (In-Process `afm` & HTTP Shim `apple_fm`)
- **Description**: On-device Apple Intelligence inference on macOS 26+ Apple Silicon either in-process (`afm` via `apple-fm-sdk >= 0.2.1`) or via local HTTP shim (`apple_fm` on `:8079`).
- **User Workflows**: Install `--extra afm` (requires Xcode Swift compilation) and invoke `jarvis ask --engine afm --model afm-3-core "..."`.
- **Inputs & Outputs**: Inputs: messages (system converted into session `instructions`), prompt. Outputs: text/stream snapshots plus real token counts via `SystemLanguageModel.token_count` and Neural Engine (`ane`) energy telemetry.
- **UI Components**: CLI / API model configuration.
- **Backend Requirements**: `engine/apple_fm.py`, `engine/apple_fm_shim.py`, `engine/_apple_fm_support.py`, `telemetry/energy_apple.py` (`zeus-apple-silicon`).
- **Business Logic**: Measures prompt vs transcript token counts sequentially because `token_count` rejects combined value + instructions; runs predominantly on Apple Neural Engine (`energy_basis = "soc"`).
- **Error Handling**: Explicitly unavailable on non-Apple Silicon or pre-macOS 26 hosts; documents cumulative chunk streaming caveat (~8–10 tokens/snapshot) affecting TTFT/ITL interpretation.
- **Edge Cases**: Model variant names (`afm-3`, `afm-3-core`, `afm-3-core-advanced`) act as metadata labels while OS dynamic profile chooses execution tier (`CHANGELOG.md`).
- **Dependencies**: `apple-fm-sdk>=0.2.1`, Xcode developer tools, macOS 26+.
- **Priority**: `P2` (platform-specific)
- **Verification Status**: Verified (`engine/apple_fm.py`, `engine/apple_fm_shim.py` 268L FastAPI OpenAI shim, `CHANGELOG.md`, `security/data_boundary_audit.py`).

### `F005`: Multi-Model Routing & Complexity-Aware Dispatch
- **Description**: Routes queries across multiple candidate engines/models using `MultiEngine` and pluggable `RouterPolicyRegistry` policies (`HeuristicRouter`, `TraceDrivenPolicy`, `SFTRouterPolicy`, `BanditRouterPolicy`, `GRPORouterPolicy`), plus server-side complexity scoring (`routes.py`).
- **User Workflows**: Configure `[learning]` router policy or `[routing]` rules; queries are classified (coding, reasoning, creative, factual, etc.) and scored for complexity to adjust model selection and `suggested_max_tokens`.
- **Inputs & Outputs**: Inputs: query text, `RoutingContext`, trace history. Outputs: selected `(engine, model)` decision, `complexity` SSE metadata (`score`, `tier`, `suggested_max_tokens`).
- **UI Components**: `XRayFooter.tsx` renders complexity score, tier, and routing decision telemetry; `LearningCurve.tsx` charts bandit arm stats & routing weights.
- **Backend Requirements**: `engine/multi.py`, `learning/` routers, `server/routes.py` complexity analyzer, Rust equivalents in `openjarvis-learning`.
- **Business Logic**: `HeuristicRouter` applies 6 deterministic classification/routing rules; `TraceDrivenPolicy` and Bandit policies update weights using historical accuracy/latency/cost rewards.
- **Error Handling**: Falls back to default engine/model if policy initialization or trace lookup fails.
- **Edge Cases**: While older `docs/architecture/learning.md` flagged GRPO as a partial stub, Second-Pass inspection confirmed both Rust `openjarvis-learning/src/grpo.rs` (group-advantage updates + softmax sampling) and Python `learning/intelligence/grpo_trainer.py` (`GRPOTrainer`) implement functional algorithms.
- **Dependencies**: `core/registry.py`, `traces/store.py`, `telemetry/`.
- **Priority**: `P1`
- **Verification Status**: Verified (`engine/multi.py`, `learning/routing/*`, `openjarvis-learning/src/grpo.rs`, `server/routes.py`, `Desktop/LearningCurve.tsx`).

### `F006`: Multimodal Vision & Screen Capture Queries (`jarvis ask`)
- **Description**: Attaches local image files (`-i`/`--image`) or live desktop screenshots (`-S`/`--screen`) to prompts sent to vision-capable models.
- **User Workflows**: Run `jarvis ask -m gemma3:4b -i photo.png "..."` or `jarvis ask -S "What error is on my screen?"`.
- **Inputs & Outputs**: Inputs: repeatable image paths or active screen buffer. Outputs: base64-encoded images attached to `Message.images` after context injection.
- **UI Components**: CLI flags in `cli/ask.py`.
- **Backend Requirements**: `cli/ask.py`, `_screen.py`, `Message.images` (`core/types.py`), `OllamaEngine` `/api/chat` payload.
- **Business Logic**: Captures screen via Windows `.NET` APIs or `mss`/`Pillow` fallbacks; runs privacy guard checking `LOCAL_ENGINES` and warns loudly if sending images to cloud engines; preserves `msg.images` when `GuardrailsEngine` redacts prompt text.
- **Error Handling**: Displays non-fatal warning before cloud transmission; `GuardrailsEngine` bug fix ensures image attachments are not stripped during PII redaction.
- **Edge Cases**: Attaches images only after `inject_context()` rebuilds messages so images aren't lost; supports `JARVIS_NUM_CTX` (default `16384`).
- **Dependencies**: Ollama multimodal model or compatible engine, optional `mss`/`Pillow`.
- **Priority**: `P2`
- **Verification Status**: Verified (`cli/ask.py`, `security/guardrails.py`, `CHANGELOG.md`).

### `F007`: Model Catalog Discovery, Pull & Deletion
- **Description**: Discovers models across local/cloud engines, enriches specs with curated `model_catalog.py` metadata (parameter count, VRAM, context window), and pulls/deletes Ollama or Hugging Face models.
- **User Workflows**: CLI `jarvis model list|pull|remove|info`, REST `GET /v1/models`, `POST /v1/models/pull`, `DELETE /v1/models/{model_name}`, Desktop setup/model picker.
- **Inputs & Outputs**: Inputs: model ID/tag, provider/repo. Outputs: merged `ModelSpec` catalog, pull progress stream/status, recommended model from `/v1/recommended-model`.
- **UI Components**: `InputArea.tsx`, `overlay.html`, `GetStartedPage.tsx` model cards, `SystemPanel.tsx`.
- **Backend Requirements**: `intelligence/model_catalog.py`, `engine/_discovery.py`, `cli/model.py`, `server/routes.py`, Tauri `pull_ollama_model`/`delete_ollama_model`.
- **Business Logic**: `merge_discovered_models()` combines live engine model lists with catalog specs and dynamic Pearl sidecar detection.
- **Error Handling**: Validates model names and returns structured HTTP errors if Ollama daemon is unreachable.
- **Edge Cases**: `DELETE /v1/models/{model_name:path}` uses path converter to handle `namespace/model:tag` slugs.
- **Dependencies**: Ollama daemon, `huggingface_hub` / HF HTTP API.
- **Priority**: `P1`
- **Verification Status**: Verified (`routes.py`, `intelligence/model_catalog.py`, `engine/_discovery.py`, `frontend/src-tauri/src/lib.rs`).

---

## 2. Web UI & Tauri Desktop Application

### `F008`: Conversational Web/Desktop Chat with Tool-Call Repair & Rich Rendering
- **Description**: Primary React chat interface supporting streaming tokens, conversation management, markdown/GFM/LaTeX math rendering, clickable RAG citations, tool-call cards, and malformed JSON repair.
- **User Workflows**: Open `/` -> start or select conversation in `Sidebar` -> send message via `InputArea` -> view streamed response (`MessageBubble`), tool executions (`ToolCallCard`), and citations.
- **Inputs & Outputs**: Inputs: user prompt, selected model/agent mode, conversation history. Outputs: `POST /v1/chat/completions` SSE stream persisted locally in Zustand `store.ts`.
- **UI Components**: `ChatArea.tsx`, `InputArea.tsx`, `MessageBubble.tsx`, `ToolCallCard.tsx`, `StreamingDots.tsx`, `Sidebar.tsx`, `ConversationList.tsx`, `rehype-citations.ts`, `store.ts`.
- **Backend Requirements**: `POST /v1/chat/completions`, `GET /v1/models`.
- **Business Logic**: Maintains stream ownership tokens (`store.stream-ownership.test.ts`) to prevent race conditions when switching chats mid-stream, repairs partial tool-call payloads, and renders inline `[n]` citation links.
- **Error Handling**: AbortController cancellation; error boundary (`ErrorBoundary.tsx`) and toast notifications (`sonner`).
- **Edge Cases**: Supports PWA manifest (`vite-plugin-pwa`); dynamically resolves API base across Vite proxy, direct URL, or Tauri `get_api_base`.
- **Dependencies**: React 19, Zustand, `react-markdown`, `katex`, `rehype-highlight`.
- **Priority**: `P0`
- **Verification Status**: Verified (`frontend/src/lib/store.ts`, `sse.ts`, `ChatArea.tsx`, `InputArea.tsx`).

### `F009`: WebSocket Real-Time Chat Stream
- **Description**: Low-latency bi-directional WebSocket chat streaming endpoint with trace recording and authenticated subprotocol handshake.
- **User Workflows**: Clients connect to `WS /v1/chat/stream`, send chat payloads, and receive streamed token/metadata frames.
- **Inputs & Outputs**: Inputs: JSON chat frames. Outputs: streaming chunks and recorded `Trace` via `_record_ws_trace`.
- **UI Components**: Programmatic/WebSocket clients (`WS /v1/chat/stream` in `api_routes.py`).
- **Backend Requirements**: `server/api_routes.py` (`websocket_chat_stream`), `server/auth_middleware.py`.
- **Business Logic**: Iterates synchronous engine iterators safely inside async loop (`_iterate_sync_stream`); enforces `openjarvis.auth.v1` subprotocol auth.
- **Error Handling**: Graceful disconnect handling and trace closure on error/close.
- **Edge Cases**: Rejects deprecated `?token=` query authentication (`CHANGELOG.md`).
- **Dependencies**: FastAPI/Starlette WebSockets, `AuthMiddleware`.
- **Priority**: `P1`
- **Verification Status**: Verified (`server/api_routes.py`, `server/auth_middleware.py`).

### `F010`: Interactive Deep Research UI & Clarify Loop
- **Description**: Streaming personal knowledge research workflow displaying real-time search steps, clarifying questions requiring user replies, and synthesized cited answers.
- **User Workflows**: Toggle research mode in UI (or run `jarvis ask --research`) -> submit question -> observe search steps & citations in `ResearchTimeline` -> reply if `clarify_call` pauses loop -> read cited final synthesis.
- **Inputs & Outputs**: Inputs: `query`, optional `model` -> `POST /api/research`. Outputs: SSE event stream (`search_call`, `search_result`, `clarify_call`, `clarify_response`, `final_answer`, `done`).
- **UI Components**: `ResearchTimeline.tsx`, `sse.ts` (`streamResearch`), `ChatArea.tsx`.
- **Backend Requirements**: `server/research_router.py`, `agents/research_loop.py`, `connectors/hybrid_search.py`, `connectors/store.py`, `OllamaEngine`.
- **Business Logic**: Runtime guard prevents `clarify` from executing before at least one `search` call succeeds; extracts hit citations with deep-link URLs (`Slack`, `Gmail`, etc.).
- **Error Handling**: Forces a final tool-less synthesis turn when search budget is exhausted; shows warning if `nomic-embed-text` is missing and falls back to BM25-only.
- **Edge Cases**: **Constraint**: Hardcodes `OllamaEngine()` and defaults planner to `[deep_research].model` -> `[intelligence].default_model` -> `gemma4:31b`.
- **Dependencies**: Ollama, `knowledge.db`.
- **Priority**: `P0`
- **Verification Status**: Verified (`research_router.py`, `agents/research_loop.py`, `frontend/src/components/Chat/ResearchTimeline.tsx`, `sse.ts`).

### `F011`: X-Ray Message Telemetry & Live Cost/Energy Savings Dashboard
- **Description**: Exposes per-response latency, TTFT, throughput, FLOPs, energy consumption, complexity score, and cumulative dollar/energy savings compared to major cloud providers.
- **User Workflows**: Expand X-Ray footer beneath chat bubbles (`XRayFooter.tsx`); navigate to `/dashboard` or Desktop Savings/Energy tabs to view live metrics and reset telemetry.
- **Inputs & Outputs**: Inputs: Telemetry counters from `GET /v1/savings`, `GET /v1/telemetry/stats`, `GET /v1/telemetry/energy`. Outputs: per-provider cost estimates, monthly projections, WH/Joules/FLOPs gauges, cloud agent tier comparison.
- **UI Components**: `XRayFooter.tsx`, `DashboardPage.tsx`, `Dashboard/CostComparison.tsx`, `Dashboard/EnergyDashboard.tsx`, `Desktop/SavingsDashboard.tsx`, `Desktop/EnergyDashboard.tsx`.
- **Backend Requirements**: `server/savings.py` (`CLOUD_PRICING`), `server/routes.py`, `api_routes.py`, `telemetry/store.py`, `cost_calculator.py`.
- **Business Logic**: Filters out pre-v2 (`token_counting_version IS NULL`) records when computing efficiency totals so historical denominator bugs do not skew ratios.
- **Error Handling**: Handles zero-call / empty-telemetry states cleanly with onboarding hints.
- **Edge Cases**: Local cost displayed as `$0.00` excluding electricity cost; savings assumes token count parity between local and cloud models (explicit disclaimer in UI).
- **Dependencies**: `telemetry.db`.
- **Priority**: `P1`
- **Verification Status**: Verified (`XRayFooter.tsx`, `SavingsDashboard.tsx`, `DashboardPage.tsx`, `telemetry/store.py`).

### `F012`: Public Opt-In Leaderboard (Supabase) & Opt-In Analytics (PostHog)
- **Description**: Optional privacy-preserving submission of anonymized aggregate savings metrics (for community leaderboard / contributor raffle) and strictly redacted/allowlisted product telemetry to self-hosted PostHog.
- **User Workflows**: Respond to CLI/Tauri consent prompt (`OptInModal.tsx`) or toggle analytics preference; optionally submit savings email/totals from `SavingsDashboard` via Tauri `submit_savings`.
- **Inputs & Outputs**: Inputs: boolean consent + sanitized event properties / email for leaderboard. Outputs: `POST /v1/analytics/identity|preference`, PostHog events (`analytics/events.py`), Supabase insert when `VITE_SUPABASE_ANON_KEY` is configured.
- **UI Components**: `OptInModal.tsx`, link in `SavingsDashboard.tsx`.
- **Backend Requirements**: `analytics/events.py`, `analytics/redaction.py`, `server/analytics_routes.py`, `cli/_analytics_consent.py`, `frontend/src/lib/supabase.ts`, `frontend/src-tauri/src/lib.rs` (`submit_savings`).
- **Business Logic**: Opt-in defaults to **disabled (`false`)** everywhere; Docker/CI builds omit `VITE_SUPABASE_ANON_KEY` unless explicitly supplied; regex PII redaction + explicit event allowlist strip user prompts, file paths, and API keys before sending to PostHog.
- **Error Handling**: Network/analytics failures never throw or block primary workflows; leaderboard link hidden when `LEADERBOARD_ENABLED` is false.
- **Edge Cases**: Tauri `submit_savings` requires explicit user action; PostHog host defaults to Stanford/project instance (`34.231.106.201.sslip.io`) unless overridden.
- **Dependencies**: `posthog-js`, optional Supabase project, self-hosted PostHog (`deploy/posthog/posthog-hetzner-prep.sh`).
- **Priority**: `P2`
- **Verification Status**: Verified (`core/config.py`, `analytics/events.py`, `OptInModal.tsx`, `supabase.ts`, `SavingsDashboard.tsx`, `posthog-hetzner-prep.sh`).

### `F013`: Tauri Desktop Runtime Supervisor, Setup Wizard & Keychain Vault
- **Description**: Cross-platform Tauri 2 native wrapper managing local Ollama/FastAPI lifecycles, explicit inference-source onboarding (`InferenceSourceSetup`), OS keychain API key persistence, and Windows/Linux/macOS sidecar quirks.
- **User Workflows**: Launch desktop app -> confirm Local Ollama or custom OpenAI-compat server -> watch `SetupScreen` boot backend/Ollama -> enter cloud API keys in Settings (stored via OS `keyring`) -> use full React UI or CLI wrapper.
- **Inputs & Outputs**: Inputs: user source choice (`ollama` vs `custom`), endpoint URL/model/key, `start_backend`/`stop_backend`. Outputs: spawned `jarvis serve` + Ollama processes with injected env secrets; persisted `inference_source` state.
- **UI Components**: `SetupScreen.tsx`, `InferenceSourceSetup.tsx`, `SettingsPage.tsx`, `Desktop/SettingsPanel.tsx`.
- **Backend Requirements**: `frontend/src-tauri/src/lib.rs` (30 commands), `tauri-plugin-autostart`, `keyring` crate.
- **Business Logic**: `InferenceSourceSetup` strictly prevents starting Ollama or downloading models without explicit user confirmation and rolls back staged config on start failure (`persistAndStartInferenceSource`). Strips AppImage env leaks on Linux.
- **Error Handling**: Captures sidecar stderr/exit status into `SetupScreen` diagnostics; ARM64 Windows installer verifies PE architectures of `ollama` & `llama-server.exe` in CI (`desktop.yml`).
- **Edge Cases**: **Tech Debt**: Linux `keyring` relies on `zbus 5` / GTK3 `glib 0.18.5` carry-forward advisory waivers in `.github/security/advisory-exceptions.json`. Also `uv sync` installs `desktop-native` Rust extension cleanly on host.
- **Dependencies**: Tauri v2, `uv`, Python 3.11–3.13, MSVC build tools on Windows if building native extension.
- **Priority**: `P0`
- **Verification Status**: Verified (`frontend/src-tauri/src/lib.rs`, `InferenceSourceSetup.tsx`, `SetupScreen.tsx`, `desktop.yml`).

### `F014`: Desktop Global-Hotkey Spotlight Overlay
- **Description**: Standalone lightweight translucent floating chat window toggled via global keyboard shortcut (`tauri-plugin-global-shortcut`).
- **User Workflows**: Press global hotkey anywhere on desktop -> overlay pops up (`toggle_overlay`) -> select local/cloud model, type prompt, stream markdown reply, press `Esc` to abort stream or hide overlay (`hide_overlay`).
- **Inputs & Outputs**: Inputs: global shortcut, prompt text, model choice. Outputs: direct SSE call to `/v1/chat/completions`, persisted conversation synced via `get_overlay_conversation`.
- **UI Components**: `frontend/src-tauri/src/overlay.html` (and duplicate `desktop/src-tauri/src/overlay.html`).
- **Backend Requirements**: `frontend/src-tauri/src/lib.rs` (`toggle_overlay`, `hide_overlay`, `get_overlay_conversation`), `jarvis serve` HTTP endpoint.
- **Business Logic**: Throttles markdown DOM re-renders at `requestAnimationFrame` (~30fps) with blinking caret and thinking dots; supports click-and-drag threshold window movement (`webkit.messageHandlers.overlay`).
- **Error Handling**: Escapes cleanly during stream with `AbortController`; shows friendly connection error if backend is down.
- **Edge Cases**: Duplicate copy exists under `desktop/src-tauri/src/overlay.html` alongside `frontend/src-tauri/src/overlay.html`; macOS native `<select>` mouseup quirk handled explicitly.
- **Dependencies**: Tauri window manager + `global-shortcut` plugin.
- **Priority**: `P1`
- **Verification Status**: Verified (`desktop/src-tauri/src/overlay.html`, `frontend/src-tauri/src/overlay.html`, `frontend/src-tauri/src/lib.rs`).

### `F015`: Signed Desktop Auto-Updater
- **Description**: In-app background update checker polling `desktop-latest/latest.json` and verifying Ed25519/minisign signatures before installing updates.
- **User Workflows**: Check for updates in Desktop UI (`UpdateChecker.tsx`), download and apply update cleanly.
- **Inputs & Outputs**: Inputs: remote release manifest `latest.json` + `.sig`. Outputs: update available badge, download/relaunch trigger.
- **UI Components**: `Desktop/UpdateChecker.tsx`.
- **Backend Requirements**: `tauri-plugin-updater`, `tauri-plugin-process`, `desktop.yml` CI release pipeline.
- **Business Logic**: Stable releases (`desktop-v*`) verify all 5 platform assets (`darwin-aarch64`, `darwin-x86_64`, `linux-x86_64`, `windows-x86_64`, `windows-aarch64`) and signatures before updating `desktop-latest/latest.json`, preventing dev `desktop-edge` builds from reaching end users.
- **Error Handling**: Fails gracefully offline or on signature verification mismatch.
- **Edge Cases**: Headless/Linux `.deb`/`.rpm` vs `.AppImage` update behavior governed by Tauri updater targets.
- **Dependencies**: GitHub Releases CDN, `tauri.conf.json` updater pubkey.
- **Priority**: `P2`
- **Verification Status**: Verified (`Desktop/UpdateChecker.tsx`, `docs/desktop-auto-update.md`, `.github/workflows/desktop.yml`).

### `F016`: Web Shell, Navigation, Command Palette & Logs Viewer
- **Description**: Multi-page React SPA chrome with sidebar navigation, quick command palette (`CommandPalette.tsx`), system pulse monitor, log viewer (`/logs`), settings (`/settings`), and onboarding routes.
- **User Workflows**: Navigate between `/`, `/dashboard`, `/settings`, `/get-started`, `/data-sources`, `/agents`, `/logs`; invoke command palette for rapid model/route/action switching.
- **Inputs & Outputs**: Routes and localStorage settings (`openjarvis-settings`), system pulse `/health` polling.
- **UI Components**: `Layout.tsx`, `Sidebar.tsx`, `CommandPalette.tsx`, `SystemPulse.tsx`, `SystemPanel.tsx`, `LogsPage.tsx`, `AdminPanel.tsx`.
- **Backend Requirements**: `/health`, `/v1/info`, `/v1/security/scan`.
- **Business Logic**: Client-side routing via `react-router` v8; served at `/` fallback via `_NoCacheStaticFiles` in `server/app.py`.
- **Error Handling**: `ErrorBoundary.tsx` wraps app tree.
- **Edge Cases**: `SettingsPanel.tsx` vs `SettingsPage.tsx` contain separate Desktop vs Web UI settings components.
- **Dependencies**: `react-router`, `lucide-react`, `motion`.
- **Priority**: `P1`
- **Verification Status**: Verified (`App.tsx`, `Layout.tsx`, `Sidebar.tsx`, `LogsPage.tsx`, `SettingsPanel.tsx`, `CommandPalette.tsx`).

---

## 3. Agents, Persistent Operators & Hybrid Paradigms

### `F017`: Built-In Single-Turn, ReAct, Orchestrator, Code & Recursive (`RLM`) Agents
- **Description**: Core multi-turn reasoning agent architectures registered via `AgentRegistry`, equipped with loop detection (`LoopGuard`) and tool execution.
- **User Workflows**: Invoke via `jarvis ask --agent native_react "..."` (or `simple`, `orchestrator`, `native_openhands`, `rlm`, `deep_research`, `operative`, `monitor`, `monitor_operative`), SDK `Jarvis.ask()`, or `/v1/chat/completions`.
- **Inputs & Outputs**: Inputs: query, `AgentContext` (tools, memory, session, max turns). Outputs: `AgentResult` (`content`, `tool_results`, `turns`, `metadata` usage).
- **UI Components**: Model/agent selector in Chat UI; `ToolCallCard.tsx`; legacy agent admin panel & `/v1/agents`.
- **Backend Requirements**: `agents/simple.py`, `orchestrator.py`, `native_react.py`, `native_openhands.py`, `rlm.py` + `rlm_repl.py`, `deep_research.py`, `loop_guard.py`.
- **Business Logic**: `DeepResearchAgent` runs OpenAI-format tool calls (`knowledge_search`, `knowledge_sql`, `scan_chunks`) and forces a tool-less synthesis turn on max-turns exhaustion; `RLMAgent` embeds a Python REPL for recursive context decomposition; `LoopGuard` blocks repetitive tool call loops.
- **Error Handling**: Structured `ToolResult(success=False)` messages keep loop alive cleanly; max-turns fallback ensures answer generation rather than empty error.
- **Edge Cases**: Legacy `openhands` external extra is suspended due to an upstream `orjson` advisory (`docs/architecture/agents.md`), with `native_openhands` as the in-tree pure replacement.
- **Dependencies**: Active `InferenceEngine` supporting chat/tool calls, `ToolExecutor`.
- **Priority**: `P0`
- **Verification Status**: Verified (`agents/__init__.py`, `agents/deep_research.py`, `docs/architecture/agents.md`).

### `F018`: External Coding Agent Bridges (`ClaudeCodeAgent` & `OpenCodeAgent`)
- **Description**: Wraps external autonomous coding agents (`@anthropic-ai/claude-agent-sdk` via Node.js 22+ subprocess, and `opencode serve` headless HTTP V1/V2 API backed by OpenJarvis local models).
- **User Workflows**: Select `--agent claude_code` or `--agent opencode` to delegate complex multi-file coding tasks.
- **Inputs & Outputs**: Inputs: prompt/task, working directory, target OpenJarvis engine/model URL. Outputs: normalized `AgentResult` mapping external tool steps into `ToolResult` entries and token/session metadata.
- **UI Components**: CLI / SDK / Agent config.
- **Backend Requirements**: `agents/claude_code.py`, `agents/claude_code_runner/index.mjs`, `agents/opencode.py`.
- **Business Logic**: `OpenCodeAgent` spawns `opencode serve`, auto-unwraps `InstrumentedEngine` to discover local OpenAI-compatible `_host` URLs, prefers V2 `/api/session/{id}` paginated transcripts with explicit terminal marker checks (avoiding false idle completion), and falls back to V1 `/session/{id}/message`.
- **Error Handling**: Checks binary availability (`shutil.which("opencode")`, Node 22+ check) before launch and surfaces descriptive errors in `AgentResult(metadata={"error": True})`.
- **Edge Cases**: V2 pagination handles reverse-default message ordering (`order=asc`) cleanly; wheel force-includes `claude_code_runner/`.
- **Dependencies**: Node.js `>=22`, `@anthropic-ai/claude-agent-sdk`, external `opencode` binary.
- **Priority**: `P2`
- **Verification Status**: Verified (`agents/opencode.py`, `docs/architecture/agents.md`, `pyproject.toml`).

### `F019`: Persistent Managed Agents, Tasks, Messaging & Tick Scheduler
- **Description**: Long-lived background agents (`AgentManager`) stored in SQLite (`agents.db`) supporting manual or scheduled ticks (`AgentExecutor`, `AgentScheduler`), task lists, pause/resume/recover controls, channel bindings, checkpoints, and SSE streaming chat.
- **User Workflows**: Open `/agents` (`AgentsPage.tsx` or `Desktop/AgentsPanel.tsx`) -> `+ Launch` wizard (pick template, name, cron/interval/manual schedule, tools, budget, learning toggle) -> monitor health, send queued/immediate messages, inspect tasks/state/traces/learning logs.
- **Inputs & Outputs**: Inputs: `CreateAgentRequest`, `CreateTaskRequest`, `SendMessageRequest`, channel bindings. Outputs: `/v1/managed-agents/*` REST + SSE responses, live events on `WS /v1/agents/events`.
- **UI Components**: `AgentsPage.tsx` (165 KB), `Desktop/AgentsPanel.tsx` (45 KB).
- **Backend Requirements**: `agents/manager.py`, `agents/executor.py`, `agents/scheduler.py`, `agents/monitor_operative.py`, `server/agent_manager_routes.py`, `server/ws_bridge.py`, `agents.db`.
- **Business Logic**: Supports statuses `idle`, `running`, `paused`, `error`, `archived`, `needs_attention`, `budget_exceeded`, `stalled`; checkpoints conversation and tool state per tick (`agent_checkpoints`); supports dedicated vs shared channel bindings; auto-restores Sendblue bindings on server startup (`app.py`).
- **Error Handling**: Explicit `POST /{agent_id}/recover` endpoint and global `/v1/agents/errors` & `/v1/agents/health` diagnostics.
- **Edge Cases**: `AgentExecutor` hardcodes `_AGENT_TICK_DEFAULT_MODEL = "gemma4:31b"` fallback; high complexity in monolithic `agent_manager_routes.py` & `AgentsPage.tsx`.
- **Dependencies**: `agents.db`, `InferenceEngine`, optional channels & scheduler.
- **Priority**: `P0`
- **Verification Status**: Verified (`agent_manager_routes.py`, `agents/manager.py`, `Desktop/AgentsPanel.tsx`, `app.py`).

### `F020`: Composable TOML Templates, Recipes & Operators
- **Description**: Declarative TOML definitions for agent archetypes (`16` general templates + `4` specialized agent templates), full 5-primitive recipes (`8` discrete + `8` operator recipes), and periodic operators (`4` built-in operator configs).
- **User Workflows**: Run `jarvis compose`, `jarvis operators`, or `POST /v1/templates/{id}/instantiate`; drop user overrides into `~/.openjarvis/recipes/`, `~/.openjarvis/operators/`, or `~/.openjarvis/templates/agents/`.
- **Inputs & Outputs**: Inputs: TOML manifest files + prompt `.md` files. Outputs: instantiated `Recipe`, `AgentTemplate`, `SystemBuilder` kwargs, or `EvalSuiteConfig`.
- **UI Components**: Template picker inside `AgentsPanel` Launch Wizard (`GET /v1/templates`).
- **Backend Requirements**: `templates/agent_templates.py`, `recipes/loader.py`, `recipes/composer.py`, `operators/manager.py`, `operators/loader.py`.
- **Business Logic**: User directories override built-ins by name (`discover_recipes`, `discover_templates`); legacy `[operator]` TOMLs convert seamlessly into `kind = "operator"` `Recipe` objects; resolves relative `system_prompt_path` against recipe parent directory.
- **Error Handling**: Skips malformed TOMLs gracefully during directory discovery; raises `FileNotFoundError` on explicit single-file loads.
- **Edge Cases**: Separates `templates/data/` (16), `agents/templates/` (4), `recipes/data/` (8+8), and `operators/data/` (4), creating multiple overlapping template/operator registries.
- **Dependencies**: `tomllib` (stdlib Python 3.11+).
- **Priority**: `P1`
- **Verification Status**: Verified (`recipes/loader.py`, `templates/agent_templates.py`, `operators/manager.py`, file counts verified).

### `F021`: Proactive Execution & Human-in-the-Loop Action Approval
- **Description**: Enables proactive autonomous actions (`ProactiveAgent`, `proactive_tools.py`) gated by risk tiers (`ApprovalsConfig`), queuing sensitive actions in `approvals.db` until approved or denied in UI.
- **User Workflows**: Autonomous/proactive agent triggers sensitive action -> pending badge appears on `ApprovalBell.tsx` -> user inspects payload & clicks Approve or Deny (optionally updating `permission_memory` rule).
- **Inputs & Outputs**: Inputs: `pending_actions` row + `approve`/`deny` decision. Outputs: `GET /v1/approvals/pending`, `POST /v1/approvals/{action_id}/approve|deny`, updated `permission_memory`.
- **UI Components**: `ApprovalBell.tsx` inside `Sidebar`/`Layout`.
- **Backend Requirements**: `agents/proactive_agent.py`, `tools/proactive_tools.py`, `tools/approval_store.py`, `server/approval_routes.py`, `approvals.db`.
- **Business Logic**: Evaluates permission tiers, stores notification status and expiration timestamps (`expires_at`), tracks `times_approved`/`times_denied` in `permission_memory` for repeat-action ergonomics.
- **Error Handling**: Returns 404 for missing/expired actions; polls/subscribes cleanly on UI errors.
- **Edge Cases**: Unapproved expired actions stay unexecuted.
- **Dependencies**: `approvals.db`.
- **Priority**: `P1`
- **Verification Status**: Verified (`tools/approval_store.py`, `agents/proactive_agent.py`, `approval_routes.py`, `ApprovalBell.tsx`).

### `F022`: Hybrid Local+Cloud Agent Paradigm Ports
- **Description**: Inference-only ports of six hybrid collaborative agent architectures (`minions`, `conductor`, `archon`, `advisors`, `skillorchestra`, `toolorchestra`) designed for orchestrating weak/local models alongside strong/cloud models.
- **User Workflows**: Select hybrid agent key in eval benchmarks or `jarvis` configs using TOML specs under `agents/hybrid/registry/*.toml`.
- **Inputs & Outputs**: Inputs: task query, local + cloud engine/model specs, optional SkillOrchestra handbook (`handbook_seed.json`). Outputs: `AgentResult` plus cost/energy breakdowns (`_energy.py`, `_prices.py`).
- **UI Components**: CLI / Evals harness (no dedicated web UI panel).
- **Backend Requirements**: `src/openjarvis/agents/hybrid/*` + `agents/hybrid/skillorchestra/*`.
- **Business Logic**: Implements multi-round supervisor-worker decomposition (`minions`), stage routing (`skillorchestra/stage_router.py`), ensemble fusion (`archon`), and cost-aware orchestration (`conductor`, `toolorchestra`).
- **Error Handling**: `_openai_retry.py` provides transient API backoff; graceful fallback if optional dependencies missing during `agents/__init__.py` import.
- **Edge Cases**: Explicitly scoped as **inference-only ports** (`agents/hybrid/README.md`). Second-Pass inspection of `_base.py:726` confirmed Anthropic tool-call parity is intentionally not implemented; `archon.py` and `minions.py` stub heavy unused imports (`_stub_archon_imports`, `_stub_missing_imports`), and `toolorchestra.py` spans `1,979` lines (`81 KB`).
- **Dependencies**: Dual local + cloud inference backends, optional hybrid deps.
- **Priority**: `P2`
- **Verification Status**: Verified (all `40` files under `src/openjarvis/agents/hybrid/` and `skillorchestra/` inspected individually).

### `F023`: Morning Digest Daily Briefing & Spoken Audio Delivery
- **Description**: Collects last-24h updates from configured personal connectors, synthesizes a strict <200-word spoken narrative grounded only in fetched evidence, converts to TTS audio, and persists to `digest.db`.
- **User Workflows**: Configure `[digest]` via `jarvis init --enable-digest` -> run `jarvis digest --fresh` (or scheduled run) -> play/read via CLI or `/api/digest/*`.
- **Inputs & Outputs**: Inputs: section list (`messages`, `calendar`, `health`, `world`, `music`), connector sources, persona, timezone, TTS backend/voice/speed. Outputs: `DigestArtifact` in `digest.db` + audio file in `~/.openjarvis/digests/`.
- **UI Components**: Audio playback hooks / `jarvis digest`, REST `/api/digest/*` (`digest_routes.py`).
- **Backend Requirements**: `agents/morning_digest.py`, `agents/digest_store.py`, `tools/digest_collect.py`, `tools/text_to_speech.py`, `cli/digest_cmd.py`, `digest.db`.
- **Business Logic**: Resolves section-to-connector mappings (`gmail`, `slack`, `google_tasks`, `imessage`, `github_notifications`, `gcalendar`, `oura`, `apple_health`, `weather`, `hackernews`, `news_rss`, `spotify`, `apple_music`), strips markdown artifacts before TTS synthesis, queries by local timezone date in `get_today()`.
- **Error Handling**: Ignores disconnected/empty sources per strict no-hallucination prompt rules.
- **Edge Cases**: **Verified Defect**: Calls `from openjarvis.agents.digest_evaluator import DigestEvaluator` inside `try/except Exception: pass`, but `digest_evaluator.py` does not exist in `src/openjarvis/agents/`, silently disabling quality self-evaluation (`quality_score` stays `0.0`).
- **Dependencies**: Connected data sources (`KnowledgeStore`/connectors), TTS backend (`cartesia`/`elevenlabs`/local).
- **Priority**: `P2`
- **Verification Status**: Verified (`agents/morning_digest.py`, `agents/digest_store.py`, `server/digest_routes.py`, CI `test_digest_cmd.py`).

### `F024`: Cache-Stable System Prompt Builder with Personas & Time Context
- **Description**: Constructs prompts divided into a cache-stable `frozen_prefix` (agent template, persona `SOUL.md`/`MEMORY.md`/`USER.md`, skill index/XML catalog, few-shot exemplars) and a `dynamic_suffix` (local time/timezone, session context, previous state).
- **User Workflows**: Automatic for all agent runs; users customize persona Markdown files globally or per-agent (`memory_files.persona_name`, `"none"` to opt out).
- **Inputs & Outputs**: Inputs: template string, `MemoryFilesConfig`, `SystemPromptConfig`, skill catalog/exemplars, `TimezoneMiddleware` header (`X-OpenJarvis-Timezone`). Outputs: prompt string or inspectable `PromptSection` list.
- **UI Components**: Web/Desktop `timezone.ts` injects timezone header; `SettingsPage` / filesystem Markdown editing.
- **Backend Requirements**: `prompt/builder.py`, `prompt/time_context.py`, `server/timezone_middleware.py`.
- **Business Logic**: Enforces UTF-8 reads (avoiding Windows cp9xx crashes), applies configurable `head_tail` 70%/20% truncation when exceeding max char budgets, blocks path traversal in `persona_name` (`..`, `/`, `\`).
- **Error Handling**: Raises `ValueError` on invalid persona names; skips missing files gracefully (guards empty path from `"none"` opt-out).
- **Edge Cases**: Keeps timestamp out of frozen prefix so KV-cache prefix reuse stays valid across requests.
- **Dependencies**: Local Markdown persona files under `~/.openjarvis/`.
- **Priority**: `P1`
- **Verification Status**: Verified (`prompt/builder.py`, CI timezone tests).

---

## 4. Personal Knowledge, Memory & Connectors

### `F025`: Multi-Backend Vector, Sparse & Graph Memory (`SQLiteMemory` & Registry)
- **Description**: Pluggable `MemoryBackend` abstraction supporting 7 registered backends: `sqlite` (Rust FTS5 `porter unicode61`), `bm25`, `dense`, `faiss`, `colbert`, `hybrid` (RRF fusion), and `knowledge_graph`.
- **User Workflows**: Store/retrieve agent memories via `jarvis memory store|search|index|stats`, REST `/v1/memory/*`, SDK `jarvis.memory`, or `Desktop/MemoryBrowser.tsx`.
- **Inputs & Outputs**: Inputs: text documents, source tags, metadata JSON, `top_k`. Outputs: `RetrievalResult` items ranked by BM25/cosine/RRF or graph neighbors.
- **UI Components**: `Desktop/MemoryBrowser.tsx`.
- **Backend Requirements**: `tools/storage/*.py`, Rust `openjarvis-tools/src/storage/*.rs`, `server/api_routes.py` (`memory_router`), `memory.db`, `knowledge_graph.db`.
- **Business Logic**: Default `sqlite` delegates mandatorily to `openjarvis_rust.SQLiteMemory` (WAL mode + 10s `busy_timeout` + `replace_source` atomic swap + legacy schema migration); `HybridMemory` fuses sparse + dense hits with Reciprocal Rank Fusion (`k=60`); publishes `MEMORY_STORE` / `MEMORY_RETRIEVE` events.
- **Error Handling**: Raises explicit `MemoryBackendUnavailable` if `openjarvis_rust` extension is missing rather than silently failing or falling back to incomplete Python code.
- **Edge Cases**: **Tech Debt**: `SQLiteMemory._create_tables()` Python method is unused dead code. `KnowledgeGraphMemory` runs pure Python SQLite `LIKE` queries rather than Rust backend by default.
- **Dependencies**: `openjarvis_rust` (mandatory for `sqlite`), optional `sentence-transformers`/`faiss-cpu`/`ragatouille`.
- **Priority**: `P0`
- **Verification Status**: Verified (`tools/storage/sqlite.py`, `hybrid.py`, `knowledge_graph.py`, `openjarvis-tools/src/storage/sqlite.rs`, `MemoryBrowser.tsx`).

### `F026`: Auto-Extracted Trusted User Fact Memory (`LocalFactStore`)
- **Description**: Automatically extracts persistent personal facts from conversations into `$OPENJARVIS_HOME/memory_facts.jsonl` with source-trust tiers (`auto`, `trusted`, `untrusted`) and injects relevant facts into prompts.
- **User Workflows**: Enabled automatically when `[agent] context_from_memory = true`; agent/user tools (`memory_manage`, `user_profile_manage`) also read/write facts explicitly.
- **Inputs & Outputs**: Inputs: conversation turns, fact updates. Outputs: JSONL records read by `inject_context()`.
- **UI Components**: `Desktop/MemoryBrowser.tsx` / agent chat context.
- **Backend Requirements**: `memory/service.py`, `memory/store.py`, `tools/storage/context.py`, `cli/ask.py`.
- **Business Logic**: Uses cross-process file locking (`fcntl.flock` on POSIX, `msvcrt` on Windows) for safe concurrent JSONL writes and enforces trust tier metadata on extracted assertions.
- **Error Handling**: Context injection catches storage errors gracefully so memory failure never blocks answering queries (`cli/ask.py`).
- **Edge Cases**: Separate store (`memory_facts.jsonl`) from both `memory.db` and `knowledge.db`.
- **Dependencies**: Cross-platform file locking.
- **Priority**: `P1`
- **Verification Status**: Verified (`memory/store.py`, `memory/service.py`, `cli/ask.py`).

### `F027`: Personal Data Connectors, OAuth2 Flow & Checkpointed Sync (`SyncEngine`)
- **Description**: Modular connector ecosystem (27 backend connectors) that authenticates via OAuth2, tokens, or local OS databases, chunks documents semantically, embeds them optionally via Ollama, and syncs incrementally into `knowledge.db`.
- **User Workflows**: Run `jarvis connect <id>` / `jarvis deep-research-setup`, OR use Web Setup Wizard (`SetupWizard` -> `SourcePicker` -> `SourceConnectFlow` -> `IngestDashboard` -> `ReadyScreen`) / `/data-sources` (`DataSourcesPage.tsx`).
- **Inputs & Outputs**: Inputs: folder path (Obsidian), IMAP/email creds, or OAuth2 browser redirect (`/v1/connectors/{id}/oauth/start` -> `/oauth/callback`). Outputs: rows in `knowledge_chunks` (`knowledge.db`), progress in `sync_state.db`, credentials in `0o600` `credentials.toml`.
- **UI Components**: `SetupWizard.tsx`, `SourcePicker.tsx`, `SourceConnectFlow.tsx`, `IngestDashboard.tsx`, `ReadyScreen.tsx`, `DataSourcesPage.tsx`, `types/connectors.ts`.
- **Backend Requirements**: `connectors/*.py`, `connectors/oauth.py`, `connectors/pipeline.py`, `connectors/sync_engine.py`, `connectors/store.py`, `connectors/chunker.py`, `connectors/embeddings.py`, `server/connectors_router.py`.
- **Business Logic**: `SyncEngine` batches 100 docs, tracks `cursor`, and uses SQL `COALESCE` so `last_sync` only advances on complete un-cancelled runs (`#782`). `IngestionPipeline` deduplicates chunks by SHA-256 `content_hash`, detects stale embedding model versions, and namespaces `thread_id` (`{source}:{id}`). `disconnect` stops active syncs cleanly and purges connector chunks.
- **Error Handling**: If `OllamaEmbedder` fails or daemon is offline, ingests lexical-only rows cleanly without blocking sync (`_embed_chunk`); OAuth callbacks validate state tokens.
- **Edge Cases**: **Verified Coverage & OAuth Gaps**: Backend registers **27** connectors, while frontend `SOURCE_CATALOG` surfaces **16**; additionally, Second-Pass inspection confirmed `gmail.py:417`, `dropbox.py:184`, and `slack_connector.py:328` hold empty `client_id=""` defaults, and `gmail.py`/`dropbox.py` `handle_callback` save raw auth `code` directly (`{"token": code}`). Conversely, `imap.py` and `news_rss.py` implement strict resolved-IP SSRF socket pinning (`_PinnedIMAP4`, `_PinnedHTTPSConnection`), and `slack_connector.py` enforces `xoxp-` user tokens + live `auth.test`.
- **Dependencies**: Third-party OAuth credentials / macOS local DB permissions / `OllamaEmbedder` (`nomic-embed-text`).
- **Priority**: `P0`
- **Verification Status**: Verified (all `41` files in `src/openjarvis/connectors/` inspected individually — see [SECOND_PASS_ANALYSIS.md](file:///D:/jarvis/analysis/SECOND_PASS_ANALYSIS.md)).

### `F028`: Document Upload, Paste & Attachment Text Extraction
- **Description**: Allows users to paste raw text or upload `.txt`, `.md`, `.pdf`, `.docx`, and `.csv` files directly into the personal `knowledge.db` corpus without configuring an external service.
- **User Workflows**: Choose `Upload / Paste` in `SetupWizard` or `/data-sources` -> upload files or submit text -> chunks & embeddings indexed immediately.
- **Inputs & Outputs**: Inputs: multipart file uploads or text payload to `POST /v1/connectors/upload/ingest|ingest/files`. Outputs: stored `knowledge_chunks` rows and optional raw blobs in `AttachmentStore`.
- **UI Components**: `SourceConnectFlow.tsx`, `DataSourcesPage.tsx` (`upload` catalog card).
- **Backend Requirements**: `server/upload_router.py`, `connectors/attachment_store.py`, `connectors/pipeline.py`, `pdfplumber` (for PDF text extraction).
- **Business Logic**: Extracts PDF/text/markdown/CSV attachment text, persists SHA-256 deduplicated blobs, and namespaces synthetic attachment `source_id`s (`{source_id}#{filename}`) under `idx_kc_natural_key`.
- **Error Handling**: Unsupported MIME types return empty extracted text without crashing ingest; multipart limit enforcement via Starlette/FastAPI.
- **Edge Cases**: PDF extraction depends on optional `pdfplumber`; binary-only PDFs without OCR yield empty text.
- **Dependencies**: `python-multipart`, `pdfplumber` (optional), `knowledge.db`.
- **Priority**: `P1`
- **Verification Status**: Verified (`server/upload_router.py`, `connectors/pipeline.py`, `types/connectors.ts`).

### `F029`: Hybrid Knowledge Search & Chronological Timeline Retrieval
- **Description**: Combines structured metadata filters (`person`, `time_range`, `sources`), FTS5 BM25 search, and dense cosine vector similarity fused with RRF, plus thread context hydration and SQL analytics tools.
- **User Workflows**: Invoked automatically during Deep Research (`F010`) or via agent tools (`knowledge_search`, `knowledge_sql`, `scan_chunks`, `HybridSearch.search`).
- **Inputs & Outputs**: Inputs: query string (or empty for pure metadata queries), filters, `limit`. Outputs: `SearchHit` objects with snippet (500 chars), deep link `url`, participants, fused/BM25/vector scores, and surrounding `thread_context` chunks.
- **UI Components**: Rendered citations & expandable search cards in `ResearchTimeline.tsx` and `MessageBubble.tsx`.
- **Backend Requirements**: `connectors/hybrid_search.py`, `tools/knowledge_search.py`, `tools/knowledge_sql.py`, `tools/scan_chunks.py`.
- **Business Logic**: Sanitizes arbitrary user punctuation for FTS5 (`_quote_fts`), detects upcoming calendar timeline queries (`gcalendar`) to switch fallback sort from recency-DESC to start-time-ASC, executes brute-force matrix cosine over float32 BLOBs (`numpy` lazy-imported).
- **Error Handling**: Falls back to metadata-filtered SQL snapshot when both BM25 & vector legs yield empty results.
- **Edge Cases**: Module notes brute-force vector scan fits ~5k chunks x 768 dims in ~15 MB (<50 ms) and will need an ANN index at much larger scale.
- **Dependencies**: `knowledge.db`, optional `numpy` & Ollama embedder.
- **Priority**: `P0`
- **Verification Status**: Verified (`connectors/hybrid_search.py`, `agents/deep_research.py`).

### `F030`: Cross-Channel Persistent Sessions with Consolidation & Decay
- **Description**: Maintains multi-turn conversation history across messaging channels and CLI/agent interactions, auto-summarizing long histories and expiring stale sessions.
- **User Workflows**: Send follow-up messages over Telegram/Slack/SMS or check `GET /v1/sessions` / `GET /v1/sessions/{session_id}`; `/more` fetches paginated long replies.
- **Inputs & Outputs**: Inputs: `sender_id` / `user_id`, `channel`, messages, `max_age_hours`, `consolidation_threshold`. Outputs: persisted history, `pending_response`, cross-channel identity links.
- **UI Components**: `GET /v1/sessions*` API; messaging channels.
- **Backend Requirements**: `server/session_store.py` (`channel_sessions` table), `sessions/session.py` (`sessions`/`session_messages`), Rust `openjarvis-sessions/src/lib.rs` (4 tables + checkpoints/rewind), `sessions.db`.
- **Business Logic**: `channel_sessions` caps history at `_MAX_HISTORY_TURNS = 20` inside `BEGIN IMMEDIATE` transactions; `SessionStore` consolidates oldest 50% of messages into a `[system]` summary once exceeding `consolidation_threshold` (100) and prunes sessions past `max_age_hours` (24h).
- **Error Handling**: Thread lock (`_db_locked`) + transaction rollbacks prevent race corruptions.
- **Edge Cases**: **Major Schema Divergence**: Three distinct `SessionStore` implementations target `sessions.db`: gateway's `channel_sessions`, Python `sessions.session.SessionStore`, and Rust's `openjarvis-sessions` (which adds normalized `channel_links` and `session_checkpoints`/`rewind`, unavailable from Python).
- **Dependencies**: `sessions.db`.
- **Priority**: `P1`
- **Verification Status**: Verified (`server/session_store.py`, `sessions/session.py`, `rust/crates/openjarvis-sessions/src/lib.rs`).

---

## 5. Tools, Skills, Workflows, MCP & Sandboxing

### `F031`: Built-In Tool Suite (37 Modules) & Zero-Code TOML Template Tools (10)
- **Description**: Extensible function-calling toolset (`ToolRegistry`) spanning file I/O (`file_read`, `file_write`, `apply_patch`), shell/code execution (`shell_exec`, `docker_shell_exec`, `code_interpreter`, `repl`), git, web/browser automation (`browser`, `browser_axtree`, `web_search`, `http_request`), DB/knowledge queries, media/PDF, channels, memory/skills, and declarative regex/transform TOML tools.
- **User Workflows**: Tools invoked automatically by agents or inspected/configured via `jarvis tool`, `GET /v1/tools`, `POST /v1/tools/{tool_name}/credentials`.
- **Inputs & Outputs**: Inputs: `ToolCall(id, name, arguments)` JSON; optional per-tool API keys in credentials vault. Outputs: `ToolResult(tool_name, content, success, metadata)`.
- **UI Components**: `ToolCallCard.tsx`; `AgentsPanel.tsx` Launch Wizard tool checkboxes; tool credential configuration endpoints.
- **Backend Requirements**: `tools/__init__.py` (`37` tool modules, incl. `agent_tools.py`, `browser.py`/`browser_axtree.py`, `apply_patch.py`, `fx_macro.py`, `git_tool.py`, `http_request.py`, `repl.py`, `proactive_tools.py`), `tools/templates/builtin/*.toml` (`10` utility transform TOML tools: `base64_encode`, `date_info`, `hash_compute`, `json_transform`, `regex_extract`, `text_length`, `text_lower`, `text_reverse`, `text_upper`, `unit_convert`) & `loader.py`, `tools/_stubs.py` (`ToolExecutor`), `agents/tool_resolver.py`.
- **Business Logic**: `ToolRegistry` enforces JSON schema specs; `ToolExecutor` wraps capability checks, rate limiting, and taint policies; `apply_patch` / `file_read` / `file_write` enforce allowed-directory allowlists and sensitive-file checks.
- **Error Handling**: Optional tools fail imports cleanly at package load time; missing credentials surfaced via `GET /v1/tools/{name}/credentials/status`.
- **Edge Cases**: `LaunchWizard` in `Desktop/AgentsPanel.tsx` hardcodes 6 selectable tool IDs (`web_search`, `code_interpreter`, `file_read`, `shell_exec`, `browser`, `calculator`) rather than fetching the full 37+ tool catalog dynamically.
- **Dependencies**: Optional extras (Playwright/browser libs, Docker, search/weather/FX API keys).
- **Priority**: `P0`
- **Verification Status**: Verified (all `68` files in `src/openjarvis/tools/` inspected individually).

### `F032`: Skill System (`SKILL.md`/TOML), Dependency Validation & External Importers
- **Description**: Packages reusable multi-step tool workflows and prompt instructions as Skills (`20` built-in TOML skills), supporting workspace/user discovery, DAG cycle pruning, runtime execution, and importing from GitHub, Hermes, and OpenClaw formats.
- **User Workflows**: `jarvis skill list|run|import|remove`, `GET|POST|DELETE /v1/skills`, or automatic injection into `SystemPromptBuilder`.
- **Inputs & Outputs**: Inputs: `skill.toml` or `SKILL.md` directories, remote repo/format identifiers. Outputs: registered `SkillManifest` catalog, `SkillResult`, rendered XML/Markdown skill index.
- **UI Components**: `GET|POST|DELETE /v1/skills` API, `SystemPromptBuilder` prompt injection.
- **Backend Requirements**: `skills/manager.py`, `loader.py`, `parser.py`, `dependency.py`, `executor.py`, `importer.py`, `tool_adapter.py`, `sources/{github,hermes,openclaw}.py`.
- **Business Logic**: Precedence order loads workspace skills before user/built-in skills (first-seen wins); `_prune_dependency_cycles()` iteratively strips cyclic skills so discovery never crashes the whole runtime (`#781`); applies optimization overlays from `~/.openjarvis/learning/skills/`.
- **Error Handling**: `DependencyCycleError` isolates offending cyclic skills with warnings; `_NullToolExecutor` prevents crashes if executed prior to tool wiring.
- **Edge Cases**: `find_installed_paths` searches both directory name and parsed manifest name across multiple roots before recursive deletion.
- **Dependencies**: `skills/`, `ToolExecutor`, `EventBus`.
- **Priority**: `P1`
- **Verification Status**: Verified (`skills/manager.py`, `docs/architecture/skills.md`, `skills/data/*`).

### `F033`: Bidirectional Model Context Protocol (`MCPClient` & `MCPServer`)
- **Description**: Connects to external MCP servers (`stdio`, `SSE`, `streamable-http`) to import third-party tools via `mcp_adapter`, AND exposes OpenJarvis's own registered tools as an MCP server (`jarvis mcp` / internal `MCPServer`).
- **User Workflows**: Declare `[mcp.servers]` in `config.toml` -> `SystemBuilder` / `resolve_mcp_servers()` connects at boot and registers remote tools alongside native ones; or launch OpenJarvis as an MCP tool server for external clients.
- **Inputs & Outputs**: Inputs: MCP transport config (command/args/env or URL), JSON-RPC requests. Outputs: bridged `BaseTool` instances in `ToolRegistry` or JSON-RPC tool responses.
- **UI Components**: Configuration via `config.toml` (`resolve_mcp_servers`).
- **Backend Requirements**: `mcp/client.py`, `mcp/server.py`, `tools/mcp_adapter.py`, `core/config.py`, `rust/crates/openjarvis-mcp`.
- **Business Logic**: Adapts external MCP tool JSON schemas into OpenJarvis `ToolSpec` definitions; respects security/capability policies during execution.
- **Error Handling**: Connection timeouts or transport errors fail cleanly per-server without crashing core boot.
- **Edge Cases**: `jarvis serve` vs `SystemBuilder` may initialize MCP servers differently depending on entrypoint.
- **Dependencies**: `mcp` Python SDK / `httpx`.
- **Priority**: `P1`
- **Verification Status**: Verified (`mcp/client.py`, `mcp/server.py`, `core/config.py`, `system/builder.py`).

### `F034`: DAG Workflow Engine (`WorkflowGraph` & `WorkflowEngine`)
- **Description**: Composes and executes directed acyclic graphs of multi-step agent/tool nodes with dependency edges and shared context passing.
- **User Workflows**: Define/run multi-step workflows programmatically or via `jarvis workflow`.
- **Inputs & Outputs**: Inputs: `WorkflowGraph` nodes/edges + initial payload. Outputs: per-node execution outputs and topological run status.
- **UI Components**: CLI (`cli/workflow_cmd.py`).
- **Backend Requirements**: `workflow/engine.py`, `system/builder.py`, Rust `openjarvis-workflow`.
- **Business Logic**: Validates DAG acyclicity and schedules topological stages.
- **Error Handling**: Detects cycles and node execution failures.
- **Edge Cases**: Separate from ad-hoc `OrchestratorAgent` and `TaskScheduler`.
- **Dependencies**: `system/`, `agents/`.
- **Priority**: `P2`
- **Verification Status**: Verified (`workflow/{types,graph,builder,engine,loader}.py` and Rust `openjarvis-workflow/src/lib.rs` 498L with 3-color DFS + Kahn topological sort).

### `F035`: Cron & Interval Task Scheduler (`TaskScheduler`)
- **Description**: Persistent SQLite-backed cron and fixed-interval scheduler executing prompts via configured agents and logging each run's result.
- **User Workflows**: Manage schedules via `jarvis scheduler` or automated agent setups.
- **Inputs & Outputs**: Inputs: `id`, `prompt`, `schedule_type` (`cron`/`interval`), `schedule_value`, `context_mode` (`isolated`/etc.), `agent`, `tools`. Outputs: rows in `scheduled_tasks` & `task_run_logs` (`scheduler.db`).
- **UI Components**: CLI `cli/scheduler_cmd.py` (Managed Agents have separate scheduling in `agents/scheduler.py`).
- **Backend Requirements**: `scheduler/scheduler.py`, `scheduler/store.py`, `scheduler/tools.py`, Rust `openjarvis-scheduler` (`parse_cron_next`), `scheduler.db`.
- **Business Logic**: Polls due active tasks (`next_run <= now_iso`), executes configured agent, updates `last_run` / `next_run`, and writes success/error logs to `task_run_logs`.
- **Error Handling**: Records exception strings into `task_run_logs.error` while keeping scheduler loop running.
- **Edge Cases**: Coexists alongside `AgentScheduler` (which reads `managed_agents` in `agents.db` rather than `scheduler.db`).
- **Dependencies**: `scheduler.db`, active agents/engines.
- **Priority**: `P1`
- **Verification Status**: Verified (`scheduler/store.py`, `scheduler/scheduler.py`, `rust/crates/openjarvis-python/src/lib.rs`).

### `F036`: Isolated Execution Sandboxing (Docker & WASM)
- **Description**: Executes untrusted agent turns or shell/Python code inside isolated Docker containers (`--network none`, dedicated sandbox image) or WebAssembly modules (`WasmRunner`).
- **User Workflows**: Enable sandbox in `ToolsConfig` / `[security]` or instantiate `SandboxedAgent` (`ContainerRunner`).
- **Inputs & Outputs**: Inputs: code/commands or agent payload; `deploy/docker/Dockerfile.sandbox` image (`openjarvis-sandbox=true`). Outputs: isolated stdout/stderr/files respecting timeout and no-network constraints.
- **UI Components**: Config profiles / CLI.
- **Backend Requirements**: `sandbox/runner.py`, `sandbox/wasm_runner.py`, `tools/docker_shell_exec.py`, `tools/code_interpreter_docker.py`, `deploy/docker/Dockerfile.sandbox`.
- **Business Logic**: `ContainerRunner` executes `docker run --rm --network none` against `openjarvis.sandbox.entrypoint` inside a digest-pinned Python 3.12 + Node 22 container; `subprocess_sandbox.py` hardens host subprocess calls when Docker is not used.
- **Error Handling**: Enforces execution timeouts and explicit sandbox unavailability errors if Docker daemon is absent.
- **Edge Cases**: Rootless/container availability varies by user machine (Windows/macOS Desktop Docker vs Linux native).
- **Dependencies**: Docker Engine (for container sandbox) or WASM runtime deps.
- **Priority**: `P1`
- **Verification Status**: Verified (`deploy/docker/Dockerfile.sandbox`, `sandbox/runner.py`, `sandbox/wasm_runner.py`, `docs/architecture/agents.md`).

### `F037`: Standalone Agent-to-Agent (`A2AServer`) Protocol Server
- **Description**: Implements Google-style Agent-to-Agent (`A2A`) HTTP discovery and JSON-RPC 2.0 task lifecycle (`tasks/send`, `tasks/get`, `tasks/cancel`).
- **User Workflows**: Run `A2AServer` standalone so external A2A agents discover `GET /.well-known/agent.json` and submit tasks to `POST /a2a/tasks`.
- **Inputs & Outputs**: Inputs: JSON-RPC 2.0 `tasks/send|get|cancel` payloads. Outputs: `AgentCard` JSON and task status/artifact objects.
- **UI Components**: Headless API.
- **Backend Requirements**: `a2a/server.py`, `A2AConfig` (`core/config.py`), Rust `openjarvis-a2a`.
- **Business Logic**: Decouples inter-agent RPC from user-facing API; manages stateful tasks via `A2ATaskStore`.
- **Error Handling**: Standard JSON-RPC 2.0 error codes for invalid methods or missing task IDs.
- **Edge Cases**: Explicitly **unmounted** from `jarvis serve` (`core/config.py` `A2AConfig` docstring) and requires dedicated deployment if used.
- **Dependencies**: Starlette/FastAPI HTTP stack.
- **Priority**: `P2`
- **Verification Status**: Verified (`a2a/server.py`, `core/config.py`, `rust/crates/openjarvis-python/src/lib.rs`).

---

## 6. Channels, Gateway & Speech

### `F038`: 30-Adapter Messaging Channel Gateway & Webhooks
- **Description**: Bidirectional messaging integration across 30 platforms (Telegram, Discord, Slack HTTP + SocketMode daemon, WhatsApp Cloud + Baileys Node bridge, Sendblue iMessage/SMS, BlueBubbles, iMessage daemon, Twilio SMS, Signal, Matrix, Teams, Feishu, IRC, Mattermost, Google Chat, XMPP, Zulip, LINE, Viber, Messenger, Reddit, Mastodon, Twitter/X, Twitch, Nostr, Gmail, Email IMAP/SMTP, Webhook, WebChat).
- **User Workflows**: Configure channel tokens in `config.toml` -> run `jarvis serve` or `jarvis gateway` / `jarvis daemon` -> send messages to bot on external platform or route managed agents to channels -> use `/more` for paginated long responses; send messages programmatically via `POST /v1/channels/send`.
- **Inputs & Outputs**: Inputs: inbound webhooks (`/webhooks/twilio`, `/webhooks/bluebubbles`, `/webhooks/whatsapp`, `/webhooks/sendblue`), polling/socket events, or REST send requests. Outputs: outbound platform messages + `channel_sessions` persistence.
- **UI Components**: Channel binding tab in `AgentsPanel.tsx` / `AgentsPage.tsx`, Sendblue setup/verify/test routes.
- **Backend Requirements**: `channels/__init__.py` (30 modules), `channels/whatsapp_baileys_bridge/src/bridge.ts`, `daemon/gateway.py`, `server/channel_bridge.py`, `server/webhook_routes.py`, `server/session_store.py`.
- **Business Logic**: Normalizes inbound events into `ChannelMessage`; resolves managed-agent channel bindings (`agent_manager_routes.py`) or default assistant bridge (`channel_bridge.py`); chunks oversized replies into `pending_response` retrievable via `/more`.
- **Error Handling**: Webhook handlers fail closed when verification tokens/HMAC secrets are missing; Sendblue/WhatsApp routes expose `/health` and `/verify` diagnostics.
- **Edge Cases**: WhatsApp Baileys requires Node.js 22+ and QR pairing bridge (`bridge.ts`); macOS iMessage daemon is platform-locked.
- **Dependencies**: Platform tokens/webhooks, Node.js (for Baileys), `httpx`/websockets.
- **Priority**: `P1`
- **Verification Status**: Verified (all `38` files under `src/openjarvis/channels/` inspected individually: `20` pure HTTP/stdlib + daemons, `11` Python SDK adapters with lazy `ImportError`, `whatsapp_baileys_bridge/src/bridge.ts` Node JSON-lines bridge).

### `F039`: Voice I/O — Speech-to-Text (`Whisper`) & Text-to-Speech (`Cartesia`/`ElevenLabs`/Local)
- **Description**: Enables voice-driven chat (`jarvis chat --voice`, web `MicButton`), message read-aloud (`SpeakMessageButton`, `AudioPlayer`), and spoken morning digests.
- **User Workflows**: Click mic button in chat UI or run `jarvis chat --voice` -> audio sent to `POST /v1/speech/transcribe` -> reply synthesized via `POST /v1/speech/synthesize` -> played cleanly in browser (`authenticated-audio.ts`).
- **Inputs & Outputs**: Inputs: audio upload (`multipart`), text + optional voice/speed. Outputs: transcript text, audio binary stream, `GET /v1/speech/health`, `GET /v1/speech/tts/health`.
- **UI Components**: `MicButton.tsx`, `AudioPlayer.tsx`, `SpeakMessageButton.tsx`, `lib/tts.ts`, `lib/authenticated-audio.ts`.
- **Backend Requirements**: `speech/*`, `server/api_routes.py` (`speech_router`), `tools/text_to_speech.py`, `cli/_voice_chat.py`, Tauri `transcribe_audio` / `speech_health`.
- **Business Logic**: Resolves configured STT/TTS providers from `SpeechRegistry` & `TTSRegistry`; web client fetches synthesized audio with `Authorization: Bearer` headers rather than exposing tokens in `<audio src>` URLs (`authenticated-audio.ts`).
- **Error Handling**: Health endpoints detect uninstalled optional voice deps cleanly without breaking text server boot.
- **Edge Cases**: `api_routes.py` guards `python-multipart` / TTS initialization errors cleanly.
- **Dependencies**: Optional extras `speech-whisper`, `cartesia`, `elevenlabs`.
- **Priority**: `P2`
- **Verification Status**: Verified (all `13` files under `src/openjarvis/speech/` inspected: STT `FasterWhisperBackend`/`OpenAIWhisperBackend`/`DeepgramSpeechBackend`, TTS `CartesiaTTSBackend`/`ElevenLabsTTSBackend`/`KokoroTTSBackend`/`OpenAITTSBackend`, `voice_io.py`).

### `F040`: Real-Time Event Bus & WebSocket Event Bridge
- **Description**: In-process synchronous pub/sub `EventBus` broadcasting system lifecycle events (`TRACE_COMPLETE`, `MEMORY_STORE`, `SECURITY_SCAN`, `SECURITY_ALERT`, `SECURITY_BLOCK`, `TOOL_CALL_*`, `CAPABILITY_DENIED`, `RATE_LIMITED`, etc.) and bridging agent events to WebSocket clients.
- **User Workflows**: Subscribed automatically by `TraceStore`, `AuditLogger`, telemetry handlers, and UI `useAgentEvents` hook connecting to `WS /v1/agents/events`.
- **Inputs & Outputs**: Inputs: `EventBus.publish(event_type, data)`. Outputs: WebSocket JSON push frames to subscribed frontend clients.
- **UI Components**: `lib/useAgentEvents.ts`, live status indicators in Agents views.
- **Backend Requirements**: `core/events.py`, `server/ws_bridge.py`.
- **Business Logic**: `EventBus` isolates listener failures; `useAgentEvents.ts` authenticates over `openjarvis.auth.v1` WebSocket subprotocol.
- **Error Handling**: Handles client disconnects cleanly without leaking bus subscribers.
- **Edge Cases**: `EventBus` is synchronous in-process, so blocking subscribers can delay callers unless offloaded cleanly.
- **Dependencies**: `core/events.py`, WebSockets.
- **Priority**: `P1`
- **Verification Status**: Verified (`core/events.py`, `server/ws_bridge.py`, `useAgentEvents.ts`).

---

## 7. Security, Privacy & Auditing

### `F041`: API Key Bearer Authentication, WebSocket Subprotocol Auth & Bind-Safety Guard
- **Description**: Protects server endpoints with `oj_sk_` API keys while preserving frictionless keyless ergonomics strictly on loopback (`127.0.0.1`/`localhost`) and failing startup if exposed to non-loopback interfaces without auth.
- **User Workflows**: Generate key via `jarvis auth generate-key`; set `OPENJARVIS_API_KEY` or `[server.auth].api_key`; connect browsers via `Authorization` HTTP headers and `Sec-WebSocket-Protocol` (`openjarvis.auth.v1` + `openjarvis.key.b64url.<...>`).
- **Inputs & Outputs**: Inputs: HTTP `Authorization: Bearer ...` or WS subprotocols. Outputs: 401/403 HTTP rejections or allowed request execution.
- **UI Components**: `api.ts` (`authHeaders`), `useAgentEvents.ts`, `authenticated-audio.ts`.
- **Backend Requirements**: `server/auth_middleware.py`, `cli/auth_cmd.py`, `cli/serve.py`, `server/app.py`, `deploy/systemd`, `deploy/windows/jarvis-service.ps1`, `deploy/docker/docker-compose.yml`.
- **Business Logic**: Exempts `/health`, `/` SPA static files, and `/webhooks/*`; rejects legacy `?token=` WebSocket URLs (`CHANGELOG.md`); strips wildcard `*` from CORS (`app.py`).
- **Error Handling**: `check_bind_safety()` aborts server launch immediately on unauthenticated non-loopback bindings (`0.0.0.0`).
- **Edge Cases**: `Sec-WebSocket-Protocol` base64url encoding is syntax-safe encoding, not encryption — requires `wss://` over untrusted networks.
- **Dependencies**: `AuthMiddleware`, `CORSMiddleware`, `SecurityHeadersMiddleware`.
- **Priority**: `P0`
- **Verification Status**: Verified (`auth_middleware.py`, `app.py`, `cli/auth_cmd.py`, `api.ts`, `CHANGELOG.md`).

### `F042`: Input/Output Guardrails (`SecretScanner`, `PIIScanner`, `InjectionScanner`)
- **Description**: Scans prompts, model outputs, and inputs across security profiles (`personal`, `shared`, `server`) for leaked API keys/secrets, PII, and prompt injections, reacting with `WARN`, `REDACT`, or `BLOCK`.
- **User Workflows**: Configured under `[security]`; also testable directly via `GET /v1/security/scan`.
- **Inputs & Outputs**: Inputs: text messages / completion responses. Outputs: `ScanResult` findings, masked text (`REDACT`), `EventType.SECURITY_ALERT` / `SECURITY_BLOCK` events, or `SecurityBlockError`.
- **UI Components**: `SystemPanel.tsx`, `/v1/security/scan`.
- **Backend Requirements**: `security/guardrails.py`, `security/scanner.py`, `security/injection_scanner.py`, `security/runtime.py`, `security/types.py`, Rust parity crates (`PyGuardrailsEngine`, `PySecretScanner`, `PyPIIScanner`, `PyInjectionScanner`).
- **Business Logic**: `GuardrailsEngine` wraps `InferenceEngine`, scans input synchronously prior to inference, preserves image attachments when redacting messages, and scans streamed output post-hoc to emit alerts (cannot un-yield streamed tokens).
- **Error Handling**: Raises `SecurityBlockError` in `BLOCK` mode.
- **Edge Cases**: **Critical Bypass**: Web streaming path (`server/cloud_router.py` `stream_cloud` / `stream_local`) bypasses `GuardrailsEngine` completely.
- **Dependencies**: `EventBus`, `AuditLogger`.
- **Priority**: `P0`
- **Verification Status**: Verified (`security/guardrails.py`, `security/runtime.py`, `core/config.py`, `rust/crates/openjarvis-python/src/lib.rs`).

### `F043`: Tool Capability Policy, Rate Limiting, Taint Control & File Allowlists
- **Description**: Fine-grained runtime authorization limiting which of 10 capabilities (`CapabilityPolicy`) an agent/tool may invoke, throttling call frequency (`RateLimiter`), blocking tainted data sinks (`taint.py`), and protecting sensitive OS/secret paths (`file_policy.py`, `credential_stripper.py`).
- **User Workflows**: Automatic enforcement whenever tools execute via `ToolExecutor` or configured `[security]` profiles (`personal`/`shared`/`server`).
- **Inputs & Outputs**: Inputs: tool name, arguments, agent identity, destination path/URL, rate buckets. Outputs: pass or `CAPABILITY_DENIED` / `RATE_LIMITED` events + refusal result.
- **UI Components**: `AgentsPanel` Launch Wizard / security settings.
- **Backend Requirements**: `security/capabilities.py`, `rate_limiter.py`, `taint.py`, `file_policy.py`, `file_utils.py`, `credential_stripper.py`, Rust `openjarvis-security`.
- **Business Logic**: Enforces canonical capability floors per built-in tool plus `_default` wildcard rules; `secure_create()` locks DB and credential files (`credentials.toml`) to `0o600`; `SINK_POLICY` blocks tainted external inputs from reaching dangerous sinks.
- **Error Handling**: Publishes structured events to `AuditLogger` and returns safe denial messages to agent loop.
- **Edge Cases**: Tested cross-platform on Windows + Linux in CI (`test_capabilities.py`, `test_file_policy.py`, `test_allowed_dirs_config.py`).
- **Dependencies**: `ToolExecutor`, `EventBus`.
- **Priority**: `P0`
- **Verification Status**: Verified (`security/runtime.py`, `taint.py`, `capabilities.py`, `core/credentials.py`, CI `ci.yml`).

### `F044`: Tamper-Evident Merkle Security Audit Log (`AuditLogger`)
- **Description**: Records every security scan, alert, block, capability denial, rate limit, and tool completion in SQLite (`audit.db`) linked via a SHA-256 hash chain (`row_hash` & `prev_hash`).
- **User Workflows**: Automatic event-bus logging; security operators inspect `audit.db` and verify chain integrity.
- **Inputs & Outputs**: Inputs: `SecurityEvent` or bus events. Outputs: chained rows in `security_events` table inside `0o600` `audit.db`.
- **UI Components**: `GET /v1/security/scan` & Logs/Admin inspection.
- **Backend Requirements**: `security/audit.py`, `EventBus`, Rust `PyAuditLogger`.
- **Business Logic**: Thread-locked (`_db_lock`, 30s `busy_timeout`), auto-migrates pre-Merkle schemas via `ALTER TABLE`, computes cumulative `row_hash` linking each row to `prev_hash`.
- **Error Handling**: Locks file permissions via `secure_create` and catches serialization edge cases.
- **Edge Cases**: Audit completeness relies on callers firing `EventBus` events or invoking `GuardrailsEngine`.
- **Dependencies**: `audit.db`, `EventBus`.
- **Priority**: `P1`
- **Verification Status**: Verified (`security/audit.py`, `rust/crates/openjarvis-python/src/lib.rs`).

### `F045`: SSRF Protection & Ed25519 Supply-Chain Manifest Signing
- **Description**: Validates outbound HTTP URLs against loopback/private/CGNAT/link-local/metadata/disguised IPv4/embedded-IPv6 targets with fail-closed DNS, and signs/verifies agent/skill manifests with Ed25519 keys.
- **User Workflows**: Automatic SSRF validation on `http_request` / `browser` / webhook targets (`ssrf.py`); sign/verify manifests via `security/signing.py`.
- **Inputs & Outputs**: Inputs: target URL (`check_ssrf`), or payload + Ed25519 keys (`sign_b64`/`verify_b64`). Outputs: rejection reason or boolean verification.
- **UI Components**: None (backend enforcement).
- **Backend Requirements**: `security/ssrf.py`, `security/signing.py`, Rust `openjarvis_rust.check_ssrf` / `openjarvis-security`.
- **Business Logic**: Fail-closed DNS policy unless `OPENJARVIS_SSRF_FAIL_OPEN=1`; `signing.py` requires optional `cryptography` (`--extra security-signing`) and uses raw 32B/64B Ed25519 keys (or base64 files).
- **Error Handling**: Clear `ImportError` prompt pointing to `uv sync --extra security-signing` if `cryptography` is absent.
- **Edge Cases**: `test_ssrf.py` validates Windows + Linux IP/DNS edge cases in CI.
- **Dependencies**: Rust `openjarvis-security` or Python `ipaddress`/`socket`, optional `cryptography`.
- **Priority**: `P1`
- **Verification Status**: Verified (`security/ssrf.py`, `security/signing.py`, `openjarvis-python/src/lib.rs`).

### `F046`: Host Privacy & Application Data-Boundary Scanner (`jarvis scan`)
- **Description**: Two-mode diagnostic CLI: (1) host environment privacy scanner (FileVault, MDM enrollment, iCloud sync, cloud sync daemons, remote access tools, open localhost ports), and (2) `--data-boundaries` static audit of OpenJarvis config/credentials/permissions without reading private user content.
- **User Workflows**: Run `jarvis scan` (or `--quick`, `--json`), or `jarvis scan --data-boundaries --strict` during setup/CI.
- **Inputs & Outputs**: Inputs: OS environment + loaded config metadata. Outputs: Rich diagnostic table or JSON report (`fail`/`warn`/`info` verdict), exit code 1 under `--strict`.
- **UI Components**: CLI Rich tables (`cli/scan_cmd.py`), `jarvis init` quick privacy check, `/v1/security/scan`.
- **Backend Requirements**: `cli/scan_cmd.py`, `security/data_boundary_audit.py`.
- **Business Logic**: `--data-boundaries` bootstraps in CLI *before* normal config imports (`_DATA_BOUNDARY_BOOTSTRAP`) so malformed `$OPENJARVIS_HOME` can be reported as a structured finding instead of crashing; redacts absolute user paths unless `--show-paths` is passed and skips update checks so no outbound network call occurs.
- **Error Handling**: Unavailable OS tools (`fdesetup`, `profiles`) become `"skip"` results cleanly.
- **Edge Cases**: Host scanner checks vary intentionally by `darwin` / `linux` / cross-platform.
- **Dependencies**: None (zero extra deps).
- **Priority**: `P1`
- **Verification Status**: Verified (`cli/scan_cmd.py`, `cli/__init__.py`, `security/data_boundary_audit.py`).

---

## 8. Telemetry, Learning, Evals, Mining & Operations

### `F047`: Multi-Rail Energy, FLOPs, Token & Trace Observability
- **Description**: Captures per-request GPU/CPU/DRAM/Apple Neural Engine (`ane`)/`soc` energy, power, inter-token latency percentiles (`mean`, `median`, `p90`, `p95`, `p99`, `std`), estimated FLOPs, and step-by-step agent traces.
- **User Workflows**: View `GET /v1/telemetry/stats|energy`, `GET /metrics` (Prometheus), `GET /v1/traces*`, `jarvis telemetry`, or open `Dashboard/TraceDebugger.tsx` / `Desktop/TraceDebugger.tsx`.
- **Inputs & Outputs**: Inputs: inference events from `InstrumentedEngine` and hardware energy samplers; agent `TraceStep` events. Outputs: rows in `telemetry.db` and FTS5-indexed `traces.db`, Prometheus metrics text.
- **UI Components**: `Dashboard/TraceDebugger.tsx`, `Desktop/TraceDebugger.tsx`, `Desktop/EnergyDashboard.tsx`, `XRayFooter.tsx`.
- **Backend Requirements**: `telemetry/store.py`, `telemetry/energy_*.py`, `telemetry/instrumented_engine.py`, `traces/store.py`, `traces/collector.py`, `traces/analyzer.py`, `server/api_routes.py`.
- **Business Logic**: Records `energy_basis` (`"soc"` on Apple Silicon using `zeus-apple-silicon` IOReport, `"gpu"` on NVIDIA/AMD); excludes `allow_energy_estimates` TDP approximations from masquerading as measured hardware readings (`CHANGELOG.md`); `TraceStore` encodes raw `bytes` (e.g., Gemini `thought_signature`) as base64.
- **Error Handling**: External-content FTS5 delete/update triggers prevent `traces_fts` corruption if operators prune rows manually (`traces/store.py`).
- **Edge Cases**: Historical `telemetry/energy_apple.py` previously imported a non-existent `zeus.device.soc.apple.AppleSiliconMonitor` and silently used CPU-time models before migrating to `zeus-apple-silicon`.
- **Dependencies**: `telemetry.db`, `traces.db`, optional `nvidia-ml-py` / `zeus-apple-silicon`.
- **Priority**: `P1`
- **Verification Status**: Verified (`telemetry/store.py`, `traces/store.py`, `CHANGELOG.md`, `Desktop/TraceDebugger.tsx`).

### `F048`: Closed-Loop Trace -> Mine -> Evolve -> Fine-Tune Learning Orchestrator
- **Description**: Automatically mines high-feedback execution traces (`min_quality >= 0.7`) into SFT, routing, and agent-config datasets, evolves optimal agent TOML presets (`AgentConfigEvolver`), optionally runs LoRA fine-tuning, and gates acceptance via an evaluation callback.
- **User Workflows**: Trigger via CLI/API (`POST /v1/managed-agents/{id}/learning/run`, `SystemBuilder` scheduler) and inspect via `GET /v1/learning/stats|policy` or `Desktop/AgentsPanel` Learning tab.
- **Inputs & Outputs**: Inputs: `traces.db`, `min_quality`, `min_improvement` (0.02), optional `LoRATrainingConfig`. Outputs: evolved agent configs, LoRA adapter artifacts (if `torch` + `peft` installed and `>= min_sft_pairs`), `agent_learning_log` entries.
- **UI Components**: `AgentsPanel.tsx` / `AgentsPage.tsx` learning log & "Run Learning" button; `LearningCurve.tsx`.
- **Backend Requirements**: `learning/learning_orchestrator.py`, `learning/training/data.py`, `learning/training/lora.py`, `learning/agents/agent_evolver.py`, `traces/store.py`.
- **Business Logic**: Runs skill auto-optimization independently first (even when SFT pairs = 0); rolls back/rejects updates if post-learning eval score gain falls below `min_improvement`; without `eval_fn`, accepts evolved config unconditionally.
- **Error Handling**: Gracefully skips LoRA step with structured reason if `torch` or `peft` is unavailable.
- **Edge Cases**: `min_sft_pairs` defaults to 10; LoRA fallback model defaults to `Qwen/Qwen3-0.6B`.
- **Dependencies**: `traces.db`, optional `learning` extra (`torch`, `peft`, `transformers`).
- **Priority**: `P1`
- **Verification Status**: Verified (`learning/learning_orchestrator.py`, `agent_manager_routes.py`, `Desktop/AgentsPanel.tsx`).

### `F049`: Multi-Objective LLM Configuration Optimization & Spec Search
- **Description**: LLM-driven closed-loop hyperparameter/recipe search over accuracy, latency, cost, and energy Pareto frontiers (`OptimizationEngine`, Spec Search), persisted in `optimize.db`.
- **User Workflows**: Run `jarvis optimize run -c <toml> -b <bench> -t 20`, inspect runs via `GET /v1/optimize/runs*` or CLI `list`/`export`; export winning TOML recipe.
- **Inputs & Outputs**: Inputs: search space TOML, objectives, optimizer model (`claude-sonnet-4-6` default), benchmark(s). Outputs: trial records, failure mode analyses, Pareto frontier IDs in `optimize.db`, exported recipe TOML.
- **UI Components**: CLI `jarvis optimize`, REST `/v1/optimize/runs*`.
- **Backend Requirements**: `learning/optimize/*`, `learning/spec_search/*`, `cli/optimize_cmd.py`, `server/api_routes.py`, `optimize.db`.
- **Business Logic**: Supports both single-benchmark and `MultiBenchTrialRunner` weighted evaluation; extracts structured per-sample failure modes (`TrialFeedback`) to propose next candidate configurations.
- **Error Handling**: Handles missing DB or unknown run ID cleanly; `OptimizationStore` migrates schema columns forward idempotently.
- **Edge Cases**: **Verified CLI vs Library Mismatch**: `src/openjarvis/learning/optimize/personal/{synthesizer,dataset,scorer}.py` and `tests/learning/test_personal_synthesizer.py` (`29` tests) implement personal trace benchmark synthesis, but `cli/optimize_cmd.py:419,428` still prints `"Personal optimization is not yet fully implemented"` instead of wiring them.
- **Dependencies**: `optimize.db`, optimizer LLM API key, `evals` framework.
- **Priority**: `P1`
- **Verification Status**: Verified (`cli/optimize_cmd.py`, `learning/optimize/store.py`, `learning/spec_search/orchestrator.py`).

### `F050`: Skill Prompt & Few-Shot Self-Optimization (`DSPy`/`GEPA`)
- **Description**: Optimizes per-skill descriptions and few-shot exemplars from historical skill-tagged traces using DSPy or GEPA policies, writing non-destructive overlay files loaded by `SkillManager`.
- **User Workflows**: Run `jarvis optimize skills --policy dspy --min-traces 20` (supports `--dry-run`) or enable `[learning.skills] auto_optimize = true`.
- **Inputs & Outputs**: Inputs: `traces.db`, `SkillManager` catalog, policy (`dspy`|`gepa`). Outputs: optimization overlays under `~/.openjarvis/learning/skills/`.
- **UI Components**: `Desktop/LearningCurve.tsx` displays `icl_example_count` and `discovered_skills_count`.
- **Backend Requirements**: `learning/agents/skill_optimizer.py`, `cli/optimize_cmd.py`, `skills/overlay.py`, `skills/manager.py`.
- **Business Logic**: Buckets traces by skill tag, skips skills below `min_traces`, disables `DiskCache` caching in DSPy prior to execution (documented in `.github/security/README.md` because of advisory exception boundary).
- **Error Handling**: Warns and skips cleanly if no trace store or skill traces exist.
- **Edge Cases**: Waiver validity in CI explicitly depends on keeping `DiskCache` disabled in the DSPy optimizer (`security/README.md`).
- **Dependencies**: `dspy` (`learning` extra), `traces.db`.
- **Priority**: `P2`
- **Verification Status**: Verified (`cli/optimize_cmd.py`, `skills/manager.py`, `learning/learning_orchestrator.py`, `.github/security/README.md`).

### `F051`: Comprehensive Evaluation & Cross-Framework Benchmarking Suite
- **Description**: Parallel and sequential (lifelong episode) benchmark evaluation harness (`openjarvis-eval` / `jarvis eval`) covering 42 datasets, 39 scorers, multi-turn `TaskEnvironment`s, telemetry/rail efficiency reporting (`IPW`/`IPJ`), external framework runners (`Hermes`, `OpenClaw`, `TerminalBench Native`), LLM-judge reparsing, and comparison report generation.
- **User Workflows**: Run `openjarvis-eval run -b supergpqa -m ...` or `-c suite.toml`; run `openjarvis-eval reparse`, `report`, `list`; view `/comparison`.
- **Inputs & Outputs**: Inputs: dataset config, backend (`jarvis-direct`, `jarvis-agent`, `hermes`, `openclaw`, `terminalbench-native`), `max_samples`, tracker keys (`wandb`, Google Sheets). Outputs: `.jsonl` sample traces + `.summary.json` (with per-rail energy, continuous score thresholds, and `table_gen` schema).
- **UI Components**: CLI `openjarvis-eval` / `jarvis eval` / `jarvis bench`; HTTP `/comparison` (`comparison.py`).
- **Backend Requirements**: `src/openjarvis/evals/*` (319 files across `core`, `datasets`, `scorers`, `backends`, `environments`, `execution`, `comparison`, `trackers`, `configs`), `cli/eval_cmd.py`.
- **Business Logic**: Auto-detects `iter_episodes()` overrides for lifelong sequential benchmarks; strips `<think>` tags cleanly; `reparse` re-scores failed samples from saved metadata without re-running expensive LLM inference.
- **Error Handling**: Records per-sample error fields without halting parallel `ThreadPoolExecutor` runs.
- **Edge Cases**: `cli/eval_cmd.py` hardcodes a subset (`KNOWN_BENCHMARKS`: 20 entries) compared to `evals/cli.py` (`BENCHMARKS`: 40+ entries) when `--extra evals` is not installed.
- **Dependencies**: `datasets`, Docker (TerminalBench), Node.js (OpenClaw), optional `wandb`/`gspread`.
- **Priority**: `P1`
- **Verification Status**: Verified (all `319` files under `src/openjarvis/evals/` inspected individually: `42` dataset modules, `39` scorer modules, `171` TOML configs across `29` benchmarks, `execution/`, `environments/`, `comparison/`, `trackers/`, `tests/`).

### `F052`: Pearl Decentralized Compute Mining Sidecar Integration
- **Description**: Manages external Pearl decentralized inference mining containers/processes (`vllm-pearl`, `cpu-pearl`, `apple-mps-pearl`), discovers running `vllm-pearl-mining` sidecar engines for OpenJarvis queries, parses Prometheus mining metrics, validates Pearl-quantized Hugging Face model artifacts, and records mining stats in `telemetry.db`.
- **User Workflows**: Run `jarvis mine start|stop|status|logs|inspect-artifact|attach` (or `jarvis pearl`), verify Hugging Face safetensors + Gemma4 processor configs + Pearl `quantization_method`.
- **Inputs & Outputs**: Inputs: provider (`auto` detects Apple MPS / NVIDIA Linux / CPU), wallet address, HF model ID or local path, sidecar endpoints. Outputs: sidecar JSON (`SIDECAR_PATH`), Prometheus gateway stats (`shares_submitted/accepted`, `hashrate`), `mining_stats` rows in `telemetry.db`.
- **UI Components**: CLI `jarvis mine` & `jarvis pearl`.
- **Backend Requirements**: `mining/*`, `cli/mine_cmd.py`, `engine/_discovery.py`, `telemetry/store.py`.
- **Business Logic**: `_discovery.py` inspects the live sidecar file to register `vllm-pearl-mining` dynamically as an OpenAI-compatible engine; `inspect_artifact` verifies `quant_method == "pearl"`, config/tokenizer metadata, weight extensions, and `Gemma4` processor metadata.
- **Error Handling**: Refuses unauthenticated HF models unless `HF_TOKEN` env var is set; `-f` live log follow notes `"not implemented in v1"` and prints tail cleanly.
- **Edge Cases**: Only single container name `openjarvis-pearl-miner` managed via Docker SDK.
- **Dependencies**: `docker` Python SDK, Hugging Face API, Pearl container images.
- **Priority**: `P2`
- **Verification Status**: Verified (all `16` files in `src/openjarvis/mining/` incl. `apple_mps_pearl.py`, `cpu_pearl.py`, `vllm_pearl.py`, `_docker.py`, `_miner_loop_main.py`, `_mps_miner_loop_main.py` inspected).

### `F053`: Unified CLI (`jarvis`), Daemon Control & Diagnostics (`doctor`)
- **Description**: Click-based CLI consolidating 44 registered commands/aliases (`init`, `ask`, `chat`, `serve`, `start`/`stop`/`restart`/`status`, `doctor`, `model`, `memory`, `agents`, `operators`, `skill`, `tool`, `registry`, `config`, `connect`, `digest`, `research`/`deep-research-setup`, `scan`, `telemetry`, `bench`, `eval`, `optimize`, `feedback`, `channel`/`channels`, `gateway`, `gui`, `vault`, `add`, `compose`, `host`, `quickstart`, `self-update`, `workflow`, `scheduler`, `mine`, `pearl`, `auth`, `tunnel`, `_bootstrap`).
- **User Workflows**: Interact with assistant, start/stop background daemon (`server/daemon.py`), inspect diagnostics (`jarvis doctor`), manage secrets (`vault`), open desktop GUI (`gui`).
- **Inputs & Outputs**: CLI flags/subcommands -> Rich console tables, JSON (`--json`), or daemon PID/state persistence.
- **UI Components**: Terminal Rich CLI (`cli/`).
- **Backend Requirements**: `cli/__init__.py`, `daemon_cmd.py`, `server/daemon.py` (`DaemonServer` only registers daemon state after Uvicorn opens socket), `doctor_cmd.py`, `gui_cmd.py`.
- **Business Logic**: Windows `main()` explicitly reconfigures `stdout`/`stderr` to UTF-8 (`errors="replace"`) preventing cp9xx crashes (`#293`); background thread checks PyPI updates off critical path unless `--quiet`, `--research`, or `scan --data-boundaries`.
- **Error Handling**: `DaemonServer` closes listener cleanly and removes pending PID entry on startup failure without clobbering another running daemon's state (`#daemon.py`).
- **Edge Cases**: `_DATA_BOUNDARY_BOOTSTRAP` inspects `sys.argv` manually before loading Click modules so config failures remain diagnosable.
- **Dependencies**: `click`, `rich`, `uvicorn`.
- **Priority**: `P0`
- **Verification Status**: Verified (all `59` files in `src/openjarvis/cli/` and `4` in `daemon/` inspected).

### `F054`: Multi-Target Container, OS Service & One-Liner Deployment Automation
- **Description**: Production-hardened multi-stage Docker images (CPU, NVIDIA CUDA 12.4, AMD ROCm, offline Sandbox), Docker Compose + Ollama stack, Linux `systemd` hardened unit, macOS `launchd` plist, native Windows PowerShell installer + Task Scheduler service, UNIX `install.sh` (Linux/macOS/WSL2), Render config, and automated CI security/release gates.
- **User Workflows**: Run `curl ... install.sh | bash` (UNIX/WSL2) or `irm ... install.ps1 | iex` (Windows), or `docker compose up`, or install systemd/launchd/Scheduled Task service.
- **Inputs & Outputs**: Env vars (`OPENJARVIS_API_KEY`, `OLLAMA_HOST`, `OPENJARVIS_HOME`, `OPENJARVIS_SKIP_SERVICE`). Outputs: isolated `.venv` + `openjarvis_rust` extension, system service registration, running unprivileged server on port 8000.
- **UI Components**: Terminal installers & OS service tooling.
- **Backend Requirements**: `deploy/*`, `scripts/install/*`, `.github/workflows/{ci,desktop,docker-validation,installer-integration,pypi-publish,security-sast}.yml`.
- **Business Logic**: Pinned base image digests across Dockerfiles (`#563`), frozen `uv export` hash-verified installs (`#567`), unprivileged container user UID `10001` (`#565`), fail-closed API key guards across `systemd`, Compose, and `jarvis-service.ps1`, Windows PATH registry expansion for `%LOCALAPPDATA%` (`#868` / `install.ps1`).
- **Error Handling**: `install.sh` refuses Git Bash/MSYS2/Cygwin & root; `install.ps1` throws terminating error rather than `exit` so `irm | iex` keeps user PowerShell session open (`#868`) and checks elevation before prompting for Scheduled Task creation.
- **Edge Cases**: `pypi-publish.yml` enforces strict `< 20 MiB` wheel/sdist budget (must exclude desktop binaries).
- **Dependencies**: `uv`, `git`, Rust toolchain (`1.89+` or `msvc`), optional Docker/Ollama.
- **Priority**: `P0`
- **Verification Status**: Verified (`deploy/docker/Dockerfile*`, `docker-compose.yml`, `systemd`, `launchd`, `deploy/windows/*`, `scripts/install/install.sh`, `.github/workflows/*`).
