"""Host hardware profiler and local model tier recommendation (F001)."""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

from jarvis.core.types import GpuInfo, HardwareInfo

_GPU_PROBE_LOCK = threading.Lock()
_GPU_PROBE_CACHE: tuple[float, float | None, int | None, int | None] = (0.0, None, None, None)
_GPU_PROBE_TTL_SECONDS = 5.0


def detect_physical_cores() -> int | None:
    """Return actual physical CPU core count when queryable from the OS, else None."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            length = ctypes.c_ulong(0)
            k32.GetLogicalProcessorInformation(None, ctypes.byref(length))
            if length.value > 0:
                buf = (ctypes.c_ubyte * length.value)()
                if k32.GetLogicalProcessorInformation(ctypes.byref(buf), ctypes.byref(length)):
                    # SYSTEM_LOGICAL_PROCESSOR_INFORMATION is 24 bytes on 64-bit / 24-32 bytes;
                    # Relationship field sits immediately after ULONG_PTR ProcessorMask
                    step = ctypes.sizeof(ctypes.c_void_p) + 24
                    if ctypes.sizeof(ctypes.c_void_p) == 8:
                        step = 32
                    elif ctypes.sizeof(ctypes.c_void_p) == 4:
                        step = 24
                    cores = 0
                    for off in range(0, length.value - step + 1, step):
                        rel = ctypes.c_int.from_buffer_copy(buf, off + ctypes.sizeof(ctypes.c_void_p)).value
                        if rel == 0:  # RelationProcessorCore
                            cores += 1
                    if cores > 0:
                        return cores
        except Exception:
            pass
    elif sys_name == "linux":
        try:
            lines = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
            phys_pairs = set()
            phys_id = ""
            core_id = ""
            for ln in lines:
                if ln.startswith("physical id"):
                    phys_id = ln.split(":", 1)[1].strip()
                elif ln.startswith("core id"):
                    core_id = ln.split(":", 1)[1].strip()
                elif not ln.strip() and core_id:
                    phys_pairs.add((phys_id, core_id))
                    phys_id = core_id = ""
            if phys_pairs:
                return len(phys_pairs)
        except Exception:
            pass
    return None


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


def detect_live_resources(
    include_gpu: bool = False,
    *,
    refresh: bool = False,
) -> dict[str, float | int | None]:
    """Read real-time host free RAM, load percentage, CPU threads, and optional NVIDIA GPU usage."""
    ram_available_gb: float | None = None
    memory_load_pct: int | None = None
    gpu_vram_used_gb: float | None = None
    gpu_utilization_pct: int | None = None
    gpu_temp_c: int | None = None

    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:

            class _LiveMemoryStatusEx(ctypes.Structure):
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

            stat = _LiveMemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_LiveMemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                ram_available_gb = round(stat.ullAvailPhys / (1024**3), 2)
                memory_load_pct = int(stat.dwMemoryLoad)
        except Exception:
            pass
    elif sys_name == "linux":
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            total_kb = 0
            avail_kb = 0
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
            if avail_kb > 0:
                ram_available_gb = round(avail_kb / (1024**2), 2)
            if total_kb > 0 and avail_kb > 0:
                memory_load_pct = round(((total_kb - avail_kb) / total_kb) * 100)
        except Exception:
            pass

    if include_gpu:
        global _GPU_PROBE_CACHE
        now = time.monotonic()
        with _GPU_PROBE_LOCK:
            cached_at, cached_vram, cached_util, cached_temp = _GPU_PROBE_CACHE
            if not refresh and cached_at > 0 and (now - cached_at) < _GPU_PROBE_TTL_SECONDS:
                gpu_vram_used_gb = cached_vram
                gpu_utilization_pct = cached_util
                gpu_temp_c = cached_temp
            else:
                try:
                    proc = subprocess.run(
                        [
                            "nvidia-smi",
                            "--query-gpu=memory.used,utilization.gpu,temperature.gpu",
                            "--format=csv,noheader,nounits",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=1.5,
                    )
                    if proc.returncode == 0 and proc.stdout.strip():
                        first = proc.stdout.strip().splitlines()[0]
                        parts = [p.strip() for p in first.split(",")]
                        if len(parts) >= 2:
                            gpu_vram_used_gb = round(float(parts[0]) / 1024.0, 2)
                            gpu_utilization_pct = int(float(parts[1]))
                        if len(parts) >= 3 and parts[2].replace(".", "", 1).isdigit():
                            gpu_temp_c = int(float(parts[2]))
                except Exception:
                    pass
                _GPU_PROBE_CACHE = (now, gpu_vram_used_gb, gpu_utilization_pct, gpu_temp_c)

    return {
        "ram_available_gb": ram_available_gb,
        "memory_load_pct": memory_load_pct,
        "cpu_threads": os.cpu_count() or 1,
        "cpu_physical_cores": detect_physical_cores(),
        "gpu_vram_used_gb": gpu_vram_used_gb,
        "gpu_utilization_pct": gpu_utilization_pct,
        "gpu_temp_c": gpu_temp_c,
    }


def get_process_memory_mb() -> dict[str, float]:
    """Read current Python backend process RSS and private commit MB without spawning subprocesses."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            get_mem = getattr(k32, "K32GetProcessMemoryInfo", None)
            if get_mem is not None:

                class _PMC(ctypes.Structure):
                    _fields_ = [
                        ("cb", ctypes.c_uint32),
                        ("PageFaultCount", ctypes.c_uint32),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t),
                    ]

                get_mem.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PMC), ctypes.c_uint32]
                get_mem.restype = ctypes.c_int
                pmc = _PMC()
                pmc.cb = ctypes.sizeof(_PMC)
                if get_mem(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                    return {
                        "rss_mb": round(pmc.WorkingSetSize / 1048576.0, 1),
                        "private_mb": round(pmc.PagefileUsage / 1048576.0, 1),
                    }
        except Exception:
            pass
    elif sys_name == "linux":
        try:
            for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return {"rss_mb": round(kb / 1024.0, 1), "private_mb": round(kb / 1024.0, 1)}
        except Exception:
            pass
    return {"rss_mb": 0.0, "private_mb": 0.0}


def effective_ollama_num_ctx(
    configured_num_ctx: int,
    hardware: HardwareInfo | None = None,
    free_ram_gb: float | None = None,
) -> int:
    """Cap Ollama context window conservatively on 8 GB / low-free-RAM hosts."""
    ctx = max(512, int(configured_num_ctx or 4096))
    hw = hardware or detect_hardware()
    if hw.ram_gb <= 8.5:
        if free_ram_gb is not None and free_ram_gb < 1.5:
            return min(ctx, 2048)
        return min(ctx, 4096)
    return ctx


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
        return "qwen2.5:3b"
    return ""
