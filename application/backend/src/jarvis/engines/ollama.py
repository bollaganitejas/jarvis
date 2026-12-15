"""Ollama inference & embedding adapter over /api/chat, /api/tags, /api/embed (F002, F006, F007)."""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import AsyncIterator, Sequence
from contextlib import nullcontext
from typing import Any

import httpx

from jarvis.core.registry import EngineRegistry
from jarvis.core.types import Message, StreamChunk, ToolCall
from jarvis.engines.base import EngineConnectionError, EngineContextLengthError, InferenceEngine

_THINK_CONTROL_RE = re.compile(r"</?think>|/no_think|/think")


def _clean_think_control(text: str) -> str:
    return _THINK_CONTROL_RE.sub("", text).strip()


strip_qwen_think_tags = _clean_think_control


def _messages_to_ollama(messages: Sequence[Message]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for msg in messages:
        entry: dict[str, Any] = {"role": msg.role.value, "content": msg.content}
        if msg.images:
            entry["images"] = list(msg.images)
        if msg.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": (
                            json.loads(tc.arguments) if isinstance(tc.arguments, str) else dict(tc.arguments)
                        ),
                    },
                }
                for tc in msg.tool_calls
            ]
        if msg.name:
            entry["tool_name"] = msg.name
        payloads.append(entry)
    return payloads


def _parse_ollama_tool_calls(raw_calls: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_calls, list):
        return []
    parsed: list[dict[str, Any]] = []
    for idx, call in enumerate(raw_calls):
        if not isinstance(call, dict):
            continue
        fn = call.get("function") or {}
        name = _clean_think_control(str(fn.get("name") or call.get("name") or ""))
        args = fn.get("arguments") if "function" in call else call.get("arguments", {})
        if isinstance(args, str):
            args_str = _clean_think_control(args)
        else:
            args_str = json.dumps(args or {})
        parsed.append(
            {
                "id": str(call.get("id") or f"call_{idx}"),
                "type": "function",
                "function": {"name": name, "arguments": args_str},
            }
        )
    return parsed


