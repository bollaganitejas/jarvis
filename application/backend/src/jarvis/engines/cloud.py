"""Cloud LLM multi-provider adapter & Apple Intelligence probe (F003, F004)."""

from __future__ import annotations

import json
import os
import platform
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from jarvis.core.credentials import CredentialStore
from jarvis.core.registry import EngineRegistry
from jarvis.core.types import Message, Role, StreamChunk
from jarvis.engines.base import (
    EngineConnectionError,
    InferenceEngine,
    MissingCredentialError,
    messages_to_openai_dicts,
)

CLOUD_PROVIDER_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "minimax": "https://api.minimax.chat/v1",
    "nim": "https://integrate.api.nvidia.com/v1",
}


def resolve_cloud_provider(model: str) -> tuple[str, str]:
    """Infer `(provider, clean_model_id)` from prefixed or canonical model strings."""
    if "/" in model:
        prefix, rest = model.split("/", 1)
        p = prefix.lower()
        if p in CLOUD_PROVIDER_BASE_URLS:
            return p, rest
        if p == "gemini":
            return "google", rest
        if p in {"claude", "codex"}:
            return ("anthropic" if p == "claude" else "openai"), rest

    low = model.lower()
    if low.startswith("claude"):
        return "anthropic", model
    if low.startswith("gemini"):
        return "google", model
    if low.startswith("deepseek"):
        return "deepseek", model
    return "openai", model


