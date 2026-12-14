"""Connected online plugins (#7-#11): GitHub, Browser Automation, Gmail, Calendar & Telegram."""

from __future__ import annotations

import base64
import os
import re
from html.parser import HTMLParser
from typing import Any

from jarvis.channels import TelegramChannel
from jarvis.plugins.manager import PluginContext, PluginManager
from jarvis.plugins.manifest import PluginDefinition, PluginManifest, PluginValidationError
from jarvis.security import Capability, GuardrailsEngine, RedactionMode, safe_http_request

_MUTATING_ACTIONS = {"create_issue", "send_email", "create_event", "send_message", "send"}
_LINK_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_PHONE_RE = re.compile(r"^\+?\d{7,15}$")


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            clean = " ".join(data.split())
            if clean:
                self.parts.append(clean)


def _needs_mutation_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "").lower() in _MUTATING_ACTIONS


def _resolve_transport(ctx: PluginContext) -> Any:
    return getattr(ctx.tool_executor._ctx, "http_transport", None)


def _get_google_oauth_token(ctx: PluginContext) -> str:
    tokens = ctx.credentials.get_connector_tokens("google")
    if tokens.get("access_token"):
        return str(tokens["access_token"]).strip()
    for cid in ("gmail", "gcal"):
        t = ctx.credentials.get_connector_tokens(cid)
        if t.get("access_token"):
            return str(t["access_token"]).strip()
    return os.environ.get("GOOGLE_OAUTH_ACCESS_TOKEN", "").strip()


def _handle_github(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "repo_info").lower()
    repo = str(args.get("repo") or "").strip()
    if "/" not in repo or ".." in repo:
        raise PluginValidationError("GitHub Integration requires 'repo' formatted as 'owner/name'.")

    token = (
        ctx.credentials.get_tool_credential("github", "GITHUB_TOKEN")
        or str(ctx.credentials.get_connector_tokens("github").get("access_token") or "")
        or os.environ.get("GITHUB_TOKEN", "")
    ).strip()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Jarvis-Assistant/0.1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    transport = _resolve_transport(ctx)
    if action == "repo_info":
        resp = safe_http_request(
            "GET", f"https://api.github.com/repos/{repo}", headers=headers, transport=transport
        )
        return {"action": action, "status": resp.status_code, "data": resp.json()}

    if action == "list_issues":
        resp = safe_http_request(
            "GET",
            f"https://api.github.com/repos/{repo}/issues?state=open&per_page=20",
            headers=headers,
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "issues": resp.json()}

    if action == "create_issue":
        if not token:
            raise PermissionError("Creating a GitHub issue requires a configured GITHUB_TOKEN.")
        title = str(args.get("title") or "").strip()
        if not title:
            raise PluginValidationError("'create_issue' requires a non-empty 'title'.")
        resp = safe_http_request(
            "POST",
            f"https://api.github.com/repos/{repo}/issues",
            headers=headers,
            json={"title": title, "body": str(args.get("body") or "")},
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "issue": resp.json()}

    raise PluginValidationError(f"Unsupported GitHub action: '{action}'.")


