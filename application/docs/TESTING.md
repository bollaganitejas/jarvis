# Testing Instructions

All unit and integration suites run hermetically without requiring live internet access or external API keys (external HTTP endpoints and DNS resolution are exercised deterministically via `httpx.MockTransport` and `tests/conftest.py`).

## 1. Backend Linting, Formatting & Pytest Suite
```powershell
D:\jarvis\application\backend\.venv\Scripts\ruff.exe check D:\jarvis\application\backend\src D:\jarvis\application\tests
D:\jarvis\application\backend\.venv\Scripts\pytest.exe -c D:\jarvis\application\backend\pyproject.toml D:\jarvis\application\tests -v
```

### Coverage Breakdown
- `tests/test_core.py`: `$JARVIS_HOME` isolation, source-tree guard, 16 registries, EventBus, hardware detection, config presets, CredentialStore, RuntimeContainer.
- `tests/test_db_and_memory.py`: 5 SQLite WAL DBs (`core.db`, `knowledge.db`, `observability.db`, `audit.db`, `learning.db`), FTS5 + dense vector + RRF memory, knowledge graph, trusted user facts, unified cross-channel sessions + checkpoints/rewind/consolidation/decay.
- `tests/test_security_and_auth.py`: Secret/PII/injection GuardrailsEngine + image preservation, CapabilityPolicy, RateLimiter, TaintTracker, SSRF IPv4/IPv6/decimal/hop-by-hop redirect blocks, Ed25519 manifest signing, Merkle audit tamper detection, HITL ApprovalStore, Bearer/WS subprotocol auth, Webhook HMAC, data-boundary scan.
- `tests/test_engines_pipeline.py`: Ollama & OpenAI-compat protocols, cloud credentials/adapters, Heuristic/UCB1/TraceDriven routing + fallbacks, unified `InferencePipeline` holdback redaction + monthly budget enforcement.
- `tests/test_connectors_and_rag.py`: 27-connector catalog, OAuth2 URL + `exchange_oauth_code()`, Slack `xoxp-` user token check, semantic chunking, SHA-256 attachment dedup, sync watermark preservation, hybrid search + thread hydration + chronological calendar mode.
- `tests/test_tools_skills_mcp.py`: 37 built-in + 10 TOML template tools (47 total), security gates, sandbox isolation/timeout/Docker error handling, AgentSkills cycle pruning + overlays + Hermes/OpenClaw/GitHub importers, bidirectional MCP JSON-RPC, KV cache-stable prompt builder.
- `tests/test_agents_learning_evals.py`: Simple/ReAct/DeepResearch/ResearchLoop/MorningDigest agents + `DigestEvaluator`, 6 hybrid paradigms, managed agent CRUD/ticks/checkpoints, Workflow DAG cycle detection/execution, full cron step/range scheduler, 31-channel gateway `/more` pagination, Speech STT/TTS/local WAV, GRPO + LearningOrchestrator + OptimizationEngine + `PersonalBenchmarkSynthesizer`, `EvalRunner`, Pearl mining inspection.
- `tests/test_api_and_cli.py`: FastAPI REST/SSE/WS (`openjarvis.auth.v1`) + A2A (`/.well-known/agent.json`, `/a2a/tasks`) + webhook HMAC + built SPA static mounting + approvals + `AnalyticsService` + Ed25519 updater + Click CLI commands (`init`, `doctor`, `auth`, `scan`, `serve` bind guard, `optimize personal`, `workflow`, `jarvis-eval`).

## 2. Frontend Vitest, TypeScript & Production Build
```powershell
cd D:\jarvis\application\frontend
npm test
.\node_modules\.bin\tsc.cmd --noEmit
npm run build
```

## 3. External & Host-Gated Components
Live external inference providers, remote OAuth2 portals, external coding CLIs (`claude`, `opencode`), Docker sandboxing/mining, and native Tauri Rust compilation (`cargo`) are guarded cleanly with actionable configuration errors when credentials or host binaries are absent.
