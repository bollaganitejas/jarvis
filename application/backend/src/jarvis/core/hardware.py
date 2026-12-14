"""Host hardware profiler and local model tier recommendation (F001)."""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
from pathlib import Path

from jarvis.core.types import GpuInfo, HardwareInfo


def detect_total_ram_gb() -> float:
    """Detect system physical RAM in gigabytes across Windows, Linux, and macOS."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return round(stat.ullTotalPhys / (1024**3), 2)
        except Exception:
            pass

    if sys_name == "linux":
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024**2), 2)
        except Exception:
            pass

    if sys_name == "darwin":
        try:
            proc = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip().isdigit():
                return round(int(proc.stdout.strip()) / (1024**3), 2)
        except Exception:
            pass

    return 8.0


def detect_gpu() -> GpuInfo | None:
    """Best-effort detection of NVIDIA, AMD, or Apple Silicon GPU resources."""
    sys_name = platform.system().lower()

    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            first_name, first_mem = lines[0].split(",", 1)
            vram_gb = round(float(first_mem.strip()) / 1024.0, 2)
            return GpuInfo(
                vendor="nvidia",
                name=first_name.strip(),
                vram_gb=vram_gb,
                count=len(lines),
            )
    except Exception:
        pass

    if sys_name == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}:
        ram_gb = detect_total_ram_gb()
        return GpuInfo(
            vendor="apple",
            name="Apple Silicon Unified GPU",
            vram_gb=round(ram_gb * 0.75, 2),
            count=1,
        )

    try:
        proc = subprocess.run(
            ["rocm-smi", "--showproductname"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return GpuInfo(vendor="amd", name="AMD ROCm GPU", vram_gb=0.0, count=1)
    except Exception:
        pass

    return None


def detect_hardware() -> HardwareInfo:
    """Gather host platform, CPU, RAM, and optional GPU profile."""
    return HardwareInfo(
        platform=platform.system().lower(),
        cpu_brand=platform.processor() or platform.machine() or "unknown",
        cpu_count=os.cpu_count() or 1,
        ram_gb=detect_total_ram_gb(),
        gpu=detect_gpu(),
    )


def available_memory_gb(hw: HardwareInfo) -> float:
    """Estimate memory budget usable for local inference weights."""
    if hw.gpu and hw.gpu.vram_gb > 0:
        return hw.gpu.vram_gb
    return max(0.0, round(hw.ram_gb * 0.7, 2))


def recommend_engine(hw: HardwareInfo) -> str:
    """Recommend default inference backend for detected hardware."""
    if hw.platform == "darwin" and hw.gpu and hw.gpu.vendor == "apple":
        return "ollama"
    if hw.gpu and hw.gpu.vendor == "nvidia" and hw.gpu.vram_gb >= 24.0:
        return "ollama"
    return "ollama"


def recommend_model(hw: HardwareInfo, engine: str = "ollama") -> str:
    """Select an appropriately sized local model tier based on available memory."""
    avail = available_memory_gb(hw)
    if avail >= 36.0:
        return "qwen3.5:27b"
    if avail >= 14.0:
        return "qwen3.5:9b"
    if avail >= 6.0:
        return "qwen3.5:4b"
    if avail >= 3.0:
        return "qwen3.5:2b"
    return ""
