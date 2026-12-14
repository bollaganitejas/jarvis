"""Offline speech backends: OpenWakeWord wake detection, Faster-Whisper STT & Piper TTS."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.paths import get_jarvis_home
from jarvis.core.registry import SpeechRegistry, TTSRegistry
from jarvis.speech.router import SpeechBackend, TTSBackend


def _ensure_wav_bytes(audio_bytes: bytes, *, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into a RIFF/WAV container when needed."""
    if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        return audio_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio_bytes)
    return buf.getvalue()


@dataclass(slots=True)
class WakeDetectionResult:
    """Result from wake-word detection."""

    detected: bool
    phrase: str = ""
    score: float = 0.0
    engine: str = "openwakeword"
    timestamp: float = field(default_factory=time.time)


class OpenWakeWordDetector:
    """Offline wake-word detector supporting 'Hey Jarvis' and 'Wake up Jarvis'."""

    DEFAULT_PHRASES: tuple[str, ...] = ("hey jarvis", "wake up jarvis")

    def __init__(
        self,
        *,
        phrases: tuple[str, ...] | list[str] = DEFAULT_PHRASES,
        sensitivity: float = 0.5,
        scorer: Callable[[bytes], dict[str, float] | float] | None = None,
    ) -> None:
        self.phrases = tuple(p.strip().lower() for p in phrases if p.strip()) or self.DEFAULT_PHRASES
        self.sensitivity = max(0.05, min(0.99, float(sensitivity)))
        self._scorer = scorer
        self._oww_model: Any = None

    @staticmethod
    def package_available() -> bool:
        try:
            import openwakeword  # noqa: F401

            return True
        except ImportError:
            return False

    def detect_audio(self, audio_bytes: bytes) -> WakeDetectionResult:
        """Score PCM/WAV audio bytes for wake-word activation."""
        if not audio_bytes:
            return WakeDetectionResult(detected=False, score=0.0, engine="openwakeword")

        if self._scorer is not None:
            raw = self._scorer(audio_bytes)
            if isinstance(raw, dict):
                best_phrase = ""
                best_score = 0.0
                for label, val in raw.items():
                    s = float(val)
                    if s > best_score:
                        best_score = s
                        best_phrase = str(label)
                return WakeDetectionResult(
                    detected=best_score >= self.sensitivity,
                    phrase=best_phrase or self.phrases[0],
                    score=round(best_score, 4),
                    engine="openwakeword_custom",
                )
            score = float(raw)
            return WakeDetectionResult(
                detected=score >= self.sensitivity,
                phrase=self.phrases[0],
                score=round(score, 4),
                engine="openwakeword_custom",
            )

        try:
            import numpy as np  # type: ignore[import-not-found]
            from openwakeword.model import Model  # type: ignore[import-not-found]

            if self._oww_model is None:
                self._oww_model = Model()
            pcm = audio_bytes[44:] if audio_bytes[:4] == b"RIFF" and len(audio_bytes) > 44 else audio_bytes
            arr = np.frombuffer(pcm, dtype=np.int16)
            preds = self._oww_model.predict(arr)
            best_phrase = ""
            best_score = 0.0
            for k, v in dict(preds).items():
                val = float(v)
                if val > best_score:
                    best_score = val
                    best_phrase = str(k)
            return WakeDetectionResult(
                detected=best_score >= self.sensitivity,
                phrase=best_phrase or self.phrases[0],
                score=round(best_score, 4),
                engine="openwakeword",
            )
        except ImportError:
            return WakeDetectionResult(
                detected=False, phrase="", score=0.0, engine="openwakeword_unavailable"
            )

    def detect_text(self, text: str) -> WakeDetectionResult:
        """Detect canonical wake phrases in a recognized transcript or typed command."""
        low = " ".join(text.strip().lower().split())
        for phrase in self.phrases:
            if low == phrase or low.startswith(f"{phrase} ") or low.startswith(f"{phrase},") or phrase in low:
                return WakeDetectionResult(
                    detected=True,
                    phrase=phrase,
                    score=1.0,
                    engine="phrase_match",
                )
        return WakeDetectionResult(detected=False, phrase="", score=0.0, engine="phrase_match")


