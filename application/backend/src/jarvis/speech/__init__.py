"""Speech STT & TTS backend registries and HTTP adapters (F039)."""

from jarvis.speech.router import (
    CartesiaTTSBackend,
    DeepgramSTTBackend,
    OpenAITTSBackend,
    OpenAIWhisperSTTBackend,
    SpeechBackend,
    TTSBackend,
    ensure_builtin_speech,
    speech_health_summary,
)

__all__ = [
    "CartesiaTTSBackend",
    "DeepgramSTTBackend",
    "OpenAITTSBackend",
    "OpenAIWhisperSTTBackend",
    "SpeechBackend",
    "TTSBackend",
    "ensure_builtin_speech",
    "speech_health_summary",
]
