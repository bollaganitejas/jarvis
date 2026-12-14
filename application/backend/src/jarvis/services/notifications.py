"""Task completion & security notification service: in-app SQLite, desktop, redacted Telegram/email & TTS."""

from __future__ import annotations

import json
import os
import re
import smtplib
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from jarvis.channels import TelegramChannel
from jarvis.core.events import Event, EventBus, EventType
from jarvis.core.paths import get_jarvis_home
from jarvis.plugins.online_plugins import send_whatsapp_cloud_message
from jarvis.security import GuardrailsEngine, RedactionMode

NOTIFICATION_EVENT_TYPES = {
    "task_started",
    "task_finished",
    "task_failed",
    "approval_required",
    "security_finding",
    "report_generated",
    "model_failure",
    "plugin_failure",
    "system_health",
    "task_reminder",
    "project_reminder",
    "daily_summary",
    "scheduled_task",
}

CONFIDENTIAL_EVENT_TYPES = {"security_finding", "security_alert"}
PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2, "critical": 3}
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s'\"]+|/(?:home|Users|etc|var)/[^\s'\"]+")


@dataclass(slots=True)
class NotificationSettings:
    """Persistent user preferences for multi-channel task and alert notifications."""

    in_app_enabled: bool = True
    desktop_enabled: bool = True
    telegram_enabled: bool = False
    telegram_chat_id: str = ""
    email_enabled: bool = False
    email_to: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_use_tls: bool = True
    tts_announce: bool = False
    whatsapp_enabled: bool = False
    whatsapp_to: str = ""
    quiet_hours_enabled: bool = False
    quiet_hours_start: str = "22:00"
    quiet_hours_end: str = "07:00"
    quiet_hours_allow_critical: bool = True
    min_priority_external: str = "normal"
    dedup_window_seconds: int = 300


