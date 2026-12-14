"""OpenAI-compatible inference engine & 10 pre-registered local runtime adapters (F002)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from jarvis.core.registry import EngineRegistry
from jarvis.core.types import Message, StreamChunk, ToolCall
from jarvis.engines.base import EngineConnectionError, InferenceEngine, messages_to_openai_dicts


class OpenAICompatEngine(InferenceEngine):
    """Generic HTTP adapter for OpenAI `/v1/chat/completions` & `/v1/models` endpoints."""

    engine_id: str = "openai_compat"
    default_host: str = "http://127.0.0.1:8080/v1"

    def __init__(
        self,
        *,
        host: str | None = None,
        api_key: str = "",
        timeout_seconds: float = 120.0,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        base = (host or self.default_host).rstrip("/")
        if not base.endswith("/v1") and self.engine_id != "uzu":
            base = f"{base}/v1"
        self._base_url = base
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._transport = transport
        self._async_transport = async_transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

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
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages_to_openai_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        try:
            with httpx.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = client.post("/chat/completions", json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            raise EngineConnectionError(
                f"Cannot connect to {self.engine_id} at {self._base_url}: {exc}"
            ) from exc

        if resp.status_code >= 400:
            raise EngineConnectionError(f"{self.engine_id} returned HTTP {resp.status_code}: {resp.text}")
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        return {
            "content": str(msg.get("content") or ""),
            "tool_calls": msg.get("tool_calls") or [],
            "model": str(data.get("model") or model),
            "finish_reason": str(choice.get("finish_reason") or "stop"),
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
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages_to_openai_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools

        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._async_transport,
            ) as client:
                async with client.stream(
                    "POST", "/chat/completions", json=payload, headers=self._headers()
                ) as resp:
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        raise EngineConnectionError(
                            f"{self.engine_id} returned HTTP {resp.status_code}: {text}"
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:].strip()
                        if raw == "[DONE]":
                            break
                        obj = json.loads(raw)
                        usage = obj.get("usage")
                        choices = obj.get("choices") or []
                        delta = (choices[0].get("delta") or {}) if choices else {}
                        finish = choices[0].get("finish_reason") if choices else None
                        tcs: list[ToolCall] = []
                        for tc in delta.get("tool_calls") or []:
                            fn = tc.get("function") or {}
                            tcs.append(
                                ToolCall(
                                    id=str(tc.get("id") or "call_0"),
                                    name=str(fn.get("name") or ""),
                                    arguments=str(fn.get("arguments") or ""),
                                )
                            )
                        yield StreamChunk(
                            content=str(delta.get("content") or ""),
                            tool_calls=tcs,
                            usage=usage,
                            finish_reason=finish,
                            model=str(obj.get("model") or model),
                        )
        except httpx.HTTPError as exc:
            raise EngineConnectionError(
                f"{self.engine_id} streaming failure at {self._base_url}: {exc}"
            ) from exc

    def list_models(self) -> list[str]:
        try:
            with httpx.Client(base_url=self._base_url, timeout=5.0, transport=self._transport) as client:
                resp = client.get("/models", headers=self._headers())
                if resp.status_code >= 400:
                    return []
                data = resp.json().get("data") or []
                return [str(m["id"]) for m in data if isinstance(m, dict) and "id" in m]
        except httpx.HTTPError:
            return []

    def health(self) -> bool:
        try:
            with httpx.Client(base_url=self._base_url, timeout=2.0, transport=self._transport) as client:
                return client.get("/models", headers=self._headers()).status_code == 200
        except httpx.HTTPError:
            return False


_COMPAT_PROFILES: dict[str, str] = {
    "vllm": "http://127.0.0.1:8000/v1",
    "sglang": "http://127.0.0.1:30000/v1",
    "llamacpp": "http://127.0.0.1:8080/v1",
    "mlx": "http://127.0.0.1:8080/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "exo": "http://127.0.0.1:52415/v1",
    "nexa": "http://127.0.0.1:18181/v1",
    "uzu": "http://127.0.0.1:8000",
    "apple_fm": "http://127.0.0.1:8079/v1",
    "lemonade": "http://127.0.0.1:13305/v1",
}

for _key, _host in _COMPAT_PROFILES.items():
    cls = type(
        f"{_key.title().replace('_', '')}Engine",
        (OpenAICompatEngine,),
        {"engine_id": _key, "default_host": _host},
    )
    EngineRegistry.register_value(_key, cls)
