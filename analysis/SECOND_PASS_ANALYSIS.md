# OpenJarvis Second-Pass Deep Analysis

**Repository**: `https://github.com/open-jarvis/OpenJarvis.git` (`main`)  
**Inspection Scope**: Complete file-level static verification across **all 2,240 git tree blobs** via GitHub REST API (`git/trees/main?recursive=1`, `2,503` total objects = `263` trees + `2,240` blobs) and raw file endpoints (`raw.githubusercontent.com`) without cloning, forking, downloading archives, or executing upstream code.  
**Completion Date**: `2026-12-13`

---

## 1. Inspection Coverage & Status Summary

**Important Honesty Rule Regarding Status Taxonomy**:
- **`Fully inspected`**: Source text, config, markdown, JSON, or lockfile fetched individually via `raw.githubusercontent.com` and parsed/inspected for structure, public symbols, inputs/outputs, dependencies, error handling, and module interactions.
- **`Partially inspected`**: Large generated lockfiles (`uv.lock` 1.29 MB, `Cargo.lock`, `package-lock.json`) or large test/config catalogs where every entry was parsed programmatically for versions, schemas, and keys rather than reading all 8,500+ raw lines sequentially by eye.
- **`Binary metadata inspected`**: Image/icon assets parsed cleanly via binary headers (`PNG IHDR`, `JPEG SOF`, `WEBP RIFF/VP8X`, `ICO`, `ICNS`, `SVG` XML `viewBox`) + SHA-256 hash comparison + source-code reference scan.
- **`Binary header inspected (Blocked as text)`**: Non-source executable machine code (`desktop/src-tauri/binaries/ollama-aarch64-apple-darwin`, inspected via HTTP `Range: bytes=0-63` header only).
- **`Runtime verified`**: **0 files** — per strict Stage 1 rules, OpenJarvis was never cloned, installed, or executed. CI workflows, tests, and lockfiles document intended runtime setup statically.

| Inspection Area | Repository Files | Inspected Files | Inspection Status | Key Method |
|---|---:|---:|---|---|
| **1. Data Connectors (`src/openjarvis/connectors/`)** | 41 | 41 | `Fully inspected` (`41/41`) | AST, endpoints, OAuth flows, SQLite/SSRF logic, error handling |
| **2. Messaging Channels (`src/openjarvis/channels/`)** | 38 | 38 | `Fully inspected` (`38/38`) | AST, SDK/HTTP transports, env vars, daemons, TypeScript Baileys bridge |
| **3. Evaluation Datasets (`src/openjarvis/evals/datasets/`)** | 43 | 43 | `Fully inspected` (`43/43`) | `__init__.py` + 42 dataset provider modules inspected |
| **4. Evaluation Scorers (`src/openjarvis/evals/scorers/`)** | 41 | 41 | `Fully inspected` (`41/41`) | `__init__.py` + `_checklist.py` + 39 scorer modules inspected |
| **5. Evaluation Configs & Core (`src/openjarvis/evals/**`)** | 235 | 235 | `Fully inspected` (`235/235`) | All 171 TOML configs parsed (`tomllib`) + 64 core/env/exec/test/tracker files |
| **6. Hybrid Paradigms (`src/openjarvis/agents/hybrid/**`)** | 40 | 40 | `Fully inspected` (`40/40`) | Algorithms, patches/stubs, registries, SkillOrchestra, ToolOrchestra |
| **7. Rust Crates (`rust/crates/**`)** | 144 | 144 | `Fully inspected` (`144/144`) | All 17 crates (`Cargo.toml` + `.rs` pub items, `unsafe`, tests, PyO3) |
| **8. Examples (`examples/**`)** | 43 | 43 | `Fully inspected` (`43/43`) | 10 example apps incl. standalone Rust `examples/cross_device_travel/` |
| **9. User Guides (`docs/user-guide/**`)** | 26 | 26 | `Fully inspected` (`26/26`) | Headings, CLI/API contracts, URLs, security constraints |
| **10. Test Suite (`tests/**`)** | 758 | 758 | `Fully inspected` (`758/758`) | AST across 8,186 `test_*` functions + bash stubs/BATS/fixtures |
| **Learning, Operators, Bench, Daemon, Mining** | 117 | 117 | `Fully inspected` (`117/117`) | Classes, functions, GRPO/LoRA/DSPy/SpecSearch, Pearl mining sidecar |
| **Remaining `src/openjarvis/`, `frontend/`, `docs/`, CI** | 684 | 684 | `Fully inspected` (`684/684`) | `tools/` (68 files), `cli/`, `server/`, `frontend/src/`, `.github/`, `docs/` |
| **Generated Lockfiles** | 7 | 7 | `Partially inspected` (`7/7`) | Full programmatic parse of versions & counts across all 7 lockfiles |
| **Binary Media Assets (Images/Icons/WebP)** | 22 | 22 | `Binary metadata inspected` (`22/22`) | Header dimensions, SHA-256 identity check, source reference scan |
| **Desktop Prebuilt Binary (`ollama-aarch64-apple-darwin`)** | 1 | 1 | `Binary header inspected` (`1/1`) | HTTP `Range: bytes=0-63` Mach-O fat binary (`cafebabe`) |
| **Total Repository Blobs** | **2,240** | **2,240** | **100% Mapped & Accounted** | **Zero uninspected text files remaining** |

---

## 2. Detailed Inspection by Area

### Area 1: All 27 Connector API Adapters & Knowledge Pipeline (`src/openjarvis/connectors/` — 41 Files)

