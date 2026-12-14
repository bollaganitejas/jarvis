"""Abstract InferenceEngine contract and typed engine exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Any

from jarvis.core.types import Message, StreamChunk


class EngineConnectionError(RuntimeError):
    """Raised when an inference server cannot be reached or returns HTTP 5xx."""


class EngineContextLengthError(RuntimeError):
    """Raised when input messages exceed a model's context window."""


class MissingCredentialError(RuntimeError):
    """Raised when a cloud inference provider lacks a configured API key."""


def messages_to_openai_dicts(messages: Sequence[Message]) -> list[dict[str, Any]]:
    """Serialize internal Message objects into OpenAI chat message dictionaries."""
    out: list[dict[str, Any]] = []
    for msg in messages:
        if msg.images and msg.role.value == "user":
            content: Any = [{"type": "text", "text": msg.content}]
            for img_b64 in msg.images:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{img_b64}"},
                    }
                )
        else:
            content = msg.content

        entry: dict[str, Any] = {"role": msg.role.value, "content": content}
        if msg.name:
            entry["name"] = msg.name
        if msg.tool_call_id:
            entry["tool_call_id"] = msg.tool_call_id
        if msg.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": (
                            tc.arguments
                            if isinstance(tc.arguments, str)
                            else __import__("json").dumps(tc.arguments)
                        ),
                    },
                }
                for tc in msg.tool_calls
            ]
        out.append(entry)
    return out


class InferenceEngine(ABC):
    """Unified interface implemented by all local and cloud inference engines."""

    engine_id: str = "base"

    @abstractmethod
    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Run synchronous non-streaming chat completion."""

    @abstractmethod
    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Yield incremental `StreamChunk` objects during streaming generation."""

    @abstractmethod
    def list_models(self) -> list[str]:
        """Return available model identifiers served by this engine."""

    @abstractmethod
    def health(self) -> bool:
        """Return True if the engine endpoint/runtime is reachable and ready."""

    def close(self) -> None:  # noqa: B027
        """Release underlying HTTP clients or native sessions."""
