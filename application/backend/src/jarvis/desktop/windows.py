"""Windows 11 Desktop Integration Service with allowlists, approvals, audit logs & emergency stop."""

from __future__ import annotations

import csv
import ctypes
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import webbrowser
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_hardware, detect_live_resources
from jarvis.core.paths import get_jarvis_home
from jarvis.memory.ingestion import extract_text_from_file
from jarvis.memory.knowledge_engine import _is_broad_system_root, validate_url_static
from jarvis.plugins.manifest import (
    PluginApprovalRequiredError,
    PluginDefinition,
    PluginManifest,
    PluginPermissionError,
)
from jarvis.security import (
    ApprovalStore,
    AuditLogger,
    Capability,
    SecretScanner,
    SecurityEvent,
    SecurityEventType,
    is_sensitive_file,
    validate_allowed_path,
)

_SHELL_META_RE = re.compile(r"[;&|`$><\r\n]")

PROTECTED_PROCESS_NAMES = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "winlogon.exe",
        "fontdrvhost.exe",
        "dwm.exe",
        "explorer.exe",
    }
)

DEFAULT_CONFIGURED_WEBSITES: dict[str, str] = {
    "github": "https://github.com",
    "ollama": "https://ollama.com",
    "fastapi": "https://fastapi.tiangolo.com",
    "python": "https://docs.python.org/3/",
}

_APP_ALIASES: dict[str, str] = {
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "calc": "calculator",
    "win calculator": "calculator",
    "notes": "notepad",
    "file explorer": "explorer",
    "files": "explorer",
    "windows terminal": "terminal",
    "wt": "terminal",
    "powershell": "powershell",
}


class DesktopPermissionError(PermissionError):
    """Raised when path, allowlist, or clipboard/screenshot permission denies an action."""


class DesktopEmergencyStopError(DesktopPermissionError):
    """Raised whenever emergency stop is active on desktop operations."""


class DesktopApprovalRequiredError(RuntimeError):
    """Raised when a sensitive/destructive desktop action awaits user approval."""

    def __init__(self, approval: dict[str, Any]) -> None:
        self.approval = approval
        super().__init__(
            f"Approval required for '{approval.get('action_type')}' (approval_id={approval.get('id')})"
        )


def _default_allowed_apps() -> dict[str, list[str]]:
    if platform.system().lower() == "windows":
        apps: dict[str, list[str]] = {
            "calculator": ["calc.exe"],
            "notepad": ["notepad.exe"],
            "explorer": ["explorer.exe"],
            "powershell": ["powershell.exe", "-NoExit"],
            "python": [sys.executable, "--version"],
        }
        code_exe = shutil.which("code") or shutil.which("Code.exe")
        if not code_exe:
            candidate = Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code" / "Code.exe"
            if candidate.is_file():
                code_exe = str(candidate)
        if code_exe:
            apps["vscode"] = [code_exe]
        else:
            apps["vscode"] = ["code"]
        wt = shutil.which("wt.exe")
        if wt:
            apps["terminal"] = [wt]
        return apps
    return {
        "calculator": ["gnome-calculator"],
        "notepad": ["gedit"],
        "explorer": ["xdg-open", "."],
        "vscode": ["code"],
        "python": [sys.executable, "--version"],
    }


def _default_workflows(cwd: Path) -> dict[str, dict[str, Any]]:
    return {
        "project_tests": {
            "name": "Run Project Tests",
            "description": "Execute pytest suite inside an authorized workspace cleanly (no shell).",
            "command": [sys.executable, "-m", "pytest", "-q"],
            "cwd": str(cwd),
            "requires_approval": True,
        },
        "git_status": {
            "name": "Workspace Git Status",
            "description": "Inspect short git working tree status safely.",
            "command": ["git", "status", "--short"],
            "cwd": str(cwd),
            "requires_approval": False,
        },
        "lint_check": {
            "name": "Run Python Ruff Lint",
            "description": "Check backend code formatting and lint rules without shell access.",
            "command": [sys.executable, "-m", "ruff", "check", "src"],
            "cwd": str(cwd),
            "requires_approval": True,
        },
    }


@dataclass(slots=True)
class DesktopPolicy:
    """Persistent permission-controlled policy for Windows desktop intelligence."""

    authorized_dirs: list[str] = field(default_factory=list)
    allowed_apps: dict[str, list[str]] = field(default_factory=_default_allowed_apps)
    configured_websites: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_CONFIGURED_WEBSITES))
    selected_processes: list[str] = field(
        default_factory=lambda: [
            "ollama.exe",
            "ollama",
            "python.exe",
            "python",
            "Code.exe",
            "node.exe",
            "chrome.exe",
            "msedge.exe",
        ]
    )
    selected_notification_apps: list[str] = field(
        default_factory=lambda: ["jarvis", "VisualStudioCode", "GitHub", "Windows.SystemToast"]
    )
    allow_clipboard: bool = False
    allow_screenshots: bool = False
    emergency_stop: bool = False
    emergency_reason: str = ""
    emergency_triggered_at: str = ""
    approved_workflows: dict[str, dict[str, Any]] = field(default_factory=dict)


def _encode_bgra_to_png(bgra_bytes: bytes, width: int, height: int) -> bytes:
    """Encode bottom-up or top-down 32-bit BGRA pixels into valid PNG bytes via stdlib zlib."""
    rows: list[bytes] = []
    stride = width * 4
    for y in range(height):
        offset = y * stride
        row = bgra_bytes[offset : offset + stride]
        rgba = bytearray(1 + stride)
        rgba[0] = 0
        for x in range(0, stride, 4):
            rgba[1 + x] = row[x + 2]
            rgba[1 + x + 1] = row[x + 1]
            rgba[1 + x + 2] = row[x]
            rgba[1 + x + 3] = 255
        rows.append(bytes(rgba))
    raw_scan = b"".join(rows)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw_scan, 6))
        + _chunk(b"IEND", b"")
    )


