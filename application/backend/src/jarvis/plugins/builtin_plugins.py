"""Built-in offline plugins (#1-#6 and #12): File, SysInfo, Launcher, PDF, Summarizer, Coding, Notes."""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from jarvis.core.types import Message, Role
from jarvis.plugins.manager import PluginContext, PluginManager
from jarvis.plugins.manifest import PluginDefinition, PluginManifest, PluginValidationError
from jarvis.security import Capability, is_sensitive_file, validate_allowed_path

_SHELL_META_RE = re.compile(r"[;&|`$><\r\n]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

DEFAULT_ALLOWLISTED_APPS: dict[str, list[str]] = {
    "calculator": ["calc.exe"] if platform.system().lower() == "windows" else ["gnome-calculator"],
    "notepad": ["notepad.exe"] if platform.system().lower() == "windows" else ["gedit"],
    "explorer": ["explorer.exe"] if platform.system().lower() == "windows" else ["xdg-open", "."],
    "python_version": [sys.executable, "--version"],
}


def _file_manager_caps(args: dict[str, Any]) -> list[str]:
    action = str(args.get("action") or "list").lower()
    if action in {"write", "delete"}:
        return [Capability.FILE_WRITE.value]
    return [Capability.FILE_READ.value]


def _file_manager_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "").lower() in {"write", "delete"}