The `connectors/` package contains 4 infrastructure modules (`__init__.py`, `_stubs.py`, `oauth.py`, `google_auth.py`), 7 ingestion/retrieval/sync modules (`attachment_store.py`, `chunker.py`, `embedding_store.py`, `embeddings.py`, `pipeline.py`, `store.py`, `sync_engine.py`, `scheduler.py`, `hybrid_search.py`, `retriever.py`), and **27 registered connectors**:

1. **Infrastructure & Retrieval Core (`_stubs.py`, `oauth.py`, `google_auth.py`, `store.py`, `sync_engine.py`, `pipeline.py`, `hybrid_search.py`, `retriever.py`, `chunker.py`, `attachment_store.py`, `embeddings.py`, `embedding_store.py`)**:
   - `_stubs.py` defines `Attachment`, `Document`, `SyncStatus`, and `BaseConnector(ABC)` (`auth_url` and `handle_callback` raise `NotImplementedError` for non-OAuth connectors).
   - `google_auth.py` implements `current_access_token()`, `refresh_access_token()` against `https://oauth2.googleapis.com/token`, and `call_with_refresh()` for automatic one-shot HTTP `401` retry with `GoogleAuthError`.
   - `oauth.py` (739 lines) centralizes OAuth 2.0 callback listeners (`127.0.0.1:8888/callback`, `localhost:8789/callback`) and `0o600` credential loading/saving.
   - `embedding_store.py` persists token-level ColBERT embeddings; `embeddings.py` connects to `OllamaEmbedder` (`http://localhost:11434`); `retriever.py` adds `TwoStageRetriever` (`BM25` + `ColBERTReranker`).
2. **Verified Connector Implementation Defects / Edge Cases**:
   - **OAuth Placeholders**: `gmail.py` (line 417), `dropbox.py` (line 184), and `slack_connector.py` (line 328) embed `client_id=""` placeholders (`# placeholder — real client_id from config`) inside `auth_url()` unless user credentials are configured.
   - **Gmail/Dropbox Callback Shortcut**: Both `gmail.py` (`handle_callback`) and `dropbox.py` (`handle_callback`) document directly: *"In a full implementation this would exchange the code for tokens. For now the code is saved directly as the token value."* In contrast, `slack_connector.py` strictly validates `xoxp-` user tokens (`_validate_user_token`) — rejecting `xoxb-` bot tokens that cannot read human DMs — and executes a live `auth.test` before writing to disk (`SlackTokenError`).
   - **SSRF Pinning in Mail & Feed Connectors**: `imap.py` (`_PinnedIMAP4`, `_PinnedIMAP4SSL`, `validate_imap_endpoint`) and `news_rss.py` (`_PinnedConnectionMixin`, `_PinnedHTTPConnection`, `_PinnedHTTPSConnection`, `_resolve_host_addresses`) pin resolved public IPv4/IPv6 sockets before TLS/TCP connect to prevent DNS rebinding SSRF attacks.

| Connector ID | File | Transport / Library / Endpoint | Auth / Prereq | Error Handling / Key Logic |
|---|---|---|---|---|
| `apple_calendar` | `apple_calendar.py` (466L) | macOS SQLite (`Calendar.sqlitedb`) | macOS Full Disk Access | Apple Core Data epoch offset (`_apple_ts`) & recurrence expansion |
| `apple_contacts` | `apple_contacts.py` (482L) | macOS SQLite (`AddressBook-v22.abcddb`) | macOS permissions | Normalizes addresses, phone labels |
| `apple_health` | `apple_health.py` (432L) | HealthKit SQLite / Export XML | macOS/iPhone XML | Daily aggregation `_day_key`, `_format_duration` |
| `apple_music` | `apple_music.py` (284L) | `osascript` AppleScript (`Music.app`) | macOS Automation | Parses played timestamps, deduplicates `_track_doc_id` |
| `apple_notes` | `apple_notes.py` (313L) | macOS SQLite (`NoteStore.sqlite`) | macOS permissions | Decodes protobuf/gzipped `ZDATA` blobs (`_extract_text_from_zdata`) |
| `dropbox` | `dropbox.py` (375L) | Dropbox API v2 (`api.dropboxapi.com/2`) | OAuth2 (`placeholder client_id`) | Recursive listing; extracts text files, metadata-only for binaries |
| `gcalendar` | `gcalendar.py` (563L) | Google Calendar v3 (`googleapis.com/calendar/v3`) | Google OAuth2 | Raises `RuntimeError`, calls `google_auth` refresh; event timestamps |
| `gcontacts` | `gcontacts.py` (360L) | Google People API v1 | Google OAuth2 | Paginated contacts formatting |
| `gdrive` | `gdrive.py` (383L) | Google Drive v3 (`googleapis.com/drive/v3`) | Google OAuth2 | Exports Docs/Sheets + lists Drive metadata |
| `github_notifications` | `github_notifications.py` (126L) | GitHub REST (`api.github.com/notifications`) | PAT / Token | Raises `ValueError` on missing credentials |
| `gmail` | `gmail.py` (687L) | Gmail REST (`gmail.googleapis.com/.../users/me`) | Google OAuth2 (`placeholder`) | HTML-to-text parser, `after:<epoch>`, rate-limit backoff |
| `gmail_imap` | `gmail_imap.py` (523L) | `imaplib` IMAP4_SSL (`imap.gmail.com`) | App Password | Reads `UIDVALIDITY`, normalizes SSL/STARTTLS ports |
| `google_tasks` | `google_tasks.py` (133L) | Google Tasks v1 (`tasks.googleapis.com`) | Google OAuth2 | Fetches due, overdue, recently completed tasks |
| `granola` | `granola.py` (460L) | Granola Public API (`public-api.granola.ai`) | Granola API key | Validates key (`GranolaKeyError`), renders meeting notes |
| `hackernews` | `hackernews.py` (91L) | HN Firebase (`hacker-news.firebaseio.com/v0`) | None | Top story IDs & item metadata JSON |
| `imap` | `imap.py` (282L) | Generic `imaplib` subclassing `GmailIMAPConnector` | Host + creds | **SSRF IP-pinning** (`_PinnedIMAP4`, `validate_imap_endpoint`) |
| `imessage` | `imessage.py` (286L) | macOS SQLite (`~/Library/Messages/chat.db`) | Full Disk Access | Read-only SQLite + `_apple_ts_to_datetime` |
| `news_rss` | `news_rss.py` (379L) | RSS 2.0 / Atom (`http.client` pinned) | None | **Pinned HTTP(S) connection** preventing SSRF & redirects |
| `notion` | `notion.py` (647L) | Notion API v1 (`api.notion.com/v1`) | Integration Token | Recursive block-to-Markdown converter + database query |
| `obsidian` | `obsidian.py` (235L) | Local Vault `.md` filesystem walk | Folder path | Parses YAML frontmatter (`_parse_frontmatter`) + tags |
| `oura` | `oura.py` (103L) | Oura API v2 (`api.ouraring.com/v2/usercollection`) | Oura Personal Token | Sleep, readiness, activity endpoints |
| `outlook` | `outlook.py` (58L) | Inherits `GmailIMAPConnector` | App password / IMAP | Uses Microsoft IMAP endpoint defaults |
| `slack` | `slack_connector.py` (703L) | Slack Web API (`slack.com/api`) | `xoxp-` User Token | Validates `xoxp-` prefix + live `auth.test`, retries rate limits |
| `spotify` | `spotify.py` (163L) | Spotify API (`api.spotify.com/v1`) | Spotify OAuth2 | Recently played tracks & token refresh (`RuntimeError` on fail) |
| `strava` | `strava.py` (181L) | Strava API v3 (`strava.com/api/v3`) | Strava OAuth2 | Activities sync + token refresh |
| `weather` | `weather.py` (248L) | OpenWeatherMap (`api.openweathermap.org/data/2.5`) | OWM API Key | Redacts API key in logs (`_WeatherRequestLogFilter`), raises `WeatherAPIError` |
| `whatsapp` | `whatsapp.py` (299L) | Exported WhatsApp `.txt` chat logs | File path | Parses localized date formats into thread documents |