def _windows_read_clipboard() -> str:
    if platform.system().lower() != "windows":
        raise DesktopPermissionError("Native Windows clipboard requires a Windows desktop session.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(None):
        raise RuntimeError("Unable to open Windows clipboard.")
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr) or ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _windows_write_clipboard(text: str) -> None:
    if platform.system().lower() != "windows":
        raise DesktopPermissionError("Native Windows clipboard requires a Windows desktop session.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    data = (text + "\x00").encode("utf-16-le")
    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hmem:
        raise MemoryError("Failed allocating Windows global clipboard memory.")
    ptr = kernel32.GlobalLock(hmem)
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(hmem)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(hmem)
        raise RuntimeError("Unable to open Windows clipboard for writing.")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            raise RuntimeError("SetClipboardData failed.")
    finally:
        user32.CloseClipboard()


def _windows_clear_clipboard() -> None:
    if platform.system().lower() != "windows":
        raise DesktopPermissionError("Native Windows clipboard requires a Windows desktop session.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        raise RuntimeError("Unable to open Windows clipboard.")
    try:
        user32.EmptyClipboard()
    finally:
        user32.CloseClipboard()


def _windows_capture_screen_png(out_path: Path) -> dict[str, Any]:
    if platform.system().lower() != "windows":
        raise DesktopPermissionError("Native Windows screen capture requires Windows GUI host.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    gdi32 = ctypes.windll.gdi32  # type: ignore[attr-defined]
    user32.GetDesktopWindow.restype = ctypes.c_void_p
    user32.GetWindowDC.argtypes = [ctypes.c_void_p]
    user32.GetWindowDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.BitBlt.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint32,
    ]
    width = int(user32.GetSystemMetrics(0))
    height = int(user32.GetSystemMetrics(1))
    if width <= 0 or height <= 0:
        raise RuntimeError("No active display geometry detected.")

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    hdesktop = user32.GetDesktopWindow()
    hdc_screen = user32.GetWindowDC(hdesktop)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)
    SRCCOPY = 0x00CC0020
    try:
        gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, 0, 0, SRCCOPY)
        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = width
        bmi.biHeight = -height  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), 0)
        png_bytes = _encode_bgra_to_png(buf.raw, width, height)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png_bytes)
        return {"path": str(out_path), "width": width, "height": height, "size_bytes": len(png_bytes)}
    finally:
        gdi32.SelectObject(hdc_mem, old_obj)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hdesktop, hdc_screen)


def _windows_enum_windows() -> list[dict[str, Any]]:
    if platform.system().lower() != "windows":
        return []
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    items: list[dict[str, Any]] = []

    def _cb(hwnd: int, _lparam: int) -> bool:
        handle = ctypes.c_void_p(hwnd)
        if not user32.IsWindowVisible(handle):
            return True
        length = user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        items.append({"hwnd": int(hwnd), "title": title, "pid": int(pid.value)})
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return items


def _windows_window_action(hwnd: int, action: str) -> dict[str, Any]:
    if platform.system().lower() != "windows":
        raise DesktopPermissionError("Window control requires a Windows desktop session.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    handle = ctypes.c_void_p(hwnd)
    act = action.lower().strip()
    if act == "minimize":
        user32.ShowWindow(handle, 6)
    elif act == "maximize":
        user32.ShowWindow(handle, 3)
    elif act == "restore":
        user32.ShowWindow(handle, 9)
    elif act == "focus":
        user32.ShowWindow(handle, 9)
        user32.SetForegroundWindow(handle)
    elif act == "close":
        WM_CLOSE = 0x0010
        user32.PostMessageW(handle, WM_CLOSE, None, None)
    else:
        raise ValueError(f"Unsupported window action: {action!r}")
    return {"hwnd": hwnd, "action": act, "applied": True}


_PROC_CACHE_LOCK = threading.Lock()
_PROC_CACHE: tuple[float, list[dict[str, Any]]] = (0.0, [])
_DISK_CACHE_LOCK = threading.Lock()
_DISK_CACHE: tuple[float, list[dict[str, Any]]] = (0.0, [])


def _windows_list_processes(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    if platform.system().lower() != "windows":
        return [{"name": "python", "pid": os.getpid(), "session": "Console", "memory_kb": 0}]
    now = time.monotonic()
    with _PROC_CACHE_LOCK:
        cached_at, cached_rows = _PROC_CACHE
        if not force_refresh and cached_at > 0 and (now - cached_at) < 2.5 and cached_rows:
            return [dict(r) for r in cached_rows]
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class _PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260),
            ]

        class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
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

        kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        get_mem_info = getattr(kernel32, "K32GetProcessMemoryInfo", None)
        if get_mem_info is not None:
            get_mem_info.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                ctypes.c_uint32,
            ]
            get_mem_info.restype = ctypes.c_int

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_VM_READ = 0x0010

        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap and snap != INVALID_HANDLE_VALUE:
            try:
                entry = _PROCESSENTRY32W()
                entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
                procs: list[dict[str, Any]] = []
                if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                    while True:
                        pid = int(entry.th32ProcessID)
                        mem_kb = 0
                        if get_mem_info is not None and pid > 4:
                            hproc = kernel32.OpenProcess(
                                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
                            )
                            if not hproc:
                                hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                            if hproc:
                                try:
                                    pmc = _PROCESS_MEMORY_COUNTERS()
                                    pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
                                    if get_mem_info(hproc, ctypes.byref(pmc), pmc.cb):
                                        mem_kb = int(pmc.WorkingSetSize // 1024)
                                finally:
                                    kernel32.CloseHandle(hproc)
                        procs.append(
                            {
                                "name": entry.szExeFile,
                                "pid": pid,
                                "session": "Win32",
                                "memory_kb": mem_kb,
                            }
                        )
                        if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                            break
                if procs:
                    with _PROC_CACHE_LOCK:
                        globals()["_PROC_CACHE"] = (time.monotonic(), [dict(r) for r in procs])
                    return procs
            finally:
                kernel32.CloseHandle(snap)
    except Exception:
        pass

    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
        )
        if proc.returncode != 0:
            return []
        out: list[dict[str, Any]] = []
        reader = csv.reader(io.StringIO(proc.stdout))
        for row in reader:
            if len(row) < 5:
                continue
            name, pid_s, sess, _snum, mem_s = row[:5]
            try:
                pid = int(pid_s.strip())
            except ValueError:
                continue
            digits = "".join(ch for ch in mem_s if ch.isdigit())
            mem_kb = int(digits) if digits else 0
            out.append({"name": name.strip(), "pid": pid, "session": sess.strip(), "memory_kb": mem_kb})
        with _PROC_CACHE_LOCK:
            globals()["_PROC_CACHE"] = (time.monotonic(), [dict(r) for r in out])
        return out
    except (subprocess.TimeoutExpired, OSError):
        return [{"name": "python.exe", "pid": os.getpid(), "session": "Console", "memory_kb": 0}]


