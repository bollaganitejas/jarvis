"""Managed Agents lifecycle, tasks, channels, SSE messages, templates, tool catalog, and WS event bridge."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from jarvis.agents.orchestrator import (
    OrchestratorBusyError,
    OrchestratorError,
    OrchestratorHaltedError,
)
from jarvis.api.middleware import authenticate_websocket
from jarvis.api.schemas import (
    AgentMessageRequest,
    ChannelBindRequest,
    CollaborateRequest,
    ManagedAgentCreateRequest,
    ManagedAgentUpdateRequest,
    OrchestratorControlsRequest,
    OrchestratorTaskApproveRequest,
    OrchestratorTaskCancelRequest,
    OrchestratorTaskCreateRequest,
    SpecialistAssignmentRequest,
    TaskCreateRequest,
    TaskUpdateRequest,
    ToolCredentialRequest,
)
from jarvis.core.container import RuntimeContainer
from jarvis.core.events import Event, EventType
from jarvis.core.types import AgentContext
from jarvis.prompts import load_recipes, load_templates
from jarvis.tools import get_tool_catalog


def create_agents_router(container: RuntimeContainer) -> APIRouter:
    """Mount `/v1/managed-agents/*`, `/v1/templates`, `/v1/tools/catalog`, and WS `/v1/agents/events`."""
    router = APIRouter(tags=["agents"])

    @router.get("/v1/managed-agents")
    def list_managed_agents(include_archived: bool = False) -> dict[str, Any]:
        return {"agents": container.agent_manager.list_agents(include_archived=include_archived)}

    @router.post("/v1/managed-agents", status_code=201)
    def create_managed_agent(req: ManagedAgentCreateRequest) -> dict[str, Any]:
        if not req.name.strip():
            raise HTTPException(status_code=400, detail="Agent name is required.")
        return container.agent_manager.create_agent(
            name=req.name,
            agent_type=req.agent_type,
            template_id=req.template_id,
            model=req.model,
            engine=req.engine,
            schedule_type=req.schedule_type,
            schedule_value=req.schedule_value,
            tools=req.tools,
            skills=req.skills,
            system_prompt=req.system_prompt,
            learning_enabled=req.learning_enabled,
            budget_usd=req.budget_usd,
        )

    @router.get("/v1/managed-agents/{agent_id}")
    def get_managed_agent(agent_id: str) -> dict[str, Any]:
        ag = container.agent_manager.get_agent(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return ag

    @router.patch("/v1/managed-agents/{agent_id}")
    def update_managed_agent(agent_id: str, req: ManagedAgentUpdateRequest) -> dict[str, Any]:
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        ag = container.agent_manager.update_agent(agent_id, **updates)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return ag

    @router.delete("/v1/managed-agents/{agent_id}")
    def delete_managed_agent(agent_id: str) -> dict[str, Any]:
        if not container.agent_manager.delete_agent(agent_id):
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return {"deleted": True, "agent_id": agent_id}

    @router.post("/v1/managed-agents/{agent_id}/pause")
    def pause_agent(agent_id: str) -> dict[str, Any]:
        ag = container.agent_manager.pause(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return ag

    @router.post("/v1/managed-agents/{agent_id}/resume")
    def resume_agent(agent_id: str) -> dict[str, Any]:
        ag = container.agent_manager.resume(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return ag

    @router.post("/v1/managed-agents/{agent_id}/recover")
    def recover_agent(agent_id: str) -> dict[str, Any]:
        ag = container.agent_manager.recover(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return ag

    @router.post("/v1/managed-agents/{agent_id}/run")
    def run_agent_tick(agent_id: str) -> dict[str, Any]:
        try:
            return container.agent_executor.execute_tick(agent_id, trigger="api")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/v1/managed-agents/{agent_id}/tasks")
    def list_agent_tasks(agent_id: str) -> dict[str, Any]:
        return {"tasks": container.agent_manager.list_tasks(agent_id)}

    @router.post("/v1/managed-agents/{agent_id}/tasks", status_code=201)
    def create_agent_task(agent_id: str, req: TaskCreateRequest) -> dict[str, Any]:
        if container.agent_manager.get_agent(agent_id) is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return container.agent_manager.create_task(agent_id, title=req.title, description=req.description)

    @router.patch("/v1/managed-agents/{agent_id}/tasks/{task_id}")
    def update_agent_task(agent_id: str, task_id: str, req: TaskUpdateRequest) -> dict[str, Any]:
        ok = container.agent_manager.update_task(task_id, status=req.status, findings=req.findings)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Task {task_id} not found.")
        return {"updated": True, "task_id": task_id}

    @router.get("/v1/managed-agents/{agent_id}/channels")
    def list_agent_channels(agent_id: str) -> dict[str, Any]:
        return {"bindings": container.agent_manager.list_bindings(agent_id)}

    @router.post("/v1/managed-agents/{agent_id}/channels", status_code=201)
    def bind_agent_channel(agent_id: str, req: ChannelBindRequest) -> dict[str, Any]:
        if container.agent_manager.get_agent(agent_id) is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return container.agent_manager.bind_channel(
            agent_id,
            channel=req.channel,
            peer_id=req.peer_id,
            mode=req.mode,
            session_id=req.session_id,
        )

    @router.delete("/v1/managed-agents/{agent_id}/channels/{binding_id}")
    def unbind_agent_channel(agent_id: str, binding_id: str) -> dict[str, Any]:
        if not container.agent_manager.unbind_channel(binding_id):
            raise HTTPException(status_code=404, detail=f"Binding {binding_id} not found.")
        return {"deleted": True, "binding_id": binding_id}

    @router.get("/v1/managed-agents/{agent_id}/messages")
    def list_agent_messages(agent_id: str) -> dict[str, Any]:
        return {"messages": container.agent_manager.list_messages(agent_id)}

    @router.post("/v1/managed-agents/{agent_id}/messages")
    async def post_agent_message(agent_id: str, req: AgentMessageRequest) -> Any:
        ag = container.agent_manager.get_agent(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")

        msg_rec = container.agent_manager.enqueue_message(
            agent_id, role=req.role, content=req.content, mode="interactive"
        )
        if not req.stream:
            tick = container.agent_executor.execute_tick(
                agent_id, prompt_override=req.content, trigger="message"
            )
            return {"message": msg_rec, "execution": tick}

        async def _sse_agent() -> AsyncIterator[str]:
            yield f"data: {json.dumps({'type': 'queued', 'message': msg_rec})}\n\n"
            runner = container.agent_factory(ag["agent_type"])
            ctx = AgentContext(
                session_id=agent_id,
                tools=list(ag["tools"]),
                system_prompt=ag["system_prompt"] or None,
                metadata={"model": ag["model"], "engine": ag["engine"]},
            )
            try:
                res = runner.run(req.content, context=ctx)
                container.agent_manager.enqueue_message(
                    agent_id, role="assistant", content=res.content, processed=True
                )
                msg_ev = {"type": "message", "content": res.content, "turns": res.turns}
                yield f"data: {json.dumps(msg_ev)}\n\n"
            except Exception as exc:  # noqa: BLE001
                yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_sse_agent(), media_type="text/event-stream")

    @router.get("/v1/managed-agents/{agent_id}/state")
    def get_agent_state(agent_id: str) -> dict[str, Any]:
        ag = container.agent_manager.get_agent(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found.")
        return {
            "agent": ag,
            "checkpoints": container.agent_manager.list_checkpoints(agent_id),
        }

    @router.get("/v1/managed-agents/{agent_id}/learning")
    def get_agent_learning(agent_id: str) -> dict[str, Any]:
        return {"logs": container.agent_manager.list_learning_logs(agent_id)}

    @router.get("/v1/managed-agents/{agent_id}/traces")
    def get_agent_traces(agent_id: str) -> dict[str, Any]:
        rows = container.trace_store.list_traces(limit=50)
        return {"traces": rows, "agent_id": agent_id}

    @router.get("/v1/templates")
    def list_templates_and_recipes() -> dict[str, Any]:
        return {
            "templates": list(load_templates().values()),
            "recipes": list(load_recipes().values()),
        }

    @router.get("/v1/tools/catalog")
    def tools_catalog() -> dict[str, Any]:
        items = get_tool_catalog()
        for item in items:
            reqs = item.get("external_credentials") or []
            if reqs:
                item["configured"] = any(
                    bool(container.credentials.get_tool_credential(item["name"], k)) for k in reqs
                )
            else:
                item["configured"] = True
        return {"tools": items}

    @router.post("/v1/tools/{tool_name}/credentials")
    def set_tool_credential(tool_name: str, req: ToolCredentialRequest) -> dict[str, Any]:
        container.credentials.set_tool_credential(tool_name, req.key, req.value)
        return {"tool": tool_name, "key": req.key, "configured": True}

    @router.delete("/v1/tools/{tool_name}/credentials/{key}")
    def delete_tool_credential(tool_name: str, key: str) -> dict[str, Any]:
        removed = container.credentials.delete_tool_credential(tool_name, key)
        return {"tool": tool_name, "key": key, "deleted": removed}

    @router.websocket("/v1/agents/events")
    async def ws_agent_events(websocket: WebSocket) -> None:
        subproto = await authenticate_websocket(websocket, container.config.server.auth.api_key)
        if subproto is None:
            return
        await websocket.accept(subprotocol=subproto or None)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=100)

        def _on_event(ev: Event) -> None:
            item = {
                "event_type": ev.event_type.value,
                "payload": ev.data,
                "timestamp": ev.timestamp,
            }
            if loop.is_closed():
                return
            loop.call_soon_threadsafe(
                lambda payload=item: queue.put_nowait(payload) if not queue.full() else None
            )

        watched = (
            EventType.AGENT_STATUS,
            EventType.AGENT_TICK,
            EventType.APPROVAL_REQUIRED,
            EventType.APPROVAL_RESOLVED,
            EventType.CONNECTOR_SYNC,
            EventType.SECURITY_ALERT,
            EventType.LEARNING_RUN,
            EventType.RUNTIME_MODE_CHANGED,
            EventType.MODEL_ROUTED,
            EventType.VOICE_EVENT,
            EventType.PLUGIN_EXECUTED,
            EventType.NOTIFICATION,
            EventType.SECURITY_FINDING,
        )
        for et in watched:
            container.bus.subscribe(et, _on_event)

        async def _watch_disconnect() -> None:
            try:
                while True:
                    msg = await websocket.receive()
                    if msg.get("type") == "websocket.disconnect":
                        break
            except WebSocketDisconnect:
                pass
            except Exception:  # noqa: BLE001
                pass
            finally:
                if not queue.full():
                    queue.put_nowait(None)

        disconnect_task = asyncio.create_task(_watch_disconnect())
        try:
            await websocket.send_json({"type": "connected", "subscribed": [e.value for e in watched]})
            while True:
                item = await queue.get()
                if item is None:
                    break
                await websocket.send_json(item)
        except WebSocketDisconnect:
            return
        finally:
            disconnect_task.cancel()
            for et in watched:
                container.bus.unsubscribe(et, _on_event)

    # Prompt 7 Autonomous Goal Orchestrator Endpoints ------------------------
    def _orch():
        orch = getattr(container, "orchestrator", None)
        if orch is None:
            raise HTTPException(status_code=503, detail="Task orchestrator not initialized.")
        return orch

    @router.get("/v1/orchestrator/status")
    def orchestrator_status() -> dict[str, Any]:
        return _orch().get_controls()

    @router.post("/v1/orchestrator/controls")
    def orchestrator_controls(req: OrchestratorControlsRequest) -> dict[str, Any]:
        orch = _orch()
        act = req.action.strip().lower()
        if req.max_concurrent_tasks is not None:
            orch.set_max_concurrent_tasks(req.max_concurrent_tasks)
        if act == "global_pause":
            return orch.global_pause(req.reason or "User paused task orchestration")
        if act == "global_resume":
            return orch.global_resume()
        if act == "emergency_stop":
            return orch.trigger_emergency_stop(req.reason or "User triggered emergency stop")
        if act == "reset_emergency_stop":
            return orch.reset_emergency_stop(req.notes)
        return orch.get_controls()

    @router.get("/v1/orchestrator/tasks")
    def list_autonomous_tasks(status: str | None = None, limit: int = 100) -> dict[str, Any]:
        orch = _orch()
        return {
            "tasks": orch.list_tasks(status=status, limit=limit),
            "controls": orch.get_controls(),
        }

    @router.post("/v1/orchestrator/tasks")
    def create_autonomous_task(req: OrchestratorTaskCreateRequest) -> dict[str, Any]:
        orch = _orch()
        try:
            task = orch.create_task(
                req.goal,
                preferred_agent=req.preferred_agent or None,
                preferred_model=req.preferred_model or None,
                preferred_tools=req.preferred_tools or None,
                max_retries=req.max_retries,
                require_approval=req.require_approval,
                auto_plan=True,
            )
            if req.background:
                task = orch.start_task_background(task["id"])
            elif req.auto_run:
                task = orch.run_task(task["id"], wait_for_slot=True)
            return task
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (OrchestratorHaltedError, OrchestratorBusyError, OrchestratorError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/v1/orchestrator/tasks/{task_id}")
    def get_autonomous_task(task_id: str) -> dict[str, Any]:
        task = _orch().get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @router.post("/v1/orchestrator/tasks/{task_id}/plan")
    def plan_autonomous_task(task_id: str) -> dict[str, Any]:
        try:
            return _orch().plan_task(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OrchestratorError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/v1/orchestrator/tasks/{task_id}/run")
    def run_autonomous_task(task_id: str, wait_for_slot: bool = True) -> dict[str, Any]:
        try:
            return _orch().run_task(task_id, wait_for_slot=wait_for_slot)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (OrchestratorHaltedError, OrchestratorBusyError, OrchestratorError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/v1/orchestrator/tasks/{task_id}/approve")
    def approve_autonomous_task(task_id: str, req: OrchestratorTaskApproveRequest) -> dict[str, Any]:
        try:
            return _orch().resolve_approval(
                task_id,
                approve=req.approve,
                remember=req.remember,
                notes=req.notes,
                resume_execution=req.resume_execution,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OrchestratorError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/v1/orchestrator/tasks/{task_id}/cancel")
    def cancel_autonomous_task(
        task_id: str, req: OrchestratorTaskCancelRequest | None = None
    ) -> dict[str, Any]:
        try:
            reason = req.reason if req is not None else "Cancelled by user"
            return _orch().cancel_task(task_id, reason=reason)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OrchestratorError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    # 29 Specialist Agents & Multi-Agent Collaboration Endpoints ---------------
    def _coord():
        coord = getattr(container, "specialist_coordinator", None)
        if coord is None:
            raise HTTPException(status_code=503, detail="Specialist coordinator not initialized.")
        return coord

    @router.get("/v1/specialists")
    def list_specialists() -> dict[str, Any]:
        items = _coord().list_specialists()
        by_cat: dict[str, int] = {}
        for item in items:
            by_cat[item["category"]] = by_cat.get(item["category"], 0) + 1
        return {
            "specialists": items,
            "total": len(items),
            "categories": by_cat,
        }

    @router.get("/v1/specialists/{agent_id}")
    def get_specialist(agent_id: str) -> dict[str, Any]:
        item = _coord().get_specialist(agent_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Specialist '{agent_id}' not found.")
        return item

    @router.post("/v1/specialists/{agent_id}/assignment")
    def update_specialist_assignment(agent_id: str, req: SpecialistAssignmentRequest) -> dict[str, Any]:
        try:
            return _coord().update_assignment(
                agent_id,
                model=req.model,
                provider=req.provider,
                fallback_models=req.fallback_models,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/v1/agents/collaborate")
    def list_collaborations() -> dict[str, Any]:
        return {"runs": _coord().list_runs()}

    @router.post("/v1/agents/collaborate")
    def run_collaboration(req: CollaborateRequest) -> dict[str, Any]:
        try:
            return _coord().run_collaboration(
                req.goal,
                workflow=req.workflow,
                agent_ids=req.agent_ids,
                max_parallel=req.max_parallel,
                use_cache=req.use_cache,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post("/v1/agents/collaborate/{run_id}/cancel")
    def cancel_collaboration(run_id: str) -> dict[str, Any]:
        return {"run_id": run_id, "cancelled": _coord().cancel_run(run_id)}

    return router