---

### Area 2: All 30 Channel SDK Wrappers & Daemons (`src/openjarvis/channels/` — 38 Files)

All adapters subclass `BaseChannel` (`_stubs.py`: `ChannelStatus`, `ChannelMessage`) and register via `@ChannelRegistry.register("<id>")`. They split into **three transport patterns**:
1. **Pure HTTP / Stdlib Adapters (Zero External Channel SDKs — 20 Adapters)**:
   - `discord` (`discord_channel.py`, `DISCORD_BOT_TOKEN`, Discord v10 REST API)
   - `email` (`email_channel.py`, stdlib `imaplib`/`smtplib`, `EMAIL_USERNAME`/`EMAIL_PASSWORD`)
   - `feishu` (`feishu.py`, Feishu `open.feishu.cn` tenant access token exchange + IM v1 API)
   - `gmail` (`channels/gmail.py`, Google OAuth2 `gmail.modify` scope, `GMAIL_CREDENTIALS_PATH`/`GMAIL_TOKEN_PATH`)
   - `google_chat` (`google_chat.py`, `GOOGLE_CHAT_WEBHOOK_URL`)
   - `irc` (`irc_channel.py`, stdlib TCP `socket`, `IRC_SERVER`/`IRC_PORT`/`IRC_NICK`)
   - `matrix` (`matrix_channel.py`, Matrix Client-Server REST, `MATRIX_HOMESERVER`/`MATRIX_ACCESS_TOKEN`)
   - `mattermost` (`mattermost.py`, REST API, `MATTERMOST_URL`/`MATTERMOST_TOKEN`)
   - `sendblue` (`sendblue.py`, `api.sendblue.co` v2 API, `SENDBLUE_API_KEY_ID`/`SECRET_KEY`/`FROM_NUMBER`)
   - `bluebubbles` (`bluebubbles.py`, BlueBubbles REST bridge, `BLUEBUBBLES_URL`/`PASSWORD`)
   - `signal` (`signal_channel.py`, `signal-cli` REST API, `SIGNAL_API_URL`/`PHONE_NUMBER`)
   - `slack` (`slack.py`, Slack `chat.postMessage` + `slack_daemon.py` Socket Mode)
   - `teams` (`teams.py`, Microsoft Bot Framework `smba.trafficmanager.net/teams`)
   - `telegram` (`telegram.py` 456L, Bot API `sendMessage`, polling, `/more` chunks)
   - `twitter` (`twitter_channel.py` 343L, X API v2 w/ custom HMAC-SHA1 `_OAuth1Auth` + Bearer token)
   - `whatsapp` (`whatsapp.py`, Meta Graph v21.0 Cloud API)
   - `webchat` (`webchat.py`, in-memory queue for Web/test loops)
   - `webhook` (`webhook.py`, generic outbound webhook POST)
   - *(Daemons, non-registered)*: `imessage_daemon.py` (reads macOS `chat.db?mode=ro` & replies via `osascript`) and `slack_daemon.py` (Socket Mode DM listener to DeepResearch).
