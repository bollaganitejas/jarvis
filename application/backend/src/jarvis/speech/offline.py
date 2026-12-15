"""Offline speech backends: OpenWakeWord wake detection, Faster-Whisper STT & Piper TTS."""

from __future__ import annotations

import gc
import io
import math
import os
import shutil
import struct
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

PREFERRED_UK_MALE_VOICES: tuple[str, ...] = (
    "en_GB-alan-medium",
    "en_GB-northern_english_male-medium",
    "en_GB-alan-low",
    "en_GB-semaine-medium",
)


def _extract_pcm16(audio_bytes: bytes) -> tuple[bytes, int, int]:
    """Return `(raw_pcm16_bytes, sample_rate, channels)` from WAV or raw PCM cleanly."""
    if len(audio_bytes) >= 44 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                return wf.readframes(wf.getnframes()), wf.getframerate(), wf.getnchannels()
        except wave.Error:
            pass
    return audio_bytes, 16000, 1


def _scale_wav_volume(wav_bytes: bytes, volume: float) -> bytes:
    """Scale 16-bit PCM WAV amplitude safely in memory (`0.0` to `1.5`)."""
    clamped = max(0.0, min(1.5, float(volume)))
    if abs(clamped - 1.0) < 0.02:
        return wav_bytes
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            params = wf.getparams()
            if params.sampwidth != 2:
                return wav_bytes
            raw = wf.readframes(params.nframes)
        samples = struct.unpack(f"<{len(raw) // 2}h", raw)
        scaled = [max(-32768, min(32767, int(round(s * clamped)))) for s in samples]
        out_buf = io.BytesIO()
        with wave.open(out_buf, "wb") as out_wf:
            out_wf.setparams(params)
            out_wf.writeframes(struct.pack(f"<{len(scaled)}h", *scaled))
        return out_buf.getvalue()
    except Exception:  # noqa: BLE001
        return wav_bytes


def analyze_audio_energy(audio_bytes: bytes) -> dict[str, float]:
    """Compute normalized RMS amplitude (`0.0–1.0`), decibels, and duration cleanly in pure Python."""
    pcm, sample_rate, channels = _extract_pcm16(audio_bytes)
    n_samples = len(pcm) // 2
    if n_samples <= 0:
        return {"rms": 0.0, "peak": 0.0, "db": -96.0, "duration_seconds": 0.0}
    samples = struct.unpack(f"<{n_samples}h", pcm[: n_samples * 2])
    sq_sum = 0.0
    peak = 0
    for s in samples:
        a = abs(s)
        if a > peak:
            peak = a
        sq_sum += s * s
    rms_norm = min(1.0, math.sqrt(sq_sum / n_samples) / 32768.0)
    db = round(20.0 * math.log10(max(rms_norm, 1e-5)), 2)
    dur = round(n_samples / max(1, sample_rate * channels), 3)
    return {
        "rms": round(rms_norm, 5),
        "peak": round(peak / 32768.0, 5),
        "db": db,
        "duration_seconds": dur,
    }


def detect_voice_activity(
    audio_bytes: bytes, *, vad_threshold: float = 0.012
) -> tuple[bool, dict[str, float]]:
    """Lightweight energy VAD checking whether speech stands cleanly above calibrated noise floor."""
    stats = analyze_audio_energy(audio_bytes)
    active = stats["rms"] >= max(0.001, float(vad_threshold))
    return active, stats


