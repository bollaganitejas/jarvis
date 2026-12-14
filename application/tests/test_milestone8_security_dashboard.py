"""Milestone 8 tests: separate Jarvis Security REST endpoints & isolated dashboard UX verification."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jarvis.api import create_app
from jarvis.services import build_runtime


def test_security_research_rest_api_workflow_and_scope_gates(
    isolated_jarvis_env: Path,
) -> None:
    rt = build_runtime(home=isolated_jarvis_env, probe_fn=lambda: True)
    try:
        client = TestClient(create_app(rt))

        ov = client.get("/v1/security/research/overview")
        assert ov.status_code == 200
        assert len(ov.json()["domains"]) == 7

        prog = client.post(
            "/v1/security/research/programs",
            json={
                "name": "Local Authorized Web Lab",
                "program_type": "local_lab",
                "domains": ["127.0.0.1"],
                "excluded_targets": ["admin.local"],
            },
        )
        assert prog.status_code == 201
        pid = prog.json()["id"]

        ok_scope = client.post(
            "/v1/security/research/scope-check",
            json={
                "program_id": pid,
                "target": "http://127.0.0.1:8080/api",
                "domain": "web_api",
            },
        )
        assert ok_scope.status_code == 200 and ok_scope.json()["allowed"] is True

        bad_scope = client.post(
            "/v1/security/research/scope-check",
            json={
                "program_id": pid,
                "target": "https://evil.outside.com",
                "domain": "web_api",
            },
        )
        assert bad_scope.status_code == 200 and bad_scope.json()["allowed"] is False

        # Out-of-scope engagement HTTP 403
        blocked_eng = client.post(
            "/v1/security/research/engagements",
            json={
                "program_id": pid,
                "domain": "web_api",
                "target": "https://evil.outside.com",
            },
        )
        assert blocked_eng.status_code == 403

        # In-scope engagement requires HITL approval -> HTTP 202
        pend_eng = client.post(
            "/v1/security/research/engagements",
            json={
                "program_id": pid,
                "domain": "web_api",
                "target": "http://127.0.0.1:8080/api",
            },
        )
        assert pend_eng.status_code == 202
        aid = pend_eng.json()["approval_id"]
        assert (
            client.post(
                f"/v1/approvals/{aid}/resolve", json={"approve": True}
            ).status_code
            == 200
        )

        eng = client.post(
            "/v1/security/research/engagements",
            json={
                "program_id": pid,
                "domain": "web_api",
                "target": "http://127.0.0.1:8080/api",
                "approved_id": aid,
            },
        )
        assert eng.status_code == 201
        eid = eng.json()["id"]

        finding = client.post(
            "/v1/security/research/findings",
            json={
                "engagement_id": eid,
                "severity": "high",
                "title": "Missing CORS Allowlist Validation",
                "description": "Arbitrary origin reflected with Allow-Credentials.",
            },
        )
        assert finding.status_code == 201
        fid = finding.json()["id"]

        triaged = client.patch(
            f"/v1/security/research/findings/{fid}", json={"status": "triaged"}
        )
        assert triaged.status_code == 200 and triaged.json()["status"] == "triaged"

        report = client.post(
            "/v1/security/research/reports",
            json={"engagement_id": eid, "title": "Lab Web API Report"},
        )
        assert report.status_code == 201
        assert "Missing CORS Allowlist Validation" in report.json()["content"]
    finally:
        rt.close()