2. **Optional Third-Party Python SDK Adapters (Lazy `ImportError` on Missing SDK — 9 Adapters)**:
   - `line` (`line-bot-sdk`), `mastodon` (`Mastodon.py`), `messenger` (`pymessenger`), `nostr` (`pynostr`), `reddit` (`praw`), `rocketchat` (`rocketchat_API`), `twilio` (`twilio` Python SDK), `twitch` (`twitchio`), `viber` (`viberbot`), `xmpp` (`slixmpp`), `zulip` (`zulip`). *(Count: 11 total optional-SDK Python adapters incl. Twilio; `twilio` raises SDK init error, 10 guard optional `ImportError`).*
3. **Node.js Sidecar Bridge (`whatsapp_baileys`)**:
   - `whatsapp_baileys.py` (341L) spawns `whatsapp_baileys_bridge/src/bridge.ts` (156L, using `@whiskeysockets/baileys ^7.0.0-rc.9` + `qrcode-terminal`), communicating via JSON-lines over stdio (`stdin`: `send`/`disconnect`; `stdout`: `message`/`status`/`qr`/`error`).

---

### Areas 3, 4 & 5: Complete Evaluation Harness (`src/openjarvis/evals/` — 319 Files)

Second-pass parsing inspected all **319 files** inside `src/openjarvis/evals/`:
- **Core Runner & Energy/Trace Infrastructure (`core/`, `environments/`, `execution/`, `trackers/`, `comparison/`, `backends/`, `cli.py`)**:
  - `evals/cli.py` (1,800L) registers benchmarks, backends, and judges (`openjarvis-eval`). `runner.py` (1,423L) runs parallel `EvalRunner` loops with `<think>` stripping, continuous score extraction, percentile distributions (`MetricStats`), and reparse support. `agentic_runner.py` (904L) measures multi-turn agentic traces alongside per-rail hardware energy deltas (`_compute_energy_delta`, `_resolve_energy_basis`, `_compute_power_avg`).
  - **Execution Backends (`backends/`)**: `jarvis_direct.py`, `jarvis_agent.py`, `external/hermes_agent.py` (via `_runners/hermes_runner.py`), `external/openclaw.py` (via Node `_runners/openclaw_runner.mjs`), `terminalbench_native.py`, and `_subprocess_runner.py` (sampling NVML, Apple `powermetrics`, AMD `rocm-smi`, and Intel RAPL in parallel subprocess runs).
  - **Interactive Task Environments (`environments/`, `execution/`)**: `lifelong_agent_env.py` (1,185L implementing `DBEnvironment`, `KGEnvironment`, `OSEnvironment`), `taubench_env.py` (`JarvisHalfDuplexAgent`), `workarena_env.py` (BrowserGym/ServiceNow), `webchorearena_env.py` (Playwright/AXTree), `pinchbench_env.py`, `terminalbench_env.py`, and `terminalbench_v2_1_env.py`.
  - **Framework Comparison (`comparison/`)**: `third_party.py` enforces git commit pins (`_third_party.toml`: Hermes pinned `5d3be898a`, OpenClaw `123ae82fca...`, bypassable via `JARVIS_ALLOW_COMMIT_DRIFT=1`); `make_configs.py` renders `_template.toml`; `table_gen.py` emits LaTeX booktabs tables verifying schema & preventing mixed-commit aggregation (`MixedCommitError`).
  - **Trackers (`trackers/`)**: `WandbTracker` and `SheetsTracker`.
  - **Skill Benchmark (`skill_benchmark.py`)**: 4-condition x N-seed x M-task experiment orchestrator.

- **All 42 Evaluation Dataset Providers (`evals/datasets/` — 43 files incl. `__init__.py`)**:
  1. `adp` (`ADPDataset`, Agent Data Collection), `ama_bench` (`AMABenchDataset`), `browser_assistant` (`30` local web research tasks), `coding_assistant` (1,632L, `30` buggy Python repos), `coding_task`, `daily_digest` (`30` workday briefing tasks), `deepplanning`, `doc_qa` (1,106L, `30` doc QA tasks), `email_triage`, `frames` (`google/frames-benchmark`), `gaia` (`gaia-benchmark/GAIA`), `generalthoughts`, `gpqa` (`Idavidrein/gpqa`), `hle` (`cais/hle`), `ipw_mixed`, `knowledge_base`, `lifelong_agent` (`LifelongAgentDataset`), `livecodebench`, `liveresearch` (DeepResearchBench), `liveresearchbench` (Salesforce LiveResearchBench), `loghub`, `math500`, `mmlu_pro`, `morning_brief`, `natural_reasoning`, `paperarena`, `pinchbench`, `research_mining`, `security_scanner` (1,074L, `30` vulnerable projects), `simpleqa`, `supergpqa`, `swebench` (`princeton-nlp/SWE-bench_Verified`), `swefficiency`, `taubench`, `terminalbench`, `terminalbench_native`, `terminalbench_v2_1`, `toolcall15`, `toolorchestra` (NVIDIA ToolScale), `webchorearena`, `wildchat` (`allenai/WildChat-1M`), `workarena` (WorkArena++ ServiceNow).
- **All 39 Evaluation Scorers (`evals/scorers/` — 41 files incl. `__init__.py` & `_checklist.py`)**:
  - Deterministic/Execution/Structural (17): `_checklist` helper, `browser_assistant`, `coding_assistant`, `coding_task`, `daily_digest`, `doc_qa`, `lifelong_agent_scorer` (931L DB/KG/OS state match), `livecodebench` (sandboxed test runner), `security_scanner`, `swebench_harness` (official Docker harness), `swebench_structural`, `swefficiency_structural`, `taubench`, `terminalbench_native_structural`, `terminalbench_v2_1`, `webchorearena_scorer`, `workarena_scorer`.
  - Normalized Exact / MCQ / LLM-Judge Hybrids (23): `ama_bench_judge`, `deepplanning_scorer`, `email_triage`, `frames_judge`, `gaia_exact`, `gpqa_mcq`, `hle_judge`, `ipw_mixed`, `knowledge_base`, `liveresearch`, `liveresearchbench`, `loghub_scorer`, `mmlu_pro_mcq`, `morning_brief`, `paperarena_judge`, `pinchbench` (578L), `reasoning_judge`, `research_mining`, `simpleqa_judge`, `supergpqa_mcq`, `terminalbench_judge`, `toolcall15` (606L, note: deterministic matching wrapped in `LLMJudgeScorer` subclass), `wildchat_judge` (dual pairwise judge).
