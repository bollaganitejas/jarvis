"""Prompt 6 Comprehensive Suite: Windows 11 Desktop Intelligence, Permissions & Emergency Stop."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.core import JarvisConfig
from jarvis.core.types import ToolCall
from jarvis.desktop.windows import WindowsDesktopService, _encode_bgra_to_png
from jarvis.services.runtime import build_runtime
from pypdf import PdfWriter


def _make_pdf(path: Path, text: str) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    path.write_bytes(b"%PDF-1.4\n% minimal\n")
    with path.open("wb") as fh:
        writer.write(fh)
    assert path.stat().st_size > 0 and text


def _build_env(tmp_path: Path):
    ws = tmp_path / "jarvis_workspace"
    ws.mkdir()
    outside = tmp_path / "outside_forbidden"
    outside.mkdir()
    (outside / "secret_notes.txt").write_text("TOP SECRET OUTSIDE", encoding="utf-8")

    cfg = JarvisConfig()
    cfg.server.auth.api_key = ""
    cfg.tools.allowed_dirs = [str(ws)]
    container = build_runtime(
        config=cfg,
        home=tmp_path / "jarvis_home",
        probe_fn=lambda: False,  # Fully offline host!
    )
    ds: WindowsDesktopService = container.desktop_service
    ds.update_policy(authorized_dirs=[str(ws)])
    return container, ds, ws, outside


def test_desktop_1_to_6_apps_files_search_read_clipboard_screenshot_permissions(
    tmp_path: Path,
) -> None:
    container, ds, ws, outside = _build_env(tmp_path)

    launched_cmds: list[list[str]] = []
    opened_paths: list[Path] = []
    clipboard_box = {"text": "initial desktop clip"}

    ds._launcher_fn = lambda cmd: (
        (launched_cmds.append(cmd) or 43210)[-1]
        if False
        else (launched_cmds.append(cmd) or 0) or 43210
    )
    ds._opener_fn = lambda p: opened_paths.append(p)
    ds._clipboard_get_fn = lambda: clipboard_box["text"]
    ds._clipboard_set_fn = lambda t: clipboard_box.__setitem__("text", t)
    ds._clipboard_clear_fn = lambda: clipboard_box.__setitem__("text", "")

    def _fake_shot(out: Path):
        png = _encode_bgra_to_png(b"\x10\x20\x30\xff" * 4, 2, 2)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(png)
        return {"path": str(out), "width": 2, "height": 2, "size_bytes": len(png)}

    ds._screenshot_fn = _fake_shot

    # Create sample permitted documents + latest PDF report
    old_pdf = ws / "q1_report.pdf"
    new_pdf = ws / "q4_final_report.pdf"
    _make_pdf(old_pdf, "old")
    time.sleep(0.02)
    _make_pdf(new_pdf, "new")
    os.utime(old_pdf, (time.time() - 100, time.time() - 100))
    os.utime(new_pdf, (time.time(), time.time()))
    readme = ws / "README.md"
    readme.write_text(
        "# Jarvis Notes\nControlled desktop docs offline.", encoding="utf-8"
    )
    env_file = ws / ".env"
    env_file.write_text("SECRET_TOKEN=should_never_be_read", encoding="utf-8")

    app = create_app(container, mount_static=False)
    with TestClient(app) as client:
        # 1. Open installed app ("vscode") & block unallowlisted/shell injection
        r_app = client.post("/v1/desktop/apps/open", json={"app": "VS Code"})
        assert r_app.status_code == 200 and r_app.json()["app"] == "vscode"
        assert (
            client.post(
                "/v1/desktop/apps/open", json={"app": "calc; whoami"}
            ).status_code
            == 400
        )
        assert (
            client.post("/v1/desktop/apps/open", json={"app": "rm -rf /"}).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/desktop/apps/open", json={"app": "evil_unknown_bin"}
            ).status_code
            == 403
        )

        # 2. Open permitted project folder & block unauthorized/sensitive files
        r_open = client.post("/v1/desktop/files/open", json={"path": str(ws)})
        assert r_open.status_code == 200 and opened_paths[-1] == ws.resolve()
        assert (
            client.post(
                "/v1/desktop/files/open", json={"path": str(outside)}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/desktop/files/open", json={"path": str(env_file)}
            ).status_code
            == 403
        )

        # 3. Search authorized directories -> latest PDF report comes first; root blocked
        srch = client.get(
            "/v1/desktop/files/search", params={"q": "report", "extension": ".pdf"}
        )
        assert srch.status_code == 200
        matches = srch.json()["matches"]
        assert len(matches) == 2 and matches[0]["name"] == "q4_final_report.pdf"
        assert (
            client.get(
                "/v1/desktop/files/search", params={"directory": str(Path(ws.anchor))}
            ).status_code
            == 403
        )

        # 4. Read permitted document offline & refuse .env / outside dir
        doc = client.post("/v1/desktop/files/read", json={"path": str(readme)})
        assert (
            doc.status_code == 200
            and "Controlled desktop docs" in doc.json()["content"]
        )
        assert (
            client.post(
                "/v1/desktop/files/read", json={"path": str(env_file)}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/desktop/files/read",
                json={"path": str(outside / "secret_notes.txt")},
            ).status_code
            == 403
        )

        # 5. Clipboard requires explicit user permission (202 -> grant/approve -> 200)
        unperm_clip = client.post("/v1/desktop/clipboard", json={"action": "read"})
        assert (
            unperm_clip.status_code == 202
            and unperm_clip.json()["approval_required"] is True
        )

        grant_clip = client.post(
            "/v1/desktop/clipboard", json={"action": "read", "approved": True}
        )
        assert (
            grant_clip.status_code == 200
            and grant_clip.json()["content"] == "initial desktop clip"
        )

        # Writing API key to clipboard must be refused
        secret_clip = client.post(
            "/v1/desktop/clipboard",
            json={
                "action": "write",
                "text": "sk-proj-abcdefghijklmnopqrstuvwxyz123456",
                "approved": True,
            },
        )
        assert secret_clip.status_code == 403
        assert (
            client.post(
                "/v1/desktop/clipboard",
                json={
                    "action": "write",
                    "text": "clean copied snippet",
                    "approved": True,
                },
            ).status_code
            == 200
        )
        assert clipboard_box["text"] == "clean copied snippet"

        # ToolExecutor clipboard_read works when approved cleanly
        blocked_tool = container.tool_executor.execute_call(
            ToolCall(id="clip_1", name="clipboard_read", arguments={})
        )
        assert blocked_tool.success is False
        ok_tool = container.tool_executor.execute_call(
            ToolCall(id="clip_2", name="clipboard_read", arguments={"approved": True})
        )
        assert ok_tool.success and "clean copied snippet" in ok_tool.content

        # 6. Screenshot requires explicit permission (202 -> approved PNG written locally)
        unperm_shot = client.post("/v1/desktop/screenshot", json={})
        assert (
            unperm_shot.status_code == 202
            and unperm_shot.json()["approval_required"] is True
        )
        ok_shot = client.post(
            "/v1/desktop/screenshot", json={"filename": "desk_verify", "approved": True}
        )
        assert ok_shot.status_code == 200
        shot_file = Path(ok_shot.json()["path"])
        assert shot_file.is_file() and shot_file.read_bytes().startswith(
            b"\x89PNG\r\n\x1a\n"
        )
    container.close()


def test_desktop_7_to_12_metrics_procs_windows_sites_workflows_notifs_and_emergency_stop(
    tmp_path: Path,
) -> None:
    container, ds, ws, outside = _build_env(tmp_path)

    killed: list[int] = []
    win_actions: list[tuple[int, str]] = []
    opened_urls: list[str] = []
    wf_runs: list[tuple[list[str], Path]] = []

    ds._process_list_fn = lambda: [
        {"name": "System", "pid": 4, "session": "Services", "memory_kb": 128},
        {"name": "csrss.exe", "pid": 512, "session": "Services", "memory_kb": 4096},
        {"name": "ollama.exe", "pid": 4200, "session": "Console", "memory_kb": 250000},
        {"name": "python.exe", "pid": 4201, "session": "Console", "memory_kb": 42000},
    ]
    ds._process_kill_fn = lambda pid: (
        (killed.append(pid) or True) if pid == 4201 else False
    )
    ds._window_enum_fn = lambda: [
        {"hwnd": 1001, "title": "Visual Studio Code - jarvis", "pid": 4202},
        {"hwnd": 1002, "title": "PowerShell 7", "pid": 4203},
    ]
    ds._window_action_fn = lambda hwnd, act: (
        win_actions.append((hwnd, act))
        or {"hwnd": hwnd, "action": act, "applied": True}
    )
    ds._url_open_fn = lambda url: opened_urls.append(url) or True
    ds._workflow_runner_fn = lambda cmd, cwd: (
        wf_runs.append((cmd, cwd))
        or {"returncode": 0, "stdout": "5 passed", "stderr": ""}
    )
    ds._win_notif_reader_fn = lambda apps, lim: (
        [
            {
                "id": "win_1",
                "source": "windows_toast",
                "app_id": "VisualStudioCode",
                "title": "Build Succeeded",
                "message": "0 warnings",
                "arrival_time": "2026-12-14",
            }
        ],
        "ok",
    )

    app = create_app(container, mount_static=False)
    with TestClient(app) as client:
        # 7. CPU, RAM, GPU, Disk metrics offline
        met = client.get("/v1/desktop/metrics")
        assert met.status_code == 200
        md = met.json()
        assert md["cpu_cores"] >= 1 and md["ram_total_gb"] > 0 and len(md["disks"]) >= 1

        # 8. Selected processes & protected OS kill refusal + HITL approval
        procs = client.get("/v1/desktop/processes").json()["processes"]
        assert any(p["name"] == "ollama.exe" for p in procs)
        assert (
            client.post(
                "/v1/desktop/processes/stop", json={"pid": 512, "approved": True}
            ).status_code
            == 403
        )
        assert (
            client.post("/v1/desktop/processes/stop", json={"pid": 4201}).status_code
            == 202
        )
        ok_kill = client.post(
            "/v1/desktop/processes/stop", json={"pid": 4201, "approved": True}
        )
        assert ok_kill.status_code == 200 and killed == [4201]

        # 9. Configured websites (github ok, arbitrary unconfigured site denied)
        assert (
            client.post(
                "/v1/desktop/websites/open", json={"site": "GitHub"}
            ).status_code
            == 200
        )
        assert opened_urls[-1] == "https://github.com"
        assert (
            client.post(
                "/v1/desktop/websites/open",
                json={"site": "https://untrusted.example.com"},
            ).status_code
            == 403
        )

        # 10. Window enumeration & focus / approval-gated close
        wins = client.get("/v1/desktop/windows").json()["windows"]
        assert len(wins) == 2
        assert (
            client.post(
                "/v1/desktop/windows/control",
                json={"window": "Visual Studio", "action": "focus"},
            ).status_code
            == 200
        )
        assert win_actions[-1] == (1001, "focus")
        assert (
            client.post(
                "/v1/desktop/windows/control", json={"window": 1002, "action": "close"}
            ).status_code
            == 202
        )
        assert (
            client.post(
                "/v1/desktop/windows/control",
                json={"window": 1002, "action": "close", "approved": True},
            ).status_code
            == 200
        )

        # 11. Approved development workflows (approval-gated, rejects unauthorized cwd)
        assert (
            client.post(
                "/v1/desktop/workflows/run",
                json={"workflow_id": "project_tests", "project_path": str(ws)},
            ).status_code
            == 202
        )
        assert (
            client.post(
                "/v1/desktop/workflows/run",
                json={
                    "workflow_id": "project_tests",
                    "project_path": str(outside),
                    "approved": True,
                },
            ).status_code
            == 403
        )
        wf_ok = client.post(
            "/v1/desktop/workflows/run",
            json={
                "workflow_id": "project_tests",
                "project_path": str(ws),
                "approved": True,
            },
        )
        assert wf_ok.status_code == 200 and wf_runs[-1][0][0] == sys.executable

        # 12. System notifications
        notifs = client.get("/v1/desktop/notifications").json()["notifications"]
        assert any(
            n["source"] == "windows_toast" and "Build Succeeded" in n["title"]
            for n in notifs
        )

        # Emergency Stop blocks all desktop operations with HTTP 423 + records audit!
        es = client.post("/v1/desktop/emergency-stop", json={"reason": "Safety drill"})
        assert es.status_code == 200 and es.json()["emergency_stop"] is True
        assert (
            client.post("/v1/desktop/apps/open", json={"app": "notepad"}).status_code
            == 423
        )
        assert client.get("/v1/desktop/files/search").status_code == 423
        assert (
            client.post(
                "/v1/desktop/websites/open", json={"site": "github"}
            ).status_code
            == 423
        )

        audit = container.audit_logger.list_events(limit=25)
        assert any(ev["action_taken"] == "emergency_stop" for ev in audit)

        # Reset Emergency Stop restores access cleanly
        assert client.post("/v1/desktop/emergency-stop/reset").status_code == 200
        assert (
            client.post(
                "/v1/desktop/apps/open", json={"app": "notepad", "dry_run": True}
            ).status_code
            == 200
        )

        # Also test PluginManager `windows_desktop` integration cleanly
        plug = client.post(
            "/v1/plugins/windows_desktop/execute",
            json={"arguments": {"operation": "system_metrics"}},
        )
        assert plug.status_code == 200 and plug.json()["result"]["cpu_cores"] >= 1
    container.close()


def test_desktop_voice_commands_all_examples_and_emergency_stop(tmp_path: Path) -> None:
    container, ds, ws, _outside = _build_env(tmp_path)

    launched: list[list[str]] = []
    opened: list[Path] = []
    urls: list[str] = []
    workflows: list[list[str]] = []
    ds._launcher_fn = lambda cmd: (launched.append(cmd) or 0) or 9999
    ds._opener_fn = lambda p: opened.append(p)
    ds._url_open_fn = lambda u: urls.append(u) or True
    ds._workflow_runner_fn = lambda cmd, _cwd: (
        workflows.append(cmd) or {"returncode": 0, "stdout": "ok", "stderr": ""}
    )
    _make_pdf(ws / "latest_quarterly_report.pdf", "pdf")

    vc = container.voice_controller

    r1 = vc.process_transcript(
        "Hey Jarvis, open VS Code.", require_wake=True, speak=False
    )
    assert r1["intent"] == "desktop_open_app" and r1["data"]["app"] == "vscode"

    r2 = vc.process_transcript(
        "Jarvis, open my Jarvis project.", require_wake=True, speak=False
    )
    assert r2["intent"] == "desktop_open_path" and opened[-1] == ws.resolve()

    r3 = vc.process_transcript(
        "Jarvis, find my latest PDF report.", require_wake=True, speak=False
    )
    assert r3["intent"] == "desktop_find_file"
    assert "latest_quarterly_report.pdf" in r3["response"]

    r4 = vc.process_transcript(
        "Jarvis, check GPU usage.", require_wake=True, speak=False
    )
    assert r4["intent"] == "desktop_gpu_usage" and r4["ok"] is True

    r5 = vc.process_transcript(
        "Jarvis, how much RAM is available?", require_wake=True, speak=False
    )
    assert r5["intent"] == "desktop_ram_available" and "RAM" in r5["response"]

    r6 = vc.process_transcript("Jarvis, open GitHub.", require_wake=True, speak=False)
    assert r6["intent"] == "desktop_open_website" and urls[-1] == "https://github.com"

    # Running project tests by voice requires HITL confirmation
    r7 = vc.process_transcript(
        "Jarvis, run my project tests.", require_wake=True, speak=False
    )
    assert (
        r7["intent"] == "desktop_run_workflow" and r7["requires_confirmation"] is True
    )
    assert workflows == []
    conf = vc.process_transcript(
        f"confirm {r7['data']['approval_id']}", require_wake=False, speak=False
    )
    assert conf["data"]["approved"] is True and len(workflows) == 1

    # Voice Emergency Stop locks desktop immediately
    r8 = vc.process_transcript(
        "Jarvis, emergency stop desktop", require_wake=True, speak=False
    )
    assert r8["intent"] == "desktop_emergency_stop" and ds.policy.emergency_stop is True
    container.close()


def test_live_windows_native_apis_plugin_hitl_and_policy_persistence(
    tmp_path: Path,
) -> None:
    import platform

    from jarvis.desktop.windows import (
        _detect_cpu_load_pct,
        _list_disk_volumes,
        _windows_enum_windows,
        _windows_list_processes,
    )

    # 1. Verify live native OS hardware/process/disk/window enumeration cleanly (zero timeouts)
    disks = _list_disk_volumes()
    assert len(disks) >= 1 and disks[0]["total_gb"] > 0
    procs = _windows_list_processes()
    assert len(procs) >= 1 and isinstance(procs[0]["pid"], int)
    wins = _windows_enum_windows()
    assert isinstance(wins, list)
    if platform.system().lower() == "windows":
        cpu_pct = _detect_cpu_load_pct()
        assert cpu_pct is not None and 0.0 <= cpu_pct <= 100.0
        # Check D:\ is detected alongside C:\ on multi-volume Windows hosts if present
        if Path("D:\\").exists():
            assert any(d["drive"].upper().startswith("D:") for d in disks)

    # 2. Verify PluginManager dynamic approval + Desktop policy persistence across restart
    container, ds, ws, _outside = _build_env(tmp_path)
    ds._screenshot_fn = lambda out: {
        "path": str(out),
        "width": 100,
        "height": 100,
        "size_bytes": 128,
    }
    ds.update_policy(
        allow_clipboard=True,
        add_website=("localdocs", "https://docs.python.org/3/"),
    )

    app = create_app(container, mount_static=False)
    with TestClient(app) as client:
        # Unapproved sensitive operation via /v1/plugins/windows_desktop/execute requires HITL approval
        denied = client.post(
            "/v1/plugins/windows_desktop/execute",
            json={"arguments": {"operation": "screenshot", "filename": "plug_shot"}},
        )
        assert denied.status_code == 202
        pending = client.get("/v1/approvals/pending").json()["pending"]
        shot_req = next(
            p for p in pending if p.get("action_type") == "plugin:windows_desktop"
        )
        # Approve & re-execute with approved_id
        client.post(f"/v1/approvals/{shot_req['id']}/resolve", json={"approve": True})
        ok = client.post(
            "/v1/plugins/windows_desktop/execute",
            json={
                "arguments": {"operation": "screenshot", "filename": "plug_shot"},
                "approved_id": shot_req["id"],
            },
        )
        assert ok.status_code == 200 and ok.json()["result"]["captured"] is True

        # Trigger emergency stop and verify state persists cleanly across runtime restart!
        client.post("/v1/desktop/emergency-stop", json={"reason": "Persist check"})
    container.close()

    reloaded = build_runtime(home=tmp_path / "jarvis_home", probe_fn=lambda: False)
    try:
        st = reloaded.desktop_service.status()
        assert st["emergency_stop"] is True
        assert st["allow_clipboard"] is True
        assert st["configured_websites"]["localdocs"] == "https://docs.python.org/3/"
        assert str(ws.resolve()) in [
            str(Path(d).resolve()) for d in st["authorized_dirs"]
        ]
    finally:
        reloaded.close()
