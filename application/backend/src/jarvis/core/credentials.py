"""Local credential vault with POSIX 0o600 permissions and env resolution."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from jarvis.core.paths import get_jarvis_home

TOOL_CREDENTIALS: dict[str, tuple[str, ...]] = {
    "web_search": ("TAVILY_API_KEY", "YOUDOTCOM_API_KEY", "SERPLY_API_KEY", "FIRECRAWL_API_KEY"),
    "weather": ("OPENWEATHERMAP_API_KEY",),
    "fx_macro": ("FXMACRODATA_API_KEY",),
    "text_to_speech": ("CARTESIA_API_KEY", "ELEVENLABS_API_KEY"),
}

CLOUD_KEY_ENV_MAP: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "minimax": ("MINIMAX_API_KEY",),
    "nim": ("NIM_API_KEY",),
}


def secure_create_file(path: Path, content: str = "") -> Path:
    """Create or overwrite a file safely with private owner-only permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if os.name != "nt":
        os.chmod(path, 0o600)
    return path


def generate_api_key(prefix: str = "jvs_sk_") -> str:
    """Generate a high-entropy bearer API key for server authentication."""
    return f"{prefix}{secrets.token_urlsafe(32)}"


class CredentialStore:
    """Manages local secrets for cloud providers, tools, and OAuth connectors."""

    def __init__(self, vault_path: Path | None = None) -> None:
        self._path = vault_path if vault_path is not None else get_jarvis_home() / "credentials.json"

    @property
    def path(self) -> Path:
        return self._path

    def _read_all(self) -> dict[str, Any]:
        if not self._path.exists():
            return {"cloud": {}, "tools": {}, "connectors": {}}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("cloud", {})
                data.setdefault("tools", {})
                data.setdefault("connectors", {})
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"cloud": {}, "tools": {}, "connectors": {}}

    def _write_all(self, data: dict[str, Any]) -> None:
        secure_create_file(self._path, json.dumps(data, indent=2, sort_keys=True))

    def set_cloud_key(self, provider: str, api_key: str) -> None:
        data = self._read_all()
        data["cloud"][provider.strip().lower()] = api_key.strip()
        self._write_all(data)

    def get_cloud_key(self, provider: str) -> str:
        prov = provider.strip().lower()
        for env_name in CLOUD_KEY_ENV_MAP.get(prov, ()):
            val = os.environ.get(env_name, "").strip()
            if val:
                return val
        return str(self._read_all()["cloud"].get(prov, "")).strip()

    def cloud_key_status(self) -> dict[str, bool]:
        return {prov: bool(self.get_cloud_key(prov)) for prov in CLOUD_KEY_ENV_MAP}

    def set_tool_credential(self, tool_name: str, key: str, value: str) -> None:
        data = self._read_all()
        tool_bucket = data["tools"].setdefault(tool_name, {})
        tool_bucket[key] = value.strip()
        self._write_all(data)

    def delete_tool_credential(self, tool_name: str, key: str) -> bool:
        data = self._read_all()
        tool_bucket = data["tools"].get(tool_name, {})
        existed = key in tool_bucket
        tool_bucket.pop(key, None)
        if existed:
            self._write_all(data)
        return existed

    def get_tool_credential(self, tool_name: str, key: str) -> str:
        env_val = os.environ.get(key, "").strip()
        if env_val:
            return env_val
        return str(self._read_all()["tools"].get(tool_name, {}).get(key, "")).strip()

    def tool_credential_status(self, tool_name: str) -> dict[str, bool]:
        required = TOOL_CREDENTIALS.get(tool_name, ())
        return {key: bool(self.get_tool_credential(tool_name, key)) for key in required}

    def set_connector_tokens(self, connector_id: str, tokens: dict[str, Any]) -> None:
        data = self._read_all()
        data["connectors"][connector_id] = dict(tokens)
        self._write_all(data)

    def get_connector_tokens(self, connector_id: str) -> dict[str, Any]:
        val = self._read_all()["connectors"].get(connector_id, {})
        return dict(val) if isinstance(val, dict) else {}

    def delete_connector_tokens(self, connector_id: str) -> None:
        data = self._read_all()
        if connector_id in data["connectors"]:
            data["connectors"].pop(connector_id, None)
            self._write_all(data)
