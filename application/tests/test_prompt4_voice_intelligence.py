"""Prompt 4 verification: UK British Piper voice, Faster-Whisper tiny, VAD, Windows devices & bounded worker."""

from __future__ import annotations

import json
import struct
import types
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.events import EventType
from jarvis.engines import OllamaEngine
from jarvis.services import build_runtime
from jarvis.speech import (
    BackgroundVoiceWorker,
    FasterWhisperSTTBackend,
    PiperTTSBackend,
    VoiceResourceLimitError,
    calibrate_microphone_noise,
    detect_voice_activity,
    list_audio_devices,
    parse_voice_intent,
)


def _tone_wav_bytes(amplitude: int = 12000, samples: int = 1600) -> bytes:
    buf = BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        frames = [amplitude if (i % 40) < 20 else -amplitude for i in range(samples)]
        wf.writeframes(struct.pack(f"<{samples}h", *frames))
    return buf.getvalue()


def test_whisper_tiny_uk_piper_voice_vad_calibration_and_windows_devices(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Faster-Whisper defaults to tiny & safe CPU threads
    stt = FasterWhisperSTTBackend()
    assert stt._model_size == "tiny"
    assert stt._cpu_threads == 2

    # 2. Piper selects UK English Male voice & honours sentence pauses + volume scaling
    voices_dir = isolated_jarvis_env / "models" / "piper"
    voices_dir.mkdir(parents=True, exist_ok=True)
    (voices_dir / "en_US-lessac-medium.onnx").write_bytes(b"US")
    (voices_dir / "en_GB-alan-medium.onnx").write_bytes(b"UK_ALAN")
    fake_bin = isolated_jarvis_env / "piper.exe"
    fake_bin.write_bytes(b"PIPER")

    piper = PiperTTSBackend(voices_dir=voices_dir, binary_path=str(fake_bin))
    assert piper._resolve_model("default") == voices_dir / "en_GB-alan-medium.onnx"
    assert "en_GB-alan-medium" in piper.readiness()["uk_male_installed"]

    seen_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kw: Any):
        seen_cmds.append(cmd)
        out_path = Path(cmd[cmd.index("--output_file") + 1])
        out_path.write_bytes(_tone_wav_bytes(amplitude=10000))
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("jarvis.speech.offline.subprocess.run", _fake_run)
    quiet_wav = piper.synthesize(
        "Good morning.",
        voice="en_GB-alan-medium",
        speed=1.0,
        volume=0.5,
        sentence_pause_seconds=0.35,
    )
    assert "--sentence_silence" in seen_cmds[0]
    assert seen_cmds[0][seen_cmds[0].index("--sentence_silence") + 1] == "0.35"
    # Verify PCM amplitude scaled to ~50% cleanly
    with wave.open(BytesIO(quiet_wav), "rb") as wf:
        pcm = struct.unpack("<1600h", wf.readframes(1600))
        assert max(abs(x) for x in pcm) == 5000

    # 3. Energy VAD & microphone noise calibration
    silence_wav = _tone_wav_bytes(amplitude=40)
    speech_wav = _tone_wav_bytes(amplitude=10000)
    assert detect_voice_activity(silence_wav, vad_threshold=0.015)[0] is False
    assert detect_voice_activity(speech_wav, vad_threshold=0.015)[0] is True
    cal = calibrate_microphone_noise(silence_wav)
    assert cal["recommended_vad_threshold"] >= 0.01

    # 4. Windows device enumeration works natively cleanly without third-party audio wheels
    devs = list_audio_devices()
    assert len(devs["microphones"]) >= 1
    assert len(devs["speakers"]) >= 1


