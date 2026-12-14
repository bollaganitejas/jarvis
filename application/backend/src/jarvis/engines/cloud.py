"""Cloud LLM multi-provider adapter & Apple Intelligence probe (F003, F004)."""

from __future__ import annotations

import json
import platform
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from jarvis.core.credentials import CredentialStore
from jarvis.core.registry import EngineRegistry, ModelRegistry
from jarvis.core.types import Message, Role, StreamChunk
from jarvis.engines.base import (
    EngineConnectionError,
    InferenceEngine,
    MissingCredentialError,
    messages_to_openai_dicts,
)

CLOUD_PROVIDER_BASE_URLS: dict[str, str] = {
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}


class CloudProviderError(EngineConnectionError):
    """Structured cloud provider error carrying status_code and failure classification."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model_id: str,
        status_code: int = 0,
        error_type: str = "error",
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model_id = model_id
        self.status_code = status_code
        self.error_type = error_type


def classify_cloud_error(status_code: int, text: str) -> str:
    """Classify HTTP failures into actionable provider fallback categories."""
    low = (text or "").lower()
    if status_code in {401, 403}:
        return "auth_error"
    if status_code == 404 or "not found" in low:
        return "model_not_found"
    if status_code == 429:
        if any(tok in low for tok in ("quota", "credit", "billing", "insufficient_quota", "exhausted")):
            return "quota_exceeded"
        return "rate_limited"
    if status_code >= 500 or "unavailable" in low or "high demand" in low:
        return "unavailable"
    if status_code == 400:
        return "bad_request"
    return "error"


def resolve_cloud_provider(model: str) -> tuple[str, str]:
    """Infer `(provider, clean_model_id)` strictly among Google, OpenAI, and Anthropic."""
    if "/" in model:
        prefix, rest = model.split("/", 1)
        p = prefix.lower()
        if p in CLOUD_PROVIDER_BASE_URLS:
            return p, rest
        if p == "gemini":
            return "google", rest
        if p in {"claude", "codex"}:
            return ("anthropic" if p == "claude" else "openai"), rest
        raise EngineConnectionError(
            f"Unsupported cloud provider '{prefix}'. Only Google Gemini, OpenAI, and Anthropic Claude "
            "are enabled."
        )

    low = model.lower()
    if low.startswith("claude"):
        return "anthropic", model
    if low.startswith("gemini"):
        return "google", model
    if low.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
        return "openai", model
    raise EngineConnectionError(
        f"Cannot resolve cloud provider for '{model}'. Supported cloud providers: google, openai, anthropic."
    )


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

    @staticmethod
    def _model_spec(provider: str, model_id: str, raw_model: str) -> Any:
        for key in (raw_model, f"{provider}/{model_id}", model_id):
            if ModelRegistry.contains(key):
                return ModelRegistry.get(key)
        return None

    def _build_openai_payload(
        self,
        provider: str,
        model_id: str,
        raw_model: str,
        messages: Sequence[Message],
        *,
        temperature: float,
        max_tokens: int,
        stream: bool,
        tools: list[dict[str, Any]] | None,
        kwargs: dict[str, Any],
        force_max_completion_tokens: bool = False,
        omit_temperature: bool = False,
    ) -> dict[str, Any]:
        spec = self._model_spec(provider, model_id, raw_model)
        tokens_param = (
            "max_completion_tokens"
            if force_max_completion_tokens
            else str(getattr(spec, "max_tokens_param", "max_tokens") or "max_tokens")
        )
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages_to_openai_dicts(messages),
            tokens_param: max_tokens,
            "stream": stream,
        }
        if not omit_temperature and getattr(spec, "supports_temperature", True):
            payload["temperature"] = temperature
        effort = str(kwargs.get("reasoning_effort") or kwargs.get("thinking_level") or "").strip().lower()
        if provider == "google" and effort == "minimal" and "gemini-4" in model_id.lower():
            effort = "low"
        if effort and getattr(spec, "supports_reasoning_effort", False):
            allowed = getattr(spec, "reasoning_efforts", ())
            if not allowed or effort in allowed:
                # Google OpenAI-compat supports low/medium/high; never emit unsupported thinking_budget
                if not (provider == "google" and effort == "xhigh"):
                    payload["reasoning_effort"] = effort
        if tools and getattr(spec, "supports_tools", True):
            payload["tools"] = tools
        return payload

    @staticmethod
    async def _stream_openai_sse(
        resp: httpx.Response, *, provider: str, model_id: str, health: Any
    ) -> AsyncIterator[StreamChunk]:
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
        health.record_success(provider, f"{provider}/{model_id}")

    @staticmethod
    def _should_adapt_openai_400(text: str) -> tuple[bool, bool]:
        low = text.lower()
        use_mct = "max_tokens" in low and "max_completion_tokens" in low
        drop_temp = "temperature" in low and ("unsupported" in low or "default" in low)
        return use_mct, drop_temp

    @staticmethod
    def _raise_stream_http_error(
        provider: str, model_id: str, status_code: int, text: str, health: Any
    ) -> None:
        et = classify_cloud_error(status_code, text)
        msg = f"{provider} HTTP {status_code}: {text}"
        health.record_failure(provider, f"{provider}/{model_id}", msg, status_code=status_code, error_type=et)
        raise CloudProviderError(
            msg, provider=provider, model_id=model_id, status_code=status_code, error_type=et
        )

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
        from jarvis.engines.provider_discovery import PROVIDER_HEALTH

        provider, model_id = resolve_cloud_provider(model)
        api_key = self._require_key(provider)
        thinking_req = (
            str(kwargs.get("thinking_level") or kwargs.get("reasoning_effort") or "").strip().lower()
        )

        if provider == "google" and (
            kwargs.get("use_gemini_native") or (thinking_req == "xhigh" and not tools)
        ):
            return self._generate_gemini_native(
                messages,
                model_id=model_id,
                raw_model=model,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                thinking_level=thinking_req,
            )

        if provider == "anthropic":
            return self._generate_anthropic(
                messages,
                model_id=model_id,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
            )

        base_url = CLOUD_PROVIDER_BASE_URLS[provider]
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = self._build_openai_payload(
            provider,
            model_id,
            model,
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            tools=tools,
            kwargs=kwargs,
        )

        try:
            with httpx.Client(base_url=base_url, timeout=self._timeout, transport=self._transport) as client:
                resp = client.post("/chat/completions", json=payload, headers=headers)
                if resp.status_code == 400:
                    use_mct, drop_temp = self._should_adapt_openai_400(resp.text)
                    if use_mct or drop_temp:
                        payload = self._build_openai_payload(
                            provider,
                            model_id,
                            model,
                            messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            stream=False,
                            tools=tools,
                            kwargs=kwargs,
                            force_max_completion_tokens=use_mct,
                            omit_temperature=drop_temp,
                        )
                        resp = client.post("/chat/completions", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            err_msg = f"Cloud provider {provider} error: {exc}"
            PROVIDER_HEALTH.record_failure(
                provider, f"{provider}/{model_id}", err_msg, error_type="network_error"
            )
            raise CloudProviderError(
                err_msg, provider=provider, model_id=model_id, error_type="network_error"
            ) from exc

        if resp.status_code >= 400:
            err_type = classify_cloud_error(resp.status_code, resp.text)
            err_msg = f"{provider} HTTP {resp.status_code}: {resp.text}"
            PROVIDER_HEALTH.record_failure(
                provider, f"{provider}/{model_id}", err_msg, status_code=resp.status_code, error_type=err_type
            )
            raise CloudProviderError(
                err_msg,
                provider=provider,
                model_id=model_id,
                status_code=resp.status_code,
                error_type=err_type,
            )

        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        PROVIDER_HEALTH.record_success(provider, f"{provider}/{model_id}")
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
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        from jarvis.engines.provider_discovery import PROVIDER_HEALTH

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
        if tools:
            payload["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"].get("description", ""),
                    "input_schema": t["function"].get("parameters", {"type": "object"}),
                }
                for t in tools
                if isinstance(t, dict) and isinstance(t.get("function"), dict)
            ]

        try:
            with httpx.Client(
                base_url=CLOUD_PROVIDER_BASE_URLS["anthropic"],
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = client.post("/messages", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            err_msg = f"Anthropic request error: {exc}"
            PROVIDER_HEALTH.record_failure(
                "anthropic", f"anthropic/{model_id}", err_msg, error_type="network_error"
            )
            raise CloudProviderError(
                err_msg, provider="anthropic", model_id=model_id, error_type="network_error"
            ) from exc

        if resp.status_code >= 400:
            err_type = classify_cloud_error(resp.status_code, resp.text)
            err_msg = f"Anthropic HTTP {resp.status_code}: {resp.text}"
            PROVIDER_HEALTH.record_failure(
                "anthropic",
                f"anthropic/{model_id}",
                err_msg,
                status_code=resp.status_code,
                error_type=err_type,
            )
            raise CloudProviderError(
                err_msg,
                provider="anthropic",
                model_id=model_id,
                status_code=resp.status_code,
                error_type=err_type,
            )
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        usage = data.get("usage") or {}
        pt = int(usage.get("input_tokens") or 0)
        ct = int(usage.get("output_tokens") or 0)
        PROVIDER_HEALTH.record_success("anthropic", f"anthropic/{model_id}")
        return {
            "content": text,
            "tool_calls": [],
            "model": model_id,
            "finish_reason": str(data.get("stop_reason") or "stop"),
            "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
        }

    def _build_gemini_native_payload(
        self,
        messages: Sequence[Message],
        *,
        model_id: str,
        raw_model: str,
        temperature: float,
        max_tokens: int,
        thinking_level: str = "",
    ) -> dict[str, Any]:
        sys_parts = [m.content for m in messages if m.role == Role.SYSTEM and m.content.strip()]
        contents = [
            {
                "role": "model" if m.role == Role.ASSISTANT else "user",
                "parts": [{"text": m.content}],
            }
            for m in messages
            if m.role != Role.SYSTEM
        ]
        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]
        gen_cfg: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": int(max_tokens),
        }
        spec = self._model_spec("google", model_id, raw_model)
        eff = (thinking_level or "").strip().lower()
        if eff == "minimal" and "gemini-4" in model_id.lower():
            eff = "low"
        allowed = tuple(getattr(spec, "reasoning_efforts", ("low", "medium", "high")))
        if eff in {"low", "medium", "high", "xhigh"} and eff in allowed:
            # Gemini 4 uses thinkingLevel exclusively (never thinking_budget)
            gen_cfg["thinkingConfig"] = {"thinkingLevel": eff.upper()}
        payload: dict[str, Any] = {"contents": contents, "generationConfig": gen_cfg}
        if sys_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
        return payload

    @staticmethod
    def _extract_gemini_text_and_usage(obj: dict[str, Any]) -> tuple[str, dict[str, int]]:
        cands = obj.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        um = obj.get("usageMetadata") or {}
        pt = int(um.get("promptTokenCount") or 0)
        ct = int(um.get("candidatesTokenCount") or 0) + int(um.get("thoughtsTokenCount") or 0)
        tt = int(um.get("totalTokenCount") or (pt + ct))
        return txt, {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt}

    def _generate_gemini_native(
        self,
        messages: Sequence[Message],
        *,
        model_id: str,
        raw_model: str,
        api_key: str,
        temperature: float,
        max_tokens: int,
        thinking_level: str = "",
    ) -> dict[str, Any]:
        from jarvis.engines.provider_discovery import PROVIDER_HEALTH

        payload = self._build_gemini_native_payload(
            messages,
            model_id=model_id,
            raw_model=raw_model,
            temperature=temperature,
            max_tokens=max_tokens,
            thinking_level=thinking_level,
        )
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        try:
            with httpx.Client(
                base_url="https://generativelanguage.googleapis.com/v1beta",
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = client.post(f"/models/{model_id}:generateContent", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            err_msg = f"google native error: {exc}"
            PROVIDER_HEALTH.record_failure(
                "google", f"google/{model_id}", err_msg, error_type="network_error"
            )
            raise CloudProviderError(
                err_msg, provider="google", model_id=model_id, error_type="network_error"
            ) from exc

        if resp.status_code >= 400:
            self._raise_stream_http_error("google", model_id, resp.status_code, resp.text, PROVIDER_HEALTH)

        data = resp.json()
        txt, usage = self._extract_gemini_text_and_usage(data)
        PROVIDER_HEALTH.record_success("google", f"google/{model_id}")
        return {
            "content": txt,
            "tool_calls": [],
            "model": raw_model,
            "finish_reason": "stop",
            "usage": usage,
        }

    async def _stream_gemini_native(
        self,
        messages: Sequence[Message],
        *,
        model_id: str,
        raw_model: str,
        api_key: str,
        temperature: float,
        max_tokens: int,
        thinking_level: str = "",
    ) -> AsyncIterator[StreamChunk]:
        from jarvis.engines.provider_discovery import PROVIDER_HEALTH

        payload = self._build_gemini_native_payload(
            messages,
            model_id=model_id,
            raw_model=raw_model,
            temperature=temperature,
            max_tokens=max_tokens,
            thinking_level=thinking_level,
        )
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        last_usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        try:
            async with httpx.AsyncClient(
                base_url="https://generativelanguage.googleapis.com/v1beta",
                timeout=self._timeout,
                transport=self._async_transport,
            ) as client:
                async with client.stream(
                    "POST",
                    f"/models/{model_id}:streamGenerateContent",
                    params={"alt": "sse"},
                    json=payload,
                    headers=headers,
                ) as resp:
                    if resp.status_code >= 400:
                        txt = (await resp.aread()).decode("utf-8", errors="replace")
                        self._raise_stream_http_error(
                            "google", model_id, resp.status_code, txt, PROVIDER_HEALTH
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        obj = json.loads(raw)
                        txt, u = self._extract_gemini_text_and_usage(obj)
                        if u.get("total_tokens"):
                            last_usage = u
                        if txt:
                            yield StreamChunk(content=txt, usage=last_usage, model=model_id)
            PROVIDER_HEALTH.record_success("google", f"google/{model_id}")
            yield StreamChunk(content="", usage=last_usage, finish_reason="stop", model=model_id)
        except httpx.HTTPError as exc:
            err_msg = f"google native stream error: {exc}"
            PROVIDER_HEALTH.record_failure(
                "google", f"google/{model_id}", err_msg, error_type="network_error"
            )
            raise CloudProviderError(
                err_msg, provider="google", model_id=model_id, error_type="network_error"
            ) from exc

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
        from jarvis.engines.provider_discovery import PROVIDER_HEALTH

        provider, model_id = resolve_cloud_provider(model)
        api_key = self._require_key(provider)
        thinking_req = (
            str(kwargs.get("thinking_level") or kwargs.get("reasoning_effort") or "").strip().lower()
        )
        if provider == "google" and (
            kwargs.get("use_gemini_native") or (thinking_req == "xhigh" and not tools)
        ):
            async for chunk in self._stream_gemini_native(
                messages,
                model_id=model_id,
                raw_model=model,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                thinking_level=thinking_req,
            ):
                yield chunk
            return
        if provider == "anthropic":
            if self._async_transport is not None or self._transport is None:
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
                    "stream": True,
                }
                if sys_parts:
                    payload["system"] = "\n\n".join(sys_parts)
                try:
                    async with httpx.AsyncClient(
                        base_url=CLOUD_PROVIDER_BASE_URLS["anthropic"],
                        timeout=self._timeout,
                        transport=self._async_transport,
                    ) as client:
                        async with client.stream("POST", "/messages", json=payload, headers=headers) as resp:
                            if resp.status_code >= 400:
                                text = (await resp.aread()).decode("utf-8", errors="replace")
                                err_type = classify_cloud_error(resp.status_code, text)
                                PROVIDER_HEALTH.record_failure(
                                    "anthropic",
                                    f"anthropic/{model_id}",
                                    f"Anthropic HTTP {resp.status_code}: {text}",
                                    status_code=resp.status_code,
                                    error_type=err_type,
                                )
                                raise CloudProviderError(
                                    f"Anthropic HTTP {resp.status_code}: {text}",
                                    provider="anthropic",
                                    model_id=model_id,
                                    status_code=resp.status_code,
                                    error_type=err_type,
                                )
                            ct_header = resp.headers.get("content-type", "")
                            if "application/json" in ct_header:
                                data = json.loads((await resp.aread()).decode("utf-8"))
                                blocks = data.get("content") or []
                                txt = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
                                u = data.get("usage") or {}
                                PROVIDER_HEALTH.record_success("anthropic", f"anthropic/{model_id}")
                                yield StreamChunk(
                                    content=txt,
                                    usage={
                                        "prompt_tokens": int(u.get("input_tokens") or 0),
                                        "completion_tokens": int(u.get("output_tokens") or 0),
                                        "total_tokens": int(u.get("input_tokens") or 0)
                                        + int(u.get("output_tokens") or 0),
                                    },
                                    finish_reason="stop",
                                    model=model_id,
                                )
                                return
                            pt = 0
                            ct = 0
                            async for line in resp.aiter_lines():
                                if not line.startswith("data: "):
                                    continue
                                raw = line[6:].strip()
                                if not raw or raw == "[DONE]":
                                    continue
                                obj = json.loads(raw)
                                ev_type = obj.get("type", "")
                                if ev_type == "content_block_delta":
                                    delta_txt = str((obj.get("delta") or {}).get("text") or "")
                                    if delta_txt:
                                        yield StreamChunk(content=delta_txt, model=model_id)
                                elif ev_type == "message_start":
                                    mu = (obj.get("message") or {}).get("usage") or {}
                                    pt = int(mu.get("input_tokens") or pt)
                                elif ev_type == "message_delta":
                                    du = obj.get("usage") or {}
                                    ct = int(du.get("output_tokens") or ct)
                                elif ev_type == "message_stop":
                                    PROVIDER_HEALTH.record_success("anthropic", f"anthropic/{model_id}")
                                    yield StreamChunk(
                                        content="",
                                        usage={
                                            "prompt_tokens": pt,
                                            "completion_tokens": ct,
                                            "total_tokens": pt + ct,
                                        },
                                        finish_reason="stop",
                                        model=model_id,
                                    )
                                    return
                            PROVIDER_HEALTH.record_success("anthropic", f"anthropic/{model_id}")
                            yield StreamChunk(content="", finish_reason="stop", model=model_id)
                            return
                except httpx.HTTPError as exc:
                    PROVIDER_HEALTH.record_failure(
                        "anthropic", f"anthropic/{model_id}", str(exc), error_type="network_error"
                    )
                    raise CloudProviderError(
                        f"Anthropic stream error: {exc}",
                        provider="anthropic",
                        model_id=model_id,
                        error_type="network_error",
                    ) from exc

            res = self._generate_anthropic(
                messages,
                model_id=model_id,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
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
        payload = self._build_openai_payload(
            provider,
            model_id,
            model,
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            tools=tools,
            kwargs=kwargs,
        )
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=self._timeout,
                transport=self._async_transport,
            ) as client:
                async with client.stream("POST", "/chat/completions", json=payload, headers=headers) as resp:
                    if resp.status_code == 400:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        use_mct, drop_temp = self._should_adapt_openai_400(text)
                        if use_mct or drop_temp:
                            payload2 = self._build_openai_payload(
                                provider,
                                model_id,
                                model,
                                messages,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                stream=True,
                                tools=tools,
                                kwargs=kwargs,
                                force_max_completion_tokens=use_mct,
                                omit_temperature=drop_temp,
                            )
                            async with client.stream(
                                "POST", "/chat/completions", json=payload2, headers=headers
                            ) as resp2:
                                if resp2.status_code >= 400:
                                    t2 = (await resp2.aread()).decode("utf-8", errors="replace")
                                    self._raise_stream_http_error(
                                        provider, model_id, resp2.status_code, t2, PROVIDER_HEALTH
                                    )
                                async for chunk in self._stream_openai_sse(
                                    resp2, provider=provider, model_id=model_id, health=PROVIDER_HEALTH
                                ):
                                    yield chunk
                                return
                        self._raise_stream_http_error(provider, model_id, 400, text, PROVIDER_HEALTH)
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        self._raise_stream_http_error(
                            provider, model_id, resp.status_code, text, PROVIDER_HEALTH
                        )
                    async for chunk in self._stream_openai_sse(
                        resp, provider=provider, model_id=model_id, health=PROVIDER_HEALTH
                    ):
                        yield chunk
        except httpx.HTTPError as exc:
            PROVIDER_HEALTH.record_failure(
                provider, f"{provider}/{model_id}", str(exc), error_type="network_error"
            )
            raise CloudProviderError(
                f"Cloud stream error ({provider}): {exc}",
                provider=provider,
                model_id=model_id,
                error_type="network_error",
            ) from exc

    def list_models(self) -> list[str]:
        status = self._credentials.cloud_key_status()
        models: list[str] = []
        if status.get("google"):
            models.extend(
                [
                    "google/gemini-4-hydrogen",
                    "google/gemini-4-neon",
                    "google/gemini-3.1-pro-preview",
                ]
            )
        if status.get("openai"):
            models.extend(
                [
                    "openai/gpt-6.3-astra",
                    "openai/gpt-6.2-sol",
                    "openai/gpt-6.1-terra",
                    "openai/gpt-6-luna",
                ]
            )
        if status.get("anthropic"):
            models.extend(
                [
                    "anthropic/claude-sonnet-5-5",
                    "anthropic/claude-opus-5-5",
                    "anthropic/claude-sonnet-5",
                    "anthropic/claude-sonnet-4-6",
                    "anthropic/claude-haiku-5-5",
                ]
            )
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
