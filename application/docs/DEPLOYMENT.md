# Deployment Instructions

## 1. Security Prerequisite: Non-Loopback Exposure
By default, Jarvis binds `127.0.0.1:8000`. Binding a non-loopback address (e.g. `0.0.0.0`) **requires** configuring a bearer API key (`F041`); startup fails closed otherwise:
```powershell
$env:JARVIS_API_KEY = (D:\jarvis\application\backend\.venv\Scripts\jarvis.exe auth generate-key)
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe serve --host 0.0.0.0 --port 8000
```
Run `jarvis scan --data-boundaries --strict` before opening network access.

## 2. Local Background Daemon Mode
```powershell
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe start
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe status
D:\jarvis\application\backend\.venv\Scripts\jarvis.exe stop
```

## 3. Container Deployment (Docker & Compose)
Build and launch CPU or GPU deployments from `D:\jarvis\application\services`:
```powershell
cd D:\jarvis\application\services
$env:JARVIS_API_KEY = "jvs_sk_replace_with_generated_key"
docker compose up --build -d
```
- **Dockerfile**: Multi-stage Node 22 SPA build + Python 3.11-slim non-root runtime with HTTP `/health` check.
- **Dockerfile.gpu**: NVIDIA CUDA 12.4 runtime image for GPU-backed workloads.

## 4. Linux systemd Service
1. Deploy repo to `/opt/jarvis/application` and create system user `jarvis`.
2. Copy `services/jarvis.service` to `/etc/systemd/system/jarvis.service`.
3. Put `JARVIS_API_KEY` and optional secrets in `/etc/jarvis/jarvis.env` (`chmod 600`).
4. Enable & start:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now jarvis
   ```

## 5. Windows Service / Logon Task
```powershell
D:\jarvis\application\services\jarvis-service.ps1 -Action Install
D:\jarvis\application\services\jarvis-service.ps1 -Action Start
```

## 6. Standalone Google A2A Agent Server
Start main API with `--a2a` (`jarvis serve --a2a`) or run A2A independently:
```powershell
D:\jarvis\application\backend\.venv\Scripts\uvicorn.exe jarvis.a2a.server:create_a2a_app --factory --host 127.0.0.1 --port 8010
```

## 7. Desktop Wrapper (Tauri Reference Contract)
`services/tauri.conf.json` configures the desktop window, global `Ctrl/Cmd+Space` Spotlight window, CSP, and Ed25519 updater endpoints against `frontend/dist`. Install Rust (`rustup` / `cargo`) + WebView2/GTK toolchain before building desktop binaries.