def _windows_read_action_center(
    selected_apps: list[str], limit: int = 20
) -> tuple[list[dict[str, Any]], str]:
    if platform.system().lower() != "windows":
        return [], "Windows Action Center notifications are only available on Windows 11 hosts."
    db_path = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft"
        / "Windows"
        / "Notifications"
        / "wpndatabase.db"
    )
    if not db_path.is_file():
        return [], "Windows notification database not present on this profile."
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5)
        try:
            rows = conn.execute(
                """
                SELECT n.Id, n.Payload, h.PrimaryId, n.ArrivalTime
                FROM Notification n
                LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                ORDER BY n.ArrivalTime DESC
                LIMIT ?
                """,
                (max(limit * 3, 30),),
            ).fetchall()
            allowed_low = [a.lower() for a in selected_apps if a.strip()]
            parsed: list[dict[str, Any]] = []
            for nid, payload, app_id, arrival in rows:
                app_str = str(app_id or "")
                if allowed_low and not any(a in app_str.lower() for a in allowed_low):
                    continue
                text_raw = (
                    payload.decode("utf-8", errors="replace")
                    if isinstance(payload, bytes)
                    else str(payload or "")
                )
                texts = re.findall(r"<text[^>]*>(.*?)</text>", text_raw, re.DOTALL | re.IGNORECASE)
                clean_texts = [re.sub(r"\s+", " ", t).strip() for t in texts if t.strip()]
                parsed.append(
                    {
                        "id": f"win_{nid}",
                        "source": "windows_toast",
                        "app_id": app_str,
                        "title": clean_texts[0] if clean_texts else app_str,
                        "message": " — ".join(clean_texts[1:]) if len(clean_texts) > 1 else "",
                        "arrival_time": str(arrival or ""),
                    }
                )
                if len(parsed) >= limit:
                    break
            return parsed, "ok"
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return [], f"Windows notification DB unavailable ({exc})."


