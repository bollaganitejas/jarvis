"""Phase 1 unit tests for Jarvis core architecture (F001, F040, credentials, paths, registries)."""

from __future__ import annotations

from pathlib import Path

import pytest
from jarvis.core.config import (
    available_presets,
    clear_config_cache,
    generate_default_toml,
    generate_minimal_toml,
    load_config,
)
from jarvis.core.container import RuntimeContainer
from jarvis.core.credentials import CredentialStore, generate_api_key
from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_hardware, recommend_engine, recommend_model
from jarvis.core.paths import ConfigurationError, ensure_home_structure, get_jarvis_home
from jarvis.core.registry import ALL_REGISTRIES, EngineRegistry, TypedRegistry
from jarvis.core.types import GpuInfo, HardwareInfo


def test_home_isolation_and_source_tree_guard(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert get_jarvis_home(create=False) == isolated_jarvis_env
    dirs = ensure_home_structure(isolated_jarvis_env)
    assert dirs["personas"].is_dir()
    assert dirs["skills"].is_dir()

    backend_root = Path(__file__).resolve().parents[1] / "backend"
    monkeypatch.setenv("JARVIS_HOME", str(backend_root))
    with pytest.raises(ConfigurationError):
        get_jarvis_home(create=False)


def test_all_16_registries_and_decorator() -> None:
    assert len(ALL_REGISTRIES) == 16

    @EngineRegistry.register("test_engine")
    class DummyEngine:
        pass

    assert EngineRegistry.contains("test_engine")
    assert EngineRegistry.get("test_engine") is DummyEngine
    assert EngineRegistry.keys() == ["test_engine"]

    reg = TypedRegistry[str]("custom")
    with pytest.raises(ValueError):
        reg.register_value("   ", "bad")
    with pytest.raises(KeyError):
        reg.get("missing")


def test_event_bus_publishes_and_isolates_failures() -> None:
    bus = EventBus(record_history=True)
    received: list[str] = []

    def broken(_ev) -> None:
        raise RuntimeError("boom")

    def healthy(ev) -> None:
        received.append(str(ev.data.get("msg")))

    bus.subscribe(EventType.SECURITY_ALERT, broken)
    bus.subscribe(EventType.SECURITY_ALERT, healthy)
    ev = bus.publish(EventType.SECURITY_ALERT, {"msg": "ok"})

    assert ev.event_type == EventType.SECURITY_ALERT
    assert received == ["ok"]
    assert len(bus.history()) == 1


def test_hardware_detection_and_model_tiers() -> None:
    hw = detect_hardware()
    assert hw.cpu_count >= 1
    assert hw.ram_gb > 0

    low_ram = HardwareInfo(platform="linux", cpu_brand="x86", cpu_count=4, ram_gb=2.0)
    assert recommend_model(low_ram) == ""

    mid_ram = HardwareInfo(platform="linux", cpu_brand="x86", cpu_count=8, ram_gb=12.0)
    assert recommend_model(mid_ram) == "qwen3.5:4b"

    high_gpu = HardwareInfo(
        platform="linux",
        cpu_brand="x86",
        cpu_count=16,
        ram_gb=64.0,
        gpu=GpuInfo(vendor="nvidia", name="RTX 4090", vram_gb=48.0),
    )
    assert recommend_engine(high_gpu) == "ollama"
    assert recommend_model(high_gpu) == "qwen3.5:27b"


def test_config_profiles_presets_and_env_overrides(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = isolated_jarvis_env / "jarvis.toml"
    cfg_path.write_text(
        '[security]\nprofile = "server"\n[server]\nport = 9001\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("JARVIS_API_KEY", "jvs_sk_secret123")
    monkeypatch.setenv("JARVIS_CORS_ORIGINS", "https://app.example.com,*")
    clear_config_cache()

    cfg = load_config(cfg_path)
    assert cfg.security.guardrail_mode == "block"
    assert cfg.security.allow_shell_exec is False
    assert cfg.server.port == 9001
    assert cfg.server.auth.api_key == "jvs_sk_secret123"
    assert cfg.server.cors_origins == ["https://app.example.com"]

    presets = available_presets()
    assert {
        "chat-simple",
        "deep-research",
        "code-assistant",
        "scheduled-monitor",
    }.issubset(set(presets.keys()))

    minimal = generate_minimal_toml()
    default = generate_default_toml()
    assert "[intelligence]" in minimal
    assert "[deep_research]" in default


def test_credential_store_and_runtime_container(
    isolated_jarvis_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = generate_api_key()
    assert key.startswith("jvs_sk_")

    creds = CredentialStore(isolated_jarvis_env / "credentials.json")
    creds.set_cloud_key("openai", "sk-stored-key")
    assert creds.get_cloud_key("openai") == "sk-stored-key"

    # Environment variable takes precedence over stored secret
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-override")
    assert creds.get_cloud_key("openai") == "sk-env-override"

    creds.set_tool_credential("weather", "OPENWEATHERMAP_API_KEY", "owm-123")
    assert creds.tool_credential_status("weather")["OPENWEATHERMAP_API_KEY"] is True
    assert creds.delete_tool_credential("weather", "OPENWEATHERMAP_API_KEY") is True

    cleaned = []
    container = RuntimeContainer(home=isolated_jarvis_env)
    container.register_cleanup(lambda: cleaned.append(True))
    container.close()
    assert cleaned == [True]
