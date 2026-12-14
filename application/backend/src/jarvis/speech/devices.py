"""Windows-native (WinMM ctypes) and optional sounddevice audio input/output enumeration."""

from __future__ import annotations

import ctypes
import platform
from typing import Any


def _enumerate_windows_winmm() -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    """Query native Windows MMSystem (`winmm.dll`) microphone & speaker endpoints with zero extra deps."""
    if platform.system().lower() != "windows":
        return None
    try:
        winmm = ctypes.windll.winmm  # type: ignore[attr-defined]

        class _WaveInCapsW(ctypes.Structure):
            _fields_ = [
                ("wMid", ctypes.c_ushort),
                ("wPid", ctypes.c_ushort),
                ("vDriverVersion", ctypes.c_uint),
                ("szPname", ctypes.c_wchar * 32),
                ("dwFormats", ctypes.c_uint),
                ("wChannels", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort),
            ]

        class _WaveOutCapsW(ctypes.Structure):
            _fields_ = [
                ("wMid", ctypes.c_ushort),
                ("wPid", ctypes.c_ushort),
                ("vDriverVersion", ctypes.c_uint),
                ("szPname", ctypes.c_wchar * 32),
                ("dwFormats", ctypes.c_uint),
                ("wChannels", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort),
                ("dwSupport", ctypes.c_uint),
            ]

        inputs: list[dict[str, Any]] = []
        in_count = int(winmm.waveInGetNumDevs())
        for idx in range(in_count):
            caps = _WaveInCapsW()
            if winmm.waveInGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                inputs.append(
                    {
                        "id": f"winmm:in:{idx}",
                        "index": idx,
                        "name": str(caps.szPname).strip() or f"Microphone {idx + 1}",
                        "channels": int(caps.wChannels or 1),
                        "backend": "windows_winmm",
                    }
                )

        outputs: list[dict[str, Any]] = []
        out_count = int(winmm.waveOutGetNumDevs())
        for idx in range(out_count):
            caps = _WaveOutCapsW()
            if winmm.waveOutGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                outputs.append(
                    {
                        "id": f"winmm:out:{idx}",
                        "index": idx,
                        "name": str(caps.szPname).strip() or f"Speaker {idx + 1}",
                        "channels": int(caps.wChannels or 2),
                        "backend": "windows_winmm",
                    }
                )
        return inputs, outputs
    except Exception:  # noqa: BLE001
        return None


def list_audio_devices() -> dict[str, Any]:
    """Return available Windows-compatible microphones and speakers safely."""
    inputs: list[dict[str, Any]] = [
        {"id": "default", "index": -1, "name": "System Default Microphone", "backend": "system"}
    ]
    outputs: list[dict[str, Any]] = [
        {"id": "default", "index": -1, "name": "System Default Speaker", "backend": "system"}
    ]

    win_res = _enumerate_windows_winmm()
    if win_res is not None:
        win_in, win_out = win_res
        inputs.extend(win_in)
        outputs.extend(win_out)
        return {
            "platform": platform.system().lower(),
            "backend": "windows_winmm",
            "microphones": inputs,
            "speakers": outputs,
        }

    try:
        import sounddevice as sd  # type: ignore[import-not-found]

        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_input_channels") or 0) > 0:
                inputs.append(
                    {
                        "id": f"sd:in:{idx}",
                        "index": idx,
                        "name": str(dev.get("name") or f"Input {idx}"),
                        "channels": int(dev["max_input_channels"]),
                        "backend": "sounddevice",
                    }
                )
            if int(dev.get("max_output_channels") or 0) > 0:
                outputs.append(
                    {
                        "id": f"sd:out:{idx}",
                        "index": idx,
                        "name": str(dev.get("name") or f"Output {idx}"),
                        "channels": int(dev["max_output_channels"]),
                        "backend": "sounddevice",
                    }
                )
        return {
            "platform": platform.system().lower(),
            "backend": "sounddevice",
            "microphones": inputs,
            "speakers": outputs,
        }
    except Exception:  # noqa: BLE001
        return {
            "platform": platform.system().lower(),
            "backend": "fallback_default",
            "microphones": inputs,
            "speakers": outputs,
        }
