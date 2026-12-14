"""Cache-stable persona prompt construction & declarative TOML recipes/templates (F020, F024)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from jarvis.core.config import JarvisConfig
from jarvis.core.paths import get_components_dir


def head_tail_truncate(text: str, max_chars: int, *, strategy: str = "head_tail") -> str:
    """Truncate text keeping recent appended content at the tail when `strategy == 'head_tail'`."""
    clean = text.strip()
    if max_chars <= 0 or len(clean) <= max_chars:
        return clean
    if strategy == "head":
        return clean[: max(1, max_chars - 16)] + "\n...[truncated]"
    marker = "\n...[truncated]...\n"
    usable = max(20, max_chars - len(marker))
    head_len = int(usable * 0.6)
    tail_len = usable - head_len
    return clean[:head_len] + marker + clean[-tail_len:]


class SystemPromptBuilder:
    """Constructs a cache-stable frozen prompt prefix followed by a dynamic per-turn tail."""

    def __init__(self, config: JarvisConfig) -> None:
        self._config = config

    @staticmethod
    def _read_optional(path_str: str) -> str:
        if not path_str:
            return ""
        p = Path(path_str).expanduser()
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
        return ""

    def build_frozen_prefix(
        self,
        *,
        base_instruction: str = "",
        skills_summary: list[tuple[str, str]] | None = None,
    ) -> str:
        """Assemble immutable prefix so KV prompt caches hit cleanly across turns."""
        sp_cfg = self._config.system_prompt
        mf_cfg = self._config.memory_files
        parts: list[str] = []

        persona = mf_cfg.persona_name.strip() or "Jarvis"
        parts.append(f"You are {persona}, a privacy-first local AI assistant.")
        if base_instruction.strip():
            parts.append(base_instruction.strip())

        soul = head_tail_truncate(
            self._read_optional(mf_cfg.soul_path),
            sp_cfg.soul_max_chars,
            strategy=sp_cfg.truncation_strategy,
        )
        if soul:
            parts.append(f"## Persona Soul\n{soul}")

        mem = head_tail_truncate(
            self._read_optional(mf_cfg.memory_path),
            sp_cfg.memory_max_chars,
            strategy=sp_cfg.truncation_strategy,
        )
        if mem:
            parts.append(f"## Curated Memory\n{mem}")

        user_doc = head_tail_truncate(
            self._read_optional(mf_cfg.user_path),
            sp_cfg.user_max_chars,
            strategy=sp_cfg.truncation_strategy,
        )
        if user_doc:
            parts.append(f"## User Profile\n{user_doc}")

        if skills_summary:
            skill_lines = []
            for sname, sdesc in skills_summary:
                clipped = head_tail_truncate(sdesc, sp_cfg.skill_desc_max_chars, strategy="head")
                skill_lines.append(f"- {sname}: {clipped}")
            parts.append("## Available Skills\n" + "\n".join(skill_lines))

        return "\n\n".join(parts)

    def build_prompt(
        self,
        *,
        base_instruction: str = "",
        skills_summary: list[tuple[str, str]] | None = None,
        channel: str = "",
        dynamic_context: str = "",
        now_override: datetime | None = None,
    ) -> str:
        """Combine frozen prefix + dynamic time/channel/memory suffix at the prompt tail."""
        prefix = self.build_frozen_prefix(
            base_instruction=base_instruction,
            skills_summary=skills_summary,
        )
        tail_parts: list[str] = []
        if self._config.system_prompt.include_current_time:
            try:
                tz = ZoneInfo(self._config.system_prompt.timezone)
            except Exception:  # noqa: BLE001
                tz = UTC
            now = now_override or datetime.now(tz=tz)
            tail_parts.append(f"Current Time: {now.strftime('%Y-%m-%d %H:%M %Z')}")
        if channel:
            tail_parts.append(f"Active Channel: {channel}")
        if dynamic_context.strip():
            tail_parts.append(dynamic_context.strip())
        if not tail_parts:
            return prefix
        return prefix + "\n\n## Runtime Context\n" + "\n".join(tail_parts)


@dataclass(slots=True)
class AgentTemplate:
    """Reusable TOML agent configuration loaded from `components/templates/`."""

    id: str
    name: str
    description: str
    agent_type: str = "native_react"
    model: str = "qwen3.5:2b"
    max_turns: int = 10
    temperature: float = 0.7
    tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    system_prompt: str = ""


@dataclass(slots=True)
class Recipe:
    """Parameterized workflow prompt recipe loaded from `components/recipes/`."""

    id: str
    name: str
    description: str
    agent: str = "native_react"
    default_prompt: str = ""
    tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)

    def render(self, values: dict[str, Any] | None = None) -> str:
        vars_dict = dict(values or {})
        missing = [v for v in self.variables if v not in vars_dict]
        if missing:
            raise ValueError(f"Recipe {self.id!r} missing required variables: {missing}")
        return self.default_prompt.format(**vars_dict)


def load_templates(templates_dir: Path | None = None) -> dict[str, AgentTemplate]:
    directory = templates_dir or (get_components_dir() / "templates")
    if not directory.is_dir():
        return {}
    out: dict[str, AgentTemplate] = {}
    for path in sorted(directory.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        tid = str(data.get("id") or path.stem)
        out[tid] = AgentTemplate(
            id=tid,
            name=str(data.get("name") or tid),
            description=str(data.get("description") or ""),
            agent_type=str(data.get("agent_type") or "native_react"),
            model=str(data.get("model") or "qwen3.5:2b"),
            max_turns=int(data.get("max_turns") or 10),
            temperature=float(data.get("temperature") or 0.7),
            tools=list(data.get("tools") or []),
            skills=list(data.get("skills") or []),
            system_prompt=str(data.get("system_prompt") or ""),
        )
    return out


def load_recipes(recipes_dir: Path | None = None) -> dict[str, Recipe]:
    directory = recipes_dir or (get_components_dir() / "recipes")
    if not directory.is_dir():
        return {}
    out: dict[str, Recipe] = {}
    for path in sorted(directory.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        rid = str(data.get("id") or path.stem)
        out[rid] = Recipe(
            id=rid,
            name=str(data.get("name") or rid),
            description=str(data.get("description") or ""),
            agent=str(data.get("agent") or "native_react"),
            default_prompt=str(data.get("default_prompt") or ""),
            tools=list(data.get("tools") or []),
            skills=list(data.get("skills") or []),
            variables=list(data.get("variables") or []),
        )
    return out
