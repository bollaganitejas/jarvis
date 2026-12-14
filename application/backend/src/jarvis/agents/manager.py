"""Persistent managed agents, tasks, bindings, checkpoints, messages, executor & scheduler (F019)."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from jarvis.core.events import EventBus, EventType
from jarvis.core.registry import AgentRegistry
from jarvis.core.types import AgentContext
from jarvis.db.core_db import CoreDatabase

ALLOWED_AGENT_STATUSES = {
    "idle",
    "running",
    "paused",
    "error",
    "archived",
    "needs_attention",
    "budget_exceeded",
    "stalled",
}


class AgentManager:
    """SQLite-backed CRUD & state machine for persistent background agents in `core.db` (`F019`)."""

    def __init__(self, db: CoreDatabase, *, bus: EventBus | None = None) -> None:
        self._db = db
        self._bus = bus

    def create_agent(
        self,
        *,
        name: str,
        agent_type: str = "native_react",
        template_id: str = "",
        model: str = "qwen3.5:2b",
        engine: str = "ollama",
        schedule_type: str = "manual",
        schedule_value: str = "",
        tools: list[str] | None = None,
        skills: list[str] | None = None,
        system_prompt: str = "",
        learning_enabled: bool = False,
        budget_usd: float = 0.0,
    ) -> dict[str, Any]:
        now = time.time()
        agent_id = f"agt_{uuid.uuid4().hex[:12]}"
        cfg = {
            "template_id": template_id,
            "model": model,
            "engine": engine,
            "schedule_type": schedule_type,
            "schedule_value": schedule_value,
            "next_run_at": None,
            "tools": tools or [],
            "skills": skills or [],
            "system_prompt": system_prompt,
            "learning_enabled": bool(learning_enabled),
            "budget_usd": float(budget_usd),
            "spent_usd": 0.0,
            "last_error": "",
        }
        self._db.execute(
            """
            INSERT INTO managed_agents(
                id, name, agent_type, config_json, status, summary_memory,
                last_run_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, 'idle', '', NULL, ?, ?)
            """,
            (agent_id, name.strip(), agent_type, json.dumps(cfg), now, now),
        )
        return self.get_agent(agent_id) or {"id": agent_id}

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT * FROM managed_agents WHERE id = ?", (agent_id,))
        return self._row_to_agent(row) if row else None

    def list_agents(self, *, include_archived: bool = False) -> list[dict[str, Any]]:
        if include_archived:
            rows = self._db.fetchall("SELECT * FROM managed_agents ORDER BY created_at DESC")
        else:
            rows = self._db.fetchall(
                "SELECT * FROM managed_agents WHERE status != 'archived' ORDER BY created_at DESC"
            )
        return [self._row_to_agent(r) for r in rows]

    def update_agent(self, agent_id: str, **fields: Any) -> dict[str, Any] | None:
        existing = self.get_agent(agent_id)
        if existing is None:
            return None

        cfg_keys = {
            "template_id",
            "model",
            "engine",
            "schedule_type",
            "schedule_value",
            "next_run_at",
            "tools",
            "skills",
            "system_prompt",
            "learning_enabled",
            "budget_usd",
            "spent_usd",
            "last_error",
        }
        cfg = {k: existing[k] for k in cfg_keys if k in existing}
        for k, v in fields.items():
            if k in cfg_keys:
                cfg[k] = v

        status = str(fields.get("status") or existing["status"])
        name = str(fields.get("name") or existing["name"])
        summary_memory = str(
            fields.get("summary_memory") if "summary_memory" in fields else existing["summary_memory"]
        )
        last_run_at = fields["last_run_at"] if "last_run_at" in fields else existing["last_run_at"]

        self._db.execute(
            """
            UPDATE managed_agents
            SET name = ?, config_json = ?, status = ?, summary_memory = ?, last_run_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (name, json.dumps(cfg), status, summary_memory, last_run_at, time.time(), agent_id),
        )
        updated = self.get_agent(agent_id)
        if updated and "status" in fields and self._bus:
            self._bus.publish(EventType.AGENT_STATUS, {"agent_id": agent_id, "status": updated["status"]})
        return updated

    def delete_agent(self, agent_id: str) -> bool:
        return self._db.execute("DELETE FROM managed_agents WHERE id = ?", (agent_id,)).rowcount > 0

    def pause(self, agent_id: str) -> dict[str, Any] | None:
        return self.update_agent(agent_id, status="paused")

    def resume(self, agent_id: str) -> dict[str, Any] | None:
        return self.update_agent(agent_id, status="idle", last_error="")

    def recover(self, agent_id: str) -> dict[str, Any] | None:
        return self.update_agent(agent_id, status="idle", last_error="")

    # Tasks ------------------------------------------------------------------
    def create_task(self, agent_id: str, *, title: str, description: str = "") -> dict[str, Any]:
        now = time.time()
        tid = f"tsk_{uuid.uuid4().hex[:12]}"
        full_desc = f"{title}: {description}".strip(": ") if title else description
        self._db.execute(
            """
            INSERT INTO agent_tasks(
                id, agent_id, description, status, progress_json, findings_json, created_at, updated_at
            )
            VALUES (?, ?, ?, 'pending', ?, '[]', ?, ?)
            """,
            (tid, agent_id, full_desc, json.dumps({"title": title}), now, now),
        )
        return dict(self._db.fetchone("SELECT * FROM agent_tasks WHERE id = ?", (tid,)) or {})

    def list_tasks(self, agent_id: str) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM agent_tasks WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,)
        )
        return [dict(r) for r in rows]

    def update_task(
        self, task_id: str, *, status: str | None = None, findings: list[str] | None = None
    ) -> bool:
        cur = self._db.execute(
            """
            UPDATE agent_tasks
            SET status = COALESCE(?, status),
                findings_json = COALESCE(?, findings_json),
                updated_at = ?
            WHERE id = ?
            """,
            (status, json.dumps(findings) if findings is not None else None, time.time(), task_id),
        )
        return cur.rowcount > 0

    # Channel Bindings -------------------------------------------------------
    def bind_channel(
        self,
        agent_id: str,
        *,
        channel: str,
        peer_id: str = "*",
        mode: str = "dedicated",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        bid = f"bnd_{uuid.uuid4().hex[:10]}"
        self._db.execute(
            """
            INSERT INTO channel_bindings(id, agent_id, channel_type, config_json, session_id, routing_mode)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (bid, agent_id, channel, json.dumps({"peer_id": peer_id}), session_id, mode),
        )
        return {"id": bid, "agent_id": agent_id, "channel": channel, "peer_id": peer_id, "mode": mode}

    def list_bindings(self, agent_id: str | None = None) -> list[dict[str, Any]]:
        if agent_id:
            rows = self._db.fetchall("SELECT * FROM channel_bindings WHERE agent_id = ?", (agent_id,))
        else:
            rows = self._db.fetchall("SELECT * FROM channel_bindings")
        return [dict(r) for r in rows]

    def unbind_channel(self, binding_id: str) -> bool:
        return self._db.execute("DELETE FROM channel_bindings WHERE id = ?", (binding_id,)).rowcount > 0

    # Messages & Checkpoints & Learning Logs ---------------------------------
    def enqueue_message(
        self,
        agent_id: str,
        *,
        role: str = "user",
        content: str,
        mode: str = "queued",
        processed: bool = False,
    ) -> dict[str, Any]:
        mid = f"msg_{uuid.uuid4().hex[:12]}"
        now = time.time()
        direction = "inbound" if role == "user" else "outbound"
        status = "processed" if processed else "pending"
        self._db.execute(
            """
            INSERT INTO agent_messages(id, agent_id, direction, content, mode, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (mid, agent_id, direction, content, mode, status, now),
        )
        return {
            "id": mid,
            "agent_id": agent_id,
            "direction": direction,
            "content": content,
            "status": status,
            "created_at": now,
        }

    def list_messages(self, agent_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM agent_messages WHERE agent_id = ? ORDER BY created_at ASC LIMIT ?",
            (agent_id, limit),
        )
        return [dict(r) for r in rows]

    def save_checkpoint(
        self,
        agent_id: str,
        state: dict[str, Any],
        *,
        tick_id: str,
        tool_state: dict[str, Any] | None = None,
    ) -> str:
        cid = f"chk_{uuid.uuid4().hex[:10]}"
        self._db.execute(
            """
            INSERT INTO agent_checkpoints(id, agent_id, tick_id, conversation_state, tool_state, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cid, agent_id, tick_id, json.dumps(state), json.dumps(tool_state or {}), time.time()),
        )
        return cid

    def list_checkpoints(self, agent_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM agent_checkpoints WHERE agent_id = ? ORDER BY created_at DESC LIMIT ?",
            (agent_id, limit),
        )
        out = []
        for r in rows:
            d = dict(r)
            d["state"] = json.loads(d.pop("conversation_state") or "{}")
            d["tool_state"] = json.loads(d.get("tool_state") or "{}")
            out.append(d)
        return out

    def record_learning_log(
        self,
        agent_id: str,
        description: str,
        *,
        event_type: str = "cycle",
        data: dict[str, Any] | None = None,
    ) -> str:
        lid = f"ll_{uuid.uuid4().hex[:10]}"
        self._db.execute(
            """
            INSERT INTO agent_learning_log(id, agent_id, event_type, description, data_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (lid, agent_id, event_type, description, json.dumps(data or {}), time.time()),
        )
        return lid

    def list_learning_logs(self, agent_id: str) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM agent_learning_log WHERE agent_id = ? ORDER BY created_at DESC LIMIT 50",
            (agent_id,),
        )
        return [dict(r) for r in rows]

    @staticmethod
    def _row_to_agent(row: Any) -> dict[str, Any]:
        d = dict(row)
        cfg = json.loads(d.get("config_json") or "{}")
        return {
            "id": d["id"],
            "name": d["name"],
            "agent_type": d["agent_type"],
            "status": d["status"],
            "summary_memory": d["summary_memory"],
            "last_run_at": d["last_run_at"],
            "created_at": d["created_at"],
            "updated_at": d["updated_at"],
            "template_id": cfg.get("template_id", ""),
            "model": cfg.get("model", "qwen3.5:2b"),
            "engine": cfg.get("engine", "ollama"),
            "schedule_type": cfg.get("schedule_type", "manual"),
            "schedule_value": cfg.get("schedule_value", ""),
            "next_run_at": cfg.get("next_run_at"),
            "tools": list(cfg.get("tools") or []),
            "skills": list(cfg.get("skills") or []),
            "system_prompt": cfg.get("system_prompt", ""),
            "learning_enabled": bool(cfg.get("learning_enabled", False)),
            "budget_usd": float(cfg.get("budget_usd", 0.0)),
            "spent_usd": float(cfg.get("spent_usd", 0.0)),
            "last_error": cfg.get("last_error", ""),
        }


class AgentExecutor:
    """Executes one managed agent tick: drains pending messages, calls registered agent, checkpoints."""

    def __init__(
        self,
        *,
        manager: AgentManager,
        agent_factory: Any,
        bus: EventBus | None = None,
    ) -> None:
        self._manager = manager
        self._agent_factory = agent_factory
        self._bus = bus

    def execute_tick(
        self,
        agent_id: str,
        *,
        prompt_override: str | None = None,
        trigger: str = "manual",
    ) -> dict[str, Any]:
        agent_rec = self._manager.get_agent(agent_id)
        if agent_rec is None:
            raise KeyError(f"Unknown managed agent: {agent_id}")
        if agent_rec["status"] == "paused":
            return {"agent_id": agent_id, "status": "paused", "skipped": True}
        if agent_rec["budget_usd"] > 0 and agent_rec["spent_usd"] >= agent_rec["budget_usd"]:
            self._manager.update_agent(agent_id, status="budget_exceeded")
            return {"agent_id": agent_id, "status": "budget_exceeded", "skipped": True}

        pending = [
            m
            for m in self._manager.list_messages(agent_id)
            if m["status"] == "pending" and m["direction"] == "inbound"
        ]
        prompt = prompt_override or ("\n".join(m["content"] for m in pending) if pending else "")
        if not prompt:
            tasks = [t for t in self._manager.list_tasks(agent_id) if t["status"] == "pending"]
            if tasks:
                prompt = f"Work on task: {tasks[0]['description']}".strip()
        if not prompt:
            return {"agent_id": agent_id, "status": "idle", "skipped": True, "reason": "no_work"}

        self._manager.update_agent(agent_id, status="running")
        if self._bus:
            self._bus.publish(EventType.AGENT_TICK, {"agent_id": agent_id, "trigger": trigger})

        try:
            runner = self._agent_factory(agent_rec["agent_type"])
            ctx = AgentContext(
                session_id=agent_id,
                tools=list(agent_rec["tools"]),
                system_prompt=agent_rec["system_prompt"] or None,
                metadata={"model": agent_rec["model"], "engine": agent_rec["engine"]},
            )
            res = runner.run(prompt, context=ctx)
            for pm in pending:
                self._manager._db.execute(
                    "UPDATE agent_messages SET status = 'processed' WHERE id = ?", (pm["id"],)
                )
            self._manager.enqueue_message(agent_id, role="assistant", content=res.content, processed=True)
            prev_chks = self._manager.list_checkpoints(agent_id, limit=1)
            next_tick = len(prev_chks) + 1
            chk_id = self._manager.save_checkpoint(
                agent_id,
                {"last_prompt": prompt[:200], "turns": res.turns},
                tick_id=f"tick_{next_tick}",
            )
            self._manager.update_agent(agent_id, status="idle", last_run_at=time.time(), last_error="")
            return {
                "agent_id": agent_id,
                "status": "completed",
                "content": res.content,
                "checkpoint_id": chk_id,
                "tick": next_tick,
            }
        except Exception as exc:  # noqa: BLE001
            self._manager.update_agent(agent_id, status="error", last_error=str(exc))
            return {"agent_id": agent_id, "status": "error", "error": str(exc)}


class AgentScheduler:
    """Polls due interval managed agents and runs ticks via `AgentExecutor` (`F019`)."""

    def __init__(self, manager: AgentManager, executor: AgentExecutor) -> None:
        self._manager = manager
        self._executor = executor

    def run_due_agents(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now or datetime.now(tz=UTC)
        ref_ts = ref.timestamp()
        results: list[dict[str, Any]] = []
        for ag in self._manager.list_agents():
            if ag["status"] in {"paused", "budget_exceeded", "error"}:
                continue
            if ag["schedule_type"] != "interval" or not str(ag["schedule_value"]).isdigit():
                continue
            interval_s = max(1, int(ag["schedule_value"]))
            last_raw = ag.get("last_run_at")
            due = True if last_raw is None else ((ref_ts - float(last_raw)) >= interval_s)
            if due:
                res = self._executor.execute_tick(ag["id"], trigger="scheduler")
                self._manager.update_agent(
                    ag["id"],
                    next_run_at=(ref + timedelta(seconds=interval_s)).isoformat(),
                )
                results.append(res)
        return results


def ensure_builtin_agents() -> None:
    """Register all built-in and hybrid agents into `AgentRegistry` (`F017`, `F018`, `F022`, `F023`)."""
    from jarvis.agents.builtin import (
        ClaudeCodeAgent,
        DeepResearchAgent,
        MorningDigestAgent,
        NativeReActAgent,
        OpenCodeAgent,
        OrchestratorAgent,
        ProactiveAgent,
        RLMAgent,
        SimpleAgent,
    )
    from jarvis.agents.hybrid import (
        AdvisorsAgent,
        ArchonAgent,
        ConductorAgent,
        MinionsAgent,
        SkillOrchestraAgent,
        ToolOrchestraAgent,
    )

    mapping = {
        "simple": SimpleAgent,
        "native_react": NativeReActAgent,
        "react": NativeReActAgent,
        "orchestrator": OrchestratorAgent,
        "rlm": RLMAgent,
        "deep_research": DeepResearchAgent,
        "proactive": ProactiveAgent,
        "morning_digest": MorningDigestAgent,
        "claude_code": ClaudeCodeAgent,
        "opencode": OpenCodeAgent,
        "minions": MinionsAgent,
        "conductor": ConductorAgent,
        "archon": ArchonAgent,
        "advisors": AdvisorsAgent,
        "skillorchestra": SkillOrchestraAgent,
        "toolorchestra": ToolOrchestraAgent,
    }
    for key, cls in mapping.items():
        AgentRegistry.register_value(key, cls)

    from jarvis.agents.specialists import register_specialist_agents

    register_specialist_agents()