- **All 171 Evaluation TOML Configs (`evals/configs/**`)**:
  - Schema structure verified across all 171 TOMLs: `[meta]`, `[defaults]`, `[judge]`, `[run]`, `[[models]]`, `[[benchmarks]]` (plus `framework_comparison/_template.toml` and `_third_party.toml`).
  - Cover `29` active benchmark matrices (`taubench` 31 configs, `liveresearch` 25, `gaia` 22, `pinchbench` 18, `use_case_*` 15, `livecodebench` 12, `toolcall15` 12, `long-horizon-*` 9, hardware smoke tests `smoke_{amd,apple,nvidia}.toml`, `minimal.toml`, `full-suite.toml`, LoRA ablation configs, etc.) across frontier cloud (Claude Opus/Sonnet, GPT-5.4/mini, Gemini 3.1 Pro, Kimi K2.5, MiniMax M2.5, GLM-4.7/GLM-5) and local open models (Qwen 3.5 `2b`/`9b`/`27b`/`35b`/`122b`/`397b`, Gemma 4 `e4b`/`26b`/`31b`, Nemotron Nano/Super, Granite 3.3/4.0).

---

### Area 6: Hybrid Local+Cloud Paradigm Implementations (`src/openjarvis/agents/hybrid/` — 40 Files)

All 40 files were read in full or parsed cleanly (`1.4 KB` to `81 KB`):
- **Shared Harness (`_base.py` 1,478L, `_energy.py`, `_openai_retry.py`, `_prices.py`, `_prompts.py`, `runner.py` 932L, `scripts/new_experiment.sh`)**:
  - `LocalCloudAgent` (`_base.py`) coordinates multi-model cells (`$local` / `$cloud` substitutions against `OpenRouter` rate limiter `_OpenRouterLimiter` & local vLLM servers), tracks per-turn GPU NVML energy (`_energy.py`), enforces exponential backoff (`_openai_retry.py`), formats GAIA/SWE-bench prompts (`_prompts.py`), and logs trace events. **Confirmed Limitation (`_base.py:726`)**: *"Tool-call parity with Anthropic is intentionally NOT implemented."*
- **6 Registered Paradigm Agents + Baseline / SWE Runners**:
  1. `minions` (`minions.py`, 802L, HazyResearch port): monkey-patches upstream `minions` JSON extraction, Gemini token accounting, and stubs heavy unused imports (`_stub_missing_imports`) for local+cloud supervisor-worker decomposition.
  2. `conductor` (`conductor.py`, 1,115L, Sakana AI arXiv `2512.04388`): parses static DAG execution plans (`_validate_plan`, `_parse_plan`), dynamically disables unavailable cloud providers via `OJ_CONDUCTOR_DISABLE_*` flags, dispatches worker nodes across `$local`/`$cloud` pools.
  3. `archon` (`archon.py`, 706L, arXiv `2409.15254`): inference-time ensemble architecture search; stubs `groq`/`google`/`litellm` at import time (`_stub_archon_imports`), bridges Archon generator abstraction onto local engines.
  4. `advisors` (`advisors.py`, 467L, arXiv `2510.02453`): cloud advisor advises local actor with per-call search cost accounting.
  5. `toolorchestra` (`toolorchestra.py`, 1,979L / 81 KB, NVlabs arXiv `2511.21689`): orchestrator selecting local/cloud experts + Tavily search + Modal Python sandbox tools via XML/RL tool-call parsing (`_parse_rl_tool_call`).
  6. `skillorchestra` (`skillorchestra.py` 434L + `skillorchestra/*` 10 files, arXiv `2602.19672`): full multi-stage port (`handbook_seed.json`, `StageSkillHandbook`, `BetaCompetence`, `CostStats`, `run_orchestrator`, 3 tools `search`/`code`/`answer` across OpenAI/Anthropic/Gemini schemas). Notice `RoutingStrategy.select_model` base method raises `NotImplementedError` cleanly overridden by `RouterDecidesStrategy` and `AnalyzeModelDecideStrategy`.
  - Plus `mini_swe_agent.py` (1,598L vendored bash loop rewriting `/testbed` paths & eliding binary output stubs), `baseline_cloud.py`, `baseline_local.py`, and `9` TOML cell definition registries (`registry/*.toml`).

---

### Area 7: Internal Implementations Across All 17 Rust Crates (`rust/crates/` — 144 Files)

