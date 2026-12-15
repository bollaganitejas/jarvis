"""Voice Pipeline Controller: wake state, interruption, follow-up mode & safe intent routing."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.core.hardware import detect_hardware, detect_live_resources
from jarvis.core.paths import get_jarvis_home
from jarvis.core.registry import SpeechRegistry, TTSRegistry
from jarvis.core.types import Message, Role
from jarvis.engines.catalog import check_models_health
from jarvis.engines.routing import OfflineModeError
from jarvis.speech.background import BackgroundVoiceWorker
from jarvis.speech.devices import list_audio_devices
from jarvis.speech.offline import (
    OpenWakeWordDetector,
    _scale_wav_volume,
    calibrate_microphone_noise,
    detect_voice_activity,
    offline_speech_readiness,
)

_CLOUD_SPEECH_BACKENDS = {"openai_whisper", "deepgram", "openai", "cartesia", "elevenlabs"}

_CONFIRM_RE = re.compile(
    r"^(?:please\s+)?(?:confirm|approve|yes\s+confirm|proceed\s+with)\b(?:\s+([a-z0-9_-]+))?$",
    re.IGNORECASE,
)
_CANCEL_CONFIRM_RE = re.compile(
    r"^(?:cancel|deny|reject|stop\s+confirmation)(?:\s+([a-z0-9_-]+))?$",
    re.IGNORECASE,
)
_RAW_SHELL_RE = re.compile(
    r"\b(?:run\s+shell|execute\s+shell|bash\s+-c|powershell\s+-c|cmd\s+/c|rm\s+-rf|del\s+/f|sudo\s+)\b",
    re.IGNORECASE,
)
_DESTRUCTIVE_RE = re.compile(
    r"\b(?:delete|remove|wipe|purge|drop|format|shutdown|restart|kill|terminate|uninstall)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class VoiceSettings:
    """User-configurable voice & offline audio pipeline settings."""

    voice_enabled: bool = True
    wake_word_enabled: bool = True
    wake_phrases: list[str] = field(default_factory=lambda: ["hey jarvis", "wake up jarvis"])
    wake_sensitivity: float = 0.5
    stt_backend: str = "faster_whisper"
    tts_backend: str = "piper"
    voice: str = "en_GB-alan-medium"
    speed: float = 1.0
    volume: float = 1.0
    pause_seconds: float = 0.2
    input_device: str = "default"
    output_device: str = "default"
    push_to_talk: bool = True
    vad_enabled: bool = True
    vad_threshold: float = 0.012
    noise_floor_rms: float = 0.005
    follow_up_window_seconds: float = 15.0
    barge_in_enabled: bool = True
    speak_responses: bool = True
    speak_notifications: bool = False
    continuous_recording: bool = False
    store_conversations: bool = False


@dataclass(slots=True)
class VoiceIntent:
    """Deterministic voice command classification without blind shell execution."""

    intent: str
    summary: str
    route: str | None = None
    model: str | None = None
    offline_only: bool | None = None
    plugin_id: str | None = None
    plugin_args: dict[str, Any] = field(default_factory=dict)
    query: str = ""
    sensitive: bool = False
    requires_confirmation: bool = False
    blocked_reason: str = ""


def strip_wake_phrase(text: str, phrases: tuple[str, ...] | list[str]) -> tuple[bool, str]:
    """Strip a leading wake phrase from recognized text cleanly."""
    clean = " ".join(text.strip().split())
    low = clean.lower()
    ordered = sorted({*(p.strip().lower() for p in phrases if p.strip()), "jarvis"}, key=len, reverse=True)
    for phrase in ordered:
        if low == phrase:
            return True, ""
        for sep in (", ", ": ", " "):
            prefix = phrase + sep
            if low.startswith(prefix):
                return True, clean[len(prefix) :].strip()
    return False, clean


def parse_voice_intent(transcript: str, wake_phrases: list[str] | tuple[str, ...] = ()) -> VoiceIntent:
    """Parse transcript into deterministic safe intents or confirmation-gated sensitive actions."""
    phrases = tuple(wake_phrases) or OpenWakeWordDetector.DEFAULT_PHRASES
    had_wake, cmd = strip_wake_phrase(transcript, phrases)
    text = cmd.strip().rstrip(".!?")
    low = text.lower()

    if not text and had_wake:
        return VoiceIntent(intent="wake_ack", summary="Wake phrase acknowledged.")

    m_conf = _CONFIRM_RE.match(low)
    if m_conf:
        return VoiceIntent(
            intent="confirm_action",
            summary="Confirm pending sensitive action.",
            plugin_args={"approval_id": m_conf.group(1) or ""},
        )

    m_deny = _CANCEL_CONFIRM_RE.match(low)
    if m_deny:
        return VoiceIntent(
            intent="deny_action",
            summary="Cancel pending sensitive action.",
            plugin_args={"approval_id": m_deny.group(1) or ""},
        )

    if _RAW_SHELL_RE.search(low):
        return VoiceIntent(
            intent="blocked_shell",
            summary="Arbitrary voice-driven shell execution is blocked for safety.",
            sensitive=True,
            requires_confirmation=False,
            blocked_reason="Arbitrary shell command execution from voice transcripts is disabled.",
        )

    if any(p in low for p in ("stop speaking", "stop talking", "be quiet", "cancel speech", "shut up")):
        return VoiceIntent(intent="stop_speaking", summary="Understood. Stopping speech.")

    if any(p in low for p in ("good morning", "morning jarvis")):
        return VoiceIntent(intent="morning_briefing", summary="Good morning.")

    if re.match(
        r"^(?:hi|hello|hey|good\s+(?:afternoon|evening)|thanks|thank\s+you)[\s!.?]*$",
        low,
    ):
        return VoiceIntent(
            intent="greeting_ack",
            summary="Yes, sir. Jarvis is online and ready to assist.",
        )

    m_style = re.search(
        r"\b(?:switch\s+to|set\s+(?:response\s+style|responses?)\s+(?:to\s+)?|use|be)\s*(brief|short|concise|normal|balanced|detailed|comprehensive)\b",
        low,
    )
    if m_style:
        raw_style = m_style.group(1)
        norm_style = (
            "brief"
            if raw_style in {"brief", "short", "concise"}
            else "detailed"
            if raw_style in {"detailed", "comprehensive"}
            else "normal"
        )
        return VoiceIntent(
            intent="set_response_style",
            summary=f"Switch response style to {norm_style}.",
            plugin_args={"style": norm_style},
        )

    if any(
        p in low
        for p in (
            "open my development workspace",
            "open development workspace",
            "open projects",
            "show projects",
        )
    ):
        return VoiceIntent(
            intent="navigate",
            summary="Certainly. Opening your development workspace.",
            route="/projects",
        )

    if any(
        p in low
        for p in (
            "how is my computer performing",
            "computer performance",
            "system performance",
        )
    ):
        return VoiceIntent(
            intent="system_performance",
            summary="Inspecting system performance metrics.",
            plugin_id="system_info",
        )

    if any(
        p in low for p in ("what tasks are running", "running tasks", "active tasks", "show running tasks")
    ):
        return VoiceIntent(
            intent="running_tasks",
            summary="Checking active tasks and managed agents.",
            route="/tasks",
        )

    if any(p in low for p in ("summarize my notes", "summarise my notes", "summarize notes")):
        return VoiceIntent(
            intent="summarize_notes",
            summary="Summarizing your private local notes.",
        )

    if any(
        p in low
        for p in (
            "check yourself",
            "run self diagnostics",
            "self diagnostics",
            "run diagnostics",
            "diagnostic check",
        )
    ):
        return VoiceIntent(
            intent="self_diagnostics",
            summary="Running complete 16-point Jarvis self-diagnostics check.",
            route="/monitor",
        )

    if any(p in low for p in ("check your system health", "check system health", "system health")):
        return VoiceIntent(
            intent="system_health",
            summary="Inspecting local engine, model, and hardware health.",
        )

    if any(
        p in low for p in ("activate offline mode", "switch to offline", "enable offline mode", "go offline")
    ):
        return VoiceIntent(
            intent="mode_offline", summary="Activate strict offline-only mode.", offline_only=True
        )

    if any(p in low for p in ("activate online mode", "switch to online", "enable online mode", "go online")):
        return VoiceIntent(intent="mode_online", summary="Switch to online mode.", offline_only=False)

    if "switch to gemini" in low or "use gemini" in low:
        return VoiceIntent(
            intent="switch_model",
            summary="Switch active model to Gemini 4 Hydrogen.",
            model="google/gemini-4-hydrogen",
        )

    if any(p in low for p in ("switch to local", "use local model", "use ollama", "switch to ollama")):
        return VoiceIntent(
            intent="switch_model", summary="Switch active model to local Ollama.", model="__fallback_local__"
        )

    if any(
        p in low
        for p in (
            "show my security findings",
            "show security findings",
            "open security dashboard",
            "open security",
        )
    ):
        return VoiceIntent(
            intent="security_findings", summary="Show security findings summary.", route="/security"
        )

    if any(
        p in low
        for p in (
            "start an approved research job",
            "start approved research job",
            "start security scan",
            "run security scan",
        )
    ):
        return VoiceIntent(
            intent="security_research_start",
            summary="Start an authorized Jarvis Security research job.",
            route="/security",
            query=text,
            sensitive=True,
            requires_confirmation=True,
        )

    if any(p in low for p in ("read my notifications", "check notifications", "show notifications")):
        return VoiceIntent(
            intent="read_notifications", summary="Read pending notifications.", route="/notifications"
        )

    if any(p in low for p in ("system info", "check hardware", "check system")):
        return VoiceIntent(
            intent="run_plugin",
            summary="Inspect local system information.",
            plugin_id="system_info",
            plugin_args={},
        )

    if any(p in low for p in ("open my files", "open files", "show my files")):
        return VoiceIntent(
            intent="navigate",
            summary="Open local files workspace.",
            route="/memory",
            plugin_id="file_manager",
        )

    # Knowledge, Memory & Hyperlink voice commands (deletion / bulk move require HITL confirmation)
    m_del_kb = re.match(
        r"^(?:please\s+)?(?:delete|remove)\s+(?:saved\s+)?(bookmark|link|memory|note|document)\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_del_kb:
        return VoiceIntent(
            intent="knowledge_delete",
            summary=f"Delete {m_del_kb.group(1).lower()} '{m_del_kb.group(2).strip()}' and its search index.",
            route="/knowledge",
            query=m_del_kb.group(2).strip(),
            plugin_args={"kind": m_del_kb.group(1).lower(), "target": m_del_kb.group(2).strip()},
            sensitive=True,
            requires_confirmation=True,
        )

    m_bulk_move = re.match(
        r"^move\s+all\s+(?:bookmarks|links)\s+(?:to|into)\s+(?:my\s+)?([a-z0-9_-]+)(?:\s+collection|\s+bookmarks)?$",
        text,
        re.IGNORECASE,
    )
    if m_bulk_move:
        return VoiceIntent(
            intent="knowledge_bulk_move",
            summary=f"Bulk-move bookmarks into collection '{m_bulk_move.group(1).lower()}'.",
            route="/knowledge",
            plugin_args={"collection": m_bulk_move.group(1).lower()},
            sensitive=True,
            requires_confirmation=True,
        )

    if any(
        p in low
        for p in (
            "open my last saved research reference",
            "open last saved research reference",
            "open my last saved link",
            "open last saved link",
        )
    ):
        return VoiceIntent(
            intent="knowledge_open_last_link",
            summary="Locate and open your most recently saved research reference.",
            route="/knowledge",
        )

    if (
        "remember this link" in low
        or "save this website" in low
        or "save this link" in low
        or low.startswith(("save link ", "bookmark "))
    ):
        m_url = re.search(r"(https?://[^\s<>\"']+)", text, re.IGNORECASE)
        m_coll = re.search(
            r"(?:to|into|in)\s+(?:my\s+)?([a-z0-9_-]+)\s+(?:bookmarks?|collection)",
            low,
        )
        return VoiceIntent(
            intent="knowledge_save_link",
            summary="Save hyperlink to personal knowledge bookmarks.",
            route="/knowledge",
            query=m_url.group(1) if m_url else text,
            plugin_args={
                "url": m_url.group(1) if m_url else "",
                "collection": m_coll.group(1) if m_coll else "general",
            },
        )

    m_note = re.match(
        r"^(?:save|remember|add)\s+(?:this\s+)?note(?:\s+(?:to|for|in)\s+(?:my\s+)?([a-z0-9_-]+)\s+project)?[:\s,-]*(.*)$",
        text,
        re.IGNORECASE,
    )
    if m_note:
        return VoiceIntent(
            intent="knowledge_save_note",
            summary="Save personal project note locally.",
            route="/knowledge",
            query=m_note.group(2).strip(),
            plugin_args={
                "project": (m_note.group(1) or "").strip(),
                "content": m_note.group(2).strip(),
            },
        )

    m_sum_art = re.match(
        r"^summari[sz]e\s+(?:this\s+|my\s+)?saved\s+article(?:\s+(?:about|on|for)?\s*(.+))?$",
        text,
        re.IGNORECASE,
    )
    if m_sum_art:
        return VoiceIntent(
            intent="knowledge_summarize_article",
            summary="Summarize locally indexed saved article.",
            route="/knowledge",
            query=(m_sum_art.group(1) or "").strip(),
        )

    m_find_links = re.match(
        r"^(?:find|show|get)(?:\s+my|\s+all)?\s+(.+?)\s+(?:documentation\s+)?links?$",
        text,
        re.IGNORECASE,
    ) or re.match(
        r"^(?:show|find|list)\s+(?:all\s+)?links?\s+(?:related\s+to|for|about)\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_find_links:
        topic = m_find_links.group(1).strip()
        return VoiceIntent(
            intent="knowledge_find_links",
            summary=f"Search saved hyperlinks for '{topic}'.",
            route="/knowledge",
            query=topic,
        )

    m_search_kb = re.match(
        r"^search\s+(?:my\s+)?knowledge\s+base(?:\s+for)?(?:\s+(.+))?$",
        text,
        re.IGNORECASE,
    )
    if m_search_kb:
        kb_q = (m_search_kb.group(1) or "").strip()
        if not kb_q:
            return VoiceIntent(
                intent="clarify",
                summary="Ask what topic to search in the local knowledge base.",
                route="/knowledge",
                plugin_id="knowledge_base",
                query="What topic or keyword should I search in your local knowledge base?",
            )
        return VoiceIntent(
            intent="knowledge_search",
            summary=f"Search local knowledge base for '{kb_q}'.",
            route="/knowledge",
            plugin_id="knowledge_base",
            query=kb_q,
        )

    m_sum_pdf = re.match(
        r"^summari[sz]e\s+(?:this\s+|the\s+|my\s+)?pdf(?:\s+(.+))?$",
        text,
        re.IGNORECASE,
    )
    if m_sum_pdf:
        pdf_target = (m_sum_pdf.group(1) or "").strip()
        if not pdf_target:
            return VoiceIntent(
                intent="clarify",
                summary="Ask which PDF document to summarize.",
                route="/plugins",
                plugin_id="pdf_reader",
                query="Please specify the PDF file path you would like me to summarize.",
            )
        return VoiceIntent(
            intent="plugin_pdf_summarize",
            summary=f"Summarize PDF document '{pdf_target}'.",
            route="/plugins",
            plugin_id="pdf_reader",
            plugin_args={"action": "summarize", "path": pdf_target},
        )

    m_exp_err = re.match(
        r"^(?:explain|diagnose|debug)\s+(?:this\s+)?(?:python\s+)?error(?:\s*[:,-]\s*|\s+)(.*)$",
        text,
        re.IGNORECASE,
    )
    if m_exp_err or low in {"explain this python error", "explain this error", "diagnose this error"}:
        err_detail = (m_exp_err.group(1) if m_exp_err else "").strip()
        if not err_detail:
            return VoiceIntent(
                intent="clarify",
                summary="Ask for the Python error or file path to explain.",
                route="/plugins",
                plugin_id="coding_assistant",
                query="Please provide or paste the Python error message or file path you want explained.",
            )
        return VoiceIntent(
            intent="plugin_coding_diagnose",
            summary="Diagnose Python error using Coding Assistant plugin.",
            route="/plugins",
            plugin_id="coding_assistant",
            plugin_args={"task": "diagnose", "error": err_detail},
        )

    if "whatsapp" in low and any(w in low for w in ("notify", "notification", "alert", "task")):
        return VoiceIntent(
            intent="plugin_whatsapp_notify",
            summary="Check or enable WhatsApp task-completion notifications.",
            route="/notifications",
            plugin_id="whatsapp_notifications",
            query=text,
        )

    # Windows 11 Desktop Intelligence intents (Prompt 6)
    if any(p in low for p in ("emergency stop", "desktop emergency stop", "halt all desktop")):
        return VoiceIntent(
            intent="desktop_emergency_stop",
            summary="Activate Windows desktop emergency stop immediately.",
            route="/monitor",
        )

    if any(p in low for p in ("check gpu usage", "gpu usage", "check gpu", "vram usage")):
        return VoiceIntent(
            intent="desktop_gpu_usage",
            summary="Inspect local GPU VRAM and utilization.",
            route="/monitor",
            plugin_id="system_info",
        )

    if any(
        p in low
        for p in (
            "how much ram",
            "ram is available",
            "available ram",
            "check ram",
            "computer's ram",
            "computers ram",
            "free memory",
        )
    ):
        return VoiceIntent(
            intent="desktop_ram_available",
            summary="Inspect live host RAM availability.",
            route="/monitor",
            plugin_id="system_info",
        )

    if any(p in low for p in ("run my project tests", "run project tests", "run tests")):
        return VoiceIntent(
            intent="desktop_run_workflow",
            summary="Run approved workflow 'project_tests'.",
            route="/monitor",
            plugin_args={"workflow_id": "project_tests"},
            sensitive=True,
            requires_confirmation=True,
        )

    if any(p in low for p in ("capture screenshot", "take a screenshot", "take screenshot")):
        return VoiceIntent(
            intent="desktop_screenshot",
            summary="Capture local Windows screenshot.",
            route="/monitor",
            sensitive=True,
            requires_confirmation=True,
        )

    if any(p in low for p in ("read clipboard", "read my clipboard", "what is on my clipboard")):
        return VoiceIntent(
            intent="desktop_clipboard_read",
            summary="Read Windows clipboard contents with permission.",
            route="/monitor",
            sensitive=True,
            requires_confirmation=True,
        )

    m_find_file = re.match(
        r"^(?:find|locate|search\s+for)\s+(?:my\s+)?(?:latest|newest|recent)?\s*(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_find_file and any(
        w in low for w in ("pdf", "report", "docx", "file", "document", "markdown", "project", ".py", ".txt")
    ):
        phrase = m_find_file.group(1).strip()
        ext = ""
        for cand_ext, kw in (
            (".pdf", "pdf"),
            (".docx", "docx"),
            (".md", "markdown"),
            (".py", "python"),
            (".txt", "txt"),
        ):
            if kw in low:
                ext = cand_ext
                break
        cleaned_terms = " ".join(
            t
            for t in phrase.split()
            if t.lower()
            not in {
                "pdf",
                "docx",
                "markdown",
                "python",
                "txt",
                "file",
                "files",
                "document",
                "project",
                "projects",
                "folder",
                "folders",
                "directory",
                "directories",
                "my",
                "latest",
                "newest",
                "recent",
            }
        )
        return VoiceIntent(
            intent="desktop_find_file",
            summary=f"Search authorized folders for '{phrase}'.",
            route="/monitor",
            query=cleaned_terms or phrase,
            plugin_args={"extension": ext, "query": cleaned_terms},
        )

    m_proj_path = re.match(
        r"^open\s+(?:my\s+)?(?:folder\s+|directory\s+)?([a-z0-9_.\-\s]+?\s+project)$",
        text,
        re.IGNORECASE,
    ) or re.match(
        r"^open\s+(?:folder|directory)\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_proj_path:
        target_p = m_proj_path.group(1).strip()
        return VoiceIntent(
            intent="desktop_open_path",
            summary=f"Open authorized desktop path '{target_p}'.",
            route="/monitor",
            query=target_p,
            plugin_args={"path": target_p},
        )

    m_open_site = re.match(
        r"^open\s+(?:website\s+)?(github|ollama|fastapi|python|[a-z0-9_-]+\.(?:com|org|dev|io))$",
        low,
    )
    if m_open_site:
        site = m_open_site.group(1).strip()
        return VoiceIntent(
            intent="desktop_open_website",
            summary=f"Open configured website '{site}'.",
            query=site,
            plugin_args={"site": site},
        )

    m_open_app = re.match(
        r"^(?:open|launch|start)\s+(vs\s+code|visual\s+studio\s+code|vscode|code|notepad|calculator|calc|explorer|file\s+explorer|terminal|windows\s+terminal|powershell)$",
        low,
    )
    if m_open_app:
        app_target = m_open_app.group(1).strip()
        return VoiceIntent(
            intent="desktop_open_app",
            summary=f"Launch allowlisted application '{app_target}'.",
            plugin_args={"app": app_target},
        )

    nav_map = {
        "plugins": "/plugins",
        "marketplace": "/plugins",
        "models": "/models",
        "providers": "/providers",
        "voice settings": "/voice",
        "tasks": "/tasks",
        "task manager": "/tasks",
        "knowledge base": "/knowledge",
        "knowledge": "/knowledge",
        "bookmarks": "/knowledge",
        "memory": "/memory",
        "settings": "/settings",
    }
    for kw, route in nav_map.items():
        if f"open {kw}" in low or f"show {kw}" in low or f"go to {kw}" in low:
            return VoiceIntent(intent="navigate", summary=f"Navigate to {kw}.", route=route)

    # Digital Twin & Research Department voice directives
    if any(
        p in low
        for p in (
            "show me your digital twin",
            "show digital twin",
            "open digital twin",
            "digital twin",
        )
    ):
        return VoiceIntent(
            intent="digital_twin_show",
            summary="Opening Jarvis Digital Twin read-only system view.",
            route="/digital-twin",
        )
    if any(
        p in low
        for p in (
            "what is consuming my ram",
            "consuming ram",
            "using my ram",
            "top memory processes",
            "ram consumers",
        )
    ):
        return VoiceIntent(
            intent="digital_twin_ram",
            summary="Inspecting top live RAM consumers and system memory pressure.",
            route="/digital-twin",
        )
    if any(p in low for p in ("show active agents", "active agents", "which agents are active")):
        return VoiceIntent(
            intent="digital_twin_agents",
            summary="Inspecting active managed and specialist agents.",
            route="/digital-twin",
        )

    m_res_topic = re.match(
        r"^(?:please\s+)?research(?:\s+this\s+topic[:\s]*|\s+about\s+|\s+on\s+|\s+)(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_res_topic and "security" not in low:
        topic_val = m_res_topic.group(1).strip()
        return VoiceIntent(
            intent="research_topic",
            summary=f"Investigating topic '{topic_val}' in Jarvis Research Department.",
            route="/research",
            query=topic_val,
        )
    if any(
        p in low for p in ("prepare a research report", "generate research report", "create research report")
    ):
        return VoiceIntent(
            intent="research_report",
            summary="Preparing structured Markdown/PDF research report.",
            route="/research",
        )
    if any(
        p in low
        for p in (
            "summarize my previous research",
            "summarise my previous research",
            "previous research",
            "latest research summary",
        )
    ):
        return VoiceIntent(
            intent="research_summarize",
            summary="Summarizing most recent saved research project.",
            route="/research",
        )

    if any(
        p in low
        for p in (
            "analyze this repository",
            "analyse this repository",
            "analyze repository",
            "analyze workspace",
        )
    ):
        return VoiceIntent(
            intent="coding_analysis",
            summary="Analyze workspace repository locally using coding routing.",
            query=text,
            plugin_id="coding_assistant",
        )

    if _DESTRUCTIVE_RE.search(low) or low.startswith(("launch ", "open app ", "run plugin ")):
        return VoiceIntent(
            intent="sensitive_request",
            summary=f"Sensitive voice request requiring confirmation: {text}",
            query=text,
            sensitive=True,
            requires_confirmation=True,
        )

    return VoiceIntent(intent="chat", summary="Conversational voice query.", query=text)


class VoiceController:
    """Manages local-first wake state, barge-in interruption, follow-up window & voice actions."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        bus: EventBus | None = None,
        connectivity: Any = None,
        pipeline: Any = None,
        approvals: Any = None,
        credentials: Any = None,
        notification_service: Any = None,
        security_research: Any = None,
        plugin_manager: Any = None,
        memory_store: Any = None,
        knowledge_service: Any = None,
        desktop_service: Any = None,
        task_scheduler: Any = None,
        agent_manager: Any = None,
        hardware: Any = None,
        config: Any = None,
        worker: BackgroundVoiceWorker | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._home = Path(home) if home is not None else get_jarvis_home(create=True)
        self._settings_path = self._home / "voice_settings.json"
        self._bus = bus
        self._connectivity = connectivity
        self._pipeline = pipeline
        self._approvals = approvals
        self._credentials = credentials
        self._notifications = notification_service
        self._security = security_research
        self._plugins = plugin_manager
        self._memory = memory_store
        self._knowledge = knowledge_service
        self._desktop = desktop_service
        self._scheduler = task_scheduler
        self._agent_manager = agent_manager
        self._hardware = hardware
        self._config = config
        self._proactive: Any = None
        self._diagnostics: Any = None
        self._digital_twin: Any = None
        self._research: Any = None
        self._worker = worker or BackgroundVoiceWorker()

        self.settings = VoiceSettings()
        self._load_settings()

        self._state = "idle"
        self._last_wake_at = 0.0
        self._follow_up_until = 0.0
        self._last_transcript = ""
        self._last_response = ""
        self._interrupt_generation = 0
        self._pending_voice_actions: dict[str, VoiceIntent] = {}
        self._stt_cache: dict[str, tuple[type[Any], Any]] = {}
        self._detector = OpenWakeWordDetector(
            phrases=self.settings.wake_phrases,
            sensitivity=self.settings.wake_sensitivity,
        )

    def release_idle_models(self, *, force: bool = False, max_idle_seconds: float = 120.0) -> int:
        """Unload cached STT models when idle or during low-RAM reclamation cleanly."""
        unloaded = 0
        now = time.monotonic()
        with self._lock:
            for key, (_cls, inst) in list(self._stt_cache.items()):
                last_used = float(getattr(inst, "_last_used_at", 0.0) or 0.0)
                if force or (last_used > 0 and (now - last_used) >= max(5.0, float(max_idle_seconds))):
                    fn = getattr(inst, "unload_model", None)
                    if callable(fn) and fn():
                        unloaded += 1
                    if force:
                        self._stt_cache.pop(key, None)
        return unloaded

    def shutdown(self) -> None:
        """Stop bounded background voice worker and free cached STT models during teardown."""
        self._worker.stop()
        self.release_idle_models(force=True)

    def _load_settings(self) -> None:
        if not self._settings_path.is_file():
            return
        try:
            data = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        if "wake_word_enabled" in data:
            self.settings.wake_word_enabled = bool(data["wake_word_enabled"])
        if "voice_enabled" in data:
            self.settings.voice_enabled = bool(data["voice_enabled"])
        if isinstance(data.get("wake_phrases"), list) and data["wake_phrases"]:
            self.settings.wake_phrases = [
                str(p).strip().lower() for p in data["wake_phrases"] if str(p).strip()
            ]
        if "wake_sensitivity" in data:
            self.settings.wake_sensitivity = max(0.05, min(0.99, float(data["wake_sensitivity"])))
        if data.get("stt_backend"):
            self.settings.stt_backend = str(data["stt_backend"])
        if data.get("tts_backend"):
            self.settings.tts_backend = str(data["tts_backend"])
        if data.get("voice"):
            self.settings.voice = str(data["voice"])
        if "speed" in data:
            self.settings.speed = max(0.5, min(2.0, float(data["speed"])))
        if "volume" in data:
            self.settings.volume = max(0.0, min(1.5, float(data["volume"])))
        if "pause_seconds" in data:
            self.settings.pause_seconds = max(0.0, min(1.5, float(data["pause_seconds"])))
        if data.get("input_device"):
            self.settings.input_device = str(data["input_device"])
        if data.get("output_device"):
            self.settings.output_device = str(data["output_device"])
        if "push_to_talk" in data:
            self.settings.push_to_talk = bool(data["push_to_talk"])
        if "vad_enabled" in data:
            self.settings.vad_enabled = bool(data["vad_enabled"])
        if "vad_threshold" in data:
            self.settings.vad_threshold = max(0.001, min(0.5, float(data["vad_threshold"])))
        if "noise_floor_rms" in data:
            self.settings.noise_floor_rms = max(0.0, min(0.5, float(data["noise_floor_rms"])))
        if "follow_up_window_seconds" in data:
            self.settings.follow_up_window_seconds = max(
                0.0, min(120.0, float(data["follow_up_window_seconds"]))
            )
        if "barge_in_enabled" in data:
            self.settings.barge_in_enabled = bool(data["barge_in_enabled"])
        if "speak_responses" in data:
            self.settings.speak_responses = bool(data["speak_responses"])
        if "speak_notifications" in data:
            self.settings.speak_notifications = bool(data["speak_notifications"])
        if "continuous_recording" in data:
            self.settings.continuous_recording = bool(data["continuous_recording"])
        if "store_conversations" in data:
            self.settings.store_conversations = bool(data["store_conversations"])

    def _persist_settings(self) -> None:
        self._home.mkdir(parents=True, exist_ok=True)
        self._settings_path.write_text(
            json.dumps(asdict(self.settings), indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def _emit(self, event_name: str, extra: dict[str, Any] | None = None) -> None:
        if self._bus is not None:
            self._bus.publish(
                EventType.VOICE_EVENT,
                {
                    "event": event_name,
                    "state": self._state,
                    "follow_up_active": self.is_follow_up_active(),
                    **(extra or {}),
                },
            )

    def _list_scheduled_tasks(self) -> list[dict[str, Any]]:
        if self._scheduler is None:
            return []
        store = getattr(self._scheduler, "store", None)
        if store is not None and callable(getattr(store, "list_tasks", None)):
            return list(store.list_tasks())
        if callable(getattr(self._scheduler, "list_tasks", None)):
            return list(self._scheduler.list_tasks())
        return []

    def is_follow_up_active(self) -> bool:
        with self._lock:
            return self._follow_up_until > time.time()

    def update_settings(self, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            if "voice_enabled" in kwargs and kwargs["voice_enabled"] is not None:
                self.settings.voice_enabled = bool(kwargs["voice_enabled"])
                if not self.settings.voice_enabled:
                    self._state = "disabled"
                    self._worker.stop()
                elif self._state == "disabled":
                    self._state = "idle"
            if "wake_word_enabled" in kwargs and kwargs["wake_word_enabled"] is not None:
                self.settings.wake_word_enabled = bool(kwargs["wake_word_enabled"])
            if kwargs.get("wake_phrases"):
                self.settings.wake_phrases = [
                    str(p).strip().lower() for p in kwargs["wake_phrases"] if str(p).strip()
                ]
            if kwargs.get("wake_sensitivity") is not None:
                self.settings.wake_sensitivity = max(0.05, min(0.99, float(kwargs["wake_sensitivity"])))
            if kwargs.get("stt_backend"):
                self.settings.stt_backend = str(kwargs["stt_backend"])
            if kwargs.get("tts_backend"):
                self.settings.tts_backend = str(kwargs["tts_backend"])
            if kwargs.get("voice"):
                self.settings.voice = str(kwargs["voice"])
            if kwargs.get("speed") is not None:
                self.settings.speed = max(0.5, min(2.0, float(kwargs["speed"])))
            if kwargs.get("volume") is not None:
                self.settings.volume = max(0.0, min(1.5, float(kwargs["volume"])))
            if kwargs.get("pause_seconds") is not None:
                self.settings.pause_seconds = max(0.0, min(1.5, float(kwargs["pause_seconds"])))
            if kwargs.get("input_device") is not None:
                self.settings.input_device = str(kwargs["input_device"])
            if kwargs.get("output_device") is not None:
                self.settings.output_device = str(kwargs["output_device"])
            if "push_to_talk" in kwargs and kwargs["push_to_talk"] is not None:
                self.settings.push_to_talk = bool(kwargs["push_to_talk"])
            if "vad_enabled" in kwargs and kwargs["vad_enabled"] is not None:
                self.settings.vad_enabled = bool(kwargs["vad_enabled"])
            if kwargs.get("vad_threshold") is not None:
                self.settings.vad_threshold = max(0.001, min(0.5, float(kwargs["vad_threshold"])))
            if kwargs.get("noise_floor_rms") is not None:
                self.settings.noise_floor_rms = max(0.0, min(0.5, float(kwargs["noise_floor_rms"])))
            if kwargs.get("follow_up_window_seconds") is not None:
                self.settings.follow_up_window_seconds = max(
                    0.0, min(120.0, float(kwargs["follow_up_window_seconds"]))
                )
            if "barge_in_enabled" in kwargs and kwargs["barge_in_enabled"] is not None:
                self.settings.barge_in_enabled = bool(kwargs["barge_in_enabled"])
            if "speak_responses" in kwargs and kwargs["speak_responses"] is not None:
                self.settings.speak_responses = bool(kwargs["speak_responses"])
            if "speak_notifications" in kwargs and kwargs["speak_notifications"] is not None:
                self.settings.speak_notifications = bool(kwargs["speak_notifications"])
            if "continuous_recording" in kwargs and kwargs["continuous_recording"] is not None:
                self.settings.continuous_recording = bool(kwargs["continuous_recording"])
            if "store_conversations" in kwargs and kwargs["store_conversations"] is not None:
                self.settings.store_conversations = bool(kwargs["store_conversations"])
                if not self.settings.store_conversations:
                    self._last_transcript = ""
            self._detector = OpenWakeWordDetector(
                phrases=self.settings.wake_phrases,
                sensitivity=self.settings.wake_sensitivity,
            )
            self._persist_settings()
            self._emit("settings_updated")
            return self.status()

    def list_devices(self) -> dict[str, Any]:
        """Enumerate Windows-compatible microphone and speaker interfaces cleanly."""
        devices = list_audio_devices()
        return {
            **devices,
            "selected_input_device": self.settings.input_device,
            "selected_output_device": self.settings.output_device,
        }

    def calibrate_microphone(self, audio_bytes: bytes) -> dict[str, Any]:
        """Measure ambient microphone noise floor and persist a clean VAD threshold."""
        self._worker.validate_audio_size(audio_bytes)
        cal = calibrate_microphone_noise(audio_bytes)
        with self._lock:
            self.settings.noise_floor_rms = cal["noise_floor_rms"]
            self.settings.vad_threshold = cal["recommended_vad_threshold"]
            self._persist_settings()
        self._emit("microphone_calibrated", cal)
        return {**cal, "settings": asdict(self.settings)}

    def service_control(self, action: str) -> dict[str, Any]:
        """Start, stop, or inspect the bounded background voice processing worker."""
        act = action.strip().lower()
        if act == "start":
            if not self.settings.voice_enabled:
                return {"ok": False, "reason": "voice_disabled", "worker": self._worker.stats()}
            self._worker.start()
        elif act == "stop":
            self._worker.stop()
        return {"ok": True, "action": act, "worker": self._worker.stats()}

    def set_detector_scorer(self, scorer: Any) -> None:
        """Attach a custom audio frame scorer onto OpenWakeWordDetector."""
        with self._lock:
            self._detector = OpenWakeWordDetector(
                phrases=self.settings.wake_phrases,
                sensitivity=self.settings.wake_sensitivity,
                scorer=scorer,
            )

    def wake(self, *, phrase: str | None = None, audio_bytes: bytes | None = None) -> dict[str, Any]:
        """Trigger or validate wake-word activation and open the listening window."""
        with self._lock:
            if not self.settings.voice_enabled:
                return {
                    "detected": False,
                    "phrase": "",
                    "score": 0.0,
                    "engine": "disabled",
                    "state": "disabled",
                    "follow_up_until": 0.0,
                }
            if audio_bytes is not None:
                res = self._detector.detect_audio(audio_bytes)
            else:
                res = self._detector.detect_text(phrase or self.settings.wake_phrases[0])

            if res.detected:
                if self.settings.barge_in_enabled and self._state == "speaking":
                    self._interrupt_generation += 1
                self._state = "listening"
                self._last_wake_at = time.time()
                self._follow_up_until = self._last_wake_at + self.settings.follow_up_window_seconds
                self._emit("wake_detected", {"phrase": res.phrase, "score": res.score, "engine": res.engine})
            return {
                "detected": res.detected,
                "phrase": res.phrase,
                "score": res.score,
                "engine": res.engine,
                "state": self._state,
                "follow_up_until": self._follow_up_until,
            }

    def interrupt(self) -> dict[str, Any]:
        """Immediately stop ongoing voice speech synthesis/playback (voice barge-in)."""
        with self._lock:
            self._interrupt_generation += 1
            prev_state = self._state
            self._state = "listening"
            self._follow_up_until = time.time() + self.settings.follow_up_window_seconds
            self._emit(
                "barge_in_interrupted",
                {"previous_state": prev_state, "generation": self._interrupt_generation},
            )
            return {
                "interrupted": True,
                "previous_state": prev_state,
                "state": self._state,
                "generation": self._interrupt_generation,
            }

    def synthesize_speech(
        self,
        text: str,
        *,
        backend: str | None = None,
        voice: str | None = None,
        speed: float | None = None,
        volume: float | None = None,
        pause_seconds: float | None = None,
        fallback_to_local: bool = True,
    ) -> dict[str, Any]:
        """Synthesize spoken audio cleanly via Piper or fallback offline WAV generator."""
        if not self.settings.voice_enabled:
            return {
                "audio_base64": "",
                "byte_length": 0,
                "backend": "disabled",
                "voice": self.settings.voice,
                "speed": self.settings.speed,
                "interrupted": False,
                "skipped": "voice_disabled",
            }
        target_backend = (backend or self.settings.tts_backend or "piper").strip()
        if (
            self._connectivity is not None
            and self._connectivity.offline_only
            and target_backend in _CLOUD_SPEECH_BACKENDS
        ):
            raise OfflineModeError(f"Cloud TTS backend '{target_backend}' is blocked in offline-only mode.")

        with self._lock:
            gen_before = self._interrupt_generation
            self._state = "speaking"

        chosen_voice = voice or self.settings.voice
        chosen_speed = speed if speed is not None else self.settings.speed
        chosen_volume = volume if volume is not None else self.settings.volume
        chosen_pause = pause_seconds if pause_seconds is not None else self.settings.pause_seconds
        used_backend = target_backend
        audio_bytes = b""

        try:
            if TTSRegistry.contains(target_backend):
                cls = TTSRegistry.get(target_backend)
                adapter = cls(credentials=self._credentials)
                if target_backend == "piper":
                    audio_bytes = adapter.synthesize(
                        text,
                        voice=chosen_voice,
                        speed=chosen_speed,
                        volume=chosen_volume,
                        sentence_pause_seconds=chosen_pause,
                    )
                else:
                    audio_bytes = _scale_wav_volume(
                        adapter.synthesize(text, voice=chosen_voice, speed=chosen_speed),
                        chosen_volume,
                    )
            else:
                raise RuntimeError(f"Unknown TTS backend: {target_backend}")
        except RuntimeError:
            if not fallback_to_local or target_backend == "local" or not TTSRegistry.contains("local"):
                with self._lock:
                    self._state = "idle"
                raise
            used_backend = "local"
            audio_bytes = _scale_wav_volume(
                TTSRegistry.get("local")(credentials=self._credentials).synthesize(
                    text, voice=chosen_voice, speed=chosen_speed
                ),
                chosen_volume,
            )

        with self._lock:
            interrupted = self._interrupt_generation != gen_before
            if not interrupted:
                self._state = "follow_up" if self.settings.follow_up_window_seconds > 0 else "idle"
                self._follow_up_until = time.time() + self.settings.follow_up_window_seconds

        return {
            "audio_base64": "" if interrupted else base64.b64encode(audio_bytes).decode("ascii"),
            "byte_length": 0 if interrupted else len(audio_bytes),
            "backend": used_backend,
            "voice": chosen_voice,
            "speed": chosen_speed,
            "interrupted": interrupted,
        }

    def synthesize_speech_chunks(
        self,
        text: str,
        *,
        backend: str | None = None,
        voice: str | None = None,
        speed: float | None = None,
    ) -> list[dict[str, Any]]:
        """Synthesize spoken audio incrementally per sentence for immediate first-audio playback."""
        raw_parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
        if not raw_parts:
            return []
        chunks: list[dict[str, Any]] = []
        for idx, part in enumerate(raw_parts):
            res = self.synthesize_speech(part, backend=backend, voice=voice, speed=speed)
            res["chunk_index"] = idx
            res["total_chunks"] = len(raw_parts)
            res["text"] = part
            chunks.append(res)
            if res.get("interrupted"):
                break
        return chunks

    def _queue_confirmation(self, intent: VoiceIntent) -> dict[str, Any]:
        if self._approvals is not None:
            req = self._approvals.request_approval(
                action_type=f"voice:{intent.intent}",
                description=intent.summary,
                payload={"query": intent.query, "route": intent.route},
                permission_key=f"voice:{intent.intent}:{int(time.time() * 1000)}",
            )
            approval_id = str(req["id"])
        else:
            approval_id = f"vconf_{int(time.time() * 1000)}"
        self._pending_voice_actions[approval_id] = intent
        if self._bus is not None:
            self._bus.publish(
                EventType.APPROVAL_REQUIRED,
                {"request_id": approval_id, "source": "voice", "summary": intent.summary},
            )
        return {
            "requires_confirmation": True,
            "approval_id": approval_id,
            "response": (
                f"Confirmation required before proceeding ({intent.summary}). "
                f"Say 'confirm {approval_id}' or approve in Jarvis."
            ),
        }

    def confirm_action(self, approval_id: str = "", *, approved: bool = True) -> dict[str, Any]:
        """Resolve a pending confirmation-gated voice command explicitly."""
        with self._lock:
            target_id = approval_id.strip()
            if not target_id and self._pending_voice_actions:
                target_id = next(reversed(self._pending_voice_actions))
            intent = self._pending_voice_actions.pop(target_id, None)

        if not target_id or intent is None:
            return {"resolved": False, "response": "No matching pending voice confirmation was found."}

        if self._approvals is not None:
            self._approvals.resolve(target_id, approve=approved, notes="Resolved via voice command")

        if not approved:
            return {
                "resolved": True,
                "approved": False,
                "approval_id": target_id,
                "response": "Action cancelled.",
            }

        if intent.intent == "security_research_start":
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "ui_action": {"type": "navigate", "route": "/security"},
                "response": (
                    "Confirmed. Opening Jarvis Security research workspace cleanly so an authorized "
                    "target scope can run."
                ),
            }

        if intent.intent == "knowledge_delete" and self._knowledge is not None:
            kind = str(intent.plugin_args.get("kind") or "bookmark")
            target = str(intent.plugin_args.get("target") or "").strip()
            deleted_flag = False
            if kind in {"bookmark", "link"}:
                if target.startswith("lnk_"):
                    deleted_flag = self._knowledge.delete_bookmark(target)
                else:
                    matches = self._knowledge.search(target, limit=1).get("bookmarks", [])
                    if matches:
                        deleted_flag = self._knowledge.delete_bookmark(matches[0]["id"])
            elif kind in {"memory", "note"}:
                if target.startswith("mem_"):
                    deleted_flag = self._knowledge.delete_memory(target)
                else:
                    matches = self._knowledge.search(target, limit=1).get("memories", [])
                    if matches:
                        deleted_flag = self._knowledge.delete_memory(matches[0]["id"])
            elif kind == "document":
                res = self._knowledge.delete_document(target)
                deleted_flag = bool(res.get("deleted"))
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "deleted": deleted_flag,
                "response": (
                    f"Confirmed and deleted {kind} '{target}' along with its indexed chunks."
                    if deleted_flag
                    else f"Confirmed, though no matching {kind} '{target}' was found."
                ),
            }

        if intent.intent == "knowledge_bulk_move" and self._knowledge is not None:
            target_coll = str(intent.plugin_args.get("collection") or "general")
            all_bms = self._knowledge.list_bookmarks(limit=500)
            for bm in all_bms:
                self._knowledge.update_bookmark(bm["id"], collection=target_coll)
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "moved": len(all_bms),
                "response": f"Confirmed. Moved {len(all_bms)} bookmark(s) to collection '{target_coll}'.",
            }

        if intent.intent == "desktop_run_workflow" and self._desktop is not None:
            wid = str(intent.plugin_args.get("workflow_id") or "project_tests")
            try:
                res = self._desktop.run_workflow(wid, approved=True, approval_id=target_id)
                return {
                    "resolved": True,
                    "approved": True,
                    "approval_id": target_id,
                    "intent": intent.intent,
                    "workflow": res,
                    "response": (
                        f"Confirmed. Workflow '{wid}' finished with exit code {res.get('returncode')}."
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "resolved": True,
                    "approved": True,
                    "approval_id": target_id,
                    "intent": intent.intent,
                    "error": str(exc),
                    "response": f"Confirmed, but workflow blocked: {exc}",
                }

        if intent.intent == "desktop_screenshot" and self._desktop is not None:
            shot = self._desktop.capture_screenshot(approved=True, approval_id=target_id)
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "screenshot": shot,
                "response": f"Confirmed. Saved local screenshot to {shot.get('path')}.",
            }

        if intent.intent == "desktop_clipboard_read" and self._desktop is not None:
            clip = self._desktop.manage_clipboard(action="read", approved=True, approval_id=target_id)
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "clipboard": clip,
                "response": f"Confirmed. Clipboard contains {len(clip.get('content', ''))} character(s).",
            }

        if intent.intent == "personal_skill" and self._proactive is not None:
            skill_id = str(intent.plugin_args.get("skill_id") or "")
            res = self._proactive.run_personal_skill(skill_id, approved_id=target_id)
            return {
                "resolved": True,
                "approved": True,
                "approval_id": target_id,
                "intent": intent.intent,
                "skill_run": res,
                "response": (
                    f"Confirmed and executed personal skill '{res.get('skill', {}).get('name', skill_id)}'."
                    if res.get("ok")
                    else f"Skill execution finished with warning: {res.get('error', 'blocked')}"
                ),
            }

        return {
            "resolved": True,
            "approved": True,
            "approval_id": target_id,
            "intent": intent.intent,
            "response": f"Confirmed: {intent.summary}",
        }

    def process_transcript(
        self,
        transcript: str,
        *,
        require_wake: bool = False,
        speak: bool | None = None,
    ) -> dict[str, Any]:
        """Parse and safely execute or confirm a recognized voice command."""
        if not self.settings.voice_enabled:
            return {"ok": True, "ignored": True, "reason": "voice_disabled", "state": "disabled"}

        raw = transcript.strip()
        if not raw:
            return {"ok": False, "ignored": True, "reason": "empty_transcript", "state": self._state}

        with self._lock:
            wake_res = self._detector.detect_text(raw)
            follow_up_now = self.is_follow_up_active() or self._state in {"listening", "follow_up"}
            if (
                require_wake
                and self.settings.wake_word_enabled
                and not wake_res.detected
                and not follow_up_now
            ):
                return {"ok": True, "ignored": True, "reason": "wake_word_required", "state": self._state}
            if self.settings.barge_in_enabled and self._state == "speaking":
                self._interrupt_generation += 1
            self._state = "processing"
            self._last_transcript = raw if self.settings.store_conversations else ""

        intent = parse_voice_intent(raw, self.settings.wake_phrases)
        if intent.intent == "chat" and self._proactive is not None:
            matched_skill = self._proactive.match_enabled_skill(raw)
            if matched_skill is not None:
                intent = VoiceIntent(
                    intent="personal_skill",
                    summary=f"Run personal skill '{matched_skill['name']}'.",
                    route="/skills",
                    plugin_args={"skill_id": matched_skill["id"]},
                    sensitive=bool(matched_skill.get("requires_approval")),
                    requires_confirmation=False,
                )

        ui_action: dict[str, Any] | None = None
        data: dict[str, Any] = {}
        response_text = ""

        # Enforce plugin enabled guard whenever voice targets a specific plugin
        if intent.plugin_id and self._plugins is not None:
            plug_meta = self._plugins.get_plugin(intent.plugin_id)
            if plug_meta is not None and not plug_meta.get("enabled"):
                disabled_resp = (
                    f"Plugin '{plug_meta['name']}' is currently disabled. "
                    "Enable it in the Plugin Manager before invoking it by voice."
                )
                return {
                    "ok": False,
                    "ignored": False,
                    "transcript": raw,
                    "intent": intent.intent,
                    "blocked_reason": "plugin_disabled",
                    "plugin_id": intent.plugin_id,
                    "response": disabled_resp,
                    "data": {"plugin": plug_meta},
                    "audio": {},
                    "state": "idle",
                    "follow_up_active": self.is_follow_up_active(),
                }

        if intent.intent == "wake_ack":
            response_text = "Yes, I am listening. How may I assist you?"
        elif intent.intent == "greeting_ack":
            response_text = intent.summary
        elif intent.intent == "set_response_style":
            style_val = str(intent.plugin_args.get("style") or "normal")
            if self._connectivity is not None:
                data = self._connectivity.update_routing(response_style=style_val)
            elif self._config is not None:
                self._config.intelligence.response_style = style_val  # type: ignore[assignment]
                data = {"response_style": style_val}
            response_text = f"Understood. Switched Jarvis response style to {style_val}."
        elif intent.intent == "stop_speaking":
            data = self.interrupt()
            response_text = "Very well. Stopping speech."
            speak = False
        elif intent.intent == "blocked_shell":
            response_text = "Blocked: voice commands cannot run arbitrary shell instructions."
        elif intent.intent == "confirm_action":
            conf = self.confirm_action(intent.plugin_args.get("approval_id", ""), approved=True)
            ui_action = conf.get("ui_action")
            data = conf
            response_text = str(conf.get("response") or "")
        elif intent.intent == "deny_action":
            conf = self.confirm_action(intent.plugin_args.get("approval_id", ""), approved=False)
            data = conf
            response_text = str(conf.get("response") or "")
        elif intent.intent == "morning_briefing":
            task_count = len(self._list_scheduled_tasks())
            unread = (
                len(self._notifications.list_notifications(unread_only=True, limit=10))
                if self._notifications is not None
                else 0
            )
            mode = self._connectivity.effective_status() if self._connectivity is not None else "online"
            data = {"tasks": task_count, "unread_notifications": unread, "mode": mode}
            response_text = (
                f"Good morning. Jarvis systems are operating in {mode.replace('_', ' ')} mode "
                f"with {task_count} scheduled task(s) and {unread} unread notification(s)."
            )
        elif intent.intent == "system_performance":
            if self._plugins is not None:
                res = self._plugins.execute("system_info", {}, agent_id="voice_controller")
                info = res.get("result", {}) if isinstance(res, dict) else {}
            else:
                hw = self._hardware or detect_hardware()
                info = {
                    "cpu_cores": hw.cpu_count,
                    "ram_gb": hw.ram_gb,
                    "gpu_name": hw.gpu.name if hw.gpu else None,
                }
            live = detect_live_resources(include_gpu=bool(info.get("gpu_name")))
            data = {**info, **live}
            ram_free = live.get("ram_available_gb")
            ram_str = (
                f"{ram_free} of {info.get('ram_gb')} gigabytes free"
                if ram_free is not None
                else f"{info.get('ram_gb')} gigabytes total"
            )
            gpu_str = f"with {info['gpu_name']} ready" if info.get("gpu_name") else "on CPU"
            response_text = (
                f"Certainly. Your system has {info.get('cpu_cores', 0)} CPU cores, {ram_str}, "
                f"operating {gpu_str}."
            )
        elif intent.intent == "running_tasks":
            ui_action = {"type": "navigate", "route": "/tasks"}
            sched_tasks = self._list_scheduled_tasks()
            agents = self._agent_manager.list_agents() if self._agent_manager is not None else []
            running_agents = [a for a in agents if a.get("status") in {"running", "active"}]
            data = {"scheduled_tasks": sched_tasks, "running_agents": running_agents}
            response_text = (
                f"There are {len(sched_tasks)} scheduled task(s) and {len(running_agents)} "
                f"active background agent(s)."
            )
        elif intent.intent == "summarize_notes":
            notes_items: list[dict[str, Any]] = []
            if self._plugins is not None:
                try:
                    res = self._plugins.execute(
                        "local_notes_memory",
                        {"action": "list_notes", "limit": 6},
                        agent_id="voice_controller",
                    )
                    notes_items = list((res.get("result") or {}).get("items") or [])
                except Exception:  # noqa: BLE001
                    notes_items = []
            if not notes_items:
                data = {"notes_count": 0}
                response_text = "Your local notes store currently has no recorded entries to summarize."
            elif self._pipeline is not None:
                joined = "\n".join(f"- {n.get('content', '')[:200]}" for n in notes_items[:6])
                gen = self._pipeline.generate(
                    [
                        Message(
                            role=Role.SYSTEM,
                            content="Summarize these local notes concisely as a calm British AI assistant.",
                        ),
                        Message(role=Role.USER, content=joined),
                    ],
                    task_type="general",
                )
                response_text = str(gen.get("content") or "")
                data = {"notes_count": len(notes_items), "model": gen.get("model")}
            else:
                response_text = f"You have {len(notes_items)} saved local note(s)."
                data = {"notes_count": len(notes_items)}
        elif intent.intent in {"digital_twin_show", "digital_twin_ram", "digital_twin_agents"}:
            ui_action = {"type": "navigate", "route": "/digital-twin"}
            dt = getattr(self, "_digital_twin", None)
            if dt is not None:
                focus = (
                    "ram"
                    if intent.intent == "digital_twin_ram"
                    else "agents"
                    if intent.intent == "digital_twin_agents"
                    else "overview"
                )
                exp = dt.explain_for_voice(focus=focus)
                data = exp["snapshot"]
                response_text = exp["text"]
            else:
                response_text = "Digital Twin telemetry service is currently unavailable."
        elif intent.intent == "research_topic":
            ui_action = {"type": "navigate", "route": "/research"}
            rsvc = getattr(self, "_research", None)
            if rsvc is not None:
                try:
                    proj = rsvc.create_project(intent.query, run_now=True)
                    data = proj
                    response_text = (
                        f"Research project ready on '{proj['title']}' in {proj['mode']} mode "
                        f"with {len(proj.get('sources') or [])} citation(s). "
                        f"{proj.get('summary_text', '')}"
                    ).strip()
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Research execution encountered an error: {exc}"
            else:
                response_text = "Research Department service is currently unavailable."
        elif intent.intent == "research_report":
            ui_action = {"type": "navigate", "route": "/research"}
            rsvc = getattr(self, "_research", None)
            if rsvc is not None:
                projs = rsvc.list_projects(limit=1)
                if projs:
                    latest = projs[0]
                    data = latest
                    response_text = (
                        f"Prepared report '{latest['title']}' with {len(latest.get('facts') or [])} "
                        f"verified fact(s) and {len(latest.get('sources') or [])} source(s), "
                        "ready for Markdown or PDF export."
                    )
                else:
                    response_text = (
                        "Opening Research Department. Specify a topic first by saying "
                        "'Jarvis, research this topic'."
                    )
            else:
                response_text = "Research Department service is unavailable."
        elif intent.intent == "research_summarize":
            ui_action = {"type": "navigate", "route": "/research"}
            rsvc = getattr(self, "_research", None)
            if rsvc is not None:
                projs = rsvc.list_projects(limit=1)
                if projs:
                    latest = projs[0]
                    data = latest
                    response_text = (
                        f"Summary of your latest research '{latest['title']}': "
                        f"{latest.get('summary_text') or 'Report completed.'}"
                    )
                else:
                    response_text = "No previous research projects have been saved yet."
            else:
                response_text = "Research Department service is unavailable."
        elif intent.intent == "self_diagnostics":
            ui_action = {"type": "navigate", "route": "/monitor"}
            if self._diagnostics is not None:
                diag = self._diagnostics.run_check()
                data = diag
                ram = diag["checks"]["ram"]
                ollama_up = diag["checks"]["ollama"]["running"]
                mode_label = (
                    "offline-only"
                    if diag["offline_status"].get("offline_only")
                    else str(diag["offline_status"].get("status", "online"))
                )
                warn_cnt = len(diag["warnings"])
                response_text = (
                    f"Self-diagnostics complete: status is {diag['overall_status']} in {mode_label} mode. "
                    f"Backend and databases online, Ollama {'running' if ollama_up else 'standby'}, "
                    f"{ram.get('ram_available_gb', 'unknown')} gigabytes RAM free, "
                    f"with {warn_cnt} warning(s)."
                )
            else:
                response_text = "Self-diagnostics service is currently unavailable."
        elif intent.intent == "system_health":
            hw = self._hardware or detect_hardware()
            if self._config is not None:
                health = check_models_health(
                    config=self._config,
                    hardware=hw,
                    connectivity=self._connectivity,
                    credentials=self._credentials,
                    ollama_engine=getattr(self._pipeline, "_engines", {}).get("ollama")
                    if self._pipeline is not None
                    else None,
                )
                ollama_up = health["ollama"]["running"]
                asst = health["configured_models"]["assistant"]["model"]
                data = health
                response_text = (
                    f"System health nominal. Local Ollama engine is {'online' if ollama_up else 'standby'}, "
                    f"active model is {asst}, running on {hw.ram_gb} gigabytes RAM."
                )
            else:
                mode = self._connectivity.effective_status() if self._connectivity is not None else "online"
                data = {"mode": mode, "ram_gb": hw.ram_gb}
                response_text = f"System health nominal in {mode.replace('_', ' ')} mode."
        elif intent.intent == "mode_offline":
            if self._connectivity is not None:
                data = self._connectivity.set_offline_only(True)
            response_text = "Offline mode activated. All cloud requests and telemetry are now disabled."
        elif intent.intent == "mode_online":
            if self._connectivity is not None:
                data = self._connectivity.set_offline_only(False)
            response_text = "Online mode enabled."
        elif intent.intent == "switch_model":
            if (
                str(intent.model or "").startswith("google/")
                and self._connectivity
                and self._connectivity.offline_only
            ):
                response_text = (
                    "Cannot switch to cloud Gemini while strict offline-only mode is active. "
                    "Say 'activate online mode' first."
                )
            else:
                fallback_default = (
                    self._config.intelligence.fallback_model if self._config is not None else "qwen2.5:3b"
                )
                target_model = intent.model or fallback_default
                if self._connectivity is not None:
                    if target_model == "__fallback_local__":
                        target_model = self._connectivity.status_snapshot().get(
                            "fallback_model", fallback_default
                        )
                    data = self._connectivity.update_mode_settings(default_model=target_model)
                response_text = f"Very well. Switched active model to {target_model}."
        elif intent.intent == "security_findings":
            ui_action = {"type": "navigate", "route": "/security"}
            if self._security is not None:
                summary = self._security.store.summary()
                data = {"summary": summary}
                response_text = (
                    f"Jarvis Security has {summary['findings']} recorded finding(s) across "
                    f"{summary['engagements']} engagement(s). Opening the Security dashboard."
                )
            else:
                response_text = "Opening your Jarvis Security findings overview."
        elif intent.intent == "read_notifications":
            ui_action = {"type": "navigate", "route": "/notifications"}
            if self._notifications is not None:
                items = self._notifications.list_notifications(unread_only=True, limit=5)
                data = {"notifications": items}
                response_text = (
                    f"You have {len(items)} unread notifications."
                    if items
                    else "You have no unread notifications."
                )
            else:
                response_text = "Opening your notification center."
        elif intent.intent == "run_plugin" and intent.plugin_id:
            if self._plugins is not None:
                res = self._plugins.execute(intent.plugin_id, intent.plugin_args, agent_id="voice_controller")
                data = res
                summary_json = json.dumps(res.get("result", {}), default=str)[:200]
                response_text = f"Executed plugin {intent.plugin_id}: {summary_json}"
            else:
                response_text = f"Plugin '{intent.plugin_id}' requested."
        elif intent.intent == "navigate":
            ui_action = {"type": "navigate", "route": intent.route or "/"}
            response_text = intent.summary
        elif intent.intent == "clarify":
            response_text = intent.query or "Could you clarify what you would like me to do?"
            if intent.route:
                ui_action = {"type": "navigate", "route": intent.route}
        elif intent.intent == "personal_skill" and self._proactive is not None:
            sid = str(intent.plugin_args.get("skill_id") or "")
            ui_action = {"type": "navigate", "route": "/skills"}
            run_res = self._proactive.run_personal_skill(sid)
            data = run_res
            if run_res.get("approval_required") and run_res.get("approval_id"):
                aid = str(run_res["approval_id"])
                self._pending_voice_actions[aid] = intent
                response_text = (
                    f"Confirmation required before running sensitive steps in '{intent.summary}'. "
                    f"Say 'confirm {aid}' or approve in Jarvis."
                )
            elif run_res.get("ok"):
                response_text = f"Executed personal workflow '{run_res.get('skill', {}).get('name', sid)}'."
            else:
                response_text = f"Skill execution encountered an issue: {run_res.get('error', 'failed')}."
        elif intent.intent == "plugin_pdf_summarize" and self._plugins is not None:
            ui_action = {"type": "navigate", "route": "/plugins"}
            try:
                res = self._plugins.execute("pdf_reader", intent.plugin_args, agent_id="voice_controller")
                data = res
                response_text = str(res.get("result", {}).get("summary") or "PDF summarized cleanly.")
            except Exception as exc:  # noqa: BLE001
                response_text = f"Could not summarize PDF: {exc}"
        elif intent.intent == "plugin_coding_diagnose" and self._plugins is not None:
            ui_action = {"type": "navigate", "route": "/plugins"}
            try:
                res = self._plugins.execute(
                    "coding_assistant", intent.plugin_args, agent_id="voice_controller"
                )
                data = res
                response_text = str(res.get("result", {}).get("analysis") or "Diagnosis complete.")
            except Exception as exc:  # noqa: BLE001
                response_text = f"Could not diagnose error: {exc}"
        elif intent.intent == "plugin_whatsapp_notify":
            ui_action = {"type": "navigate", "route": "/notifications"}
            if self._plugins is not None:
                pmeta = self._plugins.get_plugin("whatsapp_notifications") or {}
                conn = pmeta.get("connection_status") or {}
                if not pmeta.get("enabled") or not conn.get("configured"):
                    data = {"connection_status": conn}
                    response_text = (
                        "WhatsApp Notifications requires Meta WhatsApp Business credentials "
                        "and connection verification before enabling alerts."
                    )
                else:
                    if self._notifications is not None:
                        self._notifications.update_settings(whatsapp_enabled=True)
                    response_text = "WhatsApp task-completion notifications enabled."
            else:
                response_text = "WhatsApp notification settings opened."
        elif intent.intent == "knowledge_save_link":
            ui_action = {"type": "navigate", "route": "/knowledge"}
            url = str(intent.plugin_args.get("url") or "").strip()
            coll = str(intent.plugin_args.get("collection") or "general").strip()
            if not url:
                response_text = (
                    f"Opening Knowledge Base bookmarks ({coll}). Speak or paste the exact URL to save it."
                )
            elif self._knowledge is not None:
                try:
                    res = self._knowledge.save_bookmark(url, collection=coll, fetch=False)
                    bm = res["bookmark"]
                    data = res
                    if res.get("duplicate"):
                        response_text = (
                            f"That link ({bm['domain']}) is already in your '{bm['collection']}' bookmarks."
                        )
                    else:
                        response_text = f"Saved {bm['original_url']} to your '{bm['collection']}' bookmarks."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Could not save that link safely: {exc}"
            else:
                response_text = "Knowledge service is unavailable for saving links."
        elif intent.intent == "knowledge_save_note":
            ui_action = {"type": "navigate", "route": "/knowledge"}
            project = str(intent.plugin_args.get("project") or "").strip()
            content = str(intent.plugin_args.get("content") or "").strip()
            if not content:
                response_text = "What content would you like me to save in your local note?"
            elif self._knowledge is not None:
                try:
                    mem = self._knowledge.create_memory(
                        content=content,
                        category="project_knowledge" if project else "note",
                        project=project,
                        source="voice",
                    )
                    data = {"memory": mem}
                    proj_note = f" under project {project}" if project else ""
                    response_text = f"Saved your local note{proj_note}."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Unable to save note: {exc}"
            else:
                response_text = "Knowledge service unavailable."
        elif intent.intent in {"knowledge_find_links", "knowledge_search"}:
            ui_action = {"type": "navigate", "route": "/knowledge"}
            if intent.plugin_id == "knowledge_base" and self._plugins is not None:
                res = self._plugins.execute(
                    "knowledge_base",
                    {"action": "answer", "query": intent.query},
                    agent_id="voice_controller",
                ).get("result", {})
                data = res
                bms = res.get("bookmarks", [])
                hits = res.get("hits", [])
                mems = res.get("memories", [])
                if bms:
                    top = bms[0]
                    response_text = (
                        f"Found {len(bms)} saved link(s) for '{intent.query}'. "
                        f"Top match: {top['title']} ({top['original_url']})."
                    )
                elif hits or mems:
                    response_text = (
                        f"Found {len(hits)} document match(es) and {len(mems)} personal memory "
                        f"entries matching '{intent.query}'."
                    )
                else:
                    response_text = f"No saved links or indexed entries matched '{intent.query}'."
            elif self._knowledge is not None:
                res = self._knowledge.answer_question(intent.query)
                data = res
                bms = res.get("bookmarks", [])
                hits = res.get("hits", [])
                mems = res.get("memories", [])
                if bms:
                    top = bms[0]
                    response_text = (
                        f"Found {len(bms)} saved link(s) for '{intent.query}'. "
                        f"Top match: {top['title']} ({top['original_url']})."
                    )
                elif hits or mems:
                    response_text = (
                        f"Found {len(hits)} document match(es) and {len(mems)} personal memory "
                        f"entries matching '{intent.query}'."
                    )
                else:
                    response_text = f"No saved links or indexed entries matched '{intent.query}'."
            else:
                response_text = "Knowledge search service unavailable."
        elif intent.intent == "knowledge_open_last_link":
            if self._knowledge is not None:
                bms = self._knowledge.list_bookmarks(sort_by="saved_at", limit=1)
                if bms:
                    latest = self._knowledge.update_bookmark(bms[0]["id"], mark_visited=True)
                    data = {"bookmark": latest, "original_url": latest["original_url"]}
                    ui_action = {"type": "open_url", "url": latest["original_url"], "route": "/knowledge"}
                    response_text = (
                        f"Opening your last saved link: {latest['title']} ({latest['original_url']})."
                    )
                else:
                    ui_action = {"type": "navigate", "route": "/knowledge"}
                    response_text = "You have no saved research references yet."
            else:
                response_text = "Knowledge service unavailable."
        elif intent.intent == "knowledge_summarize_article":
            if self._knowledge is not None:
                candidates = (
                    self._knowledge.search(intent.query, limit=3).get("bookmarks", [])
                    if intent.query
                    else self._knowledge.list_bookmarks(limit=5)
                )
                target_bm = next(
                    (b for b in candidates if b.get("extracted_text") or b.get("description")),
                    candidates[0] if candidates else None,
                )
                if target_bm is None:
                    response_text = "No saved articles were found in your local knowledge library."
                else:
                    excerpt = (
                        target_bm.get("extracted_text") or target_bm.get("description") or target_bm["title"]
                    )
                    data = {"bookmark": target_bm}
                    if self._pipeline is not None and len(excerpt) > 80:
                        try:
                            gen = self._pipeline.generate(
                                [
                                    Message(
                                        role=Role.SYSTEM,
                                        content=(
                                            "Summarize this locally stored web article concisely as Jarvis."
                                        ),
                                    ),
                                    Message(
                                        role=Role.USER,
                                        content=f"Title: {target_bm['title']}\n\n{excerpt[:3000]}",
                                    ),
                                ],
                                task_type="voice",
                            )
                            response_text = str(gen.get("content") or "") or excerpt[:240]
                        except Exception:  # noqa: BLE001
                            response_text = f"Summary of {target_bm['title']}: {excerpt[:240]}"
                    else:
                        response_text = f"Saved article {target_bm['title']}: {excerpt[:240]}"
            else:
                response_text = "Knowledge service unavailable."
        elif intent.intent == "desktop_emergency_stop":
            ui_action = {"type": "navigate", "route": "/monitor"}
            if self._desktop is not None:
                data = self._desktop.trigger_emergency_stop("Voice command emergency stop")
                response_text = "Emergency stop activated. All desktop integrations are now locked."
            else:
                response_text = "Desktop emergency stop signal noted."
        elif intent.intent == "desktop_gpu_usage":
            ui_action = {"type": "navigate", "route": "/monitor"}
            if self._desktop is not None:
                metrics = self._desktop.system_metrics()
                data = metrics
                gpu = metrics.get("gpu")
                if gpu:
                    response_text = (
                        f"{gpu['name']} detected: {gpu.get('utilization_pct') or 0}% utilization, "
                        f"{gpu.get('vram_used_gb') or 0} of {gpu['vram_total_gb']} gigabytes VRAM used."
                    )
                else:
                    response_text = "No dedicated GPU was reported on this host."
            else:
                response_text = "Desktop hardware metrics unavailable."
        elif intent.intent == "desktop_ram_available":
            ui_action = {"type": "navigate", "route": "/monitor"}
            if self._desktop is not None:
                metrics = self._desktop.system_metrics()
                data = metrics
                avail = metrics.get("ram_available_gb")
                tot = metrics.get("ram_total_gb")
                response_text = (
                    f"{avail} gigabytes of RAM available out of {tot} gigabytes total "
                    f"({metrics.get('memory_load_pct') or 0}% in use)."
                    if avail is not None
                    else f"Total physical RAM is {tot} gigabytes."
                )
            else:
                response_text = "RAM metrics unavailable."
        elif intent.intent == "desktop_open_app":
            if self._desktop is not None:
                try:
                    data = self._desktop.open_app(str(intent.plugin_args.get("app") or ""))
                    response_text = f"Opening {data['app']} cleanly."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Unable to open application: {exc}"
            else:
                response_text = "Desktop service unavailable."
        elif intent.intent == "desktop_open_path":
            if self._desktop is not None:
                try:
                    data = self._desktop.open_path(str(intent.plugin_args.get("path") or ""))
                    response_text = f"Opened {data['path']}."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Could not open path safely: {exc}"
            else:
                response_text = "Desktop service unavailable."
        elif intent.intent == "desktop_open_website":
            if self._desktop is not None:
                try:
                    data = self._desktop.open_website(str(intent.plugin_args.get("site") or ""))
                    ui_action = {"type": "open_url", "url": data["url"]}
                    response_text = f"Opening configured website {data['url']}."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Could not open website: {exc}"
            else:
                response_text = "Desktop service unavailable."
        elif intent.intent == "desktop_find_file":
            ui_action = {"type": "navigate", "route": "/monitor"}
            if self._desktop is not None:
                try:
                    matches = self._desktop.search_directories(
                        str(intent.plugin_args.get("query") or ""),
                        extension=str(intent.plugin_args.get("extension") or ""),
                        limit=5,
                        sort_by="mtime",
                    )
                    data = {"matches": matches}
                    if matches:
                        top = matches[0]
                        response_text = (
                            f"Found {len(matches)} matching file(s). Latest: {top['name']} ({top['path']})."
                        )
                    else:
                        response_text = "No matching files were found inside authorized directories."
                except Exception as exc:  # noqa: BLE001
                    response_text = f"Directory search blocked: {exc}"
            else:
                response_text = "Desktop service unavailable."
        elif intent.requires_confirmation:
            data = self._queue_confirmation(intent)
            response_text = str(data["response"])
        elif intent.intent == "coding_analysis":
            if self._pipeline is not None:
                res = self._pipeline.generate(
                    [
                        Message(
                            role=Role.USER,
                            content=f"Provide a safe high-level repository overview: {intent.query}",
                        )
                    ],
                    task_type="coding",
                )
                response_text = str(res.get("content") or "")
                data = {"model": res.get("model"), "engine": res.get("engine")}
            else:
                response_text = "Coding analysis request prepared."
        else:
            if self._pipeline is not None:
                res = self._pipeline.generate(
                    [
                        Message(
                            role=Role.SYSTEM,
                            content=(
                                "You are Jarvis, a calm, intelligent British personal AI assistant. "
                                "Keep spoken replies concise, articulate, and helpful."
                            ),
                        ),
                        Message(role=Role.USER, content=intent.query or raw),
                    ],
                    task_type="voice",
                )
                response_text = str(res.get("content") or "")
                data = {
                    "model": res.get("model"),
                    "engine": res.get("engine"),
                    "fallback_used": bool(res.get("fallback_used", False)),
                }
            else:
                response_text = f"Heard: {intent.query or raw}"

        self._last_response = response_text if self.settings.store_conversations else ""
        should_speak = self.settings.speak_responses if speak is None else bool(speak)
        audio_payload: dict[str, Any] = {}
        if should_speak and response_text and self.settings.voice_enabled:
            try:
                audio_payload = self.synthesize_speech(response_text, fallback_to_local=True)
            except Exception as exc:  # noqa: BLE001
                audio_payload = {"tts_error": str(exc)}

        with self._lock:
            self._state = "follow_up" if self.settings.follow_up_window_seconds > 0 else "idle"
            self._follow_up_until = time.time() + self.settings.follow_up_window_seconds

        self._emit("command_processed", {"intent": intent.intent, "sensitive": intent.sensitive})
        return {
            "ok": True,
            "ignored": False,
            "transcript": raw,
            "intent": intent.intent,
            "sensitive": intent.sensitive,
            "requires_confirmation": intent.requires_confirmation,
            "blocked_reason": intent.blocked_reason,
            "ui_action": ui_action,
            "response": response_text,
            "data": data,
            "audio": audio_payload,
            "state": self._state,
            "follow_up_active": self.is_follow_up_active(),
        }

    def process_audio(
        self,
        audio_bytes: bytes,
        *,
        stt_backend: str | None = None,
        require_wake: bool = True,
        speak: bool | None = None,
        bypass_vad: bool = False,
    ) -> dict[str, Any]:
        """Run bounded background STT transcription (with VAD & resource limits) and execute safely."""
        if not self.settings.voice_enabled:
            return {"ok": True, "ignored": True, "reason": "voice_disabled", "state": "disabled"}

        self._worker.validate_audio_size(audio_bytes)
        backend_key = (stt_backend or self.settings.stt_backend or "faster_whisper").strip()
        if (
            self._connectivity is not None
            and self._connectivity.offline_only
            and backend_key in _CLOUD_SPEECH_BACKENDS
        ):
            raise OfflineModeError(f"Cloud STT backend '{backend_key}' is blocked in offline-only mode.")

        if self.settings.vad_enabled and not bypass_vad:
            speech_detected, vad_stats = detect_voice_activity(
                audio_bytes, vad_threshold=self.settings.vad_threshold
            )
            if not speech_detected:
                return {
                    "ok": True,
                    "ignored": True,
                    "reason": "silence_vad",
                    "vad": vad_stats,
                    "state": self._state,
                }

        if require_wake and self.settings.wake_word_enabled and not self.is_follow_up_active():
            if self._state != "listening":
                wake_res = self._detector.detect_audio(audio_bytes)
                if wake_res.detected:
                    self._state = "listening"
                    self._last_wake_at = time.time()
                    self._follow_up_until = self._last_wake_at + self.settings.follow_up_window_seconds
                    self._emit(
                        "wake_detected",
                        {"phrase": wake_res.phrase, "score": wake_res.score, "engine": wake_res.engine},
                    )

        if not SpeechRegistry.contains(backend_key):
            raise RuntimeError(f"Unknown STT backend: {backend_key}")

        def _bg_job() -> dict[str, Any]:
            stt_cls = SpeechRegistry.get(backend_key)
            with self._lock:
                cached = self._stt_cache.get(backend_key)
                if cached is not None and cached[0] is stt_cls:
                    stt = cached[1]
                else:
                    stt = stt_cls(credentials=self._credentials)
                    self._stt_cache[backend_key] = (stt_cls, stt)
            stt_out = stt.transcribe(audio_bytes)
            text = str(stt_out.get("text") or "").strip()
            cmd_res = self.process_transcript(text, require_wake=require_wake, speak=speak)
            return {**cmd_res, "stt": stt_out}

        return self._worker.submit(_bg_job)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": "disabled" if not self.settings.voice_enabled else self._state,
                "follow_up_active": self.is_follow_up_active(),
                "follow_up_until": self._follow_up_until,
                "last_wake_at": self._last_wake_at,
                "last_transcript": self._last_transcript if self.settings.store_conversations else "",
                "last_response": self._last_response if self.settings.store_conversations else "",
                "pending_confirmations": list(self._pending_voice_actions.keys()),
                "settings": asdict(self.settings),
                "worker": self._worker.stats(),
                "readiness": offline_speech_readiness(self._home),
            }
