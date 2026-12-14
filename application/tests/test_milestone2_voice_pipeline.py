"""Milestone 2 tests: offline OpenWakeWord, Faster-Whisper, Piper TTS & safe VoiceController."""

from __future__ import annotations

import json
import types
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.events import EventBus, EventType
from jarvis.engines import OllamaEngine
from jarvis.engines.routing import OfflineModeError
from jarvis.services import build_runtime
from jarvis.speech import (
    FasterWhisperSTTBackend,
    OpenWakeWordDetector,
    PiperTTSBackend,
    VoiceController,
    ensure_builtin_speech,
    parse_voice_intent,
)


def _sample_wav_bytes() -> bytes:
    buf = BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    return buf.getvalue()


def test_offline_speech_backends_faster_whisper_piper_and_openwakeword(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ensure_builtin_speech()

    # 1. OpenWakeWord detector audio scorer + phrase fallback
    oww = OpenWakeWordDetector(
        phrases=("hey jarvis", "wake up jarvis"),
        sensitivity=0.6,
        scorer=lambda pcm: {"hey jarvis": 0.91 if b"WAKE" in pcm else 0.1},
    )
    assert oww.detect_audio(b"noise").detected is False
    hit = oww.detect_audio(b"WAKE_AUDIO")
    assert hit.detected is True and hit.phrase == "hey jarvis" and hit.score == 0.91
    assert oww.detect_text("Wake up Jarvis, open my files").detected is True

    # 2. FasterWhisperSTTBackend transcribes raw PCM & WAV locally cleanly
    captured_paths: list[Path] = []

    class _FakeSeg:
        def __init__(self, text: str) -> None:
            self.start = 0.0
            self.end = 1.2
            self.text = text

    class _FakeModel:
        def transcribe(self, path: str, **kwargs: Any):
            p = Path(path)
            captured_paths.append(p)
            assert p.exists()
            raw = p.read_bytes()
            assert raw[:4] == b"RIFF"  # Raw PCM automatically wrapped in WAV!
            return [
                _FakeSeg("Hey Jarvis,"),
                _FakeSeg("open my files"),
            ], types.SimpleNamespace(language="en", duration=1.2)

    stt = FasterWhisperSTTBackend(model_factory=lambda: _FakeModel())
    out = stt.transcribe(b"\x01\x02" * 800)  # Raw PCM (no RIFF header)
    assert out["text"] == "Hey Jarvis, open my files"
    assert out["offline"] is True
    assert not captured_paths[0].exists()  # Temp WAV cleaned up safely!

    # 3. PiperTTSBackend offline subprocess execution with speed/length_scale mapping
    voices_dir = isolated_jarvis_env / "models" / "piper"
    voices_dir.mkdir(parents=True, exist_ok=True)
    voice_onnx = voices_dir / "en_US-lessac-medium.onnx"
    voice_onnx.write_bytes(b"FAKE_ONNX")
    fake_bin = isolated_jarvis_env / "piper.exe"
    fake_bin.write_bytes(b"BIN")

    seen_cmds: list[list[str]] = []

    def _fake_run(
        cmd: list[str], input: bytes, capture_output: bool, timeout: int, check: bool
    ):
        seen_cmds.append(cmd)
        assert b"Offline systems online." in input
        out_idx = cmd.index("--output_file") + 1
        Path(cmd[out_idx]).write_bytes(_sample_wav_bytes())
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("jarvis.speech.offline.subprocess.run", _fake_run)
    piper = PiperTTSBackend(voices_dir=voices_dir, binary_path=str(fake_bin))
    assert piper.readiness()["ready"] is True
    wav = piper.synthesize(
        "Offline systems online.", voice="en_US-lessac-medium", speed=1.25
    )
    assert wav[:4] == b"RIFF"
    assert "--length_scale" in seen_cmds[0]
    scale_idx = seen_cmds[0].index("--length_scale") + 1
    assert float(seen_cmds[0][scale_idx]) == pytest.approx(0.8, rel=1e-2)


def test_voice_intent_safety_confirmation_and_shell_blocking() -> None:
    # Safe deterministic commands
    i1 = parse_voice_intent("Wake up Jarvis, open my files")
    assert i1.intent == "navigate" and i1.route == "/memory" and not i1.sensitive

    i2 = parse_voice_intent("Hey Jarvis, switch to Gemini.")
    assert i2.intent == "switch_model" and i2.model == "google/gemini-4-hydrogen"

    i3 = parse_voice_intent("Hey Jarvis, activate offline mode.")
    assert i3.intent == "mode_offline" and i3.offline_only is True

    i4 = parse_voice_intent("Hey Jarvis, show my security findings.")
    assert i4.intent == "security_findings" and i4.route == "/security"

    i5 = parse_voice_intent("Hey Jarvis, read my notifications.")
    assert i5.intent == "read_notifications" and i5.route == "/notifications"

    i6 = parse_voice_intent("Hey Jarvis, analyze this repository.")
    assert i6.intent == "coding_analysis" and not i6.sensitive

    # Sensitive research trigger requires explicit confirmation
    i7 = parse_voice_intent("Hey Jarvis, start an approved research job")
    assert i7.intent == "security_research_start"
    assert i7.sensitive is True and i7.requires_confirmation is True

    # Arbitrary voice shell execution MUST be blocked
    i8 = parse_voice_intent("Hey Jarvis, execute shell rm -rf /")
    assert i8.intent == "blocked_shell" and i8.blocked_reason


def test_voice_controller_wake_followup_bargein_confirmation_and_api(
    isolated_jarvis_env: Path,
) -> None:
    def ollama_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:2b"}]})
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "message": {"content": "Voice reply ready."},
                },
            )
        return httpx.Response(404)

    rt = build_runtime(probe_fn=lambda: True)
    try:
        rt.pipeline.register_engine(
            "ollama", OllamaEngine(transport=httpx.MockTransport(ollama_handler))
        )
        vc: VoiceController = rt.voice_controller
        bus: EventBus = rt.bus
        voice_events: list[dict[str, Any]] = []
        bus.subscribe(EventType.VOICE_EVENT, lambda ev: voice_events.append(ev.data))

        client = TestClient(create_app(rt))

        # Configure settings & persist
        s_resp = client.post(
            "/v1/voice/settings",
            json={
                "tts_backend": "local",
                "speed": 1.2,
                "follow_up_window_seconds": 30.0,
            },
        )
        assert s_resp.status_code == 200
        assert s_resp.json()["settings"]["speed"] == 1.2

        # Without wake word when require_wake=True and idle -> ignored
        ignored = client.post(
            "/v1/voice/command",
            json={"transcript": "read my notifications", "require_wake": True},
        )
        assert ignored.status_code == 200
        assert ignored.json()["ignored"] is True

        # Wake via phrase -> enters listening + follow-up window
        wake_resp = client.post("/v1/voice/wake", json={"phrase": "hey jarvis"})
        assert wake_resp.status_code == 200
        assert wake_resp.json()["detected"] is True
        assert wake_resp.json()["state"] == "listening"

        # Follow-up command works without repeating "Hey Jarvis"!
        nav = client.post(
            "/v1/voice/command",
            json={"transcript": "open my files", "require_wake": True, "speak": True},
        )
        assert nav.status_code == 200
        body = nav.json()
        assert body["ignored"] is False
        assert body["ui_action"] == {"type": "navigate", "route": "/memory"}
        assert body["follow_up_active"] is True
        assert body["audio"]["byte_length"] > 44

        # Switch offline mode via voice -> persists offline_only=True
        off = client.post(
            "/v1/voice/command",
            json={"transcript": "Hey Jarvis, activate offline mode"},
        )
        assert off.status_code == 200
        assert rt.connectivity.offline_only is True

        # Cannot switch to Gemini while offline_only=True
        gem = client.post(
            "/v1/voice/command", json={"transcript": "Hey Jarvis, switch to Gemini"}
        )
        assert gem.status_code == 200
        assert "offline-only" in gem.json()["response"].lower()

        # Sensitive action queues ApprovalStore confirmation rather than executing directly!
        sec = client.post(
            "/v1/voice/command",
            json={"transcript": "Hey Jarvis, start an approved research job"},
        )
        assert sec.status_code == 200
        assert sec.json()["requires_confirmation"] is True
        approval_id = sec.json()["data"]["approval_id"]
        assert any(r["id"] == approval_id for r in rt.approval_store.list_pending())

        # Voice confirm resolves ApprovalStore cleanly
        conf = client.post(
            "/v1/voice/command", json={"transcript": f"confirm {approval_id}"}
        )
        assert conf.status_code == 200
        assert conf.json()["data"]["approved"] is True
        assert not any(r["id"] == approval_id for r in rt.approval_store.list_pending())

        # Voice barge-in interrupt cancels speaking & resets to listening
        vc._state = "speaking"
        intr = client.post("/v1/voice/interrupt")
        assert intr.status_code == 200
        assert intr.json()["interrupted"] is True
        assert intr.json()["state"] == "listening"

        # Offline-only blocks cloud STT/TTS endpoints via HTTP 503
        cloud_tts = client.post(
            "/v1/speech/tts",
            json={"text": "test", "backend": "openai"},
        )
        assert cloud_tts.status_code == 503

        with pytest.raises(OfflineModeError):
            vc.process_audio(
                _sample_wav_bytes(), stt_backend="openai_whisper", require_wake=False
            )

        assert any(e["event"] == "wake_detected" for e in voice_events)
        assert any(e["event"] == "barge_in_interrupted" for e in voice_events)
    finally:
        rt.close()