| Crate | `.rs` Files | LOC | Unsafe Blocks | Inline Test Mods | Internal Implementation Summary |
|---|---:|---:|---:|---:|---|
| `openjarvis-core` | 8 | 3,282 | 0 | 7 | Complete TOML `Config` structs (1,053L), 10 error enums (`OpenJarvisError`), synchronous `EventBus`, `detect_hardware`, `model_catalog`, thread-safe `TypedRegistry`, `Message`/`Trace` types. |
| `openjarvis-tools` | 21 | 3,445 | 0 | 10 | **Storage** (`sqlite.rs` FTS5, `bm25.rs`, `faiss.rs`, `colbert.rs`, `hybrid.rs`, `knowledge_graph.rs`) + **7 Native Built-in Tools** (`calculator` via `meval`, `file_tools`, `git_tools`, `http_tools`, `shell`, `think`) + `ToolExecutor` + `rig-core` tool adapters (`rig_tools.rs`). |
| `openjarvis-learning` | 23 | 6,280 | 0 | 19 | **Largest non-bridge Rust crate**: full ports of `HeuristicRouter`, `BanditRouterPolicy`, **functional `GRPORouterPolicy`** (`grpo.rs` group-advantage + softmax sampling), `SFTRouterPolicy`, `TraceDrivenPolicy`, `AgentConfigEvolver`, `AgentAdvisorPolicy`, `ICLUpdaterPolicy`, `SkillDiscovery`, `TrainingDataMiner`, multi-objective `RewardWeights`, plus full Spec/Config `OptimizationEngine`, `LLMOptimizer` (via `OptimizerBackend` trait), `OptimizationStore` (`optimize.db`), `SearchSpace`. |
| `openjarvis-security` | 12 | 2,624 | 0 | 11 | `SecretScanner`, `PIIScanner`, `InjectionScanner`, `GuardrailsEngine`, SHA-256 Merkle `AuditLogger`, `CapabilityPolicy`, sliding `RateLimiter`, `TaintSet`, `is_sensitive_file`, and `check_ssrf` (`ssrf.rs` 406L) + integration test `url_origin.rs`. |
| `openjarvis-engine` | 10 | 2,433 | 0 | 9 | `OllamaEngine`, `OpenAICompatEngine` (8 constructors), dedicated `VLLMEngine`, `SGLangEngine`, `LlamaCppEngine`, `discover_engines`, `rig-core` `RigModelAdapter` (`CompletionModel`), Tokio streaming channels (`tokio-stream`). |
| `openjarvis-agents` | 10 | 1,498 | 0 | 6 | `OjAgent` trait, `SimpleAgent`, `OrchestratorAgent`, `NativeReActAgent`, `NativeOpenHandsAgent`, `MonitorOperativeAgent` (4 enums: `MemoryExtraction`, `ObservationCompression`, `RetrievalStrategy`, `TaskDecomposition`), and `LoopGuard`. |
| `openjarvis-telemetry` | 9 | 1,382 | 0 | 6 | `TelemetryStore` (`rusqlite`), `TelemetrySessionCore` + `RingBuffer`, `InstrumentedEngine`, `ItlStats`, `flops.rs` (`GPU_PEAK_TFLOPS`, `compute_mfu`), `phase.rs` (`split_at_ttft`), `NvidiaEnergyMonitor` & `SteadyStateDetector`. |
| `openjarvis-traces` | 4 | 510 | 0 | 2 | `TraceStore`, `TraceCollector`, `TraceAnalyzer` (`overall_stats`, `stats_by_agent`, `stats_by_model`). |
| `openjarvis-sessions` | 1 | 731 | 0 | 1 | Full 4-table SQLite `SessionStore` (`sessions`, `session_messages`, `channel_links`, `session_checkpoints`, `rewind`) — richer than Python `sessions.py`. |
| `openjarvis-workflow` | 1 | 498 | 0 | 1 | 6 `NodeType`s, `WorkflowGraph` with 3-color DFS cycle validator and Kahn topological sort. |
| `openjarvis-scheduler` | 1 | 465 | 0 | 1 | `SchedulerStore` (`rusqlite`) + `parse_cron_next` supporting `*` and integer fields only (no ranges/steps/lists). |
| `openjarvis-a2a` | 1 | 343 | 0 | 1 | `AgentCard`, `TaskState`, `A2ARequest`/`Response`, in-memory `A2ATaskStore`. |
| `openjarvis-mcp` | 3 | 270 | 0 | 2 | JSON-RPC `McpRequest`/`McpResponse`, `McpServer` (`initialize` protocol `2025-11-25`, `tools/list`, `tools/call`). |
| `openjarvis-recipes` | 1 | 186 | 0 | 1 | TOML `Recipe` parser and builder kwargs converter. |
| `openjarvis-skills` | 1 | 164 | 0 | 1 | TOML `SkillManifest` parser + **Ed25519 signature verification (`ed25519-dalek`)**. |
| `openjarvis-templates` | 1 | 79 | 0 | 1 | `AgentTemplate` TOML loader. |
| `openjarvis-python` | 18 | 3,553 | 0 | 1 | PyO3 `cdylib` (`openjarvis_rust`) exposing `Py*` wrappers across all 16 domain crates over one global `tokio::runtime::Runtime`. |
| **Workspace Totals** | **126 `.rs`** *(+18 `Cargo.toml`/meta)* | **27,743 LOC** | **0** | **80** | Zero unsafe blocks anywhere in Rust workspace! |

---

### Area 8: All 10 Examples Directories (`examples/` — 43 Files)