def test_background_worker_limits_all_8_commands_spoken_alerts_and_privacy(
    isolated_jarvis_env: Path,
) -> None:
    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        body = json.loads(req.content.decode("utf-8"))
        user_txt = (body.get("messages") or [{}])[-1].get("content", "")
        if "quarterly architecture" in user_txt.lower():
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Notes cover local architecture."},
                },
            )
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "message": {"content": "Certainly, I can assist."},
            },
        )

    worker = BackgroundVoiceWorker(max_queue_size=2, max_audio_bytes=64 * 1024)
    rt = build_runtime(
        home=isolated_jarvis_env,
        engines={"ollama": OllamaEngine(transport=httpx.MockTransport(ollama_handler))},
        probe_fn=lambda: False,
    )
    try:
        # Swap strict small worker cleanly onto voice controller
        rt.voice_controller._worker.stop()
        rt.voice_controller._worker = worker
        rt.memory_store.store(
            "Prepare quarterly architecture review slides.", source="plugin:notes"
        )
        rt.task_scheduler.create_task(
            name="Daily Audit", prompt="Check logs", schedule="24h"
        )

        client = TestClient(create_app(rt))

        # Check Windows devices + bounded worker endpoints
        assert client.get("/v1/voice/devices").status_code == 200
        svc = client.post("/v1/voice/service", json={"action": "start"}).json()
        assert svc["worker"]["running"] is True

        # Noise calibration persists calibrated VAD threshold cleanly
        silence = _tone_wav_bytes(amplitude=50)
        cal_res = client.post(
            "/v1/voice/calibrate",
            files={"file": ("cal.wav", silence, "audio/wav")},
        )
        assert cal_res.status_code == 200
        assert cal_res.json()["settings"]["vad_threshold"] >= 0.01

        # Silence audio rejected immediately by VAD before touching STT
        sil_audio = client.post(
            "/v1/voice/audio?require_wake=false",
            files={"file": ("quiet.wav", silence, "audio/wav")},
        )
        assert sil_audio.status_code == 200
        assert sil_audio.json()["reason"] == "silence_vad"

        # Oversized audio rejected cleanly with HTTP 429 protecting 8 GB RAM
        oversized = client.post(
            "/v1/voice/audio?bypass_vad=true&require_wake=false",
            files={"file": ("big.wav", b"0" * (70 * 1024), "audio/wav")},
        )
        assert oversized.status_code == 429

        # Direct unit limit check
        with pytest.raises(VoiceResourceLimitError):
            worker.validate_audio_size(b"x" * (80 * 1024))

        # All 8 prompt example commands execute via existing plugins, agents & tools!
        c1 = client.post(
            "/v1/voice/command", json={"transcript": "Hey Jarvis, good morning."}
        ).json()
        assert "Good morning" in c1["response"] and c1["data"]["tasks"] >= 1

        c2 = client.post(
            "/v1/voice/command",
            json={"transcript": "Jarvis, open my development workspace."},
        ).json()
        assert c2["ui_action"] == {"type": "navigate", "route": "/projects"}

        c3 = client.post(
            "/v1/voice/command",
            json={"transcript": "Jarvis, how is my computer performing?"},
        ).json()
        assert "CPU cores" in c3["response"] and c3["data"]["ram_gb"] > 0

        c4 = client.post(
            "/v1/voice/command", json={"transcript": "Jarvis, what tasks are running?"}
        ).json()
        assert c4["ui_action"] == {"type": "navigate", "route": "/tasks"}
        assert len(c4["data"]["scheduled_tasks"]) >= 1

        c5 = client.post(
            "/v1/voice/command", json={"transcript": "Jarvis, switch to offline mode."}
        ).json()
        assert rt.connectivity.offline_only is True and "Offline mode" in c5["response"]

        c6 = client.post(
            "/v1/voice/command", json={"transcript": "Jarvis, summarize my notes."}
        ).json()
        assert c6["data"]["notes_count"] >= 1
        assert "architecture" in c6["response"].lower()

        c7 = client.post(
            "/v1/voice/command", json={"transcript": "Jarvis, stop speaking."}
        ).json()
        assert c7["intent"] == "stop_speaking" and c7["audio"] == {}

        c8 = client.post(
            "/v1/voice/command",
            json={"transcript": "Jarvis, check your system health."},
        ).json()
        assert "health" in c8["response"].lower() and "hardware" in c8["data"]

        # Shell blocking remains enforced
        sh = client.post(
            "/v1/voice/command", json={"transcript": "Jarvis, execute shell whoami"}
        ).json()
        assert sh["intent"] == "blocked_shell"

        # Default privacy: conversations not stored unless enabled
        st = client.get("/v1/voice/status").json()
        assert st["settings"]["continuous_recording"] is False
        assert st["settings"]["store_conversations"] is False
        assert st["last_transcript"] == ""

        # Spoken task completion, error & approval notifications emit WAV audio when speak_notifications=True
        spoken_events: list[dict[str, Any]] = []
        rt.bus.subscribe(
            EventType.VOICE_EVENT, lambda ev: spoken_events.append(ev.data)
        )
        client.post(
            "/v1/voice/settings",
            json={"tts_backend": "local", "speak_notifications": True},
        )
        n_done = rt.notification_service.notify(
            "task_finished", "Backup Complete", "All files synced."
        )
        n_err = rt.notification_service.notify(
            "task_failed", "Indexer Error", "Permission denied."
        )
        n_app = rt.notification_service.notify(
            "approval_required", "Approval", "Confirm file delete."
        )
        assert n_done["channels"]["tts"].startswith("synthesized:")
        assert n_err["channels"]["tts"].startswith("synthesized:")
        assert n_app["channels"]["tts"].startswith("synthesized:")
        assert any(
            e.get("event") == "notification_spoken" and e.get("audio_base64")
            for e in spoken_events
        )

        # Master voice enable/disable switch disables processing & TTS cleanly
        client.post("/v1/voice/settings", json={"voice_enabled": False})
        dis = client.post(
            "/v1/voice/command", json={"transcript": "Hey Jarvis, good morning."}
        ).json()
        assert dis["ignored"] is True and dis["reason"] == "voice_disabled"

        assert parse_voice_intent("Jarvis, stop speaking").intent == "stop_speaking"
    finally:
        rt.close()
