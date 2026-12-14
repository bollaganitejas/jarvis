"""Pytest fixtures isolating runtime home, config cache, and typed registries."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from jarvis.core.config import clear_config_cache
from jarvis.core.registry import clear_all_registries


@pytest.fixture
def mock_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve test external domains deterministically without requiring live network DNS."""
    public_hosts = {
        "example.com",
        "example.org",
        "hn.algolia.com",
        "export.arxiv.org",
        "api.open-meteo.com",
        "api.github.com",
        "www.googleapis.com",
        "en.wikipedia.org",
        "raw.githubusercontent.com",
        "api.telegram.org",
        "slack.com",
        "oauth2.googleapis.com",
    }
    orig_getaddrinfo = socket.getaddrinfo

    def _fake_getaddrinfo(
        host: str | bytes | None,
        port: str | int | None,
        family: int = 0,
        type: int = 0,
        proto: int = 0,
        flags: int = 0,
    ):
        host_str = (
            host.decode("utf-8", errors="ignore")
            if isinstance(host, bytes)
            else (host or "")
        ).lower()
        if host_str in public_hosts:
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    6,
                    "",
                    ("93.184.216.34", int(port or 443)),
                )
            ]
        return orig_getaddrinfo(host, port, family, type, proto, flags)

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)


@pytest.fixture(autouse=True)
def isolated_jarvis_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate `$JARVIS_HOME`, clear config cache, and reset registries per test."""
    home = tmp_path / "jarvis_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("JARVIS_HOME", str(home))
    monkeypatch.delenv("JARVIS_CONFIG", raising=False)
    for var in (
        "JARVIS_API_KEY",
        "JARVIS_HOST",
        "JARVIS_PORT",
        "OLLAMA_HOST",
        "JARVIS_DEFAULT_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)

    clear_config_cache()
    clear_all_registries()
    yield home
    clear_config_cache()
    clear_all_registries()
