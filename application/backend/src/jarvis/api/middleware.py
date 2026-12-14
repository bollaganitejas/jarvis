"""HTTP security headers, IANA timezone header propagation, and Bearer/WS authentication middleware."""

from __future__ import annotations

from contextvars import ContextVar
from zoneinfo import ZoneInfo

from fastapi import Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from jarvis.security.auth import (
    WS_AUTH_SUBPROTOCOL,
    extract_ws_subprotocol_key,
    verify_bearer_token,
)

request_timezone: ContextVar[str] = ContextVar("request_timezone", default="UTC")

_PROTECTED_PREFIXES = ("/v1/", "/api/", "/metrics", "/a2a/")
_EXEMPT_EXACT = {"/health", "/v1/info", "/.well-known/agent.json"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach restrictive browser security headers to every HTTP response."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=()")
        return response


class TimezoneMiddleware(BaseHTTPMiddleware):
    """Validate and store client `X-Timezone` header for date-aware operations (`F024`, `F023`)."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        raw_tz = request.headers.get("X-Timezone", "UTC").strip()
        try:
            ZoneInfo(raw_tz)
            chosen = raw_tz
        except Exception:  # noqa: BLE001
            chosen = "UTC"
        token = request_timezone.set(chosen)
        try:
            return await call_next(request)
        finally:
            request_timezone.reset(token)


class AuthMiddleware(BaseHTTPMiddleware):
    """Enforce constant-time Bearer token auth when `[server.auth].api_key` is configured (`F041`)."""

    def __init__(self, app, *, api_key: str) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self._api_key = api_key.strip()

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        if not self._api_key:
            return await call_next(request)
        path = request.url.path
        if request.method == "OPTIONS" or path in _EXEMPT_EXACT or path.startswith("/webhooks/"):
            return await call_next(request)
        if any(path == p.rstrip("/") or path.startswith(p) for p in _PROTECTED_PREFIXES):
            auth_hdr = request.headers.get("Authorization")
            if not verify_bearer_token(auth_hdr, self._api_key):
                return JSONResponse(
                    status_code=401,
                    content={
                        "error": {
                            "message": "Invalid or missing Bearer token.",
                            "type": "authentication_error",
                        }
                    },
                )
        return await call_next(request)


async def authenticate_websocket(websocket: WebSocket, expected_key: str) -> str | None:
    """Authenticate a WebSocket connection using subprotocol token or Bearer header (`F041`).

    Returns negotiated subprotocol string (or empty string if unauthenticated local dev)
    when accepted, or returns `None` after closing the socket cleanly with 4401.
    """
    raw_protos = websocket.headers.get("sec-websocket-protocol", "")
    protos = [p.strip() for p in raw_protos.split(",") if p.strip()]
    decoded_key, has_auth_proto = extract_ws_subprotocol_key(protos)

    if not expected_key.strip():
        return WS_AUTH_SUBPROTOCOL if has_auth_proto else ""

    if has_auth_proto and decoded_key and verify_bearer_token(f"Bearer {decoded_key}", expected_key):
        return WS_AUTH_SUBPROTOCOL

    auth_hdr = websocket.headers.get("authorization")
    if verify_bearer_token(auth_hdr, expected_key):
        return WS_AUTH_SUBPROTOCOL if has_auth_proto else ""

    await websocket.close(code=4401, reason="Unauthorized WebSocket connection")
    return None
