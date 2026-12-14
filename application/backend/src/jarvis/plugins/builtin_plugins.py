"""Built-in offline plugins (#1-#6 and #12): File, SysInfo, Launcher, PDF, Summarizer, Coding, Notes."""

from __future__ import annotations

import difflib
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from jarvis.core.hardware import detect_live_resources
from jarvis.core.types import Message, Role
from jarvis.plugins.manager import PluginContext, PluginManager
from jarvis.plugins.manifest import PluginDefinition, PluginManifest, PluginValidationError
from jarvis.security import Capability, is_sensitive_file, validate_allowed_path

_SHELL_META_RE = re.compile(r"[;&|`$><\r\n]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_BLOCKED_SHELL_EXES = {"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "bash", "sh"}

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
    return str(args.get("action") or "").lower() in {"write", "delete", "open"}


def _handle_file_manager(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "list").lower()
    path_str = str(args.get("path") or ".").strip()
    if action == "list":
        res = ctx.run_tool("list_dir", {"path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "list", "output": res["content"]}
    if action == "read":
        res = ctx.run_tool("file_read", {"path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "read", "output": res["content"]}
    if action == "find":
        pattern = str(args.get("pattern") or "*").strip()
        res = ctx.run_tool("glob_files", {"pattern": pattern, "path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "find", "output": res["content"]}
    if action == "search":
        pattern = str(args.get("pattern") or "")
        if not pattern:
            raise PluginValidationError("File Manager 'search' action requires 'pattern'.")
        res = ctx.run_tool("grep_search", {"pattern": pattern, "path": path_str})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"action": "search", "output": res["content"]}
    if action == "open":
        target = Path(path_str)
        allowed, reason = validate_allowed_path(target, list(ctx.config.tools.allowed_dirs))
        if not allowed:
            raise PermissionError(reason or f"Path '{path_str}' is outside allowed directories.")
        if is_sensitive_file(str(target)):
            raise PermissionError(f"Refusing to open sensitive file '{target.name}'.")
        if not target.exists():
            raise FileNotFoundError(f"Path not found: {target}")
        if ctx.desktop_service is not None:
            opened = ctx.desktop_service.open_path(str(target))
            return {"action": "open", "output": f"Opened {opened.get('path', target)}", **opened}
        return {
            "action": "open",
            "path": str(target.resolve()),
            "opened": True,
            "output": f"Verified path {target}",
        }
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
    gpu_name = hw.gpu.name if getattr(hw, "gpu", None) else None
    live = detect_live_resources(include_gpu=bool(gpu_name))
    disk_used_gb = round((disk.total - disk.free) / (1024**3), 2)
    disk_used_pct = round(((disk.total - disk.free) / disk.total) * 100.0, 1) if disk.total > 0 else 0.0
    warnings: list[str] = []
    ram_avail = live.get("ram_available_gb")
    mem_pct = live.get("memory_load_pct")
    if isinstance(ram_avail, (int, float)) and ram_avail < 1.0:
        warnings.append(f"Low available RAM: {ram_avail} GB remaining")
    if isinstance(mem_pct, (int, float)) and mem_pct >= 90.0:
        warnings.append(f"High memory load: {mem_pct}%")
    if disk_used_pct >= 90.0:
        warnings.append(f"Low disk space: {disk_used_pct}% used")
    return {
        "platform": getattr(hw, "platform", platform.platform()),
        "python_version": platform.python_version(),
        "cpu_brand": getattr(hw, "cpu_brand", platform.processor()),
        "cpu_cores": getattr(hw, "cpu_count", 0),
        "cpu_load_pct": live.get("cpu_load_pct"),
        "ram_gb": getattr(hw, "ram_gb", 0.0),
        "ram_available_gb": ram_avail,
        "memory_load_pct": mem_pct,
        "gpu_name": gpu_name,
        "gpu_vram_total_gb": hw.gpu.vram_gb if getattr(hw, "gpu", None) else 0.0,
        "gpu_vram_used_gb": live.get("gpu_vram_used_gb"),
        "gpu_utilization_pct": live.get("gpu_utilization_pct"),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_used_pct": disk_used_pct,
        "health": "warning" if warnings else "nominal",
        "warnings": warnings,
        "runtime_status": ctx.connectivity.status_snapshot() if ctx.connectivity else {"status": "online"},
    }


def _app_launcher_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "launch").lower() in {"launch", "add_shortcut"}


def _handle_app_launcher(args: dict[str, Any], cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "launch").strip().lower()
    allowlist: dict[str, list[str]] = dict(DEFAULT_ALLOWLISTED_APPS)
    custom_apps = dict(cfg.get("allowed_apps") or {})
    for k, v in custom_apps.items():
        if isinstance(v, list) and v:
            allowlist[str(k).strip().lower()] = [str(part) for part in v]

    if action == "list":
        apps = []
        for aid, cmd in sorted(allowlist.items()):
            exe = cmd[0]
            apps.append(
                {
                    "app": aid,
                    "command": cmd,
                    "installed": bool(Path(exe).is_file() or shutil.which(exe)),
                    "source": "custom" if aid in custom_apps else "default",
                }
            )
        return {"action": "list", "apps": apps, "count": len(apps)}

    app_id = str(args.get("app") or "").strip().lower()
    if not app_id or _SHELL_META_RE.search(app_id) or not app_id.replace("_", "").replace("-", "").isalnum():
        raise PluginValidationError("Invalid application identifier (use letters, digits, '_' or '-').")

    if action == "add_shortcut":
        raw_cmd = args.get("command") or ([] if not args.get("executable") else [str(args["executable"])])
        if not isinstance(raw_cmd, list) or not raw_cmd:
            raise PluginValidationError("'add_shortcut' requires non-empty 'command' list or 'executable'.")
        clean_cmd = [str(part).strip() for part in raw_cmd if str(part).strip()]
        if not clean_cmd or any(_SHELL_META_RE.search(p) for p in clean_cmd):
            raise PluginValidationError("Shortcut command contains empty values or unsafe shell characters.")
        exe_name = Path(clean_cmd[0]).name.lower()
        if exe_name in _BLOCKED_SHELL_EXES or app_id in _BLOCKED_SHELL_EXES:
            raise PermissionError("Refusing to add raw shell interpreter as an application shortcut.")
        updated_custom = {str(k).strip().lower(): v for k, v in custom_apps.items()}
        updated_custom[app_id] = clean_cmd
        ctx.update_plugin_config("app_launcher", {"allowed_apps": updated_custom})
        return {
            "action": "add_shortcut",
            "app": app_id,
            "command": clean_cmd,
            "saved": True,
        }

    if action != "launch":
        raise PluginValidationError(f"Unsupported Application Launcher action: '{action}'.")

    if app_id not in allowlist:
        raise PermissionError(
            f"Application '{app_id}' is not in the allowlisted application registry ({sorted(allowlist)})."
        )

    cmd = allowlist[app_id]
    dry_run = bool(args.get("dry_run", False))
    if dry_run:
        return {"action": "launch", "app": app_id, "command": cmd, "launched": False, "dry_run": True}

    exe = cmd[0]
    if not Path(exe).is_file() and not shutil.which(exe):
        raise FileNotFoundError(f"Allowlisted executable '{exe}' is not installed on this host.")

    proc = subprocess.Popen(cmd, shell=False)
    return {
        "action": "launch",
        "app": app_id,
        "command": cmd,
        "launched": True,
        "pid": proc.pid,
        "dry_run": False,
    }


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


def _pdf_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "extract").lower() == "open"


def _handle_pdf_reader(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "extract").lower()
    target = _validate_readable_file(str(args["path"]), ctx)
    if action == "open":
        if ctx.desktop_service is not None:
            opened = ctx.desktop_service.open_path(str(target))
            return {"action": "open", "path": str(target), **opened}
        return {"action": "open", "path": str(target), "opened": True}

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

    extracted_text = "\n\n".join(c for c in chunks if c)
    meta = {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items()}
    if action == "summarize":
        if not extracted_text:
            raise PluginValidationError("PDF contains no extractable text to summarize.")
        sum_res = _handle_document_summarizer(
            {
                "text": extracted_text,
                "max_sentences": int(args.get("max_sentences") or 4),
                "use_llm": bool(args.get("use_llm", ctx.pipeline is not None)),
            },
            {},
            ctx,
        )
        return {
            "action": "summarize",
            "path": str(target),
            "page_count": total_pages,
            "metadata": meta,
            "summary": sum_res["summary"],
            "method": sum_res["method"],
            "model": sum_res.get("model"),
        }

    return {
        "action": action,
        "path": str(target),
        "page_count": total_pages,
        "extracted_pages": len(pages_out),
        "metadata": meta,
        "text": extracted_text,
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


def _coding_caps(args: dict[str, Any]) -> list[str]:
    task = str(args.get("task") or "review").lower()
    if task == "apply_diff":
        return [Capability.FILE_WRITE.value]
    return [Capability.FILE_READ.value]


def _coding_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("task") or "review").lower() in {"apply_diff", "run_tests"}


def _handle_coding_assistant(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    task = str(args.get("task") or "review").lower()
    instruction = str(args.get("prompt") or args.get("instruction") or f"Perform a {task} check cleanly.")
    code_snippet = str(args.get("code") or "")
    target_path = str(args.get("path") or "").strip()

    if task == "inspect_dir":
        res = ctx.run_tool("list_dir", {"path": target_path or "."})
        if not res["success"]:
            raise PermissionError(res["content"])
        return {"task": "inspect_dir", "path": target_path or ".", "entries": res["content"]}

    if task == "run_tests":
        if ctx.desktop_service is not None:
            out = ctx.desktop_service.run_workflow(
                "project_tests",
                project_path=target_path or "",
                approved=True,
            )
            return {"task": "run_tests", "path": target_path or None, **out}
        raise PluginValidationError("Approved test runner requires desktop_service workflow support.")

    if task == "apply_diff":
        if not target_path or "new_code" not in args:
            raise PluginValidationError("'apply_diff' requires 'path' and 'new_code'.")
        new_code = str(args.get("new_code") or "")
        write_res = ctx.run_tool("file_write", {"path": target_path, "content": new_code})
        if not write_res["success"]:
            raise PermissionError(write_res["content"])
        return {"task": "apply_diff", "path": target_path, "applied": True, "output": write_res["content"]}

    if target_path and not code_snippet:
        read_res = ctx.run_tool("file_read", {"path": target_path})
        if not read_res["success"]:
            raise PermissionError(read_res["content"])
        code_snippet = str(read_res["content"])[:10000]

    if task in {"propose_patch", "suggest"}:
        if not code_snippet:
            raise PluginValidationError("Generating a proposed patch requires 'code' or readable 'path'.")
        proposed_code = str(args.get("new_code") or "").strip()
        model_used = "local_diff"
        analysis_text = ""
        if not proposed_code and ctx.pipeline is not None:
            res = ctx.pipeline.generate(
                [
                    Message(
                        role=Role.USER,
                        content=(
                            f"Instruction: {instruction}\n"
                            "Return concise improvement notes and proposed updated code.\n\n"
                            f"```\n{code_snippet}\n```"
                        ),
                    )
                ],
                task_type="coding",
            )
            analysis_text = str(res.get("content") or "")
            model_used = str(res.get("model") or "coding_model")
            proposed_code = analysis_text
        diff_lines = list(
            difflib.unified_diff(
                code_snippet.splitlines(),
                (proposed_code or code_snippet).splitlines(),
                fromfile=target_path or "original",
                tofile=f"{target_path or 'original'} (proposed)",
                lineterm="",
            )
        )
        return {
            "task": task,
            "path": target_path or None,
            "model": model_used,
            "diff": "\n".join(diff_lines),
            "analysis": analysis_text or "Review diff and execute 'apply_diff' with approval to write.",
            "requires_approval_to_apply": True,
        }

    error_text = str(args.get("error") or "").strip()
    if not code_snippet and not error_text:
        raise PluginValidationError("Coding Assistant requires 'code', 'error', or a readable 'path'.")

    if ctx.pipeline is not None:
        combined_input = f"Error:\n{error_text}\n\n" if error_text else ""
        if code_snippet:
            combined_input += f"Code:\n```\n{code_snippet}\n```"
        res = ctx.pipeline.generate(
            [
                Message(
                    role=Role.USER,
                    content=f"Task: {task}\nInstruction: {instruction}\n\n{combined_input}",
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
        "analysis": (
            f"Inspected {len(lines)} line(s) for {task}"
            + (f" (error context: {error_text[:120]})" if error_text else "")
            + " cleanly."
        ),
    }


def _notes_caps(args: dict[str, Any]) -> list[str]:
    action = str(args.get("action") or "list_notes").lower()
    if action in {"add_note", "edit_note", "delete_note", "add_fact"}:
        return [Capability.MEMORY_WRITE.value]
    return [Capability.FILE_READ.value]


def _notes_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "").lower() == "delete_note"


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
    if action == "edit_note":
        note_id = str(args.get("id") or args.get("note_id") or "").strip()
        content = str(args.get("content") or "").strip()
        if not note_id or not content:
            raise PluginValidationError("'edit_note' requires 'id' and non-empty 'content'.")
        if ctx.knowledge_service is not None and note_id.startswith("mem_"):
            try:
                updated = ctx.knowledge_service.update_memory(note_id, content=content)
                if updated:
                    return {"action": "edit_note", "id": note_id, "updated": True}
            except FileNotFoundError:
                pass
        deleted = ctx.memory_store.delete(note_id)
        if not deleted:
            raise FileNotFoundError(f"Note '{note_id}' not found.")
        new_id = ctx.memory_store.store(content, source=str(args.get("source") or "plugin:notes"))
        return {"action": "edit_note", "old_id": note_id, "id": new_id, "updated": True}
    if action == "delete_note":
        note_id = str(args.get("id") or args.get("note_id") or "").strip()
        if not note_id:
            raise PluginValidationError("'delete_note' requires 'id'.")
        removed = ctx.memory_store.delete(note_id)
        if not removed and ctx.knowledge_service is not None:
            removed = ctx.knowledge_service.delete_memory(note_id)
        if not removed:
            raise FileNotFoundError(f"Note '{note_id}' not found.")
        return {"action": "delete_note", "id": note_id, "deleted": True}
    if action == "search_notes":
        query = str(args.get("query") or "").strip()
        hits = ctx.memory_store.retrieve(query, top_k=int(args.get("limit") or 10))
        return {
            "action": "search_notes",
            "items": [
                {
                    "id": getattr(h, "doc_id", "") or getattr(h, "id", ""),
                    "content": h.content,
                    "source": h.source,
                }
                for h in hits
            ],
        }
    if action == "list_notes":
        hits = ctx.memory_store.list_recent(limit=int(args.get("limit") or 15))
        return {
            "action": "list_notes",
            "items": [
                {
                    "id": getattr(h, "doc_id", "") or getattr(h, "id", ""),
                    "content": h.content,
                    "source": h.source,
                }
                for h in hits
            ],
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


def _handle_knowledge_base(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "search").lower()
    query = str(args.get("query") or "").strip()
    limit = max(1, min(50, int(args.get("limit") or 10)))

    if ctx.knowledge_service is not None:
        ks = ctx.knowledge_service
        if action == "search":
            return {"action": "search", **ks.search(query, limit=limit)}
        if action == "answer":
            return {"action": "answer", **ks.answer_question(query)}
        if action == "list_bookmarks":
            return {"action": "list_bookmarks", "bookmarks": ks.list_bookmarks(limit=limit)}
        if action == "list_documents":
            return {"action": "list_documents", "documents": ks.list_documents(limit=limit)}
        if action == "list_memories":
            return {"action": "list_memories", "memories": ks.list_memories(limit=limit)}
        raise PluginValidationError(f"Unsupported Knowledge Base action: '{action}'.")

    # Fallback directly to existing memory_store if full KnowledgeIntelligenceService absent
    if action in {"search", "answer"}:
        hits = ctx.memory_store.retrieve(query, top_k=limit)
        return {
            "action": action,
            "query": query,
            "memories": [],
            "documents": [],
            "bookmarks": [],
            "hits": [{"doc_id": h.doc_id, "content": h.content, "source": h.source} for h in hits],
        }
    if action == "list_memories":
        return {"action": "list_memories", "memories": ctx.fact_store.list_facts(limit=limit)}
    raise PluginValidationError(f"Knowledge Intelligence service required for '{action}'.")


def ensure_builtin_offline_plugins(manager: PluginManager) -> None:
    """Register the offline-capable core personal plugins cleanly on PluginManager."""
    definitions = [
        PluginDefinition(
            manifest=PluginManifest(
                id="file_manager",
                name="File Assistant",
                description=(
                    "Find, list, read, search, open, write, and delete files strictly within approved dirs."
                ),
                category="filesystem",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "Find & read allowed workspace files/folders",
                    "Open, write, and delete files with HITL confirmation",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["list", "find", "read", "search", "open", "write", "delete"],
                        },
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
                name="System Monitor",
                description="Inspect local CPU load, RAM, NVIDIA GPU VRAM, disk usage, and runtime health.",
                category="system",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read host CPU, RAM, GPU VRAM, and storage telemetry"],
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
                description=(
                    "List, add shortcuts for, and launch allowlisted Windows applications with confirmation."
                ),
                category="system",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "List configured Windows applications",
                    "Add shortcuts & launch desktop apps (requires HITL approval)",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                destructive=False,
                requires_approval=False,
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["launch", "list", "add_shortcut"]},
                        "app": {"type": "string"},
                        "executable": {"type": "string"},
                        "command": {"type": "array"},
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
            requires_approval_fn=_app_launcher_needs_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="pdf_reader",
                name="PDF Assistant",
                description="Open, extract text, and summarize local PDF documents offline/AI via pypdf.",
                category="documents",
                offline_capable=True,
                requires_internet=False,
                permissions=["Read local PDF documents inside allowed directories"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["path"],
                    "properties": {
                        "action": {"type": "string", "enum": ["extract", "read", "summarize", "open"]},
                        "path": {"type": "string"},
                        "start_page": {"type": "integer"},
                        "end_page": {"type": "integer"},
                        "max_chars": {"type": "integer"},
                        "max_sentences": {"type": "integer"},
                        "use_llm": {"type": "boolean"},
                    },
                },
            ),
            handler=_handle_pdf_reader,
            requires_approval_fn=_pdf_needs_approval,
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
                description=(
                    "Inspect project dirs, explain/diagnose code, preview diffs, apply approved edits, "
                    "and run approved tests."
                ),
                category="developer",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "Read allowed project directories & source files",
                    "Apply patches and run approved project tests with HITL confirmation",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "enum": [
                                "review",
                                "explain",
                                "debug",
                                "diagnose",
                                "refactor",
                                "inspect_dir",
                                "propose_patch",
                                "suggest",
                                "apply_diff",
                                "run_tests",
                            ],
                        },
                        "prompt": {"type": "string"},
                        "path": {"type": "string"},
                        "code": {"type": "string"},
                        "new_code": {"type": "string"},
                        "error": {"type": "string"},
                    },
                },
            ),
            handler=_handle_coding_assistant,
            required_capabilities_fn=_coding_caps,
            requires_approval_fn=_coding_needs_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="local_notes_memory",
                name="Notes Manager",
                description=(
                    "Create, edit, search, and confirmation-gated delete local offline notes and facts."
                ),
                category="memory",
                offline_capable=True,
                requires_internet=False,
                permissions=[
                    "Create, search & edit local notes",
                    "Delete notes only with HITL confirmation",
                ],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "add_note",
                                "edit_note",
                                "delete_note",
                                "search_notes",
                                "list_notes",
                                "add_fact",
                                "list_facts",
                            ],
                        },
                        "id": {"type": "string"},
                        "note_id": {"type": "string"},
                        "content": {"type": "string"},
                        "query": {"type": "string"},
                        "category": {"type": "string"},
                        "source": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                },
            ),
            handler=_handle_local_notes_memory,
            required_capabilities_fn=_notes_caps,
            requires_approval_fn=_notes_needs_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="knowledge_base",
                name="Knowledge Base",
                description=(
                    "Search Jarvis memories, indexed documents, and saved hyperlinks via the unified "
                    "local knowledge engine."
                ),
                category="memory",
                offline_capable=True,
                requires_internet=False,
                permissions=["Search unified local memories, documents & saved bookmarks"],
                required_capabilities=[Capability.FILE_READ.value],
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["search", "answer", "list_bookmarks", "list_documents", "list_memories"],
                        },
                        "query": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                },
            ),
            handler=_handle_knowledge_base,
        ),
    ]
    for defn in definitions:
        manager.register(defn)
