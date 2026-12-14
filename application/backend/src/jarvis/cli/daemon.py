"""Cross-platform server startup and PID-verified background daemon supervision (F053)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from jarvis.core.paths import get_jarvis_home


def _pid_file(home: Path | None = None) -> Path:
    root = home or get_jarvis_home(create=True)
    return root / "jarvis.pid.json"


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        line = proc.stdout.strip()
        if not line or "No tasks are running" in line:
            return False
        low = line.lower()
        return any(tok in low for tok in ("python", "jarvis", "uvicorn"))
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def write_pid_record(pid: int, *, host: str, port: int, home: Path | None = None) -> Path:
    path = _pid_file(home)
    path.write_text(
        json.dumps({"pid": pid, "host": host, "port": port, "started_at": time.time()}, indent=2),
        encoding="utf-8",
    )
    return path


def read_pid_status(home: Path | None = None) -> dict[str, Any]:
    path = _pid_file(home)
    if not path.is_file():
        return {"running": False, "pid": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
        alive = _is_pid_running(pid)
        if not alive:
            path.unlink(missing_ok=True)
        return {
            "running": alive,
            "pid": pid if alive else None,
            "host": data.get("host"),
            "port": data.get("port"),
            "started_at": data.get("started_at"),
        }
    except (OSError, json.JSONDecodeError, ValueError):
        return {"running": False, "pid": None}


def stop_daemon(home: Path | None = None) -> dict[str, Any]:
    st = read_pid_status(home)
    pid = st.get("pid")
    if not st["running"] or not pid:
        return {"stopped": False, "reason": "not_running"}
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True)
        else:
            os.kill(int(pid), signal.SIGTERM)
    finally:
        _pid_file(home).unlink(missing_ok=True)
    return {"stopped": True, "pid": pid}


def spawn_daemon(
    *,
    host: str,
    port: int,
    a2a: bool = False,
    home: Path | None = None,
) -> dict[str, Any]:
    root = home or get_jarvis_home(create=True)
    logs_dir = root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "server.log"

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "jarvis.api.app:create_app",
        "--factory",
        "--host",
        host,
        "--port",
        str(port),
    ]
    env = os.environ.copy()
    env["JARVIS_HOST"] = host
    env["JARVIS_PORT"] = str(port)
    if a2a:
        env["JARVIS_ENABLE_A2A"] = "1"

    log_fh = open(log_path, "ab")
    try:
        kwargs: dict[str, Any] = {
            "stdout": log_fh,
            "stderr": subprocess.STDOUT,
            "env": env,
            "close_fds": True,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kwargs)
    finally:
        log_fh.close()

    write_pid_record(proc.pid, host=host, port=port, home=root)
    return {"started": True, "pid": proc.pid, "host": host, "port": port, "log_path": str(log_path)}
