"""Speech STT, TTS, offline voice backends, wake detection, and voice controller."""

from jarvis.speech.controller import VoiceController, VoiceIntent, VoiceSettings, parse_voice_intent
from jarvis.speech.offline import (
    FasterWhisperSTTBackend,
    OpenWakeWordDetector,
    PiperTTSBackend,
    WakeDetectionResult,
    ensure_offline_speech_backends,
    offline_speech_readiness,
)
from jarvis.speech.router import (
    CartesiaTTSBackend,
    DeepgramSTTBackend,
    OpenAITTSBackend,
    OpenAIWhisperSTTBackend,
    SpeechBackend,
    TTSBackend,
    speech_health_summary,
)
from jarvis.speech.router import (
    ensure_builtin_speech as _ensure_router_speech,
)


def ensure_builtin_speech() -> None:
    """Register all built-in cloud and offline STT/TTS backends."""
    _ensure_router_speech()
    ensure_offline_speech_backends()


__all__ = [
    "CartesiaTTSBackend",
    "DeepgramSTTBackend",
    "FasterWhisperSTTBackend",
    "OpenAITTSBackend",
    "OpenAIWhisperSTTBackend",
    "OpenWakeWordDetector",
    "PiperTTSBackend",
    "SpeechBackend",
    "TTSBackend",
    "VoiceController",
    "VoiceIntent",
    "VoiceSettings",
    "WakeDetectionResult",
    "ensure_builtin_speech",
    "ensure_offline_speech_backends",
    "offline_speech_readiness",
    "parse_voice_intent",
    "speech_health_summary",
]
