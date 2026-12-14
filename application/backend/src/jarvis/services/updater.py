"""Ed25519-verified release manifest checker for clean self-update checks (F015)."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from jarvis.security.ssrf import SSRFError, safe_http_request, verify_b64

DEFAULT_UPDATE_MANIFEST_URL = (
    "https://github.com/open-jarvis/OpenJarvis/releases/latest/download/manifest.json"
)


def parse_semver(version: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", version)]
    return tuple(nums) if nums else (0, 0, 0)


def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """Serialize signed release fields deterministically without the signature itself."""
    subset = {k: manifest[k] for k in sorted(manifest.keys()) if k != "signature"}
    return json.dumps(subset, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify_release_manifest(
    manifest: dict[str, Any],
    *,
    signature_b64: str | None = None,
    public_key_pem: bytes | None = None,
) -> bool:
    """Verify Ed25519 signature over canonical release manifest payload."""
    sig = signature_b64 or str(manifest.get("signature") or "")
    if not sig or not public_key_pem:
        return False
    return verify_b64(canonical_manifest_bytes(manifest), sig, public_key_pem)


def check_for_updates(
    *,
    current_version: str = "0.1.0",
    manifest_url: str = DEFAULT_UPDATE_MANIFEST_URL,
    public_key_pem: bytes | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch remote release manifest over SSRF-checked HTTPS and verify signature if provided."""
    try:
        resp = safe_http_request("GET", manifest_url, transport=transport, timeout=8.0)
        resp.raise_for_status()
        manifest = resp.json()
    except (SSRFError, httpx.HTTPError, ValueError) as exc:
        return {
            "status": "unreachable",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "verified": False,
            "error": str(exc),
        }

    latest = str(manifest.get("version") or current_version)
    verified = (
        True if public_key_pem is None else verify_release_manifest(manifest, public_key_pem=public_key_pem)
    )
    if public_key_pem is not None and not verified:
        return {
            "status": "signature_invalid",
            "current_version": current_version,
            "latest_version": latest,
            "update_available": False,
            "verified": False,
            "error": "Ed25519 release signature verification failed.",
        }

    is_newer = parse_semver(latest) > parse_semver(current_version)
    return {
        "status": "update_available" if is_newer else "up_to_date",
        "current_version": current_version,
        "latest_version": latest,
        "update_available": is_newer,
        "verified": verified,
        "release_notes": str(manifest.get("notes") or ""),
        "download_url": str(manifest.get("url") or ""),
    }
