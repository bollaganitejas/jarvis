"""STT & TTS providers registered cleanly in SpeechRegistry and TTSRegistry (F039)."""

from __future__ import annotations

import io
import os
import wave
from abc import ABC, abstractmethod
from typing import Any

import httpx

from jarvis.core.credentials import CredentialStore
from jarvis.core.registry import SpeechRegistry, TTSRegistry


class SpeechBackend(ABC):
    backend_id: str = "base_stt"

    def __init__(
        self,
        *,
        credentials: CredentialStore | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._credentials = credentials or CredentialStore()
        self._transport = transport

    @abstractmethod
    def transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> dict[str, Any]:
        """Transcribe uploaded audio bytes to text."""

    def available(self) -> bool:
        return True


class TTSBackend(ABC):
    backend_id: str = "base_tts"

    def __init__(
        self,
        *,
        credentials: CredentialStore | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._credentials = credentials or CredentialStore()
        self._transport = transport

    @abstractmethod
    def synthesize(self, text: str, *, voice: str = "default", speed: float = 1.0) -> bytes:
        """Synthesize spoken audio bytes (WAV/MP3)."""

    def available(self) -> bool:
        return True


@SpeechRegistry.register("openai_whisper")
class OpenAIWhisperSTTBackend(SpeechBackend):
    backend_id = "openai_whisper"

    def _key(self) -> str:
        return os.environ.get("OPENAI_API_KEY") or self._credentials.get_cloud_key("openai")

    def available(self) -> bool:
        return bool(self._key())

    def transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> dict[str, Any]:
        key = self._key()
        if not key:
            raise PermissionError("OpenAI Whisper STT requires OPENAI_API_KEY.")
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            resp = client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {key}"},
                data={"model": "whisper-1"},
                files={"file": (filename, audio_bytes, "audio/wav")},
            )
            resp.raise_for_status()
            data = resp.json()
        return {"text": str(data.get("text") or ""), "provider": self.backend_id}


@SpeechRegistry.register("deepgram")
class DeepgramSTTBackend(SpeechBackend):
    backend_id = "deepgram"

    def _key(self) -> str:
        return os.environ.get("DEEPGRAM_API_KEY", "").strip()

    def available(self) -> bool:
        return bool(self._key())

    def transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> dict[str, Any]:
        key = self._key()
        if not key:
            raise PermissionError("Deepgram STT requires DEEPGRAM_API_KEY.")
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            resp = client.post(
                "https://api.deepgram.com/v1/listen",
                headers={"Authorization": f"Token {key}", "Content-Type": "audio/wav"},
                content=audio_bytes,
            )
            resp.raise_for_status()
            data = resp.json()
        alts = ((data.get("results") or {}).get("channels") or [{}])[0].get("alternatives") or [{}]
        return {"text": str(alts[0].get("transcript") or ""), "provider": self.backend_id}


@SpeechRegistry.register("faster_whisper")
class FasterWhisperStubBackend(SpeechBackend):
    backend_id = "faster_whisper"

    def available(self) -> bool:
        try:
            __import__("faster_whisper")
            return True
        except ImportError:
            return False

    def transcribe(self, audio_bytes: bytes, *, filename: str = "audio.wav") -> dict[str, Any]:
        raise RuntimeError(
            "Local faster-whisper package is missing; install `faster-whisper` or set OPENAI_API_KEY."
        )


@TTSRegistry.register("cartesia")
class CartesiaTTSBackend(TTSBackend):
    backend_id = "cartesia"

    def _key(self) -> str:
        return self._credentials.get_tool_credential("text_to_speech", "CARTESIA_API_KEY")

    def available(self) -> bool:
        return bool(self._key())

    def synthesize(self, text: str, *, voice: str = "default", speed: float = 1.0) -> bytes:
        key = self._key()
        if not key:
            raise PermissionError("Cartesia TTS requires CARTESIA_API_KEY.")
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            resp = client.post(
                "https://api.cartesia.ai/tts/bytes",
                headers={"X-API-Key": key, "Cartesia-Version": "2024-06-10"},
                json={
                    "model_id": "sonic-2",
                    "transcript": text,
                    "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 24000},
                },
            )
            resp.raise_for_status()
            return resp.content


@TTSRegistry.register("elevenlabs")
class ElevenLabsTTSBackend(TTSBackend):
    backend_id = "elevenlabs"

    def _key(self) -> str:
        return self._credentials.get_tool_credential("text_to_speech", "ELEVENLABS_API_KEY")

    def available(self) -> bool:
        return bool(self._key())

    def synthesize(self, text: str, *, voice: str = "21m00Tcm4TlvDq8ikWAM", speed: float = 1.0) -> bytes:
        key = self._key()
        if not key:
            raise PermissionError("ElevenLabs TTS requires ELEVENLABS_API_KEY.")
        vid = voice if voice != "default" else "21m00Tcm4TlvDq8ikWAM"
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            resp = client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
                headers={"xi-api-key": key},
                json={"text": text, "model_id": "eleven_multilingual_v2"},
            )
            resp.raise_for_status()
            return resp.content


@TTSRegistry.register("openai")
class OpenAITTSBackend(TTSBackend):
    backend_id = "openai"

    def _key(self) -> str:
        return os.environ.get("OPENAI_API_KEY") or self._credentials.get_cloud_key("openai")

    def available(self) -> bool:
        return bool(self._key())

    def synthesize(self, text: str, *, voice: str = "alloy", speed: float = 1.0) -> bytes:
        key = self._key()
        if not key:
            raise PermissionError("OpenAI TTS requires OPENAI_API_KEY.")
        v = voice if voice != "default" else "alloy"
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            resp = client.post(
                "https://api.openai.com/v1/audio/speech",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": "gpt-4o-mini-tts", "input": text, "voice": v, "speed": speed},
            )
            resp.raise_for_status()
            return resp.content


@TTSRegistry.register("local")
class LocalSilentWaveTTSBackend(TTSBackend):
    """Produces valid deterministic offline WAV framing for non-cloud test/digest dry runs."""

    backend_id = "local"

    def synthesize(self, text: str, *, voice: str = "default", speed: float = 1.0) -> bytes:
        buf = io.BytesIO()
        frames = max(1600, min(16000, len(text) * 40))
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * frames)
        return buf.getvalue()


def ensure_builtin_speech() -> None:
    SpeechRegistry.register_value("openai_whisper", OpenAIWhisperSTTBackend)
    SpeechRegistry.register_value("deepgram", DeepgramSTTBackend)
    SpeechRegistry.register_value("faster_whisper", FasterWhisperStubBackend)
    TTSRegistry.register_value("cartesia", CartesiaTTSBackend)
    TTSRegistry.register_value("elevenlabs", ElevenLabsTTSBackend)
    TTSRegistry.register_value("openai", OpenAITTSBackend)
    TTSRegistry.register_value("local", LocalSilentWaveTTSBackend)


def speech_health_summary(credentials: CredentialStore | None = None) -> dict[str, Any]:
    ensure_builtin_speech()
    stt = {k: SpeechRegistry.get(k)(credentials=credentials).available() for k in SpeechRegistry.keys()}
    tts = {k: TTSRegistry.get(k)(credentials=credentials).available() for k in TTSRegistry.keys()}
    return {"stt": stt, "tts": tts}
