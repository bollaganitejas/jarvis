"""SSRF validation and Ed25519 manifest signing (F045)."""

from __future__ import annotations

import base64
import ipaddress
import os
import re
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx


class SSRFError(ValueError):
    """Raised when a URL or HTTP redirect hop violates SSRF network policy."""


def redact_url_secrets(text: str) -> str:
    """Scrub sensitive query parameters (`appid`, `api_key`, `token`) from URLs/logs."""
    return re.sub(
        r"(?i)(appid|api_key|access_token|token|key|secret)=([^&\s]+)",
        r"\1=[REDACTED]",
        text,
    )


def _check_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped

    if addr.is_loopback:
        return f"Blocked loopback address: {addr}"
    if addr.is_private:
        return f"Blocked private network address: {addr}"
    if addr.is_link_local:
        return f"Blocked link-local / metadata address: {addr}"
    if addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        return f"Blocked reserved/unspecified address: {addr}"

    if isinstance(addr, ipaddress.IPv4Address):
        cgnat = ipaddress.ip_network("100.64.0.0/10")
        if addr in cgnat:
            return f"Blocked CGNAT address: {addr}"
    return None


def check_ssrf(url: str) -> str | None:
    """Validate URL safety against SSRF. Returns error message if blocked, else None."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        return f"Blocked unsupported URL scheme: {parsed.scheme!r}"
    host = parsed.hostname
    if not host:
        return "Blocked URL without hostname"
    if host.lower() in {"localhost", "metadata.google.internal", "169.254.169.254"}:
        return f"Blocked forbidden SSRF host: {host}"

    # Direct / disguised IP literals (decimal int, hex 0x..., standard)
    try:
        if host.isdigit():
            ip = ipaddress.ip_address(int(host))
            return _check_ip(ip)
        if host.lower().startswith("0x"):
            ip = ipaddress.ip_address(int(host, 16))
            return _check_ip(ip)
        ip = ipaddress.ip_address(host)
        return _check_ip(ip)
    except ValueError:
        pass

    fail_open = os.environ.get("JARVIS_SSRF_FAIL_OPEN", "0") == "1"
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        if fail_open:
            return None
        return f"Blocked URL due to DNS failure (fail-closed): {exc}"

    for info in infos:
        sockaddr = info[4]
        raw_ip = sockaddr[0].split("%")[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            return f"Blocked unparseable resolved IP: {raw_ip}"
        if reason := _check_ip(resolved_ip):
            return reason
    return None


def safe_http_request(
    method: str,
    url: str,
    *,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json: Any = None,
    transport: httpx.BaseTransport | None = None,
    max_redirects: int = 5,
) -> httpx.Response:
    """Execute HTTP request validating the initial URL and every redirect hop against `check_ssrf`."""
    current_url = url.strip()
    if err := check_ssrf(current_url):
        raise SSRFError(err)

    current_method = method.upper()
    with httpx.Client(timeout=timeout, transport=transport, follow_redirects=False) as client:
        for _hop in range(max_redirects + 1):
            resp = client.request(
                current_method,
                current_url,
                headers=headers,
                params=params if _hop == 0 else None,
                json=json if _hop == 0 else None,
            )
            if resp.status_code in {301, 302, 303, 307, 308}:
                loc = resp.headers.get("location")
                if not loc:
                    return resp
                next_url = urljoin(current_url, loc)
                if err := check_ssrf(next_url):
                    raise SSRFError(f"Blocked redirect target {next_url!r}: {err}")
                current_url = next_url
                if resp.status_code == 303 and current_method not in {"GET", "HEAD"}:
                    current_method = "GET"
                continue
            return resp
    raise SSRFError(f"Exceeded maximum SSRF-checked redirects ({max_redirects})")


@dataclass(slots=True)
class KeyPair:
    private_key: bytes
    public_key: bytes


def generate_keypair() -> KeyPair:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    return KeyPair(
        private_key=priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        ),
        public_key=priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        ),
    )


def sign_b64(data: bytes, private_key: bytes) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    sig = Ed25519PrivateKey.from_private_bytes(private_key).sign(data)
    return base64.b64encode(sig).decode("ascii")


def verify_b64(data: bytes, signature_b64: str, public_key: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        sig = base64.b64decode(signature_b64)
        Ed25519PublicKey.from_public_bytes(public_key).verify(sig, data)
        return True
    except (InvalidSignature, ValueError):
        return False