def _handle_browser_automation(
    args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    action = str(args.get("action") or "fetch_text").lower()
    url = str(args.get("url") or "").strip()
    if not url:
        raise PluginValidationError("Browser Automation requires a non-empty 'url'.")

    transport = _resolve_transport(ctx)
    resp = safe_http_request("GET", url, transport=transport, timeout=12.0)
    html = resp.text

    if action == "inspect_headers":
        return {"url": str(resp.url), "status": resp.status_code, "headers": dict(resp.headers)}

    if action == "extract_links":
        links = _LINK_HREF_RE.findall(html)[:50]
        return {"url": str(resp.url), "status": resp.status_code, "links": links, "count": len(links)}

    if action == "fetch_text":
        parser = _TextHTMLParser()
        parser.feed(html)
        max_chars = max(200, int(args.get("max_chars") or 8000))
        return {
            "url": str(resp.url),
            "status": resp.status_code,
            "text": " ".join(parser.parts)[:max_chars],
        }

    raise PluginValidationError(f"Unsupported Browser Automation action: '{action}'.")


def _handle_gmail(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "list_messages").lower()
    token = _get_google_oauth_token(ctx)
    if not token:
        raise PermissionError("Gmail Integration requires connected Google OAuth credentials.")

    headers = {"Authorization": f"Bearer {token}"}
    transport = _resolve_transport(ctx)
    base = "https://gmail.googleapis.com/gmail/v1/users/me"

    if action == "list_messages":
        q = str(args.get("query") or "")
        max_res = max(1, min(25, int(args.get("limit") or 10)))
        resp = safe_http_request(
            "GET",
            f"{base}/messages?maxResults={max_res}&q={q}",
            headers=headers,
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "data": resp.json()}

    if action == "send_email":
        to = str(args.get("to") or "").strip()
        subj = str(args.get("subject") or "").strip()
        body = str(args.get("body") or "")
        if not to or not subj:
            raise PluginValidationError("'send_email' requires 'to' and 'subject'.")
        raw_mime = f"To: {to}\r\nSubject: {subj}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}"
        encoded = base64.urlsafe_b64encode(raw_mime.encode("utf-8")).decode("ascii")
        resp = safe_http_request(
            "POST",
            f"{base}/messages/send",
            headers=headers,
            json={"raw": encoded},
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "sent": resp.json()}

    raise PluginValidationError(f"Unsupported Gmail action: '{action}'.")


def _handle_google_calendar(args: dict[str, Any], _cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    action = str(args.get("action") or "list_events").lower()
    token = _get_google_oauth_token(ctx)
    if not token:
        raise PermissionError("Google Calendar Integration requires connected Google OAuth credentials.")

    headers = {"Authorization": f"Bearer {token}"}
    transport = _resolve_transport(ctx)
    base = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

    if action == "list_events":
        max_res = max(1, min(25, int(args.get("limit") or 10)))
        resp = safe_http_request(
            "GET",
            f"{base}?maxResults={max_res}&singleEvents=true",
            headers=headers,
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "data": resp.json()}

    if action == "create_event":
        summary = str(args.get("summary") or "").strip()
        start_iso = str(args.get("start_iso") or "").strip()
        end_iso = str(args.get("end_iso") or "").strip()
        if not summary or not start_iso or not end_iso:
            raise PluginValidationError("'create_event' requires 'summary', 'start_iso', and 'end_iso'.")
        resp = safe_http_request(
            "POST",
            base,
            headers=headers,
            json={
                "summary": summary,
                "start": {"dateTime": start_iso},
                "end": {"dateTime": end_iso},
            },
            transport=transport,
        )
        return {"action": action, "status": resp.status_code, "event": resp.json()}

    raise PluginValidationError(f"Unsupported Google Calendar action: '{action}'.")


def _handle_telegram(args: dict[str, Any], cfg: dict[str, Any], ctx: PluginContext) -> dict[str, Any]:
    chat_id = str(args.get("chat_id") or cfg.get("default_chat_id") or "").strip()
    message = str(args.get("message") or "").strip()
    if not chat_id or not message:
        raise PluginValidationError("Telegram Notifications requires non-empty 'chat_id' and 'message'.")

    redactor = GuardrailsEngine(mode=RedactionMode.REDACT, scan_input=False, scan_output=True)
    safe_text = redactor.inspect_output(message)

    token = (
        ctx.credentials.get_tool_credential("telegram", "TELEGRAM_BOT_TOKEN")
        or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    ).strip()
    transport = _resolve_transport(ctx)
    res = TelegramChannel(transport=transport).send(
        chat_id,
        safe_text,
        config={"token": token} if token else {},
    )
    return {"chat_id": chat_id, "sent": True, "response": res}


def _resolve_whatsapp_creds(credentials: Any, cfg: dict[str, Any]) -> tuple[str, str]:
    token = ""
    phone_id = str(cfg.get("phone_number_id") or "").strip()
    if credentials is not None:
        token = str(credentials.get_tool_credential("whatsapp", "WHATSAPP_ACCESS_TOKEN") or "").strip()
        if not phone_id:
            phone_id = str(
                credentials.get_tool_credential("whatsapp", "WHATSAPP_PHONE_NUMBER_ID") or ""
            ).strip()
    if not token:
        token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
    if not phone_id:
        phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    return token, phone_id


def whatsapp_connection_status(
    *,
    enabled: bool,
    credentials: Any,
    cfg: dict[str, Any],
    offline_only: bool = False,
) -> dict[str, Any]:
    token, phone_id = _resolve_whatsapp_creds(credentials, cfg)
    has_creds = bool(token and phone_id)
    verified = bool(cfg.get("last_verified_ok", False)) and has_creds
    if not enabled:
        state = "disabled"
    elif offline_only:
        state = "blocked_offline"
    elif not has_creds:
        state = "unconfigured"
    elif verified:
        state = "connected"
    else:
        state = "configured_untested"
    return {
        "status": state,
        "enabled": enabled,
        "configured": has_creds,
        "verified": verified,
        "phone_number_id_set": bool(phone_id),
        "access_token_set": bool(token),
        "offline_only": offline_only,
        "verified_at": str(cfg.get("last_verified_at") or ""),
        "official_api": "Meta WhatsApp Business Platform Cloud API (graph.facebook.com)",
    }


def send_whatsapp_cloud_message(
    *,
    to: str,
    message: str,
    credentials: Any,
    cfg: dict[str, Any],
    transport: Any = None,
) -> dict[str, Any]:
    clean_to = re.sub(r"[\s\-()]+", "", to.strip())
    if not _PHONE_RE.match(clean_to):
        raise PluginValidationError(
            "WhatsApp recipient must be a valid phone number (7-15 digits, e.g. +14155551234)."
        )
    token, phone_id = _resolve_whatsapp_creds(credentials, cfg)
    if not token or not phone_id:
        raise PermissionError(
            "WhatsApp Cloud API requires official credentials: "
            "WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID."
        )
    redactor = GuardrailsEngine(mode=RedactionMode.REDACT, scan_input=False, scan_output=True)
    safe_body = redactor.inspect_output(message.strip())
    if not safe_body:
        raise PluginValidationError("WhatsApp message cannot be empty.")

    resp = safe_http_request(
        "POST",
        f"https://graph.facebook.com/v20.0/{phone_id}/messages",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "messaging_product": "whatsapp",
            "to": clean_to.lstrip("+"),
            "type": "text",
            "text": {"body": safe_body[:1000]},
        },
        transport=transport,
    )
    resp.raise_for_status()
    return {"sent": True, "to": clean_to, "official_api": "meta_cloud", "response": resp.json()}


def _whatsapp_needs_approval(args: dict[str, Any]) -> bool:
    return str(args.get("action") or "status").lower() == "send"


def _handle_whatsapp_notifications(
    args: dict[str, Any], cfg: dict[str, Any], ctx: PluginContext
) -> dict[str, Any]:
    action = str(args.get("action") or "status").lower()
    offline_only = bool(ctx.connectivity.offline_only) if ctx.connectivity is not None else False
    if action == "status":
        return whatsapp_connection_status(
            enabled=True,
            credentials=ctx.credentials,
            cfg=cfg,
            offline_only=offline_only,
        )

    token, phone_id = _resolve_whatsapp_creds(ctx.credentials, cfg)
    if not token or not phone_id:
        raise PermissionError(
            "WhatsApp Business API credentials not configured "
            "(WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID)."
        )
    transport = _resolve_transport(ctx)
    if action == "test_connection":
        resp = safe_http_request(
            "GET",
            f"https://graph.facebook.com/v20.0/{phone_id}",
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
        )
        resp.raise_for_status()
        payload = resp.json()
        now_iso = str(payload.get("verified_at") or os.environ.get("JARVIS_NOW") or "")
        if not now_iso:
            from datetime import UTC, datetime

            now_iso = datetime.now(UTC).isoformat()
        ctx.update_plugin_config(
            "whatsapp_notifications",
            {"last_verified_ok": True, "last_verified_at": now_iso, "phone_number_id": phone_id},
        )
        return {
            "connected": True,
            "verified": True,
            "phone_number_id": phone_id,
            "display_phone_number": payload.get("display_phone_number", ""),
            "verified_name": payload.get("verified_name", ""),
        }

    if action == "send":
        recipient = str(args.get("to") or cfg.get("default_recipient") or "").strip()
        msg = str(args.get("message") or "").strip()
        return send_whatsapp_cloud_message(
            to=recipient,
            message=msg,
            credentials=ctx.credentials,
            cfg=cfg,
            transport=transport,
        )

    raise PluginValidationError(f"Unsupported WhatsApp Notifications action: '{action}'.")


def ensure_builtin_online_plugins(manager: PluginManager) -> None:
    """Register connected online plugins (#7-#11) cleanly on PluginManager."""
    definitions = [
        PluginDefinition(
            manifest=PluginManifest(
                id="github_integration",
                name="GitHub Integration",
                description=("Inspect repositories, read issues, and file issues via GitHub REST API."),
                category="developer",
                offline_capable=False,
                requires_internet=True,
                permissions=["GitHub REST network access", "Write issues only after HITL confirmation"],
                required_capabilities=[Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "required": ["action", "repo"],
                    "properties": {
                        "action": {"type": "string", "enum": ["repo_info", "list_issues", "create_issue"]},
                        "repo": {"type": "string"},
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            ),
            handler=_handle_github,
            requires_approval_fn=_needs_mutation_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="browser_automation",
                name="Browser Automation",
                description=("Fetch SSRF-verified web pages, extract readable DOM text, links, and headers."),
                category="web",
                offline_capable=False,
                requires_internet=True,
                permissions=["SSRF-guarded public HTTP/browser inspection"],
                required_capabilities=[Capability.BROWSER.value, Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "required": ["url"],
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["fetch_text", "extract_links", "inspect_headers"],
                        },
                        "url": {"type": "string"},
                        "max_chars": {"type": "integer"},
                    },
                },
            ),
            handler=_handle_browser_automation,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="gmail_integration",
                name="Gmail Integration",
                description=(
                    "Search Gmail messages and send emails using connected Google OAuth with confirmation."
                ),
                category="communication",
                offline_capable=False,
                requires_internet=True,
                permissions=["Google OAuth Gmail read", "Send emails only with HITL confirmation"],
                required_capabilities=[Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string", "enum": ["list_messages", "send_email"]},
                        "query": {"type": "string"},
                        "limit": {"type": "integer"},
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                },
            ),
            handler=_handle_gmail,
            requires_approval_fn=_needs_mutation_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="google_calendar",
                name="Google Calendar Integration",
                description=("View calendar events and schedule meetings via official Google Calendar API."),
                category="productivity",
                offline_capable=False,
                requires_internet=True,
                permissions=["Google Calendar read", "Create calendar events only with HITL confirmation"],
                required_capabilities=[Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string", "enum": ["list_events", "create_event"]},
                        "limit": {"type": "integer"},
                        "summary": {"type": "string"},
                        "start_iso": {"type": "string"},
                        "end_iso": {"type": "string"},
                    },
                },
            ),
            handler=_handle_google_calendar,
            requires_approval_fn=_needs_mutation_approval,
        ),
        PluginDefinition(
            manifest=PluginManifest(
                id="telegram_notifications",
                name="Telegram Notifications",
                description=("Deliver scrubbed status alerts to Telegram chat with offline-only blocking."),
                category="communication",
                offline_capable=False,
                requires_internet=True,
                permissions=["Outbound Telegram Bot API network send (secrets redacted)"],
                required_capabilities=[Capability.CHANNEL_SEND.value, Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "required": ["message"],
                    "properties": {
                        "chat_id": {"type": "string"},
                        "message": {"type": "string"},
                    },
                },
                config_schema={"type": "object", "properties": {"default_chat_id": {"type": "string"}}},
                default_config={"default_chat_id": ""},
            ),
            handler=_handle_telegram,
        ),
    ]
    for d in definitions:
        manager.register(d)

    # Register official Meta WhatsApp Business Platform API plugin disabled until configured
    manager.register(
        PluginDefinition(
            manifest=PluginManifest(
                id="whatsapp_notifications",
                name="WhatsApp Notifications",
                description=(
                    "Optional Meta WhatsApp Business Platform Cloud API alerts for task completion "
                    "and critical notifications (disabled until configured & verified)."
                ),
                category="communication",
                offline_capable=False,
                requires_internet=True,
                permissions=[
                    "Official Meta Graph API network send (secrets & confidential evidence redacted)",
                    "Manual message sends require HITL confirmation",
                ],
                required_capabilities=[Capability.CHANNEL_SEND.value, Capability.NETWORK.value],
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["status", "test_connection", "send"]},
                        "to": {"type": "string"},
                        "message": {"type": "string"},
                    },
                },
                config_schema={
                    "type": "object",
                    "properties": {
                        "phone_number_id": {"type": "string"},
                        "default_recipient": {"type": "string"},
                    },
                },
                default_config={
                    "phone_number_id": "",
                    "default_recipient": "",
                    "last_verified_ok": False,
                    "last_verified_at": "",
                },
            ),
            handler=_handle_whatsapp_notifications,
            requires_approval_fn=_whatsapp_needs_approval,
        ),
        default_enabled=False,
    )