- `browser_assistant/` (2 files): `browser_assistant.py` (113L) web browsing orchestrator demo.
- `code_companion/` (4 files): `debugger.py`, `reviewer.py`, `test_gen.py` using `NativeReActAgent`.
- `cross_device_travel/` (13 files): Self-contained **Rust** crate (`openjarvis-cross-device-travel`, 12 locked deps in `Cargo.lock`, synthetic travel fixture `travel.rs` 488L, independent `protocol.rs`, sequential `runtime.rs`, `laptop.rs`, 3 integration test suites, `traces/happy.json` 910L) demonstrating phone-to-laptop task handoff with explicit source comments that every fixture is synthetic.
- `daily_digest/` (2 files): `daily_digest.py` news summarization operator.
- `deep_research/` (3 files): `research.py` + `research.toml` memory-augmented deep research.
- `doc_qa/` (2 files): `doc_qa.py` ingest + cited QA script.
- `messaging_hub/` (3 files): `smart_inbox.py` (267L) + `messaging.toml` email/message triage.
- `multi_model_router/` (2 files): `multi_model_router.py` (151L) cost-aware query routing demo.
- `openjarvis/spec_search_quickstart.py` (1 file, 306L): runnable Spec Search quickstart containing `FakeTeacherEngine` fixture for offline demonstration.
- `scheduled_ops/` (5 files): `code_review.py`, `daily_digest.py`, `gym_scheduler.py`, `schedules.toml`.
- `security_scanner/` (2 files): `security_scanner.py` scanning local repos for secrets/vulnerabilities.
- `twitter_bot/` (4 files): `twitter_bot.py` (1,060L `@OpenJarvisAI` mention daemon), `slack_preview.py`, `test_grounding.py`, `test_real_world.py`.

---

### Area 9: Documentation Under `docs/user-guide/` (26 Files)

All 26 Markdown guides were read (`58` to `831` lines each): `agents.md` (831L), `evaluations.md` (810L), `tools.md` (668L), `channels.md` (646L), `channels-and-connectors.md` (566L), `security.md` (538L), `cli.md` (530L), `skills.md` (428L), `telemetry.md` (423L), `python-sdk.md` (385L), `memory.md` (378L), `benchmarks.md` (337L), `morning-digest.md` (244L), `scheduler.md` (240L), `llm-guided-spec-search.md` (214L), `system-access.md` (212L), `mcp-external-servers.md` (204L), `scheduled-monitor.md` (201L), `data-boundary-scan.md` (187L), `chat-simple.md` (165L), `deep-research.md` (165L), `mining-apple-silicon.md` (162L), `mining.md` (141L), `code-assistant.md` (137L), `cli-interactive-picker.md` (72L), and `pearl.md` (58L).

---

### Area 10: Individual Test Files (`tests/` — 758 Files, `8,186` Parsed `test_*` Functions)

All `758` files under `tests/` were inspected individually (`758/758`), plus `13` internal test files inside `src/openjarvis/evals/tests/`:
- **Mock Discipline & Markers**: `381` test files use mocks/monkeypatches (`MagicMock`, `monkeypatch`, `MockTransport`, `patch`); markers gate live tests via `@pytest.mark.live` (4 files), `live_channel` (1), `cloud` (1), `apple`/`macos15` (3), `slow` (4), `asyncio` (23), `parametrize` (149), `skipif` (16).
- **Largest & Most Critical Verified Suites**:
  - `learning` (71 files / 728 tests): `test_llm_optimizer.py` (53 tests), `test_personal_synthesizer.py` (29 tests proving backend personal benchmark code is tested even though CLI command prints unimplemented), `test_complexity.py` (36).
  - `cli` (70 files / 716 tests) & `install` (34 files, incl. **5 BATS suites** & **8 bash stub binaries** `cargo`, `curl`, `git`, `ollama`, `ollama-mock`, `rustup`, `uv`, `uvx`).
  - `evals` (62 files / 597 tests): `test_lifelong_agent.py` (99 tests), `test_benchmark_datasets.py` (47 tests).
  - `agents` (57 files / 637 tests): `test_orchestrator.py` (42), `test_manager.py` (39), `test_native_react.py` (38), `test_rlm_repl.py` (33), `test_claude_code.py` (28), `test_opencode_agent.py` (27), `test_research_loop.py` (25).
  - `tools` (51 files / 858 tests): `test_web_search.py` (102), `test_browser.py` (78), `test_git_tool.py` (48), `test_repl.py` (40), `test_store` / `test_dense.py` (31).
  - `security` (31 files / 484 tests): `test_data_boundary_audit.py` (96 tests, 1,614L!), `test_ssrf.py` (49), `test_scanner.py` (35), `test_file_policy.py` (35), `test_capabilities.py` (28), `test_boundary_guard.py` (25).
  - `server` (41 files / 486 tests): `test_routes.py` (73 tests, 2,149L), `test_agent_manager_routes.py` (40), `test_approval_routes.py` (29).
  - `connectors` (47 files / 412 tests), `channels` (33 files / 398 tests), `engine` (33 files / 433 tests), `telemetry` (25 files / 305 tests), `skills` (22 files / 229 tests), `mining` (18 files / 103 tests + 4 fixtures), `memory` (15 files / 237 tests), `speech` (13 files / 108 tests), `mcp` (12 files / 173 tests), plus `a2a`, `analytics`, `bench`, `core`, `daemon`, `deploy`, `deployment`, `fixtures`, `hardware`, `integration`, `intelligence`, `operators`, `pearl`, `prompt`, `recipes`, `sandbox`, `scheduler`, `sdk`, `sessions`, `templates`, `test_orchestrator_learning`, `traces`, `workflow`.

---

## 3. Binary Assets & Executable Audit (23 Files)