@EngineRegistry.register("ollama")
class OllamaEngine(InferenceEngine):
    """HTTP adapter talking directly to a local/remote Ollama daemon."""

    engine_id = "ollama"

    def __init__(
        self,
        *,
        host: str | None = None,
        timeout_seconds: float = 120.0,
        num_ctx: int = 4096,
        keep_alive: str | int = "120s",
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved = host or os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        self._host = resolved.rstrip("/")
        self._timeout = timeout_seconds
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._transport = transport
        self._async_transport = async_transport
        self._client_lock = threading.Lock()
        self._pooled_client: httpx.Client | None = None

    def close(self) -> None:
        with self._client_lock:
            if self._pooled_client is not None:
                try:
                    self._pooled_client.close()
                except Exception:  # noqa: BLE001
                    pass
                self._pooled_client = None

    def _client_ctx(self):
        if self._transport is not None:
            return httpx.Client(base_url=self._host, timeout=self._timeout, transport=self._transport)
        with self._client_lock:
            if self._pooled_client is None or self._pooled_client.is_closed:
                self._pooled_client = httpx.Client(
                    base_url=self._host,
                    timeout=self._timeout,
                    limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                )
            return nullcontext(self._pooled_client)

    def _build_chat_body(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        stream: bool,
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": temperature,
            "num_predict": max_tokens,
            "num_ctx": int(kwargs.get("num_ctx") or self._num_ctx),
        }
        if kwargs.get("num_gpu") is not None:
            options["num_gpu"] = int(kwargs["num_gpu"])

        body: dict[str, Any] = {
            "model": model,
            "messages": _messages_to_ollama(messages),
            "stream": stream,
            "options": options,
        }
        resolved_keep_alive = (
            kwargs.get("keep_alive") if kwargs.get("keep_alive") is not None else self._keep_alive
        )
        if resolved_keep_alive is not None and str(resolved_keep_alive) != "":
            body["keep_alive"] = resolved_keep_alive
        if "think" in kwargs and kwargs["think"] is not None:
            body["think"] = bool(kwargs["think"])
        elif "qwen3" in model.lower():
            body["think"] = False
        if tools:
            body["tools"] = tools
        return body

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
        body = self._build_chat_body(
            messages,
            model=model,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            kwargs=kwargs,
        )

        req_timeout = float(kwargs.get("timeout_seconds") or self._timeout)
        try:
            with self._client_ctx() as client:
                resp = client.post("/api/chat", json=body, timeout=req_timeout)
        except httpx.TimeoutException as exc:
            raise EngineConnectionError(
                f"Ollama request timed out after {req_timeout}s at {self._host} for model {model!r}."
            ) from exc
        except httpx.HTTPError as exc:
            raise EngineConnectionError(
                f"Cannot connect to Ollama at {self._host}: {exc}. Start `ollama serve`."
            ) from exc

        if resp.status_code == 400 and "context" in resp.text.lower():
            raise EngineContextLengthError(resp.text)
        if resp.status_code >= 400:
            raise EngineConnectionError(f"Ollama returned HTTP {resp.status_code}: {resp.text}")

        data = resp.json()
        msg = data.get("message") or {}
        prompt_tokens = int(data.get("prompt_eval_count") or 0)
        completion_tokens = int(data.get("eval_count") or 0)
        parsed_tcs = _parse_ollama_tool_calls(msg.get("tool_calls"))
        return {
            "content": str(msg.get("content") or ""),
            "tool_calls": parsed_tcs,
            "model": str(data.get("model") or model),
            "finish_reason": "tool_calls" if parsed_tcs else str(data.get("done_reason") or "stop"),
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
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
        body = self._build_chat_body(
            messages,
            model=model,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            kwargs=kwargs,
        )

        req_timeout = float(kwargs.get("timeout_seconds") or self._timeout)
        try:
            async with httpx.AsyncClient(
                base_url=self._host,
                timeout=req_timeout,
                transport=self._async_transport,
            ) as client:
                async with client.stream("POST", "/api/chat", json=body) as resp:
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        raise EngineConnectionError(f"Ollama HTTP {resp.status_code}: {text}")
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        obj = json.loads(line)
                        msg = obj.get("message") or {}
                        tcs = [
                            ToolCall(
                                id=tc["id"],
                                name=tc["function"]["name"],
                                arguments=tc["function"]["arguments"],
                            )
                            for tc in _parse_ollama_tool_calls(msg.get("tool_calls"))
                        ]
                        done = bool(obj.get("done"))
                        usage = None
                        if done:
                            pt = int(obj.get("prompt_eval_count") or 0)
                            ct = int(obj.get("eval_count") or 0)
                            usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
                        yield StreamChunk(
                            content=str(msg.get("content") or ""),
                            tool_calls=tcs,
                            usage=usage,
                            finish_reason="stop" if done else None,
                            model=str(obj.get("model") or model),
                        )
        except httpx.TimeoutException as exc:
            raise EngineConnectionError(
                f"Ollama streaming request timed out after {req_timeout}s at {self._host}."
            ) from exc
        except httpx.HTTPError as exc:
            raise EngineConnectionError(f"Ollama streaming failure at {self._host}: {exc}") from exc

    def _probe_timeout(self, cap: float) -> float:
        """Cap lightweight control/health requests by the configured engine timeout."""
        configured = float(self._timeout)
        return max(0.05, min(cap, configured)) if configured > 0 else cap

    def list_models(self) -> list[str]:
        try:
            with self._client_ctx() as client:
                resp = client.get("/api/tags", timeout=self._probe_timeout(5.0))
                if resp.status_code >= 400:
                    return []
                data = resp.json()
                return [str(m["name"]) for m in data.get("models", []) if isinstance(m, dict) and "name" in m]
        except httpx.HTTPError:
            return []

    def pull_model(self, model_name: str) -> dict[str, Any]:
        """Pull an Ollama model over streaming NDJSON so multi-GB downloads do not hit short timeouts."""
        stream_timeout = httpx.Timeout(
            connect=10.0, read=max(300.0, self._timeout * 5), write=30.0, pool=10.0
        )
        try:
            with httpx.Client(
                base_url=self._host, timeout=stream_timeout, transport=self._transport
            ) as client:
                with client.stream(
                    "POST",
                    "/api/pull",
                    json={"name": model_name, "stream": True},
                ) as resp:
                    resp.raise_for_status()
                    last_payload: dict[str, Any] = {"status": "success"}
                    for line in resp.iter_lines():
                        clean = line.strip()
                        if not clean:
                            continue
                        obj = json.loads(clean)
                        if isinstance(obj, dict):
                            if "error" in obj:
                                raise EngineConnectionError(
                                    f"Ollama pull error for {model_name!r}: {obj['error']}"
                                )
                            last_payload = obj
                    return last_payload
        except httpx.HTTPError as exc:
            raise EngineConnectionError(f"Failed to pull Ollama model {model_name!r}: {exc}") from exc

    def delete_model(self, model_name: str) -> bool:
        try:
            with self._client_ctx() as client:
                resp = client.request("DELETE", "/api/delete", json={"name": model_name})
                return resp.status_code < 400
        except httpx.HTTPError:
            return False

    def embed(self, text: str, *, model: str = "nomic-embed-text") -> list[float] | None:
        try:
            with self._client_ctx() as client:
                resp = client.post("/api/embed", json={"model": model, "input": text}, timeout=10.0)
                if resp.status_code >= 400:
                    return None
                data = resp.json()
                embs = data.get("embeddings")
                if isinstance(embs, list) and embs and isinstance(embs[0], list):
                    return [float(x) for x in embs[0]]
                return None
        except httpx.HTTPError:
            return None

    def running_models(self) -> list[dict[str, Any]]:
        """Query `/api/ps` returning local models currently pinned in RAM/VRAM."""
        try:
            with self._client_ctx() as client:
                resp = client.get("/api/ps", timeout=self._probe_timeout(1.5))
                if resp.status_code >= 400:
                    return []
                data = resp.json()
                models = data.get("models")
                return [m for m in models if isinstance(m, dict)] if isinstance(models, list) else []
        except httpx.HTTPError:
            return []

    def unload_model(self, model_name: str) -> bool:
        """Best-effort unload of a loaded Ollama model (`keep_alive=0`) to free VRAM/RAM."""
        if not model_name:
            return False
        try:
            with self._client_ctx() as client:
                resp = client.post(
                    "/api/chat",
                    json={"model": model_name, "messages": [], "keep_alive": 0},
                    timeout=self._probe_timeout(1.5),
                )
                return resp.status_code < 400
        except httpx.HTTPError:
            return False

    def health(self) -> bool:
        try:
            with self._client_ctx() as client:
                resp = client.get("/api/tags", timeout=self._probe_timeout(2.0))
                return resp.status_code == 200
        except httpx.HTTPError:
            return False
