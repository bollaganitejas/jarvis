"""Observability, sessions, skills, approvals, learning, digest, speech, security, scheduler & webhooks."""

from __future__ import annotations

import json
import os
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

from jarvis.api.middleware import request_timezone
from jarvis.api.schemas import (
    AnalyticsConsentRequest,
    ApprovalResolveRequest,
    CloudKeysUpdateRequest,
    DigestGenerateRequest,
    EvalRunRequest,
    NotificationCreateRequest,
    NotificationSettingsRequest,
    PersonalOptimizeRequest,
    PersonalSkillCreateRequest,
    PersonalSkillRunRequest,
    PersonalSkillUpdateRequest,
    ProactiveReminderCreateRequest,
    SchedulerCreateRequest,
    SessionCheckpointRequest,
    SessionCreateRequest,
    SessionRewindRequest,
    SkillImportRequest,
    TraceFeedbackRequest,
    TTSRequest,
    VoiceCommandRequest,
    VoiceServiceControlRequest,
    VoiceSettingsUpdateRequest,
    VoiceWakeRequest,
)
from jarvis.channels import ChannelMessage
from jarvis.core.container import RuntimeContainer
from jarvis.core.registry import MinerRegistry, SpeechRegistry, TTSRegistry
from jarvis.engines.routing import OfflineModeError
from jarvis.security import build_data_boundary_report, verify_webhook_hmac
from jarvis.speech import VoiceResourceLimitError, offline_speech_readiness, speech_health_summary