@SpeechRegistry.register("faster_whisper")
class FasterWhisperSTTBackend(SpeechBackend):
    """Offline Speech-to-Text backed by local Faster-Whisper (or an injected model factory)."""

    backend_id = "faster_whisper"

    def __init__(
        self,
        credentials: Any = None,
        *,
        model_size: str = "base.en",
        device: str = "cpu",
        compute_type: str = "int8",
        download_root: Path | None = None,
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._credentials = credentials
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._download_root = download_root
        self._model_factory = model_factory
        self._model: Any = None

    @staticmethod
    def package_available() -> bool:
        try:
            import faster_whisper  # noqa: F401

            return True
        except ImportError:
            return False

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        if self._model_factory is not None:
            self._model = self._model_factory()
            return self._model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Offline Faster-Whisper STT requires 'faster-whisper'. "
                "Install it locally and download a Whisper model before offline use."
            ) from exc
        kwargs: dict[str, Any] = {"device": self._device, "compute_type": self._compute_type}
        if self._download_root is not None:
            kwargs["download_root"] = str(self._download_root)
        self._model = WhisperModel(self._model_size, **kwargs)
        return self._model

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.wav",
        language: str | None = None,
    ) -> dict[str, Any]:
        _ = filename
        wav_data = _ensure_wav_bytes(audio_bytes)
        model = self._get_model()

        fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="jarvis_stt_")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            tmp_path.write_bytes(wav_data)
            kwargs: dict[str, Any] = {"beam_size": 5}
            if language:
                kwargs["language"] = language
            segments_iter, info = model.transcribe(str(tmp_path), **kwargs)
            segments = []
            parts: list[str] = []
            for seg in segments_iter:
                seg_text = str(getattr(seg, "text", "")).strip()
                if seg_text:
                    parts.append(seg_text)
                segments.append(
                    {
                        "start": float(getattr(seg, "start", 0.0)),
                        "end": float(getattr(seg, "end", 0.0)),
                        "text": seg_text,
                    }
                )
            return {
                "text": " ".join(parts).strip(),
                "language": str(getattr(info, "language", language or "en")),
                "duration": float(getattr(info, "duration", 0.0)),
                "segments": segments,
                "backend": self.backend_id,
                "offline": True,
            }
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


@TTSRegistry.register("piper")
class PiperTTSBackend(TTSBackend):
    """Offline Text-to-Speech via local Piper binary + ONNX voice models."""

    backend_id = "piper"

    def __init__(
        self,
        credentials: Any = None,
        *,
        voices_dir: Path | None = None,
        binary_path: str | None = None,
        synth_fn: Callable[[str, str, float], bytes] | None = None,
    ) -> None:
        self._credentials = credentials
        self._voices_dir = voices_dir or (get_jarvis_home(create=True) / "models" / "piper")
        self._binary_path = binary_path
        self._synth_fn = synth_fn

    def list_local_voices(self) -> list[str]:
        if not self._voices_dir.is_dir():
            return []
        return sorted(p.stem for p in self._voices_dir.glob("*.onnx") if p.is_file())

    def _resolve_binary(self) -> str | None:
        if self._binary_path:
            return self._binary_path if Path(self._binary_path).exists() else None
        return shutil.which("piper")

    def _resolve_model(self, voice: str) -> Path | None:
        if not self._voices_dir.is_dir():
            return None
        clean = (voice or "").strip()
        if clean and clean != "default":
            candidate = Path(clean)
            if candidate.is_file():
                return candidate
            named = self._voices_dir / (clean if clean.endswith(".onnx") else f"{clean}.onnx")
            if named.is_file():
                return named
        models = sorted(self._voices_dir.glob("*.onnx"))
        return models[0] if models else None

    def readiness(self) -> dict[str, Any]:
        binary = self._resolve_binary()
        voices = self.list_local_voices()
        return {
            "binary_found": bool(binary),
            "binary_path": binary,
            "voices_dir": str(self._voices_dir),
            "voices": voices,
            "ready": bool(binary and voices) or (self._synth_fn is not None),
        }

    def synthesize(self, text: str, *, voice: str = "default", speed: float = 1.0) -> bytes:
        clamped_speed = max(0.5, min(2.0, float(speed or 1.0)))
        if self._synth_fn is not None:
            return self._synth_fn(text, voice, clamped_speed)

        binary = self._resolve_binary()
        model_path = self._resolve_model(voice)
        if not binary or model_path is None:
            raise RuntimeError(
                "Offline Piper TTS requires the 'piper' executable and at least one '.onnx' voice model in "
                f"'{self._voices_dir}'."
            )

        length_scale = 1.0 / clamped_speed
        fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="jarvis_piper_")
        os.close(fd)
        out_wav = Path(tmp_name)
        try:
            proc = subprocess.run(
                [
                    binary,
                    "--model",
                    str(model_path),
                    "--length_scale",
                    f"{length_scale:.3f}",
                    "--output_file",
                    str(out_wav),
                ],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0 or not out_wav.is_file():
                err = proc.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"Piper TTS failed ({proc.returncode}): {err}")
            return out_wav.read_bytes()
        finally:
            try:
                out_wav.unlink(missing_ok=True)
            except OSError:
                pass


def ensure_offline_speech_backends() -> None:
    """Register functional offline Faster-Whisper & Piper backends cleanly."""
    SpeechRegistry.register_value("faster_whisper", FasterWhisperSTTBackend)
    TTSRegistry.register_value("piper", PiperTTSBackend)


def offline_speech_readiness(home: Path | None = None) -> dict[str, Any]:
    """Inspect real local availability of OpenWakeWord, Faster-Whisper, and Piper TTS."""
    resolved_home = Path(home) if home is not None else get_jarvis_home(create=True)
    piper = PiperTTSBackend(voices_dir=resolved_home / "models" / "piper")
    return {
        "openwakeword": {
            "installed": OpenWakeWordDetector.package_available(),
            "phrases": list(OpenWakeWordDetector.DEFAULT_PHRASES),
        },
        "faster_whisper": {
            "installed": FasterWhisperSTTBackend.package_available(),
            "registered": SpeechRegistry.contains("faster_whisper"),
        },
        "piper": {
            **piper.readiness(),
            "registered": TTSRegistry.contains("piper"),
        },
    }
