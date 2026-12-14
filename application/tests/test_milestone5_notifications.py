"""Milestone 5 tests: multi-channel notifications, offline blocks & strict security redaction."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core.events import EventType
from jarvis.services import NotificationService, build_runtime


def test_notifications_lifecycle_channels_redaction_and_offline_guard(
    isolated_jarvis_env: Path,
) -> None:
    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        desktop_sent: list[dict[str, Any]] = []
        tg_sent: list[tuple[str, str]] = []
        email_sent: list[tuple[str, str, str]] = []

        svc = NotificationService(
            core_db=rt.db_manager.core,
            home=isolated_jarvis_env,
            bus=rt.bus,
            connectivity=rt.connectivity,
            credentials=rt.credentials,
            voice_controller=rt.voice_controller,
            desktop_sender=lambda payload: desktop_sent.append(payload) or True,
            telegram_sender=lambda chat_id, text: (
                tg_sent.append((chat_id, text)) or {"ok": True}
            ),
            email_sender=lambda to, subj, body: (
                email_sent.append((to, subj, body)) or True
            ),
        )
        rt.notification_service = svc
        rt.voice_controller._notifications = svc
        rt.voice_controller.update_settings(tts_backend="local", speak_responses=True)

        svc.update_settings(
            in_app_enabled=True,
            desktop_enabled=True,
            telegram_enabled=True,
            telegram_chat_id="123456",
            email_enabled=True,
            email_to="sec@example.com",
            tts_announce=True,
        )

        # Reload settings cleanly from notification_settings.json
        svc2 = NotificationService(core_db=rt.db_manager.core, home=isolated_jarvis_env)
        assert svc2.get_settings()["telegram_chat_id"] == "123456"

        # 1. Task events via EventBus trigger notifications automatically
        rt.bus.publish(
            EventType.AGENT_STATUS,
            {"agent_id": "ag1", "name": "Researcher", "status": "running"},
        )
        rt.bus.publish(
            EventType.AGENT_STATUS,
            {
                "agent_id": "ag1",
                "name": "Researcher",
                "status": "completed",
                "last_run_at": "2026-12-14",
            },
        )
        rt.bus.publish(
            EventType.AGENT_STATUS,
            {
                "agent_id": "ag1",
                "name": "Worker",
                "status": "failed",
                "error": "Timeout",
            },
        )
        rt.bus.publish(
            EventType.APPROVAL_REQUIRED,
            {"id": "apr_1", "description": "Confirm file write"},
        )

        # 2. Report notification with TTS announcement
        rep = svc.notify(
            "report_generated",
            "Q4 Security Summary Ready",
            "Saved markdown report with token sk-secretapikeyshouldredact1234567890",
            announce=True,
        )
        assert rep["audio"]["byte_length"] > 44
        assert "sk-secretapikey" not in rep["message"]
        assert "sk-secretapikey" not in tg_sent[-1][1]

        # 3. CONFIDENTIAL security finding MUST NOT expose details in Telegram or Email!
        rt.bus.publish(
            EventType.SECURITY_FINDING,
            {
                "finding_id": "fnd_001",
                "severity": "critical",
                "title": "Auth Bypass on /admin/internal/reset",
                "summary": "Exploit payload admin=true&role=superuser bypasses JWT signature.",
            },
        )
        assert desktop_sent[-1]["title"] == "Jarvis Security Alert"
        assert "/admin/internal/reset" not in desktop_sent[-1]["body"]

        last_tg = tg_sent[-1][1]
        assert "Confidential Details Redacted" in last_tg
        assert "/admin/internal/reset" not in last_tg
        assert "admin=true" not in last_tg

        last_subj, last_body = email_sent[-1][1], email_sent[-1][2]
        assert "Confidential" in last_subj
        assert "/admin/internal/reset" not in last_body
        assert "JWT signature" not in last_body

        # Local in-app DB DOES retain internal reference for local operator
        items = svc.list_notifications(limit=20)
        sec_item = next(i for i in items if i["event_type"] == "security_finding")
        assert "/admin/internal/reset" in sec_item["title"]
        assert sec_item["confidential"] is True

        # 4. Offline-only mode blocks external Telegram & Email dispatch completely
        tg_before = len(tg_sent)
        email_before = len(email_sent)
        rt.connectivity.set_offline_only(True)
        off_rec = svc.notify("task_finished", "Offline Digest", "Done locally")
        assert off_rec["channels"]["telegram"] == "skipped_offline"
        assert off_rec["channels"]["email"] == "skipped_offline"
        assert len(tg_sent) == tg_before
        assert len(email_sent) == email_before

        # 5. VoiceController can read live unread notifications!
        voice_res = rt.voice_controller.process_transcript(
            "Hey Jarvis, read my notifications", speak=False
        )
        assert "unread notifications" in voice_res["response"]

        # 6. REST API list, mark read, read-all, settings & test endpoint
        client = TestClient(create_app(rt))
        api_list = client.get("/v1/notifications").json()
        assert api_list["unread_count"] >= 5

        first_id = api_list["notifications"][0]["id"]
        assert client.post(f"/v1/notifications/{first_id}/read").json()["read"] is True
        assert client.post("/v1/notifications/read-all").json()["unread_count"] == 0
        assert client.get("/v1/notifications/settings").status_code == 200
        assert (
            client.post(
                "/v1/notifications/test",
                json={"event_type": "task_finished", "title": "Ping", "message": "OK"},
            ).status_code
            == 201
        )
    finally:
        rt.close()