def _handle_file_manager(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "list").lower()
    path_str = str(args.get("path") or ".").strip()
    if action == "list":
        res = ctx.run_tool("file_list", {"path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "list", "output": res["content"]}
    if action == "read":
        res = ctx.run_tool("file_read", {"path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "read", "output": res["content"]}
    if action == "search":
        pattern = str(args.get("pattern") or "")
        if not pattern:
            raise PluginValidationError("File Manager 'search' action requires 'pattern'.")
        res = ctx.run_tool("grep_search", {"pattern": pattern, "path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "search", "output": res["content"]}
    if action == "write":
        res = ctx.run_tool("file_write", {"path": path_str, "content": str(args.get("content") or "")})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "write", "output": res["content"]}
    if action == "delete":
        target = Path(path_str)
        allowed, reason = validate_allowed_path(target, list(ctx.config.tools.allowed_dirs))
        if not allowed:
            raise PermissionError(reason or f"Path '{path_str}' is outside allowed directories.")
        if is_sensitive_file(str(target)):
            raise PermissionError(f"Refusing deletion of sensitive file '{target.name}'.")
        if not target.exists():
            raise FileNotFoundError(f"File not found: {target}")
        if target.is_dir():
            raise PermissionError("Refusing directory deletion; delete individual files only.")
        target.unlink()
        return {"action": "delete", "output": f"Deleted {target}"}
    raise PluginValidationError(f"Unsupported File Manager action: '{action}'.")


def _handle_system_info(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    target_path = Path(str(args.get("disk_path") or ctx.home))
    if not target_path.exists():
        target_path = ctx.home
    disk = shutil.disk_usage(target_path)
    hw = ctx.hardware
    return {
        "platform": getattr(hw, "platform", platform.platform()),
        "python_version": platform.python_version(),
        "cpu_brand": getattr(hw, "cpu_brand", platform.processor()),
        "cpu_cores": getattr(hw, "cpu_count", 0),
        "ram_gb": getattr(hw, "ram_gb", 0.0),
        "gpu_name": hw.gpu.name if getattr(hw, "gpu", None) else None,
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "runtime_status": ctx.connectivity.status_snapshot() if ctx.connectivity else {"status": "online"},
    }


def _handle_app_launcher(args: dict[str, Any], cfg: dict[str, Any], _ctx: PluginContext) -> dict[str, Any]:
    app_id = str(args.get("app") or "").strip().lower()
    if not app_id or _SHELL_META_RE.search(app_id):
        raise PluginValidationError("Invalid application identifier.")

    allowlist: dict[str, list[str]] = dict(DEFAULT_ALLOWLISTED_APPS)
    for k, v in (cfg.get("allowed_apps") or {}).items():
        if isinstance(v, list) and v:
            allowlist[str(k).strip().lower()] = [str(part) for part in v]

    if app_id not in allowlist:
        raise PermissionError(
            f"Application '{app_id}' is not in the allowlisted application registry ({sorted(allowlist)})."
        )

    cmd = allowlist[app_id]
    dry_run = bool(args.get("dry_run", False))
    if dry_run:
        return {"app": app_id, "command": cmd, "launched": False, "dry_run": True}

    exe = cmd[0]
    if not Path(exe).is_file() and not shutil.which(exe):
        raise FileNotFoundError(f"Allowlisted executable '{exe}' is not installed on this host.")

    proc = subprocess.Popen(cmd, shell=False)
    return {"app": app_id, "command": cmd, "launched": True, "pid": proc.pid, "dry_run": False}


def _validate_readable_file(raw_path: str, ctx: PluginContext) -> Path:
    target = Path(raw_path)
    allowed_dirs = list(ctx.config.tools.allowed_dirs or [])
    if allowed_dirs:
        ok, reason = validate_allowed_path(target, allowed_dirs)
        if not ok:
            raise PermissionError(reason or f"Path '{raw_path}' is outside allowed directories.")
    if is_sensitive_file(str(target)):
        raise PermissionError(f"Access denied to sensitive file '{target.name}'.")
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {target}")
    return target


def _handle_pdf_reader(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    target = _validate_readable_file(str(args["path"]), ctx)
    reader = PdfReader(str(target))
    total_pages = len(reader.pages)
    start_page = max(1, int(args.get("start_page") or 1))
    end_page = min(total_pages, int(args.get("end_page") or total_pages))
    max_chars = max(200, int(args.get("max_chars") or 20000))

    pages_out = []
    chunks: list[str] = []
    total_chars = 0
    for idx in range(start_page - 1, max(start_page - 1, end_page)):
        txt = (reader.pages[idx].extract_text() or "").strip()
        if total_chars + len(txt) > max_chars:
            txt = txt[: max(0, max_chars - total_chars)]
        pages_out.append({"page": idx + 1, "text": txt})
        chunks.append(txt)
        total_chars += len(txt)
        if total_chars >= max_chars:
            break

    meta = {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items()}
    return {
        "path": str(target),
        "page_count": total_pages,
        "extracted_pages": len(pages_out),
        "metadata": meta,
        "text": "\n\n".join(c for c in chunks if c),
        "pages": pages_out,
    }


def _extractive_summary(text: str, max_sentences: int = 4) -> str:
    clean = " ".join(text.split())
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(clean) if s.strip()]
    if len(sentences) <= max_sentences:
        return " ".join(sentences)
    words = [w.lower() for w in re.findall(r"[a-zA-Z]{3,}", clean)]
    freq: dict[str, int] = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    scored = []
    for idx, s in enumerate(sentences):
        score = sum(freq.get(w.lower(), 0) for w in re.findall(r"[a-zA-Z]{3,}", s))
        if idx == 0:
            score += 5
        scored.append((score, idx, s))
    top = sorted(scored, key=lambda x: x[0], reverse=True)[:max_sentences]
    ordered = [s for _, _, s in sorted(top, key=lambda x: x[1])]
    return " ".join(ordered)


def _handle_document_summarizer(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    raw_text = str(args.get("text") or "").strip()
    source_label = "inline_text"
    if not raw_text and args.get("path"):
        target = _validate_readable_file(str(args["path"]), ctx)
        source_label = str(target)
        if target.suffix.lower() == ".pdf":
            pdf = _handle_pdf_reader({"path": str(target)}, {}, ctx)
            raw_text = str(pdf["text"])
        else:
            raw_text = target.read_text(encoding="utf-8", errors="replace")

    if not raw_text:
        raise PluginValidationError("Document Summarizer requires either 'text' or a readable 'path'.")

    max_sentences = max(1, min(12, int(args.get("max_sentences") or 4)))
    use_llm = bool(args.get("use_llm", False))
    if use_llm and ctx.pipeline is not None:
        summary_prompt = (
            f"Summarize the following document concisely in at most {max_sentences} key points:\n\n"
            f"{raw_text[:8000]}"
        )
        res = ctx.pipeline.generate(
            [
                Message(
                    role=Role.USER,
                    content=summary_prompt,
                )
            ],
            task_type="general",
        )
        return {
            "source": source_label,
            "method": "llm",
            "model": res.get("model"),
            "summary": str(res.get("content") or ""),
            "char_count": len(raw_text),
        }

    return {
        "source": source_label,
        "method": "extractive_offline",
        "summary": _extractive_summary(raw_text, max_sentences=max_sentences),
        "char_count": len(raw_text),
    }


def _handle_coding_assistant(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    task = str(args.get("task") or "review").lower()
    instruction = str(args.get("prompt") or args.get("instruction") or f"Perform a {task} check cleanly.")
    code_snippet = str(args.get("code") or "")
    target_path = str(args.get("path") or "").strip()

    if target_path and not code_snippet:
        read_res = ctx.run_tool("file_read", {"path": target_path})
        if not read_res["success"]:
            raise PermissionError(read_res["content"])
        code_snippet = str(read_res["content"])[:10000]

    if not code_snippet:
        raise PluginValidationError("Coding Assistant requires either 'code' or a readable 'path'.")

    if ctx.pipeline is not None:
        res = ctx.pipeline.generate(
            [
                Message(
                    role=Role.USER,
                    content=f"Task: {task}\nInstruction: {instruction}\n\nCode:\n```\n{code_snippet}\n```",
                )
            ],
            task_type="coding",
        )
        return {
            "task": task,
            "path": target_path or None,
            "model": res.get("model"),
            "engine": res.get("engine"),
            "analysis": str(res.get("content") or ""),
        }

    lines = code_snippet.splitlines()
    return {
        "task": task,
        "path": target_path or None,
        "model": "static_offline",
        "analysis": f"Inspected {len(lines)} line(s) for {task} (no active LLM pipeline configured).",
    }


def _handle_local_notes_memory(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    action = str(args.get("action") or "list_notes").lower()
    if action == "add_note":
        content = str(args.get("content") or "").strip()
        if not content:
            raise PluginValidationError("'add_note' requires non-empty 'content'.")
        doc_id = ctx.memory_store.store(content, source=str(args.get("source") or "plugin:notes"))
        return {"action": "add_note", "id": doc_id, "stored": True}
    if action == "search_notes":
        query = str(args.get("query") or "").strip()
        hits = ctx.memory_store.retrieve(query, top_k=int(args.get("limit") or 10))
        return {
            "action": "search_notes",
            "items": [{"id": getattr(h, "id", ""), "content": h.content, "source": h.source} for h in hits],
        }
    if action == "list_notes":
        hits = ctx.memory_store.list_recent(limit=int(args.get("limit") or 15))
        return {
            "action": "list_notes",
            "items": [{"id": getattr(h, "id", ""), "content": h.content, "source": h.source} for h in hits],
        }
    if action == "add_fact":
        fact = str(args.get("content") or args.get("fact") or "").strip()
        if not fact:
            raise PluginValidationError("'add_fact' requires non-empty 'content'.")
        fid = ctx.fact_store.add_fact(fact, category=str(args.get("category") or "general"), trust="trusted")
        return {"action": "add_fact", "id": fid, "stored": True}
    if action == "list_facts":
        facts = ctx.fact_store.list_facts(limit=int(args.get("limit") or 25))
        return {"action": "list_facts", "items": facts}
    raise PluginValidationError(f"Unsupported Local Notes & Memory action: '{action}'.")


def ensure_builtin_offline_plugins(manager: PluginManager) -> None:
    """Register the initial 7 offline-capable plugins cleanly on PluginManager."""
    definitions = [
        PluginDefinition(
            manifest=PluginManifest(
                id="file_manager",
                name="File Manager",
                description=(
                    "Read, list, search, write, and delete files strictly within approved workspace dirs."
                ),
                category="filesystem",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read allowed workspace files", "Write/delete files with HITL approval"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string", "enum": ["list", "read", "search", "write", "delete"]},
                        "path": {"type": "string"},
                        "pattern": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
                output_schema={
                    "type": "object",
                    "properties": {"action": {"type": "string"}, "output": {"type": "string"}},
                },
            ),
            handler=_handle_file_manager,
            requires_approval_fn=_file_manager_needs_approval,
            required_capabilities_fn=_file_manager_caps,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="system_info",
                name="System Information",
                description="Inspect local CPU, RAM, GPU, disk space, and Jarvis runtime health.",
                category="system",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read host hardware & storage telemetry"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "properties": {"disk_path": {"type": "string"}},
                },
            ),
            handler=_handle_system_info,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="app_launcher",
                name="Application Launcher",
                description="Launch strictly allowlisted desktop utilities safely with confirmation gates.",
                category="system",
                offline_capable=True,
                requires_internet=False,
                permissions=["Launch allowlisted desktop applications (requires HITL approval)"],
                required_capabilities=[Capability.FILE_READ.value],
                destructive=False,
                requires_approval=True,
                input_schema={
                    "type": "object",
                    "required": ["app"],
                    "properties": {
                        "app": {"type": "string"},
                        "dry_run": {"type": "boolean"},
                    },
                },
                config_schema={
                    "type": "object",
                    "properties": {"allowed_apps": {"type": "object"}},
                },
                default_config={"allowed_apps": {}},
            ),
            handler=_handle_app_launcher,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="pdf_reader",
                name="PDF Reader",
                description="Extract text, page count, and metadata locally from PDF documents via pypdf.",
                category="documents",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read local PDF documents inside allowed directories"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["path"],
                    "properties": {
                        "path": {"type": "string"},
                        "start_page": {"type": "integer"},
                        "end_page": {"type": "integer"},
                        "max_chars": {"type": "integer"},
                    },
                },
            ),
            handler=_handle_pdf_reader,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="document_summarizer",
                name="Document Summarizer",
                description="Summarize local text/PDF files offline (extractive or local Ollama) or router.",
                category="documents",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read local files & summarize content"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "path": {"type": "string"},
                        "max_sentences": {"type": "integer"},
                        "use_llm": {"type": "boolean"},
                    },
                },
            ),
            handler=_handle_document_summarizer,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="coding_assistant",
                name="Coding Assistant",
                description="Analyze source code locally with task-routed coding models and file guards.",
                category="developer",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read source files & run coding inference"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "properties": {
                        "task": {"type": "string", "enum": ["review", "explain", "debug", "refactor"]},
                        "prompt": {"type": "string"},
                        "path": {"type": "string"},
                        "code": {"type": "string"},
                    },
                },
            ),
            handler=_handle_coding_assistant,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="local_notes_memory",
                name="Local Notes and Memory",
                description="Store and search private offline notes and trusted facts in SQLite FTS memory.",
                category="memory",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read and write local SQLite FTS notes & trusted facts"],
                required_capabilities=[Capability.FILE_READ.value, Capability.MEMORY_WRITE.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["add_note", "search_notes", "list_notes", "add_fact", "list_facts"],
                        },
                        "content": {"type": "string"},
                        "query": {"type": "string"},
                        "category": {"type": "string"},
                        "source": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                },
            ),
            handler=_handle_local_notes_memory,
        ),
    ]
    for defn in definitions:
        manager.register(defn)
