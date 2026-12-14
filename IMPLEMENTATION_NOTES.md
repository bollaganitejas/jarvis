# Implementation Notes & Decisions Log

**Project Root**: `D:\jarvis`  
**Application Directory**: `D:\jarvis\application`

---

## 1. Host Environment Audit (Verified 2026-12-13)
- **OS**: Windows (`powershell` shell)
- **Python**: `3.14.3` on system `PATH`; `cpython-3.11.15` installed via `uv 0.11.6` (clean target for project virtualenv).
- **Node.js / npm**: `v24.14.0` / `npm 11.9.0`.
- **Absent Local Runtimes**: `cargo` (Rust toolchain), `docker`, and `ollama` are not installed on `PATH`.
- **Sandbox Workspace Note**: `D:\jarvis` is not set as an IDE workspace; file tools (`write_file`, `edit_file`, `read_file`) operate cleanly on `D:\jarvis`, while shell commands (`uv`, `pytest`, `npm`) touching `D:\jarvis` or network package indices may require user approval outside the default sandbox.

---

## 2. Clean-Room Architectural Improvements Applied vs. Reference Analysis
1. **No Guardrail Bypass (`F042` / `F003`)**: Unlike OpenJarvis where `cloud_router` bypassed `GuardrailsEngine`, all completion paths (direct, SSE stream, cloud, local, WebSocket, research) pass through one `InferencePipeline`.
2. **Unified Session Schema (`F030`)**: Consolidates channel sessions, core sessions, cross-channel identity links, and turn checkpoints/rewind into `core.db` (`sessions`, `session_messages`, `channel_links`, `session_checkpoints`), avoiding the 3-way `sessions.db` mismatch.
3. **Working `DigestEvaluator` (`F023`)**: Implements an evidence-grounded briefing quality evaluator rather than OpenJarvis's missing-module silent `except ImportError` swallow.
4. **Dynamic Backend Catalogs (`F027` / `F031`)**: `/v1/connectors/catalog` and `/v1/tools/catalog` return all 27 connectors and 37+ built-in + 10 template tools directly to React UI components (`DataSourcesPage`, `AgentsPage` Launch Wizard) so UI and backend stay 100% synchronized.
5. **Pure Python First (`F025` / `F045`)**: SQLite FTS5 + vector RRF + SSRF + Ed25519 run natively in Python 3.11 without requiring native Rust/MSVC builds.
6. **Clean Personal Workflow Optimizer (`F049`)**: Implements `jarvis optimize personal` cleanly rather than shipping placeholder text.

---

## 3. External Credentials & Access Requirements
All local, deterministic, SQLite, security, RAG (upload/Obsidian/RSS/HN), prompt, API, UI, and CLI workflows operate with zero external accounts. The following optional external integrations require user-supplied credentials or local binaries when run against live external endpoints:
- **Local LLM Engine**: Ollama (`http://localhost:11434`) or any OpenAI-compatible server (`vllm`, `llama.cpp`, `lmstudio`, etc.) configured via `OLLAMA_HOST` / `JARVIS_ENGINE_HOST`.
- **Cloud LLM Providers**: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `MINIMAX_API_KEY`, `NIM_API_KEY`.
- **OAuth / SaaS Connectors**: OAuth client ID/secret pairs for Google (`gmail`, `gdrive`, `gcalendar`, `gcontacts`, `google_tasks`), Microsoft (`outlook`), `dropbox`, `slack`, `notion`, `oura`, `strava`, `spotify`, plus `GITHUB_TOKEN`.
- **Messaging Gateways**: Platform tokens/secrets for Telegram, Discord, Slack, WhatsApp Cloud API, Twilio (`TWILIO_ACCOUNT_SID`/`TWILIO_AUTH_TOKEN`), Sendblue, Matrix, etc.
- **Speech / Web Search / Telemetry**: `CARTESIA_API_KEY`, `ELEVENLABS_API_KEY`, `TAVILY_API_KEY`, `OPENWEATHERMAP_API_KEY`, optional `POSTHOG_*` and `SUPABASE_*`.
- **Native Desktop Compile / Container Sandboxing**: Rust `cargo` + WebView2/GTK toolchain for Tauri packaging; Docker Engine for container sandbox / Pearl mining containers.

---