@EngineRegistry.register("cloud")
class CloudEngine(InferenceEngine):
    """Unified multi-provider HTTPS inference engine with strict credential checks."""

    engine_id = "cloud"

    def __init__(
        self,
        *,
        credentials: CredentialStore | None = None,
        timeout_seconds: float = 120.0,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._credentials = credentials or CredentialStore()
        self._timeout = timeout_seconds
        self._transport = transport
        self._async_transport = async_transport

    def _require_key(self, provider: str) -> str:
        key = self._credentials.get_cloud_key(provider)
        if not key:
            raise MissingCredentialError(
                f"No API key configured for cloud provider {provider!r}. "
                f"Set the corresponding environment variable or save it via Settings / `jarvis auth`."
            )
        return key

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
        provider, model_id = resolve_cloud_provider(model)
        api_key = self._require_key(provider)

        if provider == "anthropic":
            return self._generate_anthropic(
                messages,
                model_id=model_id,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
            )

        base_url = CLOUD_PROVIDER_BASE_URLS[provider]
        if provider == "nim":
            base_url = os.environ.get("NIM_HOST", base_url).rstrip("/")
            if not base_url.endswith("/v1"):
                base_url = f"{base_url}/v1"

        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages_to_openai_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        try:
            with httpx.Client(base_url=base_url, timeout=self._timeout, transport=self._transport) as client:
                resp = client.post("/chat/completions", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise EngineConnectionError(f"Cloud provider {provider} error: {exc}") from exc

        if resp.status_code >= 400:
            raise EngineConnectionError(f"{provider} HTTP {resp.status_code}: {resp.text}")
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        return {
            "content": str(msg.get("content") or ""),
            "tool_calls": msg.get("tool_calls") or [],
            "model": model,
            "finish_reason": str(choice.get("finish_reason") or "stop"),
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
        }

    def _generate_anthropic(
        self,
        messages: Sequence[Message],
        *,
        model_id: str,
        api_key: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        sys_parts = [m.content for m in messages if m.role == Role.SYSTEM]
        non_sys = [
            {"role": "assistant" if m.role == Role.ASSISTANT else "user", "content": m.content}
            for m in messages
            if m.role != Role.SYSTEM
        ]
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": non_sys,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if sys_parts:
            payload["system"] = "\n\n".join(sys_parts)

        try:
            with httpx.Client(
                base_url=CLOUD_PROVIDER_BASE_URLS["anthropic"],
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = client.post("/messages", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise EngineConnectionError(f"Anthropic request error: {exc}") from exc

        if resp.status_code >= 400:
            raise EngineConnectionError(f"Anthropic HTTP {resp.status_code}: {resp.text}")
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        usage = data.get("usage") or {}
        pt = int(usage.get("input_tokens") or 0)
        ct = int(usage.get("output_tokens") or 0)
        return {
            "content": text,
            "tool_calls": [],
            "model": model_id,
            "finish_reason": str(data.get("stop_reason") or "stop"),
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
        }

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
        provider, model_id = resolve_cloud_provider(model)
        api_key = self._require_key(provider)
        if provider == "anthropic":
            # Single-turn normalized fallback for Anthropic when no custom SSE adapter is supplied
            res = self._generate_anthropic(
                messages,
                model_id=model_id,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            yield StreamChunk(
                content=res["content"],
                usage=res["usage"],
                finish_reason="stop",
                model=model_id,
            )
            return

        base_url = CLOUD_PROVIDER_BASE_URLS[provider]
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages_to_openai_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=self._timeout,
                transport=self._async_transport,
            ) as client:
                async with client.stream("POST", "/chat/completions", json=payload, headers=headers) as resp:
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        raise EngineConnectionError(f"{provider} HTTP {resp.status_code}: {text}")
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:].strip()
                        if raw == "[DONE]":
                            break
                        obj = json.loads(raw)
                        choices = obj.get("choices") or []
                        delta = (choices[0].get("delta") or {}) if choices else {}
                        yield StreamChunk(
                            content=str(delta.get("content") or ""),
                            usage=obj.get("usage"),
                            finish_reason=choices[0].get("finish_reason") if choices else None,
                            model=model_id,
                        )
        except httpx.HTTPError as exc:
            raise EngineConnectionError(f"Cloud stream error ({provider}): {exc}") from exc

    def list_models(self) -> list[str]:
        status = self._credentials.cloud_key_status()
        models: list[str] = []
        if status.get("openai"):
            models.extend(["openai/gpt-4o", "openai/gpt-5-mini"])
        if status.get("anthropic"):
            models.extend(["anthropic/claude-sonnet-4-6"])
        if status.get("google"):
            models.extend(["google/gemini-2.5-flash", "google/gemini-2.5-pro"])
        if status.get("openrouter"):
            models.extend(["openrouter/openrouter/free", "openrouter/auto"])
        return models

    def health(self) -> bool:
        return any(self._credentials.cloud_key_status().values())


@EngineRegistry.register("nim")
class NIMEngine(CloudEngine):
    engine_id = "nim"


@EngineRegistry.register("afm")
class AppleFMEngine(InferenceEngine):
    """Apple Foundation Models capability wrapper failing cleanly on non-Apple hosts (F004)."""

    engine_id = "afm"

    def _require_macos26(self) -> None:
        if platform.system().lower() != "darwin" or platform.machine().lower() not in {
            "arm64",
            "aarch64",
        }:
            raise EngineConnectionError(
                "Apple Foundation Models (`afm`) requires macOS 26+ on Apple Silicon."
            )
        try:
            __import__("apple_fm_sdk")
        except ImportError as exc:
            raise EngineConnectionError(
                "`apple-fm-sdk>=0.2.1` is not installed on this macOS system."
            ) from exc

    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str = "afm-3-core",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._require_macos26()
        raise EngineConnectionError("AFM SDK session bridge initialized without runtime model.")

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str = "afm-3-core",
        temperature: float = 0.7,
        max_tokens: int = 1024,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        self._require_macos26()
        if False:  # pragma: no cover
            yield StreamChunk()

    def list_models(self) -> list[str]:
        if platform.system().lower() != "darwin":
            return []
        try:
            __import__("apple_fm_sdk")
            return ["afm-3", "afm-3-core", "afm-3-core-advanced"]
        except ImportError:
            return []

    def health(self) -> bool:
        return bool(self.list_models())
