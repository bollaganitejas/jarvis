# Jarvis — Independent Local-First AI Control Center & Agent Runtime

Jarvis is a clean-room Python 3.11 + FastAPI + React 19 / TypeScript application providing local-first LLM routing, unified guardrails, hybrid SQLite FTS5 + vector memory, 27 personal knowledge connectors, 37 built-in + 10 TOML template tools, persistent managed agents, DAG workflows, cron scheduling, tamper-evident Merkle security audit logging, evaluation & self-learning loops, and a full web control center.

## Quick Start

1. **Setup**: See [docs/SETUP.md](./docs/SETUP.md) to install backend & frontend dependencies and initialize `~/.jarvis` via `jarvis init`.
2. **Environment & Credentials**: See [docs/ENV_VARS.md](./docs/ENV_VARS.md) for optional cloud keys, OAuth clients, webhooks, and telemetry variables.
3. **Run Server + UI**:
   ```powershell
   D:\jarvis\application\backend\.venv\Scripts\jarvis.exe serve
   ```
   Open `http://127.0.0.1:8000` in your browser (press `Ctrl/Cmd + K` for Spotlight Quick-Chat).
4. **Testing**: See [docs/TESTING.md](./docs/TESTING.md) to run `ruff`, `pytest`, `vitest`, `tsc`, and `vite build`.
5. **Deployment**: See [docs/DEPLOYMENT.md](./docs/DEPLOYMENT.md) for Docker Compose, GPU builds, systemd, Windows scheduled service scripts, and Tauri host configuration.