class NotificationService:
    """Dispatches task lifecycle, approval, report & security notifications cleanly."""

    def __init__(
        self,
        *,
        core_db: Any,
        home: Path | None = None,
        bus: EventBus | None = None,
        connectivity: Any = None,
        credentials: Any = None,
        voice_controller: Any = None,
        desktop_sender: Callable[[dict[str, Any]], bool] | None = None,
        telegram_sender: Callable[[str, str], dict[str, Any]] | None = None,
        email_sender: Callable[[str, str, str], bool] | None = None,
        whatsapp_sender: Callable[[str, str], dict[str, Any]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db = core_db
        self._home = Path(home) if home is not None else get_jarvis_home(create=True)
        self._settings_path = self._home / "notification_settings.json"
        self._bus = bus
        self._connectivity = connectivity
        self._credentials = credentials
        self._voice = voice_controller
        self._desktop_sender = desktop_sender
        self._telegram_sender = telegram_sender
        self._email_sender = email_sender
        self._whatsapp_sender = whatsapp_sender
        self._redactor = GuardrailsEngine(mode=RedactionMode.REDACT, scan_input=False, scan_output=True)
        self._recent_dedup: dict[str, float] = {}

        self.settings = NotificationSettings()
        self._ensure_schema()
        self._load_settings()
        if self._bus is not None:
            self._attach_bus()

    def attach_voice_controller(self, voice_controller: Any) -> None:
        self._voice = voice_controller

    def _ensure_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                severity TEXT NOT NULL,
                confidential INTEGER NOT NULL,
                read INTEGER NOT NULL,
                channels_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

    def _load_settings(self) -> None:
        if not self._settings_path.is_file():
            return
        try:
            data = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        for field_name in (
            "in_app_enabled",
            "desktop_enabled",
            "telegram_enabled",
            "telegram_chat_id",
            "email_enabled",
            "email_to",
            "smtp_host",
            "smtp_port",
            "smtp_user",
            "smtp_use_tls",
            "tts_announce",
            "whatsapp_enabled",
            "whatsapp_to",
            "quiet_hours_enabled",
            "quiet_hours_start",
            "quiet_hours_end",
            "quiet_hours_allow_critical",
            "min_priority_external",
            "dedup_window_seconds",
        ):
            if field_name in data:
                setattr(self.settings, field_name, data[field_name])

    def _persist_settings(self) -> None:
        self._home.mkdir(parents=True, exist_ok=True)
        self._settings_path.write_text(
            json.dumps(asdict(self.settings), indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            return asdict(self.settings)

    def update_settings(self, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            for k, v in kwargs.items():
                if v is not None and hasattr(self.settings, k):
                    setattr(self.settings, k, v)
            self._persist_settings()
            return asdict(self.settings)

    def _attach_bus(self) -> None:
        assert self._bus is not None

        def on_agent_status(ev: Event) -> None:
            data = dict(ev.data or {})
            status = str(data.get("status") or "").lower()
            name = str(data.get("name") or data.get("agent_id") or "Agent task")
            if status in {"running", "started"}:
                self.notify(
                    "task_started",
                    f"Task started: {name}",
                    f"Agent '{name}' began execution.",
                    metadata={"agent_id": data.get("agent_id")},
                )
            elif status in {"completed", "done", "idle"} and data.get("last_run_at"):
                self.notify(
                    "task_finished",
                    f"Task completed: {name}",
                    f"Agent '{name}' finished execution.",
                    metadata={"agent_id": data.get("agent_id")},
                )
            elif status in {"failed", "error"}:
                self.notify(
                    "task_failed",
                    f"Task failed: {name}",
                    str(data.get("error") or f"Agent '{name}' failed."),
                    severity="warning",
                    metadata={"agent_id": data.get("agent_id")},
                )

        def on_approval_required(ev: Event) -> None:
            data = dict(ev.data or {})
            summary = str(data.get("summary") or data.get("description") or "An action awaits confirmation.")
            self.notify(
                "approval_required",
                "Approval Required",
                summary,
                severity="warning",
                metadata={"request_id": data.get("request_id") or data.get("id")},
            )

        def on_security_finding(ev: Event) -> None:
            data = dict(ev.data or {})
            sev = str(data.get("severity") or "medium").lower()
            title = str(data.get("title") or "Security finding discovered")
            summary = str(data.get("summary") or "Inspect the local Jarvis Security dashboard for details.")
            self.notify(
                "security_finding",
                title,
                summary,
                severity=sev,
                confidential=True,
                metadata={"engagement_id": data.get("engagement_id"), "finding_id": data.get("finding_id")},
            )

        self._bus.subscribe(EventType.AGENT_STATUS, on_agent_status)
        self._bus.subscribe(EventType.APPROVAL_REQUIRED, on_approval_required)
        self._bus.subscribe(EventType.SECURITY_FINDING, on_security_finding)

    def _safe_external_summary(
        self,
        *,
        event_type: str,
        title: str,
        message: str,
        severity: str,
        confidential: bool,
    ) -> tuple[str, str]:
        """Guarantee confidential security findings or secrets NEVER leave local boundaries externally."""
        is_confidential = confidential or (event_type in CONFIDENTIAL_EVENT_TYPES)
        if is_confidential:
            return (
                "Jarvis Security Alert (Confidential Details Redacted)",
                f"A security event (severity: {severity}) was recorded locally. "
                "Open your local Jarvis Security dashboard to inspect full findings.",
            )
        safe_title = self._redactor.inspect_output(title)
        safe_msg = self._redactor.inspect_output(message)
        safe_title = _WINDOWS_PATH_RE.sub("[local-path-redacted]", safe_title)
        safe_msg = _WINDOWS_PATH_RE.sub("[local-path-redacted]", safe_msg)
        return safe_title, safe_msg

    def _in_quiet_hours(self, current_hhmm: str | None = None) -> bool:
        if not self.settings.quiet_hours_enabled:
            return False
        now_str = current_hhmm or datetime.now().strftime("%H:%M")
        start = str(self.settings.quiet_hours_start or "22:00").strip()
        end = str(self.settings.quiet_hours_end or "07:00").strip()
        try:
            sh, sm = (int(x) for x in start.split(":")[:2])
            eh, em = (int(x) for x in end.split(":")[:2])
            nh, nm = (int(x) for x in now_str.split(":")[:2])
        except ValueError:
            return False
        now_m = nh * 60 + nm
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            return start_m <= now_m < end_m
        return now_m >= start_m or now_m < end_m

    def _send_whatsapp(self, text: str) -> str:
        to = self.settings.whatsapp_to.strip()
        if not to:
            return "skipped_no_recipient"
        if self._whatsapp_sender is not None:
            self._whatsapp_sender(to, text)
            return "sent"
        if self._credentials is None and not os.environ.get("WHATSAPP_ACCESS_TOKEN"):
            return "skipped_missing_credentials"
        try:
            send_whatsapp_cloud_message(
                to=to,
                message=text,
                credentials=self._credentials,
                cfg={"phone_number_id": ""},
            )
            return "sent"
        except PermissionError:
            return "skipped_missing_credentials"

    def _send_telegram(self, text: str) -> str:
        chat_id = self.settings.telegram_chat_id.strip()
        if not chat_id:
            return "skipped_no_chat_id"
        if self._telegram_sender is not None:
            self._telegram_sender(chat_id, text)
            return "sent"
        token = ""
        if self._credentials is not None:
            token = self._credentials.get_tool_credential("telegram", "TELEGRAM_BOT_TOKEN")
        if not token:
            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return "skipped_missing_token"
        TelegramChannel().send(chat_id, text, config={"token": token})
        return "sent"

    def _send_email(self, subject: str, body: str) -> str:
        recipient = self.settings.email_to.strip()
        if not recipient:
            return "skipped_no_recipient"
        if self._email_sender is not None:
            ok = self._email_sender(recipient, subject, body)
            return "sent" if ok else "failed"
        host = self.settings.smtp_host.strip()
        if not host:
            return "skipped_no_smtp_host"
        sender_addr = self.settings.smtp_user.strip() or f"jarvis@{host}"
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender_addr
        msg["To"] = recipient
        msg.set_content(body)
        password = (
            self._credentials.get_tool_credential("email", "SMTP_PASSWORD")
            if self._credentials is not None
            else os.environ.get("JARVIS_SMTP_PASSWORD", "")
        )
        with smtplib.SMTP(host, int(self.settings.smtp_port or 587), timeout=10) as smtp:
            if self.settings.smtp_use_tls:
                smtp.starttls()
            if self.settings.smtp_user and password:
                smtp.login(self.settings.smtp_user, password)
            smtp.send_message(msg)
        return "sent"

    def notify(
        self,
        event_type: str,
        title: str,
        message: str,
        *,
        severity: str = "info",
        priority: str | None = None,
        dedup_key: str = "",
        quiet_hhmm_override: str | None = None,
        confidential: bool = False,
        metadata: dict[str, Any] | None = None,
        announce: bool | None = None,
    ) -> dict[str, Any]:
        """Persist in-app notification, emit event bus message, and dispatch enabled external/TTS channels."""
        ev_type = event_type.strip().lower() or "task_finished"
        eff_priority = (priority or "").strip().lower()
        if eff_priority not in PRIORITY_RANK:
            eff_priority = (
                "critical"
                if severity == "critical"
                else "high"
                if severity in {"high", "warning", "medium"}
                else "low"
                if severity == "low"
                else "normal"
            )
        is_confidential = bool(confidential or ev_type in CONFIDENTIAL_EVENT_TYPES)
        nid = f"ntf_{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()

        # Always scrub accidental raw API keys/secrets from persisted message text
        clean_title = self._redactor.inspect_output(title)
        clean_msg = self._redactor.inspect_output(message)

        dedup_window = max(0, int(self.settings.dedup_window_seconds))
        dkey = f"{ev_type}:{dedup_key or f'{clean_title}|{clean_msg[:120]}'}"
        now_mono = time.monotonic()
        with self._lock:
            if dedup_window > 0:
                last_ts = self._recent_dedup.get(dkey)
                if last_ts is not None and (now_mono - last_ts) < dedup_window:
                    return {
                        "id": "",
                        "deduplicated": True,
                        "event_type": ev_type,
                        "title": clean_title,
                        "priority": eff_priority,
                        "channels": {"in_app": "deduplicated"},
                    }
                self._recent_dedup[dkey] = now_mono
                if len(self._recent_dedup) > 500:
                    cutoff = now_mono - dedup_window
                    self._recent_dedup = {k: v for k, v in self._recent_dedup.items() if v >= cutoff}

        quiet_now = self._in_quiet_hours(quiet_hhmm_override)
        suppress_interrupts = quiet_now and not (
            eff_priority == "critical" and self.settings.quiet_hours_allow_critical
        )
        min_ext_rank = PRIORITY_RANK.get(str(self.settings.min_priority_external or "normal").lower(), 1)
        allow_external_by_priority = PRIORITY_RANK[eff_priority] >= min_ext_rank

        channels_status: dict[str, str] = {"in_app": "stored" if self.settings.in_app_enabled else "disabled"}
        desktop_payload: dict[str, Any] = {}

        if self.settings.desktop_enabled:
            if suppress_interrupts:
                channels_status["desktop"] = "quiet_hours_suppressed"
            else:
                desktop_title = "Jarvis Security Alert" if is_confidential else clean_title
                desktop_body = (
                    "Confidential security finding recorded locally." if is_confidential else clean_msg[:200]
                )
                desktop_payload = {
                    "id": nid,
                    "title": desktop_title,
                    "body": desktop_body,
                    "severity": severity,
                }
                if self._desktop_sender is not None:
                    try:
                        ok = self._desktop_sender(desktop_payload)
                        channels_status["desktop"] = "sent" if ok else "failed"
                    except Exception:  # noqa: BLE001
                        channels_status["desktop"] = "failed"
                else:
                    channels_status["desktop"] = "queued_ui"

        offline_only = bool(self._connectivity.offline_only) if self._connectivity is not None else False
        ext_title, ext_body = self._safe_external_summary(
            event_type=ev_type,
            title=clean_title,
            message=clean_msg,
            severity=severity,
            confidential=is_confidential,
        )

        if self.settings.telegram_enabled:
            if offline_only:
                channels_status["telegram"] = "skipped_offline"
            elif suppress_interrupts:
                channels_status["telegram"] = "quiet_hours_suppressed"
            elif not allow_external_by_priority:
                channels_status["telegram"] = "skipped_low_priority"
            else:
                try:
                    channels_status["telegram"] = self._send_telegram(f"{ext_title}\n\n{ext_body}")
                except Exception:  # noqa: BLE001
                    channels_status["telegram"] = "failed"

        if self.settings.email_enabled:
            if offline_only:
                channels_status["email"] = "skipped_offline"
            elif suppress_interrupts:
                channels_status["email"] = "quiet_hours_suppressed"
            elif not allow_external_by_priority:
                channels_status["email"] = "skipped_low_priority"
            else:
                try:
                    channels_status["email"] = self._send_email(ext_title, ext_body)
                except Exception:  # noqa: BLE001
                    channels_status["email"] = "failed"

        if self.settings.whatsapp_enabled:
            if offline_only:
                channels_status["whatsapp"] = "skipped_offline"
            elif suppress_interrupts:
                channels_status["whatsapp"] = "quiet_hours_suppressed"
            elif not allow_external_by_priority:
                channels_status["whatsapp"] = "skipped_low_priority"
            else:
                try:
                    channels_status["whatsapp"] = self._send_whatsapp(f"{ext_title}\n\n{ext_body}")
                except Exception:  # noqa: BLE001
                    channels_status["whatsapp"] = "failed"

        should_tts = (
            announce
            if announce is not None
            else (
                self.settings.tts_announce
                or bool(
                    self._voice is not None
                    and getattr(getattr(self._voice, "settings", None), "speak_notifications", False)
                )
            )
        )
        tts_payload: dict[str, Any] = {}
        if should_tts and suppress_interrupts:
            channels_status["tts"] = "quiet_hours_suppressed"
        elif should_tts and self._voice is not None:
            if not getattr(getattr(self._voice, "settings", None), "voice_enabled", True):
                channels_status["tts"] = "voice_disabled"
            else:
                if is_confidential:
                    spoken = "Attention. A confidential security alert has been recorded locally."
                elif ev_type == "approval_required":
                    spoken = f"Confirmation required. {clean_msg[:140]}"
                elif ev_type in {"task_failed", "error"}:
                    spoken = f"Warning, {clean_title}. {clean_msg[:140]}"
                else:
                    spoken = f"{clean_title}. {clean_msg[:140]}"
                try:
                    tts_payload = self._voice.synthesize_speech(spoken, fallback_to_local=True)
                    channels_status["tts"] = f"synthesized:{tts_payload.get('backend', 'local')}"
                    if self._bus is not None and tts_payload.get("audio_base64"):
                        self._bus.publish(
                            EventType.VOICE_EVENT,
                            {
                                "event": "notification_spoken",
                                "event_type": ev_type,
                                "title": clean_title if not is_confidential else "Jarvis Security Alert",
                                "audio_base64": tts_payload["audio_base64"],
                            },
                        )
                except Exception:  # noqa: BLE001
                    channels_status["tts"] = "failed"

        merged_meta = {**(metadata or {}), "priority": eff_priority}
        if self.settings.in_app_enabled:
            self._db.execute(
                """
                INSERT INTO notifications(
                    id, event_type, title, message, severity, confidential, read,
                    channels_json, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    nid,
                    ev_type,
                    clean_title,
                    clean_msg,
                    severity,
                    1 if is_confidential else 0,
                    json.dumps(channels_status),
                    json.dumps(merged_meta),
                    now,
                ),
            )

        record = {
            "id": nid,
            "event_type": ev_type,
            "title": clean_title,
            "message": clean_msg,
            "severity": severity,
            "priority": eff_priority,
            "confidential": is_confidential,
            "read": False,
            "channels": channels_status,
            "desktop": desktop_payload or None,
            "audio": tts_payload or None,
            "metadata": merged_meta,
            "created_at": now,
        }
        if self._bus is not None:
            self._bus.publish(EventType.NOTIFICATION, record)
        return record

    def list_notifications(self, *, unread_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        if unread_only:
            rows = self._db.fetchall(
                "SELECT * FROM notifications WHERE read = 0 ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        else:
            rows = self._db.fetchall(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "event_type": r["event_type"],
                    "title": r["title"],
                    "message": r["message"],
                    "severity": r["severity"],
                    "confidential": bool(r["confidential"]),
                    "read": bool(r["read"]),
                    "channels": json.loads(r["channels_json"] or "{}"),
                    "metadata": json.loads(r["metadata_json"] or "{}"),
                    "created_at": r["created_at"],
                }
            )
        return out

    def unread_count(self) -> int:
        row = self._db.fetchone("SELECT COUNT(*) AS n FROM notifications WHERE read = 0")
        return int(row["n"]) if row else 0

    def mark_read(self, notification_id: str) -> bool:
        existing = self._db.fetchone("SELECT id FROM notifications WHERE id = ?", (notification_id,))
        if existing is None:
            return False
        self._db.execute("UPDATE notifications SET read = 1 WHERE id = ?", (notification_id,))
        return True

    def mark_all_read(self) -> int:
        cnt = self.unread_count()
        self._db.execute("UPDATE notifications SET read = 1 WHERE read = 0")
        return cnt
