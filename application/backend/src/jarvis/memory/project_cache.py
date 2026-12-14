"""Incremental Project Intelligence Cache for fast coding/architecture answers on low-RAM hosts."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "target",
}

_EXT_LANG = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".md": "markdown",
    ".toml": "toml",
    ".json": "json",
    ".rs": "rust",
    ".go": "go",
}

_JS_SYMBOL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const)\s+([A-Za-z0-9_]+)",
    re.MULTILINE,
)
_JS_IMPORT_RE = re.compile(r"""import\s+.*?\s+from\s+['"]([^'"]+)['"]""")

_CACHE_DDL = """
CREATE TABLE IF NOT EXISTS project_file_index (
    project_dir TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    language TEXT NOT NULL,
    line_count INTEGER NOT NULL,
    symbols_json TEXT NOT NULL,
    imports_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (project_dir, rel_path)
);

CREATE TABLE IF NOT EXISTS project_summary_cache (
    project_dir TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    total_files INTEGER NOT NULL,
    summary TEXT NOT NULL,
    languages_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);
"""


def _extract_python_metadata(source: str) -> tuple[list[str], list[str]]:
    symbols: list[str] = []
    imports: list[str] = []
    try:
        tree = ast.parse(source)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.append(node.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
    except SyntaxError:
        for m in re.finditer(r"^\s*(?:def|async def|class)\s+([A-Za-z0-9_]+)", source, re.MULTILINE):
            symbols.append(m.group(1))
    return symbols[:24], list(dict.fromkeys(imports))[:20]


def _extract_file_metadata(path: Path, lang: str) -> tuple[str, int, list[str], list[str]]:
    raw_bytes = path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8", errors="ignore")
    lines = text.count("\n") + (1 if text else 0)
    if lang == "python":
        symbols, imports = _extract_python_metadata(text)
    elif lang in {"typescript", "javascript"}:
        symbols = list(dict.fromkeys(m.group(1) for m in _JS_SYMBOL_RE.finditer(text)))[:24]
        imports = list(dict.fromkeys(m.group(1) for m in _JS_IMPORT_RE.finditer(text)))[:20]
    elif lang == "markdown":
        symbols = [
            line.lstrip("# ").strip()[:60] for line in text.splitlines() if line.lstrip().startswith("#")
        ][:12]
        imports = []
    else:
        symbols = []
        imports = []
    return sha, lines, symbols, imports


class ProjectIntelligenceCache:
    """Maintains incremental per-file hashes, symbols, imports & architecture summaries."""

    def __init__(self, knowledge_db: Any) -> None:
        self._db = knowledge_db
        self._lock = threading.Lock()
        with self._db._lock:
            self._db._conn.executescript(_CACHE_DDL)
            self._db._conn.commit()
        self._hits = 0
        self._misses = 0

    def index_project(
        self,
        project_dir: str | Path,
        *,
        force: bool = False,
        max_files: int = 400,
    ) -> dict[str, Any]:
        """Incrementally index changed files inside `project_dir` using mtime + content hashes."""
        root = Path(project_dir).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Project directory not found: {root}")
        proj_key = str(root)

        # Collect eligible project files quickly
        current_files: list[tuple[str, Path, str, int, int]] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                lang = _EXT_LANG.get(fpath.suffix.lower())
                if not lang:
                    continue
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if st.st_size > 512_000:
                    continue
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                current_files.append((rel, fpath, lang, int(st.st_mtime_ns), int(st.st_size)))
                if len(current_files) >= max_files:
                    break
            if len(current_files) >= max_files:
                break

        with self._lock, self._db._lock:
            existing_rows = self._db._conn.execute(
                "SELECT rel_path, mtime_ns, size_bytes, sha256, language, "
                "line_count, symbols_json, imports_json "
                "FROM project_file_index WHERE project_dir = ?",
                (proj_key,),
            ).fetchall()
            existing = {str(r["rel_path"]): dict(r) for r in existing_rows}

            seen_paths = {rel for rel, *_ in current_files}
            removed_paths = [p for p in existing if p not in seen_paths]
            for rp in removed_paths:
                self._db._conn.execute(
                    "DELETE FROM project_file_index WHERE project_dir = ? AND rel_path = ?",
                    (proj_key, rp),
                )

            reindexed = 0
            unchanged = 0
            now = time.time()
            lang_counts: dict[str, int] = {}
            top_modules: list[str] = []
            digest_parts: list[str] = []

            for rel, fpath, lang, mtime_ns, size_bytes in current_files:
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
                prev = existing.get(rel)
                if (
                    not force
                    and prev is not None
                    and int(prev["mtime_ns"]) == mtime_ns
                    and int(prev["size_bytes"]) == size_bytes
                ):
                    unchanged += 1
                    sha = str(prev["sha256"])
                    lines = int(prev["line_count"])
                    syms = json.loads(str(prev["symbols_json"] or "[]"))
                else:
                    sha, lines, syms, imps = _extract_file_metadata(fpath, lang)
                    reindexed += 1
                    self._db._conn.execute(
                        """
                        INSERT INTO project_file_index (
                            project_dir, rel_path, mtime_ns, size_bytes, sha256,
                            language, line_count, symbols_json, imports_json, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(project_dir, rel_path) DO UPDATE SET
                            mtime_ns = excluded.mtime_ns,
                            size_bytes = excluded.size_bytes,
                            sha256 = excluded.sha256,
                            language = excluded.language,
                            line_count = excluded.line_count,
                            symbols_json = excluded.symbols_json,
                            imports_json = excluded.imports_json,
                            updated_at = excluded.updated_at
                        """,
                        (
                            proj_key,
                            rel,
                            mtime_ns,
                            size_bytes,
                            sha,
                            lang,
                            lines,
                            json.dumps(syms),
                            json.dumps(imps),
                            now,
                        ),
                    )
                digest_parts.append(f"{rel}:{sha[:12]}")
                if len(top_modules) < 12 and syms:
                    top_modules.append(f"{rel} ({lines}L): {', '.join(syms[:5])}")
                elif len(top_modules) < 12:
                    top_modules.append(f"{rel} ({lines}L)")

            digest = hashlib.sha256("\n".join(digest_parts).encode("utf-8")).hexdigest()[:16]
            cached_summary_row = self._db._conn.execute(
                "SELECT digest, summary FROM project_summary_cache WHERE project_dir = ?",
                (proj_key,),
            ).fetchone()

            if (
                not force
                and cached_summary_row is not None
                and str(cached_summary_row["digest"]) == digest
                and reindexed == 0
                and not removed_paths
            ):
                self._hits += 1
                self._db._conn.commit()
                return {
                    "project_dir": proj_key,
                    "total_files": len(current_files),
                    "reindexed": 0,
                    "unchanged": unchanged,
                    "removed": 0,
                    "cache_hit": True,
                    "digest": digest,
                    "languages": lang_counts,
                    "summary": str(cached_summary_row["summary"]),
                }

            self._misses += 1
            lang_desc = ", ".join(f"{k}: {v}" for k, v in sorted(lang_counts.items())) or "none"
            mod_lines = "\n".join(f"- {m}" for m in top_modules)
            summary = (
                f"Project `{root.name}` ({len(current_files)} indexed files; languages: {lang_desc}).\n"
                + (f"Key modules & symbols:\n{mod_lines}" if mod_lines else "")
            ).strip()

            self._db._conn.execute(
                """
                INSERT INTO project_summary_cache (
                    project_dir, digest, total_files, summary, languages_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_dir) DO UPDATE SET
                    digest = excluded.digest,
                    total_files = excluded.total_files,
                    summary = excluded.summary,
                    languages_json = excluded.languages_json,
                    updated_at = excluded.updated_at
                """,
                (proj_key, digest, len(current_files), summary, json.dumps(lang_counts), now),
            )
            self._db._conn.commit()
            return {
                "project_dir": proj_key,
                "total_files": len(current_files),
                "reindexed": reindexed,
                "unchanged": unchanged,
                "removed": len(removed_paths),
                "cache_hit": False,
                "digest": digest,
                "languages": lang_counts,
                "summary": summary,
            }

    def get_cached_summary(self, project_dir: str | Path) -> dict[str, Any] | None:
        proj_key = str(Path(project_dir).resolve())
        with self._db._lock:
            row = self._db._conn.execute(
                "SELECT project_dir, digest, total_files, summary, languages_json, updated_at "
                "FROM project_summary_cache WHERE project_dir = ?",
                (proj_key,),
            ).fetchone()
        if row is None:
            return None
        return {
            "project_dir": str(row["project_dir"]),
            "digest": str(row["digest"]),
            "total_files": int(row["total_files"]),
            "summary": str(row["summary"]),
            "languages": json.loads(str(row["languages_json"] or "{}")),
            "updated_at": float(row["updated_at"]),
        }

    def search_symbols(
        self, query: str, *, project_dir: str | Path | None = None, limit: int = 12
    ) -> list[dict[str, Any]]:
        term = f"%{query.strip()}%"
        with self._db._lock:
            if project_dir is not None:
                proj_key = str(Path(project_dir).resolve())
                rows = self._db._conn.execute(
                    "SELECT project_dir, rel_path, language, line_count, symbols_json, imports_json "
                    "FROM project_file_index WHERE project_dir = ? "
                    "AND (rel_path LIKE ? OR symbols_json LIKE ? OR imports_json LIKE ?) "
                    "LIMIT ?",
                    (proj_key, term, term, term, max(1, min(limit, 50))),
                ).fetchall()
            else:
                rows = self._db._conn.execute(
                    "SELECT project_dir, rel_path, language, line_count, symbols_json, imports_json "
                    "FROM project_file_index "
                    "WHERE rel_path LIKE ? OR symbols_json LIKE ? OR imports_json LIKE ? "
                    "LIMIT ?",
                    (term, term, term, max(1, min(limit, 50))),
                ).fetchall()
        return [
            {
                "project_dir": str(r["project_dir"]),
                "rel_path": str(r["rel_path"]),
                "language": str(r["language"]),
                "line_count": int(r["line_count"]),
                "symbols": json.loads(str(r["symbols_json"] or "[]")),
                "imports": json.loads(str(r["imports_json"] or "[]")),
            }
            for r in rows
        ]

    def stats(self) -> dict[str, Any]:
        with self._db._lock:
            f_row = self._db._conn.execute("SELECT COUNT(*) AS cnt FROM project_file_index").fetchone()
            p_row = self._db._conn.execute("SELECT COUNT(*) AS cnt FROM project_summary_cache").fetchone()
        total_req = self._hits + self._misses
        return {
            "cached_projects": int(p_row["cnt"]) if p_row else 0,
            "indexed_files": int(f_row["cnt"]) if f_row else 0,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / total_req, 3) if total_req else 0.0,
        }