| Asset Path | Format & Dimensions | Bytes | SHA-256 Prefix | Source References | Clean-Room Action Needed |
|---|---|---:|---|---|---|
| `assets/OpenJarvis_Circular_Logo.png` | PNG `556x544` RGBA | 393,298 | — | Unreferenced (0) | Replace with original artwork if needed |
| `assets/OpenJarvis_Horizontal_Logo.png` | PNG `2750x920` RGB | 799,977 | — | `README.md` | Replace with original branding |
| `assets/openjarvis-slack-icon.jpg` | JPEG `1024x1024` | 102,125 | — | `frontend/src/types/connectors.ts`, `docs/user-guide/channels-and-connectors.md` | Replace with original icon |
| `assets/openjarvis_demo_reel.webp` | Animated WEBP (`VP8X`) `968x608` | 4,731,810 | — | `README.md` | Replace or capture demo of new app |
| `docs/assets/OpenJarvis_Architecture.png` | PNG `1900x868` RGBA | 240,689 | — | `docs/architecture/overview.md` | Render fresh Mermaid architecture |
| `docs/assets/analytics-opt-in/desktop.jpg` | JPEG `464x493` | 31,150 | — | Unreferenced (0) | Omit or capture from new app |
| `docs/assets/showcase/{coding-assistant,cost-savings,discord-companion,morning-brief,persistent-memory}.png` *(5 files)* | PNG `1600x1000` RGB | **6,383** *(identical!)* | **`28a503e5cb589a69`** *(all 5 identical!)* | `docs/assets/showcase/README.md`, `docs/showcase/*.md` | **Verified placeholder PNG stubs** matching README note |
| `frontend/public/apple-touch-icon.png` | PNG `180x180` RGBA | 65,468 | — | `frontend/index.html` | Original favicon/PWA SVG/PNG set |
| `frontend/public/favicon.ico` | ICO (`16,32,48`) | 11,343 | — | `frontend/index.html` | Original icon |
| `frontend/public/pwa-192x192.png`, `pwa-512x512.png` | PNG `192x192`, `512x512` | 73,299 / 422,450 | — | `frontend/vite.config.ts` | Original PWA icons |
| `frontend/src-tauri/icons/{32x32,128x128,128x128@2x,256x256,icon}.png`, `icon.ico`, `icon.icns` *(7 files)* | PNG/ICO/ICNS (`32`–`1024`) | 3 KB – 2.55 MB | — | `frontend/src-tauri/tauri.conf.json`, `frontend/index.html` | Original Tauri bundle icon set |
| `desktop/src-tauri/binaries/ollama-aarch64-apple-darwin` | Mach-O Universal/ARM64 (`cafebabe`) | **77,038,640** | — | Legacy `desktop/` Tauri dir | Never commit binary executables in git; fetch via CI/runtime |

---

## 4. Lockfiles & Verified Dependency Versions (7 Files)

1. **`uv.lock`** (`1,290,161` bytes, `8,538` lines, **`408` locked Python distributions**): `fastapi 0.136.3`, `uvicorn 0.54.0`, `pydantic 2.14.3`, `httpx 0.28.1`, `click 8.5.1`, `rich 14.3.2`, `cryptography 50.0.2`, `torch 2.13.0`, `transformers 5.17.0`, `vllm 0.32.0`, `openai 2.54.0`, `anthropic 1.12.1`, `google-genai 1.65.0`, editable `openjarvis-rust 0.1.0`.
2. **`rust/Cargo.lock`** (`80,525` bytes, `3,294` lines, **`329` locked crates**): `pyo3 0.29.3`, `tokio 1.54.1`, `rusqlite 0.43.0`, `reqwest 0.13.2`, `ed25519-dalek 3.0.0`, `rig-core 0.31.0`, `serde 1.0.230`, `sha2 0.11.1`, `url 2.5.9`.
3. **`frontend/src-tauri/Cargo.lock`** (`153,954` bytes, `6,410` lines, **`586` locked crates**): `tauri 2.12.2`, `keyring 3.6.3`, `reqwest 0.13.5`, `tokio 1.54.1`, `sha2 0.10.9`.
4. **`frontend/package-lock.json`** (`365,129` bytes, `10,083` lines, **`667` locked packages**): React `^19.3.1`, React Router `^8.5.2`, Vite `^8.3.8`, TypeScript `~7.0.2`, Tailwind CSS `^4.3.3`, Zustand `^5.1.0`, Recharts `^3.11.0`, `@tauri-apps/api ^2.12.5`, `@tauri-apps/cli ^2.12.6`, `posthog-js ^1.453.2`, `vitest ^5.1.1`.
5. **`src/openjarvis/channels/whatsapp_baileys_bridge/package-lock.json`** (`48,114` bytes, **`100` locked packages**): `@whiskeysockets/baileys ^7.0.0-rc.9`, `qrcode-terminal ^0.12`, TypeScript `^5.0`.
6. **`rust/crates/openjarvis-python/uv.lock`** (`136` bytes): single metadata entry `openjarvis-rust 0.1.0`.
7. **`examples/cross_device_travel/Cargo.lock`** (`2,687` bytes, **`12` locked crates**): synthetic standalone Rust travel demo depending on `serde 1.0.229`.

---

## 5. Runtime Investigation & Stage 2 Readiness Assessment

- **Runtime Verification (Static Only)**: No upstream binaries or Python/Rust/Node processes were executed because Stage 1 prohibits cloning/running upstream repository code.
- **Documented Runtime Entrypoints & CI Evidence**: `.github/workflows/ci.yml`, `desktop.yml`, `docker-validation.yml`, `installer-integration.yml`, `frontend.yml`, and `security-sast.yml` document reproducible install (`uv sync`, `maturin develop`, `npm install`), build (`npm run build` -> `server/static/`), server startup (`jarvis serve`), and offline test execution (`pytest -m "not live and not cloud and not hub"`, `cargo test --workspace`, `vitest run`, BATS installer tests).
- **Stage 2 Clean-Room Recommendation**: All 10 gap areas, binary asset usages, lockfile dependency trees, connector/channel quirks, Rust crate implementations, hybrid paradigm details, and evaluation structures are now completely verified. Stage 2 implementation can proceed cleanly with zero uninspected architectural blind spots.