## 4. Incremental Verification Log
*(Entries appended after each module is built and tested.)*
- `[2026-12-13]`: Mandatory preparation complete — read all three Stage 1 analysis documents and audited local toolchain; created `DEVELOPMENT_PLAN.md`, `IMPLEMENTATION_PROGRESS.md`, `IMPLEMENTATION_NOTES.md`.
- `[2026-12-13]`: Phase 1 & Phase 2 (`core/`, `db/`, `memory/`, `components/presets/`) implemented and tested — fixed `pyproject.toml` README relative path bug caught by `hatchling`; verified `pytest` (`10 passed` across `test_core.py` and `test_db_and_memory.py`).
- `[2026-12-13]`: Phase 3 (`security/` + `audit.db` Merkle log + `approvals`) implemented and tested — verified guardrails (including image preservation), capabilities, rate limiter, taint sinks, SSRF checks, Ed25519 signatures, Merkle tampering detection, WS subprotocol auth, and data-boundary scanner (`15 passed` in `pytest`).
- `[2026-12-13]`: Phase 4 (`engines/`, `observability/`, `memory/ingestion.py`, `memory/sync_engine.py`, `memory/connectors.py`, `memory/hybrid_search.py`) implemented and tested — fixed `TypedRegistry.__contains__`, added `ensure_builtin_engines()`/`ensure_builtin_policies()`, added `ManagedSQLiteStore` lock helpers, aligned `routing_feedback.pulls`, and implemented streaming holdback guardrail redaction (`ruff check` clean + `23 passed` in `pytest`).
- `[2026-12-13]`: Stage 1 Second-Pass Deep Analysis completed (`analysis/SECOND_PASS_ANALYSIS.md`, `analysis/REMAINING_GAPS.md`, updated `REPOSITORY_ANALYSIS.md`, `FEATURE_INVENTORY.md`, `ARCHITECTURE.md` — 2,240/2,240 blobs mapped). Confirmed design requirements for Phases 5–9: full cron step/range support in Python scheduler (`F035`), working GRPO + `PersonalBenchmarkSynthesizer` wiring (`F048`/`F049`), SSRF hop-by-hop/pinning checks (`F045`), and zero checked-in binary stubs.
- `[2026-12-13]`: Phase 5 (`tools/`, `sandbox/`, `skills/`, `mcp/`, `prompts/`, `components/{tools,skills,templates,recipes}`) implemented and tested — fixed `memory_search` to invoke `retrieve(..., top_k=...)` and ordered `TaintTracker` before `RateLimiter` in `ToolExecutor.execute_call` (`ruff check` clean + `29 passed` in `pytest`).
- `[2026-12-13]`: Stage 2 Second-Pass hardening applied (`security/ssrf.py` hop-by-hop redirect validation + `redact_url_secrets`, `tools/template_loader.py` `transform` kind, `memory/connectors.py` strict `exchange_oauth_code()` & `validate_slack_user_token()` `xoxp-` verification — `31 passed`).
- `[2026-12-13]`: Phase 6 (`agents/`, `workflow/`, `scheduler/`, `channels/`, `speech/`, `learning/`, `evals/`, `mining/`) implemented and tested — aligned `AgentManager`, `MorningDigestAgent`, `TaskScheduler`, `ChannelGateway`, and `OptimizationEngine` to exact `core.db` and `learning.db` DDLs, added offline `mock_public_dns` test fixture in `tests/conftest.py` so SSRF fail-closed production logic remains untouched while unit tests run cleanly without internet (`ruff check` clean across 84 files + `34 passed in 4.39s`).
- `[2026-12-13]`: Phase 7 (`services/`, `a2a/`, `api/`, `cli/`, `evals_cli.py`, `api/openapi.json`) implemented and tested — built single `build_runtime()` composition root, FastAPI app (80 OpenAPI paths, Bearer & WS `openjarvis.auth.v1` auth middleware, HMAC webhook verifier, `/metrics`, SSE chat/research/agents), standalone A2A server (`/.well-known/agent.json` & `/a2a/tasks`), Click + Rich `jarvis` & `jarvis-eval` CLIs (`init`, `doctor`, `scan`, `optimize personal`, `workflow`, `serve` bind guard, PID daemon manager), fixed `EventBus` `.data`/unsubscribe bug & async WS disconnect watcher (`ruff check` clean across 105 files + `37 passed in 11.20s`).
- `[2026-12-13]`: Phase 8 (`frontend/` React 19 + TypeScript + Vite + Tailwind v4 SPA + auto-synced `backend/src/jarvis/static/`) implemented and tested — built responsive 8-route control center, `ApprovalBell`, `Ctrl/Cmd+K` `SpotlightModal`, `repairToolCallJson`, stream-ownership tokens, SSE chat/research/connector/agent wizards, Merkle chain verification, data-boundary posture view & Settings (`3 passed` Vitest with 0 warnings, `tsc -b` clean, Vite build in 4.33s, `38 passed in 13.12s` pytest including built SPA routes).
- `[2026-12-13]`: Phase 9 (`services/`, `docs/`, `README.md`) implemented and verified — added `Dockerfile`, `Dockerfile.gpu`, `docker-compose.yml`, `jarvis.service`, `jarvis-service.ps1`, `tauri.conf.json`, plus complete `SETUP.md`, `TESTING.md`, `DEPLOYMENT.md`, and `ENV_VARS.md`. Final end-to-end checks passed (`ruff check` clean across 105 files, `39 passed in 13.08s` pytest, `3 passed` Vitest with 0 warnings, `tsc --noEmit`/`tsc -b` clean, Vite build in 5.66s).