def calibrate_microphone_noise(audio_bytes: bytes) -> dict[str, float]:
    """Estimate ambient room noise floor and compute a safe VAD threshold."""
    stats = analyze_audio_energy(audio_bytes)
    noise_floor = max(0.002, stats["rms"])
    recommended_vad = round(min(0.25, max(0.01, noise_floor * 2.2)), 4)
    return {
        "noise_floor_rms": stats["rms"],
        "noise_floor_db": stats["db"],
        "recommended_vad_threshold": recommended_vad,
        "duration_seconds": stats["duration_seconds"],
    }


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
    """Offline Speech-to-Text backed by local Faster-Whisper `tiny` with CPU thread caps."""

    backend_id = "faster_whisper"

    def __init__(
        self,
        credentials: Any = None,
        *,
        model_size: str = "tiny",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 2,
        download_root: Path | None = None,
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._credentials = credentials
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._cpu_threads = max(1, int(cpu_threads))
        self._download_root = download_root
        self._model_factory = model_factory
        self._model: Any = None
        self._last_used_at: float = 0.0

    def unload_model(self) -> bool:
        """Release cached Whisper weights cleanly to reclaim host RAM when idle."""
        if self._model is None:
            return False
        self._model = None
        gc.collect()
        return True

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
                "Install it locally and download the Whisper tiny model before offline use."
            ) from exc
        kwargs: dict[str, Any] = {
            "device": self._device,
            "compute_type": self._compute_type,
            "cpu_threads": self._cpu_threads,
            "num_workers": 1,
        }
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
        vad_filter: bool = True,
    ) -> dict[str, Any]:
        _ = filename
        wav_data = _ensure_wav_bytes(audio_bytes)
        model = self._get_model()
        self._last_used_at = time.monotonic()

        fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="jarvis_stt_")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            tmp_path.write_bytes(wav_data)
            kwargs: dict[str, Any] = {"beam_size": 3, "vad_filter": vad_filter}
            if language:
                kwargs["language"] = language
            try:
                segments_iter, info = model.transcribe(str(tmp_path), **kwargs)
            except TypeError:
                kwargs.pop("vad_filter", None)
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
                "model_size": self._model_size,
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
        # Prefer compatible British UK male Piper ONNX voices first cleanly
        for uk_voice in PREFERRED_UK_MALE_VOICES:
            match = self._voices_dir / f"{uk_voice}.onnx"
            if match.is_file():
                return match
        models = sorted(self._voices_dir.glob("*.onnx"))
        for m in models:
            if "en_gb" in m.stem.lower():
                return m
        return models[0] if models else None

    def readiness(self) -> dict[str, Any]:
        binary = self._resolve_binary()
        voices = self.list_local_voices()
        uk_installed = [v for v in voices if v.lower().startswith("en_gb")]
        return {
            "binary_found": bool(binary),
            "binary_path": binary,
            "voices_dir": str(self._voices_dir),
            "voices": voices,
            "recommended_uk_male_voices": list(PREFERRED_UK_MALE_VOICES),
            "uk_male_installed": uk_installed,
            "ready": bool(binary and voices) or (self._synth_fn is not None),
        }

    def synthesize(
        self,
        text: str,
        *,
        voice: str = "en_GB-alan-medium",
        speed: float = 1.0,
        volume: float = 1.0,
        sentence_pause_seconds: float = 0.2,
    ) -> bytes:
        clamped_speed = max(0.5, min(2.0, float(speed or 1.0)))
        clamped_pause = max(0.0, min(1.5, float(sentence_pause_seconds)))
        if self._synth_fn is not None:
            raw = self._synth_fn(text, voice, clamped_speed)
            return _scale_wav_volume(raw, volume)

        binary = self._resolve_binary()
        model_path = self._resolve_model(voice)
        if not binary or model_path is None:
            raise RuntimeError(
                "Offline Piper TTS requires the 'piper' executable and a compatible '.onnx' voice model "
                f"(recommended British male: {', '.join(PREFERRED_UK_MALE_VOICES)}) in '{self._voices_dir}'."
            )

        length_scale = 1.0 / clamped_speed
        fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="jarvis_piper_")
        os.close(fd)
        out_wav = Path(tmp_name)
        try:
            cmd = [
                binary,
                "--model",
                str(model_path),
                "--length_scale",
                f"{length_scale:.3f}",
                "--sentence_silence",
                f"{clamped_pause:.2f}",
                "--output_file",
                str(out_wav),
            ]
            proc = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0 or not out_wav.is_file():
                err = proc.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"Piper TTS failed ({proc.returncode}): {err}")
            return _scale_wav_volume(out_wav.read_bytes(), volume)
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
    """Inspect real local availability of OpenWakeWord, Faster-Whisper, Piper TTS & Windows audio."""
    resolved_home = Path(home) if home is not None else get_jarvis_home(create=True)
    piper = PiperTTSBackend(voices_dir=resolved_home / "models" / "piper")
    return {
        "openwakeword": {
            "installed": OpenWakeWordDetector.package_available(),
            "phrases": list(OpenWakeWordDetector.DEFAULT_PHRASES),
        },
        "faster_whisper": {
            "installed": FasterWhisperSTTBackend.package_available(),
            "model_size": "tiny",
            "registered": SpeechRegistry.contains("faster_whisper"),
        },
        "piper": {
            **piper.readiness(),
            "registered": TTSRegistry.contains("piper"),
        },
    }
