"""Isolated subprocess and optional Docker container runner (F036)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SandboxMode = Literal["none", "subprocess", "docker"]

_STRIP_ENV_PREFIXES = (
    "OPENAI_",
    "ANTHROPIC_",
    "GEMINI_",
    "GOOGLE_",
    "OPENROUTER_",
    "DEEPSEEK_",
    "MINIMAX_",
    "NIM_",
    "TAVILY_",
    "AWS_",
    "GITHUB_",
    "JARVIS_API_KEY",
    "TELEGRAM_",
    "DISCORD_",
    "SLACK_",
)


class SandboxExecutionError(RuntimeError):
    """Raised when an execution sandbox rejects or fails to launch."""


@dataclass(slots=True)
class SandboxResult:
    """Normalized execution output from a sandboxed command or Python script."""

    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    mode_used: str
    duration_seconds: float


def _scrubbed_env() -> dict[str, str]:
    """Return environment with sensitive credential variables stripped."""
    clean: dict[str, str] = {}
    for k, v in os.environ.items():
        upper = k.upper()
        if any(upper.startswith(p) for p in _STRIP_ENV_PREFIXES):
            continue
        if "SECRET" in upper or "TOKEN" in upper or "PASSWORD" in upper:
            continue
        clean[k] = v
    clean["PYTHONNOUSERSITE"] = "1"
    return clean


class SandboxRunner:
    """Executes shell commands or Python snippets inside isolated workspaces or Docker."""

    def __init__(
        self,
        *,
        mode: SandboxMode = "subprocess",
        default_timeout: float = 30.0,
        docker_image: str = "python:3.11-slim",
        fallback_to_subprocess: bool = False,
    ) -> None:
        self.mode = mode
        self.default_timeout = default_timeout
        self.docker_image = docker_image
        self.fallback_to_subprocess = fallback_to_subprocess

    @staticmethod
    def docker_available() -> bool:
        return shutil.which("docker") is not None

    def run_command(
        self,
        command: str,
        *,
        cwd: str | Path | None = None,
        timeout: float | None = None,
        mode: SandboxMode | None = None,
    ) -> SandboxResult:
        chosen = mode or self.mode
        limit = timeout or self.default_timeout
        started = time.perf_counter()

        if chosen == "docker":
            if self.docker_available():
                return self._run_docker_cmd(command, cwd=cwd, timeout=limit, started=started)
            if not self.fallback_to_subprocess:
                raise SandboxExecutionError(
                    "Docker CLI is not installed on this host. Switch sandbox_mode to 'subprocess' "
                    "or install Docker Engine."
                )
            res = self._run_subprocess_cmd(command, cwd=cwd, timeout=limit, started=started)
            res.mode_used = "subprocess_fallback"
            return res

        return self._run_subprocess_cmd(command, cwd=cwd, timeout=limit, started=started)

    def _run_subprocess_cmd(
        self,
        command: str,
        *,
        cwd: str | Path | None,
        timeout: float,
        started: float,
    ) -> SandboxResult:
        if cwd is not None:
            work = str(Path(cwd).expanduser().resolve())
            return self._exec_subproc(command, work, timeout, started, mode_label=self.mode)
        with tempfile.TemporaryDirectory(prefix="jarvis_sbx_") as tmpdir:
            return self._exec_subproc(command, tmpdir, timeout, started, mode_label="subprocess")

    @staticmethod
    def _exec_subproc(
        command: str,
        work_dir: str,
        timeout: float,
        started: float,
        *,
        mode_label: str,
    ) -> SandboxResult:
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=work_dir,
                env=_scrubbed_env(),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return SandboxResult(
                stdout=proc.stdout,
                stderr=proc.stderr,
                exit_code=int(proc.returncode),
                timed_out=False,
                mode_used=mode_label,
                duration_seconds=round(time.perf_counter() - started, 4),
            )
        except subprocess.TimeoutExpired as exc:
            out = (
                exc.stdout.decode("utf-8", errors="replace")
                if isinstance(exc.stdout, bytes)
                else (exc.stdout or "")
            )
            err = (
                exc.stderr.decode("utf-8", errors="replace")
                if isinstance(exc.stderr, bytes)
                else (exc.stderr or "")
            )
            return SandboxResult(
                stdout=out,
                stderr=(err + f"\nTimed out after {timeout}s").strip(),
                exit_code=-1,
                timed_out=True,
                mode_used=mode_label,
                duration_seconds=round(time.perf_counter() - started, 4),
            )

    def _run_docker_cmd(
        self,
        command: str,
        *,
        cwd: str | Path | None,
        timeout: float,
        started: float,
    ) -> SandboxResult:
        cmd: list[str] = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--memory",
            "512m",
            "--cpus",
            "1.0",
        ]
        if cwd is not None:
            resolved = str(Path(cwd).expanduser().resolve())
            cmd.extend(["-v", f"{resolved}:/workspace:rw", "-w", "/workspace"])
        cmd.extend([self.docker_image, "/bin/sh", "-c", command])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return SandboxResult(
                stdout=proc.stdout,
                stderr=proc.stderr,
                exit_code=int(proc.returncode),
                timed_out=False,
                mode_used="docker",
                duration_seconds=round(time.perf_counter() - started, 4),
            )
        except subprocess.TimeoutExpired:
            return SandboxResult(
                stdout="",
                stderr=f"Docker execution timed out after {timeout}s",
                exit_code=-1,
                timed_out=True,
                mode_used="docker",
                duration_seconds=round(time.perf_counter() - started, 4),
            )

    def run_python(
        self,
        code: str,
        *,
        cwd: str | Path | None = None,
        timeout: float | None = None,
        mode: SandboxMode | None = None,
    ) -> SandboxResult:
        """Execute a Python snippet inside an isolated temporary script."""
        chosen = mode or self.mode
        limit = timeout or self.default_timeout
        started = time.perf_counter()

        with tempfile.TemporaryDirectory(prefix="jarvis_py_") as tmpdir:
            script = Path(tmpdir) / "snippet.py"
            script.write_text(code, encoding="utf-8")
            work = str(Path(cwd).expanduser().resolve()) if cwd else tmpdir
            if chosen == "docker":
                return self.run_command(
                    f"python -I {script.name}",
                    cwd=tmpdir,
                    timeout=limit,
                    mode="docker",
                )
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", str(script)],
                    cwd=work,
                    env=_scrubbed_env(),
                    capture_output=True,
                    text=True,
                    timeout=limit,
                )
                return SandboxResult(
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    exit_code=int(proc.returncode),
                    timed_out=False,
                    mode_used="subprocess",
                    duration_seconds=round(time.perf_counter() - started, 4),
                )
            except subprocess.TimeoutExpired:
                return SandboxResult(
                    stdout="",
                    stderr=f"Python execution timed out after {limit}s",
                    exit_code=-1,
                    timed_out=True,
                    mode_used="subprocess",
                    duration_seconds=round(time.perf_counter() - started, 4),
                )
