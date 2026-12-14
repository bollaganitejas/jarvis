"""HTTP Bearer auth, WebSocket subprotocol auth, loopback safety guard, and HMAC verification (F041, F038)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress

WS_AUTH_SUBPROTOCOL = "openjarvis.auth.v1"
WS_KEY_PREFIX = "openjarvis.key.b64url."


def is_loopback_host(host: str) -> bool:
    clean = host.strip().lower()
    if clean in {"", "localhost", "::1", "127.0.0.1"}:
        return True
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return False


def check_bind_safety(host: str, api_key: str) -> None:
    """Fail closed if server binds non-loopback interface without an API key."""
    if not is_loopback_host(host) and not api_key.strip():
        raise RuntimeError(
            f"Refusing to bind non-loopback host {host!r} without JARVIS_API_KEY / [server.auth].api_key. "
            "Run `jarvis auth generate-key` and set JARVIS_API_KEY before exposing the server."
        )


def verify_bearer_token(auth_header: str | None, expected_key: str) -> bool:
    """Constant-time validation of `Authorization: Bearer <key>` header."""
    if not expected_key:
        return True
    if not auth_header:
        return False
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].strip(), expected_key.strip())


def extract_ws_subprotocol_key(subprotocols: list[str]) -> tuple[str | None, bool]:
    """Parse `openjarvis.auth.v1` + `openjarvis.key.b64url.<...>` subprotocols cleanly."""
    has_auth_proto = False
    decoded_key: str | None = None
    for proto in subprotocols:
        p = proto.strip()
        if p == WS_AUTH_SUBPROTOCOL:
            has_auth_proto = True
        elif p.startswith(WS_KEY_PREFIX):
            encoded = p[len(WS_KEY_PREFIX) :]
            padded = encoded + ("=" * ((4 - len(encoded) % 4) % 4))
            try:
                decoded_key = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
            except Exception:
                decoded_key = None
    return decoded_key, has_auth_proto


def verify_webhook_hmac(payload: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify HMAC-SHA256 webhook callback signature, failing closed if unconfigured."""
    if not secret.strip() or not signature_header:
        return False
    sig = signature_header.strip()
    if sig.startswith("sha256="):
        sig = sig[7:]
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig.lower(), expected.lower())