def _list_disk_volumes(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    now = time.monotonic()
    with _DISK_CACHE_LOCK:
        cached_at, cached_disks = _DISK_CACHE
        if not force_refresh and cached_at > 0 and (now - cached_at) < 10.0 and cached_disks:
            return [dict(d) for d in cached_disks]
    roots: list[str] = []
    if platform.system().lower() == "windows":
        try:
            buf = ctypes.create_unicode_buffer(512)
            n = ctypes.windll.kernel32.GetLogicalDriveStringsW(511, buf)  # type: ignore[attr-defined]
            if n > 0:
                raw_chars = ctypes.wstring_at(buf, n)
                roots = [s for s in raw_chars.split("\x00") if s.strip()]
        except Exception:
            roots = []
    if not roots:
        roots = [str(Path.cwd().anchor or "/")]

    disks: list[dict[str, Any]] = []
    for root in roots:
        try:
            usage = shutil.disk_usage(root)
            disks.append(
                {
                    "drive": root,
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "used_pct": round((usage.used / max(1, usage.total)) * 100, 1),
                }
            )
        except OSError:
            continue
    with _DISK_CACHE_LOCK:
        globals()["_DISK_CACHE"] = (time.monotonic(), [dict(d) for d in disks])
    return disks


_CPU_SAMPLE_STATE: dict[str, tuple[int, int] | None] = {"prev": None}


def _detect_cpu_load_pct() -> float | None:
    if platform.system().lower() == "windows":
        try:

            class _FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

            def _ft_val(ft: _FILETIME) -> int:
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

            idle_ft, kern_ft, user_ft = _FILETIME(), _FILETIME(), _FILETIME()
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            if _CPU_SAMPLE_STATE["prev"] is None:
                if k32.GetSystemTimes(ctypes.byref(idle_ft), ctypes.byref(kern_ft), ctypes.byref(user_ft)):
                    _CPU_SAMPLE_STATE["prev"] = (_ft_val(idle_ft), _ft_val(kern_ft) + _ft_val(user_ft))
                    time.sleep(0.12)
            if k32.GetSystemTimes(ctypes.byref(idle_ft), ctypes.byref(kern_ft), ctypes.byref(user_ft)):
                cur_idle = _ft_val(idle_ft)
                cur_total = _ft_val(kern_ft) + _ft_val(user_ft)
                prev = _CPU_SAMPLE_STATE["prev"]
                if prev is not None:
                    d_idle = cur_idle - prev[0]
                    d_total = cur_total - prev[1]
                    if d_total > 0:
                        _CPU_SAMPLE_STATE["prev"] = (cur_idle, cur_total)
                        return round(max(0.0, min(100.0, ((d_total - d_idle) / d_total) * 100.0)), 1)
                _CPU_SAMPLE_STATE["prev"] = (cur_idle, cur_total)
        except Exception:
            pass
    return None


class WindowsDesktopService:
    """Permission-controlled, offline-capable Windows 11 desktop integration engine."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        config: Any = None,
        approval_store: ApprovalStore | None = None,
        audit_logger: AuditLogger | None = None,
        bus: EventBus | None = None,
        notification_service: Any = None,
        knowledge_service: Any = None,
        hardware: Any = None,
        working_dir: Path | None = None,
        launcher_fn: Callable[[list[str]], int] | None = None,
        opener_fn: Callable[[Path], None] | None = None,
        clipboard_get_fn: Callable[[], str] | None = None,
        clipboard_set_fn: Callable[[str], None] | None = None,
        clipboard_clear_fn: Callable[[], None] | None = None,
        screenshot_fn: Callable[[Path], dict[str, Any]] | None = None,
        process_list_fn: Callable[[], list[dict[str, Any]]] | None = None,
        process_kill_fn: Callable[[int], bool] | None = None,
        window_enum_fn: Callable[[], list[dict[str, Any]]] | None = None,
        window_action_fn: Callable[[int, str], dict[str, Any]] | None = None,
        url_open_fn: Callable[[str], bool] | None = None,
        workflow_runner_fn: Callable[[list[str], Path], dict[str, Any]] | None = None,
        win_notif_reader_fn: Callable[[list[str], int], tuple[list[dict[str, Any]], str]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._home = Path(home) if home is not None else get_jarvis_home(create=True)
        self._policy_path = self._home / "desktop_policy.json"
        self._screenshots_dir = self._home / "screenshots"
        self._config = config
        self._approvals = approval_store
        self._audit = audit_logger
        self._bus = bus
        self._notifications = notification_service
        self._knowledge = knowledge_service
        self._hardware = hardware
        self._cwd = Path(working_dir or Path.cwd()).resolve()
        self._scanner = SecretScanner()

        self._launcher_fn = launcher_fn
        self._opener_fn = opener_fn
        self._clipboard_get_fn = clipboard_get_fn or _windows_read_clipboard
        self._clipboard_set_fn = clipboard_set_fn or _windows_write_clipboard
        self._clipboard_clear_fn = clipboard_clear_fn or _windows_clear_clipboard
        self._screenshot_fn = screenshot_fn or _windows_capture_screen_png
        self._process_list_fn = process_list_fn or _windows_list_processes
        self._process_kill_fn = process_kill_fn
        self._window_enum_fn = window_enum_fn or _windows_enum_windows
        self._window_action_fn = window_action_fn or _windows_window_action
        self._url_open_fn = url_open_fn
        self._workflow_runner_fn = workflow_runner_fn
        self._win_notif_reader_fn = win_notif_reader_fn or _windows_read_action_center
        self._active_processes: dict[str, subprocess.Popen[str]] = {}

        self.policy = DesktopPolicy()
        self._load_or_init_policy()

    def _load_or_init_policy(self) -> None:
        cfg_dirs = list(getattr(getattr(self._config, "tools", None), "allowed_dirs", []) or [])
        if self._policy_path.is_file():
            try:
                raw = json.loads(self._policy_path.read_text(encoding="utf-8"))
                self.policy = DesktopPolicy(
                    authorized_dirs=[str(p) for p in raw.get("authorized_dirs", [])],
                    allowed_apps=raw.get("allowed_apps") or _default_allowed_apps(),
                    configured_websites=raw.get("configured_websites") or dict(DEFAULT_CONFIGURED_WEBSITES),
                    selected_processes=raw.get("selected_processes") or DesktopPolicy().selected_processes,
                    selected_notification_apps=(
                        raw.get("selected_notification_apps") or DesktopPolicy().selected_notification_apps
                    ),
                    allow_clipboard=bool(raw.get("allow_clipboard", False)),
                    allow_screenshots=bool(raw.get("allow_screenshots", False)),
                    emergency_stop=bool(raw.get("emergency_stop", False)),
                    emergency_reason=str(raw.get("emergency_reason") or ""),
                    emergency_triggered_at=str(raw.get("emergency_triggered_at") or ""),
                    approved_workflows=raw.get("approved_workflows") or _default_workflows(self._cwd),
                )
            except (OSError, json.JSONDecodeError):
                self.policy = DesktopPolicy()

        if not self.policy.authorized_dirs:
            seeds = list(cfg_dirs) if cfg_dirs else []
            if not _is_broad_system_root(self._cwd):
                seeds.append(str(self._cwd))
            self.policy.authorized_dirs = list(dict.fromkeys(seeds))
        if not self.policy.approved_workflows:
            self.policy.approved_workflows = _default_workflows(self._cwd)
        self._save_policy()

    def _save_policy(self) -> None:
        self._policy_path.parent.mkdir(parents=True, exist_ok=True)
        self._policy_path.write_text(json.dumps(asdict(self.policy), indent=2), encoding="utf-8")

    def _audit_event(
        self,
        action: str,
        summary: str,
        *,
        event_type: SecurityEventType = SecurityEventType.TOOL_EXECUTION,
    ) -> None:
        if self._audit is not None:
            self._audit.log(
                SecurityEvent(
                    event_type=event_type,
                    content_preview=f"desktop.{action}: {summary}"[:240],
                    action_taken=action,
                )
            )

    def _check_emergency(self) -> None:
        with self._lock:
            if self.policy.emergency_stop:
                raise DesktopEmergencyStopError(
                    f"Desktop EMERGENCY STOP is active ({self.policy.emergency_reason or 'manual halt'}). "
                    "Reset emergency stop explicitly before running desktop actions."
                )

    def _require_approval(
        self,
        *,
        action_type: str,
        description: str,
        payload: dict[str, Any],
        approved: bool,
        approval_id: str,
    ) -> None:
        if approved:
            if approval_id and self._approvals is not None:
                self._approvals.resolve(approval_id, approve=True, notes="Approved via desktop control")
            return
        if approval_id and self._approvals is not None and self._approvals.is_approved(approval_id):
            return
        if self._approvals is not None:
            req = self._approvals.request_approval(
                action_type=action_type,
                description=description,
                payload=payload,
                permission_key=f"{action_type}:{int(time.time() * 1000)}",
            )
            if self._bus is not None:
                self._bus.publish(
                    EventType.APPROVAL_REQUIRED,
                    {"request_id": req["id"], "source": "desktop", "summary": description},
                )
            raise DesktopApprovalRequiredError(req)
        raise DesktopPermissionError(f"Explicit user approval required for {action_type}.")

    # Emergency Stop ---------------------------------------------------------
    def trigger_emergency_stop(self, reason: str = "User triggered emergency stop") -> dict[str, Any]:
        terminated_pids: list[int] = []
        with self._lock:
            self.policy.emergency_stop = True
            self.policy.emergency_reason = reason.strip() or "Emergency stop activated"
            self.policy.emergency_triggered_at = datetime.now(UTC).isoformat()
            for wid, proc in list(self._active_processes.items()):
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        terminated_pids.append(proc.pid)
                except OSError:
                    pass
                self._active_processes.pop(wid, None)
            self._save_policy()
        self._audit_event(
            "emergency_stop",
            f"reason={self.policy.emergency_reason} killed_pids={terminated_pids}",
            event_type=SecurityEventType.BLOCK,
        )
        if self._bus is not None:
            self._bus.publish(
                EventType.SECURITY_BLOCK,
                {"source": "desktop", "emergency_stop": True, "reason": self.policy.emergency_reason},
            )
        if self._notifications is not None:
            self._notifications.notify(
                "task_failed",
                "Desktop Emergency Stop Activated",
                f"Halted desktop actions and stopped {len(terminated_pids)} active workflow(s).",
                severity="high",
            )
        return {
            "emergency_stop": True,
            "reason": self.policy.emergency_reason,
            "triggered_at": self.policy.emergency_triggered_at,
            "terminated_pids": terminated_pids,
        }

    def reset_emergency_stop(self, notes: str = "") -> dict[str, Any]:
        with self._lock:
            self.policy.emergency_stop = False
            self.policy.emergency_reason = ""
            self._save_policy()
        self._audit_event("emergency_stop_reset", notes or "manual_reset")
        return {"emergency_stop": False, "reset": True}

    # Policy & Authorized Paths ----------------------------------------------
    def update_policy(
        self,
        *,
        authorized_dirs: list[str] | None = None,
        allow_clipboard: bool | None = None,
        allow_screenshots: bool | None = None,
        add_website: tuple[str, str] | None = None,
        add_app: tuple[str, list[str]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if authorized_dirs is not None:
                validated: list[str] = []
                for raw in authorized_dirs:
                    p = Path(raw).expanduser().resolve()
                    if _is_broad_system_root(p):
                        raise DesktopPermissionError(
                            f"Refusing broad system root or home root '{p}' in authorized_dirs."
                        )
                    validated.append(str(p))
                self.policy.authorized_dirs = list(dict.fromkeys(validated))
            if allow_clipboard is not None:
                self.policy.allow_clipboard = bool(allow_clipboard)
            if allow_screenshots is not None:
                self.policy.allow_screenshots = bool(allow_screenshots)
            if add_website is not None:
                alias, url = add_website
                clean_url = validate_url_static(url)
                clean_alias = alias.strip().lower()
                if not clean_alias:
                    raise ValueError("Website alias cannot be empty.")
                self.policy.configured_websites[clean_alias] = clean_url
            if add_app is not None:
                app_id, cmd = add_app
                clean_id = app_id.strip().lower()
                if not clean_id or _SHELL_META_RE.search(clean_id):
                    raise ValueError("Invalid application alias.")
                if not cmd or any(_SHELL_META_RE.search(part) for part in cmd):
                    raise ValueError("Executable command contains disallowed shell metacharacters.")
                self.policy.allowed_apps[clean_id] = [str(part) for part in cmd]
            self._save_policy()
        self._audit_event("policy_update", "Updated desktop integration permissions/allowlists")
        return self.status()

    def _effective_authorized_dirs(self) -> list[str]:
        dirs = list(self.policy.authorized_dirs)
        if self._knowledge is not None:
            for d in self._knowledge.list_directories():
                if d.get("approved") and d.get("path"):
                    dirs.append(str(d["path"]))
        return list(dict.fromkeys(dirs))

    def _ensure_authorized_path(self, raw_path: str | Path) -> Path:
        target = Path(raw_path).expanduser().resolve()
        if is_sensitive_file(str(target)):
            raise DesktopPermissionError(f"Access denied to sensitive file '{target.name}'.")
        if _is_broad_system_root(target):
            raise DesktopPermissionError(f"Refusing direct access to broad system path '{target}'.")
        auth_dirs = self._effective_authorized_dirs()
        if not auth_dirs:
            raise DesktopPermissionError("No authorized desktop directories configured.")
        ok, reason = validate_allowed_path(target, auth_dirs)
        if not ok:
            raise DesktopPermissionError(reason or f"Path '{target}' is outside authorized directories.")
        return target

    # 1. Open installed applications -----------------------------------------
    def open_app(self, app_name: str, *, dry_run: bool = False) -> dict[str, Any]:
        self._check_emergency()
        raw_low = app_name.strip().lower()
        if not raw_low or _SHELL_META_RE.search(raw_low):
            raise ValueError("Invalid application identifier.")
        canonical = _APP_ALIASES.get(raw_low, raw_low)
        if canonical not in self.policy.allowed_apps:
            raise DesktopPermissionError(
                f"Application '{app_name}' is not allowlisted ({sorted(self.policy.allowed_apps)})."
            )
        cmd = list(self.policy.allowed_apps[canonical])
        if dry_run:
            self._audit_event("open_app_dry_run", f"{canonical} cmd={cmd}")
            return {"app": canonical, "command": cmd, "launched": False, "dry_run": True}

        if self._launcher_fn is not None:
            pid = int(self._launcher_fn(cmd))
        else:
            exe = cmd[0]
            if not Path(exe).is_file() and not shutil.which(exe):
                raise FileNotFoundError(
                    f"Executable '{exe}' for '{canonical}' is not installed on this host."
                )
            proc = subprocess.Popen(cmd, shell=False)
            pid = proc.pid
        self._audit_event("open_app", f"{canonical} pid={pid}")
        return {"app": canonical, "command": cmd, "launched": True, "pid": pid, "dry_run": False}

    # 2. Open folders and files ----------------------------------------------
    def open_path(self, path_or_alias: str) -> dict[str, Any]:
        self._check_emergency()
        cleaned = path_or_alias.strip()
        if not cleaned:
            raise ValueError("Path or project alias is required.")

        candidate: Path | None = None
        low = cleaned.lower()
        auth_dirs = self._effective_authorized_dirs()
        for d in auth_dirs:
            p = Path(d)
            if p.name.lower() == low or low in {
                p.name.lower(),
                f"{p.name.lower()} project",
                f"my {p.name.lower()} project",
            }:
                candidate = p
                break
        if (
            candidate is None
            and low in {"jarvis", "jarvis project", "my jarvis project", "workspace"}
            and auth_dirs
        ):
            candidate = Path(auth_dirs[0])
        if candidate is None:
            candidate = Path(cleaned)

        resolved = self._ensure_authorized_path(candidate)
        if not resolved.exists():
            raise FileNotFoundError(f"Path not found: {resolved}")

        if self._opener_fn is not None:
            self._opener_fn(resolved)
        elif hasattr(os, "startfile"):
            os.startfile(str(resolved))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(resolved)], shell=False)
        self._audit_event("open_path", str(resolved))
        return {"path": str(resolved), "is_dir": resolved.is_dir(), "opened": True}

    # 3. Search selected directories -----------------------------------------
    def search_directories(
        self,
        query: str = "",
        *,
        extension: str = "",
        directory: str = "",
        limit: int = 25,
        sort_by: str = "mtime",
    ) -> list[dict[str, Any]]:
        self._check_emergency()
        search_roots: list[Path] = []
        if directory.strip():
            search_roots = [self._ensure_authorized_path(directory)]
        else:
            for d in self._effective_authorized_dirs():
                p = Path(d)
                if p.is_dir() and not _is_broad_system_root(p):
                    search_roots.append(p)
        if not search_roots:
            raise DesktopPermissionError("No valid authorized directories available to search.")

        ext_norm = extension.strip().lower()
        if ext_norm and not ext_norm.startswith("."):
            ext_norm = f".{ext_norm}"
        terms = [
            t
            for t in re.findall(r"[a-z0-9_.-]+", query.lower())
            if t not in {"find", "my", "latest", "file", "files", "in"}
        ]

        skip = {".git", "node_modules", ".venv", "venv", "__pycache__"}
        matches: list[dict[str, Any]] = []
        scanned = 0
        for root in search_roots:
            for item in root.rglob("*"):
                scanned += 1
                if scanned > 4000:
                    break
                if not item.is_file():
                    continue
                if any(part in skip for part in item.relative_to(root).parts):
                    continue
                if is_sensitive_file(str(item)):
                    continue
                if ext_norm and item.suffix.lower() != ext_norm:
                    continue
                name_low = item.name.lower()
                if terms and not all(t in name_low or t in str(item).lower() for t in terms):
                    continue
                try:
                    st = item.stat()
                except OSError:
                    continue
                matches.append(
                    {
                        "name": item.name,
                        "path": str(item),
                        "extension": item.suffix.lower(),
                        "size_bytes": st.st_size,
                        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(),
                        "mtime": st.st_mtime,
                    }
                )
        matches.sort(
            key=lambda m: m["mtime"] if sort_by == "mtime" else m["name"].lower(),
            reverse=(sort_by == "mtime"),
        )
        self._audit_event("search_directories", f"q={query!r} ext={ext_norm!r} hits={len(matches)}")
        return matches[:limit]

    # 4. Read permitted documents --------------------------------------------
    def read_permitted_document(self, path: str, *, max_chars: int = 20000) -> dict[str, Any]:
        self._check_emergency()
        resolved = self._ensure_authorized_path(path)
        if not resolved.is_file():
            raise FileNotFoundError(f"Document not found: {resolved}")
        text, doc_type = extract_text_from_file(resolved)
        scan = self._scanner.scan(text)
        clipped = text[: max(200, max_chars)]
        self._audit_event("read_document", f"{resolved} type={doc_type} chars={len(clipped)}")
        return {
            "path": str(resolved),
            "name": resolved.name,
            "doc_type": doc_type,
            "content": clipped,
            "truncated": len(text) > len(clipped),
            "secret_warning": bool(scan.findings),
        }

    # 5. Manage clipboard with user permission -------------------------------
    def manage_clipboard(
        self,
        action: str = "read",
        *,
        text: str = "",
        approved: bool = False,
        approval_id: str = "",
    ) -> dict[str, Any]:
        self._check_emergency()
        act = action.lower().strip()
        if act not in {"read", "write", "clear"}:
            raise ValueError(f"Unsupported clipboard action: {action!r}")

        has_perm = approved or (self.policy.allow_clipboard and act == "read")
        self._require_approval(
            action_type=f"desktop:clipboard_{act}",
            description=f"Allow Jarvis to {act} the Windows clipboard",
            payload={"action": act, "length": len(text)},
            approved=has_perm,
            approval_id=approval_id,
        )

        if act == "read":
            clip = self._clipboard_get_fn()
            scan = self._scanner.scan(clip)
            self._audit_event("clipboard_read", f"chars={len(clip)}")
            return {
                "action": "read",
                "content": clip,
                "secret_detected": bool(scan.findings),
            }
        if act == "write":
            if self._scanner.scan(text).findings:
                raise DesktopPermissionError(
                    "Refusing to write detected credentials or API keys to clipboard."
                )
            self._clipboard_set_fn(text)
            self._audit_event("clipboard_write", f"chars={len(text)}")
            return {"action": "write", "written_chars": len(text)}

        self._clipboard_clear_fn()
        self._audit_event("clipboard_clear", "cleared")
        return {"action": "clear", "cleared": True}

    # 6. Capture screenshots with user permission ----------------------------
    def capture_screenshot(
        self,
        *,
        filename: str = "",
        approved: bool = False,
        approval_id: str = "",
    ) -> dict[str, Any]:
        self._check_emergency()
        has_perm = approved or self.policy.allow_screenshots
        self._require_approval(
            action_type="desktop:screenshot",
            description="Capture a local Windows desktop screenshot (saved locally in JARVIS_HOME)",
            payload={"filename": filename or "auto"},
            approved=has_perm,
            approval_id=approval_id,
        )
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "", Path(filename).stem) or f"screen_{int(time.time())}"
        out_path = self._screenshots_dir / f"{safe_stem}.png"
        meta = self._screenshot_fn(out_path)
        self._audit_event("screenshot", str(meta.get("path") or out_path))
        return {"captured": True, **meta}

    # 7. CPU, RAM, GPU & Disk Information ------------------------------------
    def system_metrics(self) -> dict[str, Any]:
        hw = self._hardware or detect_hardware()
        live = detect_live_resources(include_gpu=hw.gpu is not None)
        cpu_load = _detect_cpu_load_pct()
        disks = _list_disk_volumes()
        return {
            "platform": hw.platform,
            "cpu_brand": hw.cpu_brand,
            "cpu_cores": hw.cpu_count,
            "cpu_threads": live.get("cpu_threads") or hw.cpu_count,
            "cpu_physical_cores": live.get("cpu_physical_cores"),
            "cpu_load_pct": cpu_load,
            "ram_total_gb": hw.ram_gb,
            "ram_available_gb": live.get("ram_available_gb"),
            "memory_load_pct": live.get("memory_load_pct"),
            "gpu": None
            if hw.gpu is None
            else {
                "vendor": hw.gpu.vendor,
                "name": hw.gpu.name,
                "vram_total_gb": hw.gpu.vram_gb,
                "vram_used_gb": live.get("gpu_vram_used_gb"),
                "utilization_pct": live.get("gpu_utilization_pct"),
                "temperature_c": live.get("gpu_temp_c"),
            },
            "disks": disks,
            "offline_capable": True,
        }

    # 8. Monitor & safely control selected processes -------------------------
    def list_processes(
        self,
        *,
        filter_name: str = "",
        only_selected: bool = True,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        self._check_emergency()
        procs = self._process_list_fn()
        sel = [s.lower() for s in self.policy.selected_processes]
        q = filter_name.strip().lower()
        out: list[dict[str, Any]] = []
        for p in procs:
            name_low = str(p.get("name") or "").lower()
            if only_selected and sel and not any(s in name_low for s in sel):
                continue
            if q and q not in name_low:
                continue
            out.append({**p, "protected": name_low in PROTECTED_PROCESS_NAMES})
            if len(out) >= limit:
                break
        return out

    def terminate_process(
        self,
        pid: int,
        *,
        approved: bool = False,
        approval_id: str = "",
    ) -> dict[str, Any]:
        self._check_emergency()
        if pid <= 4 or pid == os.getpid():
            raise DesktopPermissionError(f"Refusing to terminate protected PID {pid}.")
        procs = self._process_list_fn()
        target = next((p for p in procs if int(p.get("pid", -1)) == pid), None)
        proc_name = str(target.get("name") or f"pid:{pid}") if target else f"pid:{pid}"
        if proc_name.lower() in PROTECTED_PROCESS_NAMES:
            raise DesktopPermissionError(f"Refusing to terminate protected OS process '{proc_name}'.")

        self._require_approval(
            action_type="desktop:terminate_process",
            description=f"Terminate process {proc_name} (PID {pid})",
            payload={"pid": pid, "name": proc_name},
            approved=approved,
            approval_id=approval_id,
        )
        if self._process_kill_fn is not None:
            ok = bool(self._process_kill_fn(pid))
        elif platform.system().lower() == "windows":
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T"], capture_output=True, text=True, shell=False
            )
            ok = res.returncode == 0
        else:
            ok = False
        self._audit_event("terminate_process", f"pid={pid} name={proc_name} ok={ok}")
        return {"pid": pid, "name": proc_name, "terminated": ok}

    # 9. Open configured websites --------------------------------------------
    def open_website(self, site_or_url: str) -> dict[str, Any]:
        self._check_emergency()
        clean = site_or_url.strip()
        if not clean:
            raise ValueError("Website alias or configured URL is required.")
        low = clean.lower()

        target_url = self.policy.configured_websites.get(low)
        if not target_url:
            for alias, u in self.policy.configured_websites.items():
                if alias == low or low == f"{alias}.com":
                    target_url = u
                    break
        if not target_url:
            # Allow configured exact URLs OR saved bookmarks from Knowledge Base cleanly
            for u in self.policy.configured_websites.values():
                if u.lower().rstrip("/") == low.rstrip("/"):
                    target_url = u
                    break
        if not target_url and self._knowledge is not None:
            for bm in self._knowledge.list_bookmarks(limit=200):
                if bm["title"].lower() == low or bm["original_url"].lower() == low:
                    target_url = bm["original_url"]
                    break
        if not target_url:
            raise DesktopPermissionError(
                f"Website '{site_or_url}' is not in configured websites "
                f"({sorted(self.policy.configured_websites)}). Add it to configured websites first."
            )

        safe_url = validate_url_static(target_url)
        opened = (
            bool(self._url_open_fn(safe_url)) if self._url_open_fn is not None else webbrowser.open(safe_url)
        )
        self._audit_event("open_website", safe_url)
        return {"url": safe_url, "opened": opened}

    # 10. Control application windows ----------------------------------------
    def list_windows(self) -> list[dict[str, Any]]:
        self._check_emergency()
        return self._window_enum_fn()

    def control_window(
        self,
        title_or_hwnd: str | int,
        action: str = "focus",
        *,
        approved: bool = False,
        approval_id: str = "",
    ) -> dict[str, Any]:
        self._check_emergency()
        act = action.lower().strip()
        if act not in {"focus", "minimize", "maximize", "restore", "close"}:
            raise ValueError(f"Unsupported window action: {action!r}")

        windows = self._window_enum_fn()
        matched: dict[str, Any] | None = None
        if isinstance(title_or_hwnd, int) or (isinstance(title_or_hwnd, str) and title_or_hwnd.isdigit()):
            target_hwnd = int(title_or_hwnd)
            matched = next((w for w in windows if int(w.get("hwnd", 0)) == target_hwnd), None)
        else:
            q = str(title_or_hwnd).strip().lower()
            matched = next((w for w in windows if q in str(w.get("title") or "").lower()), None)

        if matched is None:
            raise FileNotFoundError(f"No matching visible window for '{title_or_hwnd}'.")

        if act == "close":
            self._require_approval(
                action_type="desktop:window_close",
                description=f"Close window '{matched['title']}' (hwnd={matched['hwnd']})",
                payload=dict(matched),
                approved=approved,
                approval_id=approval_id,
            )
        res = self._window_action_fn(int(matched["hwnd"]), act)
        self._audit_event("control_window", f"hwnd={matched['hwnd']} title={matched['title']!r} act={act}")
        return {**res, "title": matched["title"]}

    # 11. Run approved development workflows ---------------------------------
    def list_workflows(self) -> list[dict[str, Any]]:
        return [{"id": wid, **spec} for wid, spec in self.policy.approved_workflows.items()]

    def run_workflow(
        self,
        workflow_id: str,
        *,
        project_path: str = "",
        approved: bool = False,
        approval_id: str = "",
    ) -> dict[str, Any]:
        self._check_emergency()
        wid = workflow_id.strip().lower()
        if wid not in self.policy.approved_workflows:
            raise DesktopPermissionError(
                f"Workflow '{workflow_id}' is not registered in approved_workflows "
                f"({sorted(self.policy.approved_workflows)})."
            )
        spec = self.policy.approved_workflows[wid]
        cmd = [str(part) for part in spec.get("command") or []]
        if not cmd or any(_SHELL_META_RE.search(part) for part in cmd):
            raise DesktopPermissionError("Workflow command rejected by shell-safety check.")
        if project_path.strip():
            cwd = self._ensure_authorized_path(project_path)
        else:
            auth_dirs = self._effective_authorized_dirs()
            candidate_cwd = str(spec.get("cwd") or self._cwd)
            ok_cwd = False
            if auth_dirs and not _is_broad_system_root(Path(candidate_cwd)):
                ok_cwd, _ = validate_allowed_path(candidate_cwd, auth_dirs)
            cwd = self._ensure_authorized_path(
                candidate_cwd if ok_cwd else (auth_dirs[0] if auth_dirs else candidate_cwd)
            )

        if spec.get("requires_approval", True):
            self._require_approval(
                action_type=f"desktop:workflow:{wid}",
                description=f"Run approved workflow '{spec.get('name', wid)}' in {cwd}",
                payload={"workflow_id": wid, "cwd": str(cwd), "command": cmd},
                approved=approved,
                approval_id=approval_id,
            )

        if self._workflow_runner_fn is not None:
            result = self._workflow_runner_fn(cmd, cwd)
        else:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
            )
            self._active_processes[wid] = proc
            try:
                stdout, stderr = proc.communicate(timeout=45)
                result = {
                    "returncode": proc.returncode,
                    "stdout": (stdout or "")[-4000:],
                    "stderr": (stderr or "")[-2000:],
                }
            finally:
                self._active_processes.pop(wid, None)

        self._audit_event("run_workflow", f"{wid} cwd={cwd} rc={result.get('returncode')}")
        if self._notifications is not None:
            ok = int(result.get("returncode", 1)) == 0
            self._notifications.notify(
                "task_finished" if ok else "task_failed",
                f"Workflow '{spec.get('name', wid)}' {'Passed' if ok else 'Failed'}",
                f"Directory: {cwd} (exit {result.get('returncode')})",
            )
        return {"workflow_id": wid, "cwd": str(cwd), **result}

    # 12. Read selected system notifications where supported -----------------
    def read_system_notifications(self, *, app_filter: str = "", limit: int = 20) -> dict[str, Any]:
        self._check_emergency()
        items: list[dict[str, Any]] = []
        if self._notifications is not None:
            for n in self._notifications.list_notifications(limit=limit):
                items.append(
                    {
                        "id": n["id"],
                        "source": "jarvis",
                        "app_id": "jarvis",
                        "title": n["title"],
                        "message": n["message"],
                        "arrival_time": n["created_at"],
                        "read": n["read"],
                    }
                )
        win_items, win_status = self._win_notif_reader_fn(self.policy.selected_notification_apps, limit)
        items.extend(win_items)
        if app_filter.strip():
            f_low = app_filter.strip().lower()
            items = [
                x
                for x in items
                if f_low in str(x.get("app_id", "")).lower() or f_low in str(x.get("title", "")).lower()
            ]
        return {"notifications": items[:limit], "windows_source_status": win_status}

    def status(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "emergency_stop": self.policy.emergency_stop,
            "emergency_reason": self.policy.emergency_reason,
            "emergency_triggered_at": self.policy.emergency_triggered_at,
            "authorized_dirs": self._effective_authorized_dirs(),
            "allowed_apps": self.policy.allowed_apps,
            "configured_websites": self.policy.configured_websites,
            "selected_processes": self.policy.selected_processes,
            "allow_clipboard": self.policy.allow_clipboard,
            "allow_screenshots": self.policy.allow_screenshots,
            "workflows": self.list_workflows(),
        }


def register_desktop_plugin(manager: Any, desktop_service: WindowsDesktopService) -> None:
    """Register controlled `windows_desktop` plugin cleanly in existing PluginManager."""

    def _caps_for(args: dict[str, Any]) -> list[str]:
        op = str(args.get("operation") or "").lower()
        if op in {
            "write_clipboard",
            "clear_clipboard",
            "terminate_process",
            "close_window",
            "run_workflow",
            "screenshot",
        }:
            return [Capability.SYSTEM_MODIFY.value]
        if op in {"open_path", "search_directories", "read_document"}:
            return [Capability.FILE_READ.value]
        if op == "open_website":
            return [Capability.BROWSER.value]
        return [Capability.FILE_READ.value]

    def _needs_approval(args: dict[str, Any]) -> bool:
        op = str(args.get("operation") or "").lower()
        return op in {
            "write_clipboard",
            "clear_clipboard",
            "screenshot",
            "terminate_process",
            "close_window",
            "run_workflow",
        }

    def _handle_desktop(args: dict[str, Any], _cfg: dict[str, Any], ctx: Any) -> dict[str, Any]:
        op = str(args.get("operation") or "").lower()
        approved = bool(getattr(ctx, "approved_action", False) or args.get("approved", False))
        try:
            if op == "open_app":
                return desktop_service.open_app(
                    str(args.get("app") or ""), dry_run=bool(args.get("dry_run", False))
                )
            if op == "open_path":
                return desktop_service.open_path(str(args.get("path") or ""))
            if op == "search_directories":
                return {
                    "matches": desktop_service.search_directories(
                        str(args.get("query") or ""),
                        extension=str(args.get("extension") or ""),
                        directory=str(args.get("directory") or ""),
                    )
                }
            if op == "read_document":
                return desktop_service.read_permitted_document(str(args.get("path") or ""))
            if op in {"read_clipboard", "write_clipboard", "clear_clipboard"}:
                act = op.split("_", 1)[0]
                return desktop_service.manage_clipboard(
                    act, text=str(args.get("text") or ""), approved=approved
                )
            if op == "screenshot":
                return desktop_service.capture_screenshot(
                    filename=str(args.get("filename") or ""), approved=approved
                )
            if op == "system_metrics":
                return desktop_service.system_metrics()
            if op == "list_processes":
                return {
                    "processes": desktop_service.list_processes(filter_name=str(args.get("filter") or ""))
                }
            if op == "terminate_process":
                return desktop_service.terminate_process(int(args.get("pid") or 0), approved=approved)
            if op == "open_website":
                return desktop_service.open_website(str(args.get("site") or ""))
            if op == "list_windows":
                return {"windows": desktop_service.list_windows()}
            if op == "control_window" or op == "close_window":
                act = "close" if op == "close_window" else str(args.get("action") or "focus")
                return desktop_service.control_window(args.get("window") or "", action=act, approved=approved)
            if op == "run_workflow":
                return desktop_service.run_workflow(
                    str(args.get("workflow_id") or "project_tests"),
                    project_path=str(args.get("project_path") or ""),
                    approved=approved,
                )
            if op == "read_notifications":
                return desktop_service.read_system_notifications(app_filter=str(args.get("app_filter") or ""))
            if op == "emergency_stop":
                return desktop_service.trigger_emergency_stop(
                    str(args.get("reason") or "plugin emergency stop")
                )
        except DesktopApprovalRequiredError as exc:
            raise PluginApprovalRequiredError(str(exc), action=exc.approval) from exc
        except DesktopPermissionError as exc:
            raise PluginPermissionError(str(exc)) from exc
        raise ValueError(f"Unsupported desktop operation: {op!r}")

    manager.register(
        PluginDefinition(
            manifest=PluginManifest(
                id="windows_desktop",
                name="Windows 11 Desktop Intelligence",
                description=(
                    "Permission-controlled Windows 11 apps, files, clipboard, screenshots, GPU/RAM/disk, "
                    "processes, windows, configured sites, workflows & emergency stop."
                ),
                category="desktop",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "Launch allowlisted apps & open authorized project folders",
                    "Inspect hardware, processes, windows & notifications",
                    "Approval-gated clipboard, screenshot, workflow & emergency stop controls",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                destructive=False,
                requires_approval=False,
                input_schema={
                    "type": "object",
                    "required": ["operation"],
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": [
                                "open_app",
                                "open_path",
                                "search_directories",
                                "read_document",
                                "read_clipboard",
                                "write_clipboard",
                                "clear_clipboard",
                                "screenshot",
                                "system_metrics",
                                "list_processes",
                                "terminate_process",
                                "open_website",
                                "list_windows",
                                "control_window",
                                "close_window",
                                "run_workflow",
                                "read_notifications",
                                "emergency_stop",
                            ],
                        },
                        "app": {"type": "string"},
                        "path": {"type": "string"},
                        "query": {"type": "string"},
                        "extension": {"type": "string"},
                        "text": {"type": "string"},
                        "site": {"type": "string"},
                        "window": {"type": "string"},
                        "action": {"type": "string"},
                        "workflow_id": {"type": "string"},
                        "approved": {"type": "boolean"},
                    },
                },
            ),
            handler=_handle_desktop,
            required_capabilities_fn=_caps_for,
            requires_approval_fn=_needs_approval,
        )
    )
