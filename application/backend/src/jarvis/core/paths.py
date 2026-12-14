"""Runtime filesystem home and path resolution for Jarvis (F001, F046)."""

from __future__ import annotations

import os
from pathlib import Path


class ConfigurationError(RuntimeError):
    """Raised when configuration or home paths violate runtime safety invariants."""


_SOURCE_MARKERS = ("pyproject.toml", "src/jarvis")


def _looks_like_source_tree(candidate: Path) -> bool:
    """Reject storing user runtime state directly inside the backend source repository."""
    try:
        resolved = candidate.resolve()
        backend_root = Path(__file__).resolve().parents[3]
        if resolved == backend_root or backend_root in resolved.parents:
            # Allow pytest temporary directories if tests mount inside backend (rare)
            return "tmp" not in str(resolved).lower()
        return (resolved / "pyproject.toml").is_file() and (resolved / "src" / "jarvis").is_dir()
    except OSError:
        return False


def get_jarvis_home(*, create: bool = True) -> Path:
    """Resolve `$JARVIS_HOME`, `$XDG_DATA_HOME/jarvis`, or `~/.jarvis`."""
    env_home = os.environ.get("JARVIS_HOME", "").strip()
    if env_home:
        home = Path(env_home).expanduser()
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            home = Path(xdg).expanduser() / "jarvis"
        else:
            home = Path.home() / ".jarvis"

    if _looks_like_source_tree(home):
        raise ConfigurationError(
            f"JARVIS_HOME ({home}) resolves inside the application source tree; "
            "set JARVIS_HOME to a dedicated data directory."
        )

    if create:
        home.mkdir(parents=True, exist_ok=True)
    return home


def get_config_path() -> Path:
    """Resolve `$JARVIS_CONFIG` or `<JARVIS_HOME>/jarvis.toml`."""
    override = os.environ.get("JARVIS_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return get_jarvis_home(create=True) / "jarvis.toml"


def get_components_dir() -> Path:
    """Locate bundled declarative assets under `application/components/`."""
    return Path(__file__).resolve().parents[4] / "components"


def ensure_home_structure(home: Path | None = None) -> dict[str, Path]:
    """Ensure standard runtime subdirectories exist under `$JARVIS_HOME`."""
    root = home if home is not None else get_jarvis_home(create=True)
    dirs = {
        "home": root,
        "personas": root / "personas",
        "skills": root / "skills",
        "recipes": root / "recipes",
        "templates": root / "templates" / "agents",
        "learning_skills": root / "learning" / "skills",
        "digests": root / "digests",
        "attachments": root / "attachments",
        "logs": root / "logs",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs
