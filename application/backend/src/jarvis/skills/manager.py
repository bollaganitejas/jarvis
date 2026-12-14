"""AgentSkills lifecycle, DFS dependency cycle pruning, and GitHub/Hermes/OpenClaw importers (F032)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from jarvis.core.paths import get_components_dir, get_jarvis_home
from jarvis.core.registry import SkillRegistry
from jarvis.security.ssrf import check_ssrf


@dataclass(slots=True)
class SkillDefinition:
    """Normalized skill definition parsed from SKILL.md, Hermes, or OpenClaw manifests."""

    name: str
    description: str
    version: str = "1.0.0"
    tools: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    body: str = ""
    source_path: str = ""
    source_format: str = "skill_md"

    def to_markdown(self) -> str:
        tools_lines = "".join(f"  - {t}\n" for t in self.tools)
        deps_lines = "".join(f"  - {d}\n" for d in self.depends_on)
        tags_lines = "".join(f"  - {t}\n" for t in self.tags)
        return (
            "---\n"
            f"name: {self.name}\n"
            f"description: {self.description}\n"
            f"version: {self.version}\n"
            + (f"tools:\n{tools_lines}" if self.tools else "tools: []\n")
            + (f"depends_on:\n{deps_lines}" if self.depends_on else "depends_on: []\n")
            + (f"tags:\n{tags_lines}" if self.tags else "tags: []\n")
            + "---\n"
            + self.body.strip()
            + "\n"
        )


def _parse_simple_yaml_block(frontmatter: str) -> dict[str, Any]:
    """Parse lightweight YAML-subset frontmatter without extra external dependencies."""
    data: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in frontmatter.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s+-\s+", line) and current_list_key:
            item = re.sub(r"^\s+-\s+", "", line).strip().strip("\"'")
            data.setdefault(current_list_key, []).append(item)
            continue
        if ":" in line and not line.startswith(" "):
            key, val = line.split(":", 1)
            key = key.strip()
            val = val.strip()
            if val == "[]":
                data[key] = []
                current_list_key = None
            elif not val:
                data[key] = []
                current_list_key = key
            else:
                data[key] = val.strip("\"'")
                current_list_key = None
    return data


def parse_skill_markdown(text: str, *, source_path: str = "") -> SkillDefinition:
    """Parse standard `SKILL.md` frontmatter and markdown prompt body."""
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        name = Path(source_path).parent.name if source_path else "unnamed_skill"
        return SkillDefinition(name=name, description=name, body=text.strip(), source_path=source_path)

    meta = _parse_simple_yaml_block(match.group(1))
    body = match.group(2).strip()
    name = str(meta.get("name") or (Path(source_path).parent.name if source_path else "skill"))
    return SkillDefinition(
        name=name,
        description=str(meta.get("description") or name),
        version=str(meta.get("version") or "1.0.0"),
        tools=list(meta.get("tools") or []),
        depends_on=list(meta.get("depends_on") or []),
        tags=list(meta.get("tags") or []),
        body=body,
        source_path=source_path,
        source_format="skill_md",
    )


def parse_hermes_skill(payload: dict[str, Any]) -> SkillDefinition:
    """Convert a Hermes JSON/YAML skill manifest into canonical `SkillDefinition`."""
    return SkillDefinition(
        name=str(payload.get("skill_id") or payload.get("name") or "hermes_skill"),
        description=str(payload.get("summary") or payload.get("description") or ""),
        version=str(payload.get("version") or "1.0.0"),
        tools=[str(t) for t in (payload.get("allowed_tools") or payload.get("tools") or [])],
        depends_on=[str(d) for d in (payload.get("requires") or payload.get("depends_on") or [])],
        tags=[str(t) for t in (payload.get("tags") or ["hermes"])],
        body=str(payload.get("instructions") or payload.get("prompt") or ""),
        source_format="hermes",
    )


def parse_openclaw_skill(payload: dict[str, Any]) -> SkillDefinition:
    """Convert an OpenClaw capability manifest into canonical `SkillDefinition`."""
    meta = payload.get("metadata") or {}
    return SkillDefinition(
        name=str(payload.get("id") or meta.get("name") or "openclaw_skill"),
        description=str(meta.get("description") or payload.get("description") or ""),
        version=str(meta.get("version") or "1.0.0"),
        tools=[str(c) for c in (payload.get("capabilities") or [])],
        depends_on=[str(d) for d in (payload.get("dependencies") or [])],
        tags=["openclaw"],
        body=str(payload.get("system_prompt") or payload.get("playbook") or ""),
        source_format="openclaw",
    )


class SkillManager:
    """Discovers bundled & user skills, merges optimization overlays, and prunes DAG cycles."""

    def __init__(
        self,
        *,
        bundled_dir: Path | None = None,
        user_dir: Path | None = None,
    ) -> None:
        self._bundled_dir = bundled_dir or (get_components_dir() / "skills")
        base_home = get_jarvis_home(create=True)
        self._user_dir = user_dir or (base_home / "skills")
        self._overlays_dir = self._user_dir / "overlays"
        self._user_dir.mkdir(parents=True, exist_ok=True)
        self._overlays_dir.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> dict[str, SkillDefinition]:
        skills: dict[str, SkillDefinition] = {}
        for directory in (self._bundled_dir, self._user_dir):
            if not directory.is_dir():
                continue
            for md_path in sorted(directory.glob("*/SKILL.md")):
                skill = parse_skill_markdown(
                    md_path.read_text(encoding="utf-8", errors="replace"),
                    source_path=str(md_path),
                )
                overlay_file = self._overlays_dir / f"{skill.name}.md"
                if overlay_file.is_file():
                    overlay_text = overlay_file.read_text(encoding="utf-8", errors="replace").strip()
                    if overlay_text:
                        skill.body = f"{skill.body}\n\n[Optimized Overlay]\n{overlay_text}".strip()
                skills[skill.name] = skill
                SkillRegistry.register_value(skill.name, skill)
        return skills

    def list_skills(self) -> list[SkillDefinition]:
        return list(self.load_all().values())

    def get_skill(self, name: str) -> SkillDefinition | None:
        return self.load_all().get(name)

    def save_skill(self, skill: SkillDefinition) -> Path:
        dest_dir = self._user_dir / re.sub(r"[^A-Za-z0-9_-]+", "_", skill.name)
        dest_dir.mkdir(parents=True, exist_ok=True)
        skill_path = dest_dir / "SKILL.md"
        skill_path.write_text(skill.to_markdown(), encoding="utf-8")
        SkillRegistry.register_value(skill.name, skill)
        return skill_path

    def save_overlay(self, skill_name: str, addition: str) -> Path:
        """Persist non-destructive prompt enhancement overlay for `F050`."""
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", skill_name)
        dest = self._overlays_dir / f"{safe}.md"
        dest.write_text(addition.strip() + "\n", encoding="utf-8")
        return dest

    def resolve_dependencies(
        self,
        root_names: list[str],
    ) -> tuple[list[SkillDefinition], list[tuple[str, str]]]:
        """Return topologically ordered skills and any pruned cyclic `(from, to)` dependency edges."""
        catalog = self.load_all()
        visited: set[str] = set()
        visiting: set[str] = set()
        ordered: list[SkillDefinition] = []
        pruned_cycles: list[tuple[str, str]] = []

        def dfs(name: str) -> None:
            if name in visited or name not in catalog:
                return
            visiting.add(name)
            skill = catalog[name]
            for dep in skill.depends_on:
                if dep in visiting:
                    pruned_cycles.append((name, dep))
                    continue
                if dep not in visited:
                    dfs(dep)
            visiting.remove(name)
            visited.add(name)
            ordered.append(skill)

        for r in root_names:
            dfs(r)
        return ordered, pruned_cycles

    def import_from_github(
        self,
        raw_or_repo_url: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> SkillDefinition:
        url = raw_or_repo_url.strip()
        if "github.com/" in url and "raw.githubusercontent.com" not in url:
            clean = url.rstrip("/").replace("https://github.com/", "").replace(".git", "")
            url = f"https://raw.githubusercontent.com/{clean}/main/SKILL.md"
        if err := check_ssrf(url):
            raise ValueError(f"SSRF check blocked skill import URL: {err}")
        with httpx.Client(timeout=15.0, transport=transport) as client:
            resp = client.get(url)
            resp.raise_for_status()
            text = resp.text
        if text.lstrip().startswith("{"):
            payload = json.loads(text)
            skill = (
                parse_openclaw_skill(payload) if "capabilities" in payload else parse_hermes_skill(payload)
            )
        else:
            skill = parse_skill_markdown(text, source_path=url)
        self.save_skill(skill)
        return skill
