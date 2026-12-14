# Setup Instructions

## Prerequisites
- **Python**: `3.11+` (project environment pinned via `uv` at `D:\jarvis\application\backend\.venv`)
- **Node.js**: `20+` (verified on `v24.14.0` / `npm 11.9.0`)
- **Optional Local Inference**: [Ollama](https://ollama.com) or any OpenAI-compatible server (`vLLM`, `llama.cpp`, `LM Studio`, `SGLang`) running locally (e.g. `http://127.0.0.1:11434`).

## 1. Backend Installation
Using `uv` (recommended):
```powershell
cd D:\jarvis\application\backend
uv venv --python 3.11 .venv
uv sync --extra dev
```

Verify the installed CLI entrypoints:
```powershell
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe --help
D:\jarvis\application\backend\.venv\Scripts\jarvis-eval.exe --help
```

## 2. Frontend Installation & Build
Installing dependencies bundles the React SPA into BOTH `frontend/dist/` and `backend/src/jarvis/static/`:
```powershell
cd D:\jarvis\application\frontend
npm install
npm run build
```

## 3. Initialize Runtime Home & Config
Detect host hardware, initialize `$JARVIS_HOME` (`~/.jarvis` unless `JARVIS_HOME` is set), and create `jarvis.toml`, `SOUL.md`, `MEMORY.md`, and `USER.md`:
```powershell
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe init
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe doctor
```

## 4. Configure Local or Cloud Models (Optional)
- **Local Ollama**: start Ollama (`ollama serve`), pull a model (`jarvis model pull qwen3.5:2b`), or configure `OLLAMA_HOST`.
- **Cloud Providers**: store keys in the `0o600` credential vault without writing plaintext keys into `jarvis.toml`:
  ```powershell
  D:\jarvis\application\backend\.venv\Scripts\jarvis.exe auth set-cloud openai sk-...
  ```

## 5. Launch the Control Center
```powershell
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe serve
```
Open `http://127.0.0.1:8000` (API OpenAPI spec is also exported at `D:\jarvis\application\api\openapi.json`).