def create_ops_router(container: RuntimeContainer) -> APIRouter:
    """Mount operational, observability, security, learning, speech, scheduler & webhook routes."""
    router = APIRouter(tags=["operations"])

    # Observability & Budget -------------------------------------------------
    @router.get("/v1/telemetry/summary")
    def telemetry_summary() -> dict[str, Any]:
        return container.telemetry_store.summary()

    @router.get("/v1/telemetry/recent")
    def telemetry_recent(limit: int = 50) -> dict[str, Any]:
        return {"records": container.telemetry_store.list_recent(limit=limit)}

    @router.get("/v1/budget")
    def get_budget() -> dict[str, Any]:
        return container.telemetry_store.savings_summary(
            monthly_budget_usd=container.config.telemetry.monthly_budget_usd
        )

    @router.get("/metrics")
    def prometheus_metrics() -> Response:
        s = container.telemetry_store.summary()
        sav = container.telemetry_store.savings_summary(
            monthly_budget_usd=container.config.telemetry.monthly_budget_usd
        )
        lines = [
            "# HELP jarvis_inference_calls_total Total recorded inference completions",
            "# TYPE jarvis_inference_calls_total counter",
            f"jarvis_inference_calls_total {s['total_calls']}",
            f"jarvis_local_calls_total {s['local_calls']}",
            f"jarvis_cloud_calls_total {s['cloud_calls']}",
            f"jarvis_local_ratio {s['local_ratio']}",
            f"jarvis_total_tokens_total {s['total_tokens']}",
            f"jarvis_estimated_savings_usd {s['estimated_savings_usd']}",
            f"jarvis_monthly_spend_usd {sav['monthly_spend_usd']}",
            f"jarvis_total_energy_joules {s['total_energy_joules']}",
            f"jarvis_avg_throughput_tok_per_sec {s['avg_throughput_tok_per_sec']}",
        ]
        return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    # Traces -----------------------------------------------------------------
    @router.get("/v1/traces")
    def list_traces(limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return {"traces": container.trace_store.list_traces(limit=limit, offset=offset)}

    @router.get("/v1/traces/search")
    def search_traces(q: str = "", limit: int = 20) -> dict[str, Any]:
        return {"traces": container.trace_store.search_traces(q, limit=limit)}

    @router.get("/v1/traces/{trace_id}")
    def get_trace(trace_id: str) -> dict[str, Any]:
        tr = container.trace_store.get_trace(trace_id)
        if tr is None:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id} not found.")
        return {
            "trace_id": tr.trace_id,
            "query": tr.query,
            "agent": tr.agent,
            "model": tr.model,
            "engine": tr.engine,
            "result": tr.result,
            "outcome": tr.outcome,
            "feedback": tr.feedback,
            "started_at": tr.started_at,
            "ended_at": tr.ended_at,
            "total_tokens": tr.total_tokens,
            "total_latency_seconds": tr.total_latency_seconds,
            "steps": [
                {
                    "step_type": st.step_type.value,
                    "timestamp": st.timestamp,
                    "duration_seconds": st.duration_seconds,
                    "input": st.input,
                    "output": st.output,
                }
                for st in tr.steps
            ],
        }

    @router.post("/v1/traces/{trace_id}/feedback")
    def rate_trace(trace_id: str, req: TraceFeedbackRequest) -> dict[str, Any]:
        ok = container.trace_store.record_feedback(trace_id, req.feedback, outcome=req.outcome)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id} not found.")
        return {"updated": True, "trace_id": trace_id, "feedback": req.feedback}

    # Sessions ---------------------------------------------------------------
    @router.get("/v1/sessions")
    def list_sessions(active_only: bool = True, limit: int = 50) -> dict[str, Any]:
        sessions = container.session_store.list_sessions(active_only=active_only, limit=limit)
        return {
            "sessions": [
                {
                    "session_id": s.session_id,
                    "user_id": s.user_id,
                    "display_name": s.display_name,
                    "message_count": len(s.messages),
                    "channels": s.channel_ids,
                    "last_activity": s.last_activity,
                }
                for s in sessions
            ]
        }

    @router.post("/v1/sessions", status_code=201)
    def create_session(req: SessionCreateRequest) -> dict[str, Any]:
        s = container.session_store.get_or_create(
            req.user_id,
            channel=req.channel,
            channel_user_id=req.channel_user_id or req.user_id,
            display_name=req.display_name,
        )
        return {"session_id": s.session_id, "user_id": s.user_id, "created_at": s.created_at}

    @router.get("/v1/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        s = container.session_store.get(session_id)
        if s is None:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found.")
        return {
            "session_id": s.session_id,
            "user_id": s.user_id,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "channel": m.channel,
                    "timestamp": m.timestamp,
                }
                for m in s.messages
            ],
            "channels": s.channel_ids,
        }

    @router.post("/v1/sessions/{session_id}/checkpoint")
    def checkpoint_session(session_id: str, req: SessionCheckpointRequest) -> dict[str, Any]:
        cp = container.session_store.checkpoint(session_id, label=req.label)
        return {"checkpoint_id": cp.checkpoint_id, "message_count": cp.message_count}

    @router.post("/v1/sessions/{session_id}/rewind")
    def rewind_session(session_id: str, req: SessionRewindRequest) -> dict[str, Any]:
        try:
            removed = container.session_store.rewind(session_id, req.checkpoint_id)
            return {"rewound": True, "messages_removed": removed}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Skills & Approvals -----------------------------------------------------
    @router.get("/v1/skills")
    def list_skills() -> dict[str, Any]:
        return {
            "skills": [
                {
                    "name": s.name,
                    "description": s.description,
                    "version": s.version,
                    "tools": s.tools,
                    "depends_on": s.depends_on,
                    "tags": s.tags,
                    "source_format": s.source_format,
                }
                for s in container.skill_manager.list_skills()
            ]
        }

    @router.post("/v1/skills/import")
    def import_skill(req: SkillImportRequest) -> dict[str, Any]:
        if req.url:
            try:
                sk = container.skill_manager.import_from_github(req.url)
                return {"imported": sk.name, "description": sk.description}
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if req.manifest:
            from jarvis.skills import parse_hermes_skill, parse_openclaw_skill

            sk = (
                parse_openclaw_skill(req.manifest)
                if "capabilities" in req.manifest
                else parse_hermes_skill(req.manifest)
            )
            container.skill_manager.save_skill(sk)
            return {"imported": sk.name, "description": sk.description}
        raise HTTPException(status_code=400, detail="Provide either `url` or `manifest`.")

    @router.get("/v1/skills/personal")
    def list_personal_skills() -> dict[str, Any]:
        if container.proactive_service is None:
            return {"skills": []}
        return {"skills": container.proactive_service.list_personal_skills()}

    @router.post("/v1/skills/personal", status_code=201)
    def create_personal_skill(req: PersonalSkillCreateRequest) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        try:
            return container.proactive_service.create_personal_skill(
                name=req.name,
                description=req.description,
                trigger_phrase=req.trigger_phrase,
                steps=req.steps,
                instruction=req.instruction,
                enabled=req.enabled,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/v1/skills/personal/{skill_id}")
    def get_personal_skill(skill_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        sk = container.proactive_service.get_personal_skill(skill_id)
        if sk is None:
            raise HTTPException(status_code=404, detail="Personal skill not found.")
        return sk

    @router.put("/v1/skills/personal/{skill_id}")
    def update_personal_skill(skill_id: str, req: PersonalSkillUpdateRequest) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        sk = container.proactive_service.update_personal_skill(
            skill_id,
            name=req.name,
            description=req.description,
            trigger_phrase=req.trigger_phrase,
            steps=req.steps,
            enabled=req.enabled,
        )
        if sk is None:
            raise HTTPException(status_code=404, detail="Personal skill not found.")
        return sk

    @router.post("/v1/skills/personal/{skill_id}/enable")
    def enable_personal_skill(skill_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        sk = container.proactive_service.update_personal_skill(skill_id, enabled=True)
        if sk is None:
            raise HTTPException(status_code=404, detail="Personal skill not found.")
        return sk

    @router.post("/v1/skills/personal/{skill_id}/disable")
    def disable_personal_skill(skill_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        sk = container.proactive_service.update_personal_skill(skill_id, enabled=False)
        if sk is None:
            raise HTTPException(status_code=404, detail="Personal skill not found.")
        return sk

    @router.delete("/v1/skills/personal/{skill_id}")
    def delete_personal_skill(skill_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        if not container.proactive_service.delete_personal_skill(skill_id):
            raise HTTPException(status_code=404, detail="Personal skill not found.")
        return {"deleted": True, "id": skill_id}

    @router.post("/v1/skills/personal/{skill_id}/run")
    def run_personal_skill(skill_id: str, req: PersonalSkillRunRequest | None = None) -> Any:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Personal skills service unavailable.")
        try:
            res = container.proactive_service.run_personal_skill(
                skill_id, approved_id=(req.approved_id if req else "")
            )
            if res.get("approval_required"):
                from fastapi.responses import JSONResponse

                return JSONResponse(status_code=202, content=res)
            return res
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/v1/approvals/pending")
    def list_pending_approvals() -> dict[str, Any]:
        return {"pending": container.approval_store.list_pending()}

    @router.post("/v1/approvals/{action_id}/resolve")
    def resolve_approval(action_id: str, req: ApprovalResolveRequest) -> dict[str, Any]:
        resolved = container.approval_store.resolve(
            action_id, approve=req.approve, remember=req.remember, notes=req.notes
        )
        if resolved is None:
            raise HTTPException(status_code=404, detail=f"Approval action {action_id} not found.")
        return resolved

    # Learning, Optimization, Evals & Mining ---------------------------------
    @router.get("/v1/learning/history")
    def learning_history(limit: int = 50) -> dict[str, Any]:
        return {"history": container.learning_orchestrator.get_history(limit=limit)}

    @router.post("/v1/learning/run")
    def trigger_learning_cycle() -> dict[str, Any]:
        return container.learning_orchestrator.run_cycle(
            min_quality=container.config.learning.min_quality,
            min_sft_pairs=container.config.learning.min_sft_pairs,
            min_improvement=container.config.learning.min_improvement,
            min_traces_per_skill=container.config.learning.min_traces_per_skill,
        )

    @router.get("/v1/optimize/runs")
    def list_optimize_runs() -> dict[str, Any]:
        return {"runs": container.optimizer_store.list_runs()}

    @router.post("/v1/optimize/personal")
    def run_personal_optimize(req: PersonalOptimizeRequest) -> dict[str, Any]:
        return container.personal_synthesizer.run_personal_optimization(
            workflow_id=req.workflow_id, max_trials=req.max_trials
        )

    @router.get("/v1/evals/benchmarks")
    def list_eval_benchmarks() -> dict[str, Any]:
        from jarvis.evals import BUILTIN_BENCHMARKS

        return {"benchmarks": [{"name": k, "items": len(v)} for k, v in BUILTIN_BENCHMARKS.items()]}

    @router.post("/v1/evals/run")
    def run_eval_benchmark(req: EvalRunRequest) -> dict[str, Any]:
        try:
            return container.eval_runner.run_benchmark(
                req.benchmark,
                model=req.model or container.config.intelligence.default_model,
                engine=req.engine or container.config.engine.default,
                output_dir=container.home / "eval_runs",
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/v1/mining/status")
    def mining_status() -> dict[str, Any]:
        return {
            "miners": MinerRegistry.keys(),
            "recent_stats": container.mining_sidecar.recent_stats(limit=20),
        }

    # Morning Digest & Speech ------------------------------------------------
    @router.get("/api/digest")
    def list_digests(limit: int = 10) -> dict[str, Any]:
        rows = container.db_manager.core.fetchall("SELECT * FROM digests ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["sections"] = json.loads(d.pop("sections_json", "[]") or "[]")
            d["sources_used"] = json.loads(d.pop("sources_used_json", "[]") or "[]")
            out.append(d)
        return {"digests": out}

    @router.post("/api/digest/generate")
    def generate_digest(req: DigestGenerateRequest) -> dict[str, Any]:
        tz_name = request_timezone.get() or container.config.digest.timezone
        return container.digest_store.generate_digest(
            sections=req.sections or container.config.digest.sections,
            timezone_name=tz_name,
        )

    @router.get("/v1/speech/health")
    def speech_health() -> dict[str, Any]:
        return {
            **speech_health_summary(container.credentials),
            "offline": offline_speech_readiness(container.home),
        }

    @router.post("/v1/speech/stt")
    async def speech_stt(
        file: Annotated[UploadFile, File()],
        backend: str = "faster_whisper",
    ) -> dict[str, Any]:
        if (
            container.connectivity is not None
            and container.connectivity.offline_only
            and backend in {"openai_whisper", "deepgram"}
        ):
            raise HTTPException(
                status_code=503,
                detail=f"Cloud STT backend '{backend}' is blocked in offline-only mode.",
            )
        if not SpeechRegistry.contains(backend):
            raise HTTPException(status_code=404, detail=f"Unknown STT backend: {backend}")
        data = await file.read()
        cls = SpeechRegistry.get(backend)
        try:
            adapter = cls(credentials=container.credentials)
            return adapter.transcribe(data, filename=file.filename or "audio.wav")
        except PermissionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post("/v1/speech/tts")
    def speech_tts(req: TTSRequest) -> Response:
        if (
            container.connectivity is not None
            and container.connectivity.offline_only
            and req.backend in {"openai", "cartesia", "elevenlabs"}
        ):
            raise HTTPException(
                status_code=503,
                detail=f"Cloud TTS backend '{req.backend}' is blocked in offline-only mode.",
            )
        if not TTSRegistry.contains(req.backend):
            raise HTTPException(status_code=404, detail=f"Unknown TTS backend: {req.backend}")
        cls = TTSRegistry.get(req.backend)
        try:
            adapter = cls(credentials=container.credentials)
            audio = adapter.synthesize(req.text, voice=req.voice, speed=req.speed)
            return Response(content=audio, media_type="audio/wav")
        except PermissionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post("/v1/speech/tts/stream")
    def speech_tts_stream(req: TTSRequest) -> StreamingResponse:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        try:
            chunks = container.voice_controller.synthesize_speech_chunks(
                req.text,
                backend=req.backend or None,
                voice=None if req.voice == "default" else req.voice,
                speed=req.speed,
            )
        except OfflineModeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        def _sse_audio():
            for ch in chunks:
                yield f"data: {json.dumps(ch)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_sse_audio(), media_type="text/event-stream")

    @router.get("/v1/voice/status")
    def voice_status() -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.status()

    @router.post("/v1/voice/wake")
    def voice_wake(req: VoiceWakeRequest) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.wake(phrase=req.phrase)

    @router.post("/v1/voice/interrupt")
    def voice_interrupt() -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.interrupt()

    @router.post("/v1/voice/command")
    def voice_command(req: VoiceCommandRequest) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        try:
            return container.voice_controller.process_transcript(
                req.transcript,
                require_wake=req.require_wake,
                speak=req.speak,
            )
        except OfflineModeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/v1/voice/audio")
    async def voice_audio(
        file: Annotated[UploadFile, File()],
        stt_backend: str | None = None,
        require_wake: bool = True,
        speak: bool | None = None,
        bypass_vad: bool = False,
    ) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        data = await file.read()
        try:
            return container.voice_controller.process_audio(
                data,
                stt_backend=stt_backend,
                require_wake=require_wake,
                speak=speak,
                bypass_vad=bypass_vad,
            )
        except OfflineModeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except VoiceResourceLimitError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/v1/voice/devices")
    def voice_devices() -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.list_devices()

    @router.post("/v1/voice/calibrate")
    async def voice_calibrate(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        data = await file.read()
        try:
            return container.voice_controller.calibrate_microphone(data)
        except VoiceResourceLimitError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc

    @router.post("/v1/voice/service")
    def voice_service_control(req: VoiceServiceControlRequest) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.service_control(req.action)

    @router.post("/v1/voice/settings")
    def update_voice_settings(req: VoiceSettingsUpdateRequest) -> dict[str, Any]:
        if container.voice_controller is None:
            raise HTTPException(status_code=503, detail="Voice controller unavailable.")
        return container.voice_controller.update_settings(
            **{k: v for k, v in req.model_dump().items() if v is not None}
        )

    # Security, Boundary Scan, Audit, Analytics & Updates --------------------
    @router.get("/v1/security/scan")
    def security_boundary_scan() -> dict[str, Any]:
        return build_data_boundary_report(container.config, container.home).to_dict()

    @router.get("/v1/security/audit")
    def security_audit_events(limit: int = 100) -> dict[str, Any]:
        rows = container.db_manager.audit.fetchall(
            "SELECT * FROM security_events ORDER BY id DESC LIMIT ?", (limit,)
        )
        return {"events": [dict(r) for r in rows]}

    @router.get("/v1/security/audit/verify")
    def verify_merkle_audit() -> dict[str, Any]:
        valid, detail = container.audit_logger.verify_chain()
        return {"valid": valid, "checked_or_failed_id": detail}

    @router.get("/v1/analytics/status")
    def analytics_status() -> dict[str, Any]:
        return container.analytics_service.status()

    @router.post("/v1/analytics/consent")
    def update_analytics_consent(req: AnalyticsConsentRequest) -> dict[str, Any]:
        return container.analytics_service.set_consent(
            enabled=req.enabled, leaderboard_enabled=req.leaderboard_enabled
        )

    @router.get("/v1/updates/check")
    def updates_check() -> dict[str, Any]:
        from jarvis.services.updater import check_for_updates

        return check_for_updates()

    @router.get("/v1/settings/keys")
    def settings_keys_status() -> dict[str, Any]:
        return {
            "cloud": container.credentials.cloud_key_status(),
            "credentials_path": str(container.credentials.path),
        }

    @router.post("/v1/settings/keys")
    def update_cloud_keys(req: CloudKeysUpdateRequest) -> dict[str, Any]:
        for prov, key in req.keys.items():
            if key and key.strip():
                container.credentials.set_cloud_key(prov, key.strip())
        return {"cloud": container.credentials.cloud_key_status(), "updated": True}

    # Scheduler & Webhooks ---------------------------------------------------
    @router.get("/v1/scheduler/tasks")
    def list_scheduled_tasks() -> dict[str, Any]:
        return {"tasks": container.task_scheduler.store.list_tasks()}

    @router.post("/v1/scheduler/tasks", status_code=201)
    def create_scheduled_task(req: SchedulerCreateRequest) -> dict[str, Any]:
        return container.task_scheduler.create_task(
            name=req.name,
            prompt=req.prompt,
            schedule=req.schedule,
            agent=req.agent,
            tools=req.tools,
        )

    @router.post("/v1/scheduler/run-due")
    def run_due_scheduler_tasks() -> dict[str, Any]:
        task_runs = container.task_scheduler.run_due_tasks()
        agent_runs = container.agent_scheduler.run_due_agents()
        return {"task_runs": task_runs, "agent_runs": agent_runs}

    @router.post("/webhooks/{channel}")
    async def receive_webhook(channel: str, request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        sig = request.headers.get("X-Hub-Signature-256") or request.headers.get("X-Jarvis-Signature")
        ch_cfg = container.config.channels.get(channel, {})
        secret = str(
            ch_cfg.get("webhook_secret")
            or os.environ.get(f"JARVIS_WEBHOOK_SECRET_{channel.upper()}")
            or os.environ.get("JARVIS_WEBHOOK_SECRET", "")
        )
        if not verify_webhook_hmac(raw_body, sig, secret):
            raise HTTPException(
                status_code=401,
                detail="Webhook signature verification failed or webhook secret unconfigured.",
            )
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Invalid webhook JSON body.") from exc

        msg = ChannelMessage(
            channel=channel,
            sender_id=str(payload.get("sender_id") or payload.get("from") or "webhook_user"),
            text=str(payload.get("text") or payload.get("body") or payload.get("message") or ""),
            metadata=payload,
        )
        reply = container.channel_gateway.handle_inbound(msg)
        return {"ok": True, "channel": channel, "reply": reply}

    # Notifications ----------------------------------------------------------
    @router.get("/v1/notifications")
    def list_notifications(unread_only: bool = False, limit: int = 50) -> dict[str, Any]:
        if container.notification_service is None:
            return {"notifications": [], "unread_count": 0}
        items = container.notification_service.list_notifications(unread_only=unread_only, limit=limit)
        return {
            "notifications": items,
            "unread_count": container.notification_service.unread_count(),
        }

    @router.get("/v1/notifications/settings")
    def get_notification_settings() -> dict[str, Any]:
        if container.notification_service is None:
            raise HTTPException(status_code=503, detail="Notification service unavailable.")
        return container.notification_service.get_settings()

    @router.post("/v1/notifications/settings")
    def update_notification_settings(req: NotificationSettingsRequest) -> dict[str, Any]:
        if container.notification_service is None:
            raise HTTPException(status_code=503, detail="Notification service unavailable.")
        return container.notification_service.update_settings(
            **{k: v for k, v in req.model_dump().items() if v is not None}
        )

    @router.post("/v1/notifications/read-all")
    def mark_all_notifications_read() -> dict[str, Any]:
        if container.notification_service is None:
            raise HTTPException(status_code=503, detail="Notification service unavailable.")
        marked = container.notification_service.mark_all_read()
        return {"marked_read": marked, "unread_count": 0}

    @router.post("/v1/notifications/{notification_id}/read")
    def mark_notification_read(notification_id: str) -> dict[str, Any]:
        if container.notification_service is None:
            raise HTTPException(status_code=503, detail="Notification service unavailable.")
        if not container.notification_service.mark_read(notification_id):
            raise HTTPException(status_code=404, detail=f"Notification '{notification_id}' not found.")
        return {
            "id": notification_id,
            "read": True,
            "unread_count": container.notification_service.unread_count(),
        }

    @router.post("/v1/notifications/test", status_code=201)
    def send_test_notification(req: NotificationCreateRequest) -> dict[str, Any]:
        if container.notification_service is None:
            raise HTTPException(status_code=503, detail="Notification service unavailable.")
        return container.notification_service.notify(
            req.event_type,
            req.title,
            req.message,
            severity=req.severity,
            priority=req.priority,
            dedup_key=req.dedup_key,
            quiet_hhmm_override=req.quiet_hhmm_override,
            confidential=req.confidential,
            announce=req.announce,
        )

    # Proactive Reminders, Health Checks & Daily Summaries -------------------
    @router.get("/v1/proactive/reminders")
    def list_proactive_reminders(status: str | None = None, kind: str | None = None) -> dict[str, Any]:
        if container.proactive_service is None:
            return {"reminders": []}
        return {"reminders": container.proactive_service.list_reminders(status=status, kind=kind)}

    @router.post("/v1/proactive/reminders", status_code=201)
    def create_proactive_reminder(req: ProactiveReminderCreateRequest) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        try:
            return container.proactive_service.create_reminder(
                title=req.title,
                message=req.message,
                kind=req.kind,
                project=req.project,
                due_at=req.due_at,
                priority=req.priority,
                repeat_interval_s=req.repeat_interval_s,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/v1/proactive/reminders/{reminder_id}/dismiss")
    def dismiss_proactive_reminder(reminder_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        rem = container.proactive_service.dismiss_reminder(reminder_id)
        if rem is None:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return rem

    @router.delete("/v1/proactive/reminders/{reminder_id}")
    def delete_proactive_reminder(reminder_id: str) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        if not container.proactive_service.delete_reminder(reminder_id):
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return {"deleted": True, "id": reminder_id}

    @router.post("/v1/proactive/check-reminders")
    def trigger_proactive_reminders_check() -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        triggered = container.proactive_service.check_due_reminders()
        return {"triggered_count": len(triggered), "triggered": triggered}

    @router.post("/v1/proactive/health-check")
    def trigger_proactive_health_check() -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        return container.proactive_service.check_system_health()

    @router.post("/v1/proactive/daily-summary")
    def trigger_proactive_daily_summary(announce: bool | None = None) -> dict[str, Any]:
        if container.proactive_service is None:
            raise HTTPException(status_code=503, detail="Proactive service unavailable.")
        return container.proactive_service.generate_daily_summary(announce=announce)

    return router
