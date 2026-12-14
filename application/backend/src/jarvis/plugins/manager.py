"""Central policy-enforced PluginManager, SQLite state persistence & Marketplace lifecycle."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.config import JarvisConfig
from jarvis.core.events import EventBus, EventType
from jarvis.core.types import ToolCall
from jarvis.engines.routing import OfflineModeError
from jarvis.plugins.manifest import (
    PluginApprovalRequiredError,
    PluginDefinition,
    PluginDisabledError,
    PluginManifest,
    PluginPermissionError,
    PluginValidationError,
    validate_json_schema,
)
from jarvis.security import (
    ApprovalStore,
    AuditLogger,
    Capability,
    CapabilityPolicy,
    SecurityEvent,
    SecurityEventType,
)
from jarvis.tools import ApprovalRequiredError


class PluginContext:
    """Explicit runtime context exposed to plugin handlers — forces central ToolExecutor routing."""

    def __init__(
        self,
        *,
        config: JarvisConfig,
        home: Path,
        tool_executor: Any,
        approval_store: ApprovalStore,
        hardware: Any = None,
        pipeline: Any = None,
        memory_store: Any = None,
        fact_store: Any = None,
        connectivity: Any = None,
        credentials: Any = None,
        security_research: Any = None,
        knowledge_service: Any = None,
        desktop_service: Any = None,
        persist_config_fn: Any = None,
        agent_id: str = "plugin_user",
        approved_action: bool = False,
    ) -> None:
        self.config = config
        self.home = home
        self.tool_executor = tool_executor
        self.approval_store = approval_store
        self.hardware = hardware
        self.pipeline = pipeline
        self.memory_store = memory_store
        self.fact_store = fact_store
        self.connectivity = connectivity
        self.credentials = credentials
        self.security_research = security_research
        self.knowledge_service = knowledge_service
        self.desktop_service = desktop_service
        self._persist_config_fn = persist_config_fn
        self.agent_id = agent_id
        self.approved_action = approved_action
        self._call_seq = 0

    def update_plugin_config(self, plugin_id: str, config: dict[str, Any]) -> dict[str, Any]:
        """Persist updated plugin configuration through central PluginManager validation."""
        if self._persist_config_fn is None:
            raise RuntimeError("Plugin configuration persistence is unavailable.")
        return self._persist_config_fn(plugin_id, config)

    def run_tool(
        self, name: str, arguments: dict[str, Any], *, bypass_approval: bool = False
    ) -> dict[str, Any]:
        """Delegate directly through ToolExecutor so CapabilityPolicy, TaintTracker & RateLimiter apply."""
        self._call_seq += 1
        res = self.tool_executor.execute_call(
            ToolCall(id=f"plug_{self._call_seq}", name=name, arguments=arguments),
            agent_id=self.agent_id,
            bypass_approval=bypass_approval or self.approved_action,
        )
        return {"success": bool(res.success), "content": res.content, "metadata": dict(res.metadata or {})}


class PluginManager:
    """Manages plugin marketplace registration, persistence, permissions, HITL approval & execution."""

    def __init__(
        self,
        *,
        core_db: Any,
        config: JarvisConfig,
        home: Path,
        tool_executor: Any,
        approval_store: ApprovalStore,
        audit_logger: AuditLogger,
        bus: EventBus | None = None,
        connectivity: Any = None,
        capability_policy: CapabilityPolicy | None = None,
        hardware: Any = None,
        pipeline: Any = None,
        memory_store: Any = None,
        fact_store: Any = None,
        credentials: Any = None,
        security_research: Any = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db = core_db
        self._config = config
        self._home = Path(home)
        self._tool_executor = tool_executor
        self._approvals = approval_store
        self._audit = audit_logger
        self._bus = bus
        self._connectivity = connectivity
        self._policy = capability_policy or next(
            (v for v in vars(tool_executor).values() if isinstance(v, CapabilityPolicy)),
            CapabilityPolicy(bus=bus),
        )
        self._hardware = hardware
        self._pipeline = pipeline
        self._memory_store = memory_store
        self._fact_store = fact_store
        self._credentials = credentials
        self._security_research = security_research
        self._knowledge_service: Any = None
        self._desktop_service: Any = None
        self._failure_hook: Any = None
        self._plugins: dict[str, PluginDefinition] = {}

        self._ensure_schema()
        self._load_custom_manifests()

    def _ensure_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS plugins (
                plugin_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL,
                source TEXT NOT NULL,
                manifest_json TEXT NOT NULL,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS plugin_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plugin_id TEXT NOT NULL,
                status TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )

    def _load_custom_manifests(self) -> None:
        rows = self._db.fetchall("SELECT * FROM plugins WHERE source = 'custom'")
        for row in rows:
            try:
                m_dict = json.loads(row["manifest_json"] or "{}")
                manifest = PluginManifest.from_dict(m_dict, source="custom")
                self._plugins[manifest.id] = PluginDefinition(manifest=manifest, handler=None)
            except (json.JSONDecodeError, PluginValidationError):
                continue

    def register(self, definition: PluginDefinition, *, default_enabled: bool = True) -> None:
        """Register a built-in plugin definition and persist initial DB state if unseen."""
        pid = definition.manifest.id
        with self._lock:
            self._plugins[pid] = definition
            existing = self._db.fetchone("SELECT plugin_id FROM plugins WHERE plugin_id = ?", (pid,))
            if existing is None:
                now = datetime.now(UTC).isoformat()
                self._db.execute(
                    """
                    INSERT INTO plugins(plugin_id, enabled, source, manifest_json, config_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        1 if default_enabled else 0,
                        definition.manifest.source,
                        json.dumps(definition.manifest.to_dict()),
                        json.dumps(definition.manifest.default_config),
                        now,
                    ),
                )

    def _row_state(self, plugin_id: str) -> tuple[bool, dict[str, Any]]:
        row = self._db.fetchone("SELECT enabled, config_json FROM plugins WHERE plugin_id = ?", (plugin_id,))
        if row is None:
            defn = self._plugins.get(plugin_id)
            return True, dict(defn.manifest.default_config) if defn else {}
        cfg = json.loads(row["config_json"] or "{}")
        return bool(row["enabled"]), cfg if isinstance(cfg, dict) else {}

    def install_custom_plugin(self, manifest_data: dict[str, Any], *, enabled: bool = True) -> dict[str, Any]:
        """Validate and install a custom declarative plugin manifest with least-privilege checks."""
        manifest = PluginManifest.from_dict(manifest_data, source="custom")
        if manifest.id in self._plugins and self._plugins[manifest.id].manifest.source == "builtin":
            raise PluginValidationError(f"Cannot overwrite built-in plugin '{manifest.id}'.")

        valid_caps = {c.value for c in Capability}
        for cap in manifest.required_capabilities:
            if cap not in valid_caps:
                raise PluginValidationError(f"Unknown capability '{cap}' in manifest.")
            if cap == Capability.SHELL_EXEC.value:
                raise PluginPermissionError(
                    "Least-privilege violation: custom plugins cannot declare 'shell_exec' capability."
                )

        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._plugins[manifest.id] = PluginDefinition(manifest=manifest, handler=None)
            self._db.execute(
                """
                INSERT INTO plugins(plugin_id, enabled, source, manifest_json, config_json, updated_at)
                VALUES (?, ?, 'custom', ?, ?, ?)
                ON CONFLICT(plugin_id) DO UPDATE SET
                    enabled = excluded.enabled,
                    manifest_json = excluded.manifest_json,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    manifest.id,
                    1 if enabled else 0,
                    json.dumps(manifest.to_dict()),
                    json.dumps(manifest.default_config),
                    now,
                ),
            )
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTION,
                content_preview=f"plugin.install:{manifest.id}:v{manifest.version}",
                action_taken="installed",
            )
        )
        return self.get_plugin(manifest.id)  # type: ignore[return-value]

    def uninstall_plugin(self, plugin_id: str) -> bool:
        """Remove a custom installed plugin cleanly; refuses removing built-in plugins."""
        with self._lock:
            defn = self._plugins.get(plugin_id)
            if defn is None:
                return False
            if defn.manifest.source == "builtin":
                raise PluginValidationError(
                    f"Built-in plugin '{plugin_id}' cannot be uninstalled; disable it instead."
                )
            del self._plugins[plugin_id]
            self._db.execute("DELETE FROM plugins WHERE plugin_id = ?", (plugin_id,))
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTION,
                content_preview=f"plugin.uninstall:{plugin_id}",
                action_taken="uninstalled",
            )
        )
        return True

    def set_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        with self._lock:
            if plugin_id not in self._plugins:
                raise KeyError(f"Unknown plugin: {plugin_id}")
            now = datetime.now(UTC).isoformat()
            self._db.execute(
                "UPDATE plugins SET enabled = ?, updated_at = ? WHERE plugin_id = ?",
                (1 if enabled else 0, now, plugin_id),
            )
        return self.get_plugin(plugin_id)  # type: ignore[return-value]

    def configure(self, plugin_id: str, config: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            defn = self._plugins.get(plugin_id)
            if defn is None:
                raise KeyError(f"Unknown plugin: {plugin_id}")
            _, current_cfg = self._row_state(plugin_id)
            merged = {**defn.manifest.default_config, **current_cfg, **(config or {})}
            defn.validate_config(merged)
            now = datetime.now(UTC).isoformat()
            self._db.execute(
                "UPDATE plugins SET config_json = ?, updated_at = ? WHERE plugin_id = ?",
                (json.dumps(merged), now, plugin_id),
            )
        return self.get_plugin(plugin_id)  # type: ignore[return-value]

    def _record_activity(
        self,
        plugin_id: str,
        status: str,
        *,
        summary: str = "",
        error: str = "",
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._db.execute(
                """
                INSERT INTO plugin_activity(plugin_id, status, summary, error, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (plugin_id, status, summary[:240], error[:300], now),
            )

    def get_activity(self, *, plugin_id: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        safe_limit = max(1, min(100, int(limit)))
        if plugin_id:
            rows = self._db.fetchall(
                """
                SELECT id, plugin_id, status, summary, error, created_at
                FROM plugin_activity
                WHERE plugin_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (plugin_id, safe_limit),
            )
        else:
            rows = self._db.fetchall(
                """
                SELECT id, plugin_id, status, summary, error, created_at
                FROM plugin_activity
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            )
        return [dict(r) for r in rows]

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        with self._lock:
            defn = self._plugins.get(plugin_id)
            if defn is None:
                return None
            enabled, cfg = self._row_state(plugin_id)
            offline_only = bool(self._connectivity.offline_only) if self._connectivity is not None else False
            blocked_offline = bool(defn.manifest.requires_internet and offline_only)
            recent = self.get_activity(plugin_id=plugin_id, limit=5)
            agg = self._db.fetchone(
                """
                SELECT
                    COUNT(*) AS total_runs,
                    SUM(
                        CASE
                            WHEN status IN ('error', 'blocked_offline_only', 'capability_denied') THEN 1
                            ELSE 0
                        END
                    ) AS error_count
                FROM plugin_activity
                WHERE plugin_id = ?
                """,
                (plugin_id,),
            )
            last_err_row = self._db.fetchone(
                "SELECT error, created_at FROM plugin_activity "
                "WHERE plugin_id = ? AND error != '' ORDER BY id DESC LIMIT 1",
                (plugin_id,),
            )
            return {
                **defn.manifest.to_dict(),
                "enabled": enabled,
                "config": {**defn.manifest.default_config, **cfg},
                "available_now": enabled and not blocked_offline,
                "blocked_by_offline_mode": blocked_offline,
                **(
                    {
                        "connection_status": __import__(
                            "jarvis.plugins.online_plugins", fromlist=["whatsapp_connection_status"]
                        ).whatsapp_connection_status(
                            enabled=enabled,
                            credentials=self._credentials,
                            cfg={**defn.manifest.default_config, **cfg},
                            offline_only=offline_only,
                        )
                    }
                    if plugin_id == "whatsapp_notifications"
                    else {}
                ),
                "activity_summary": {
                    "total_runs": int(agg["total_runs"]) if agg and agg["total_runs"] else 0,
                    "error_count": int(agg["error_count"]) if agg and agg["error_count"] else 0,
                    "last_status": recent[0]["status"] if recent else "idle",
                    "last_error": str(last_err_row["error"]) if last_err_row else "",
                    "last_run_at": recent[0]["created_at"] if recent else "",
                },
                "recent_activity": recent,
            }

    def list_plugins(
        self,
        *,
        offline_only: bool | None = None,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = [self.get_plugin(pid) for pid in sorted(self._plugins)]
        out = [p for p in items if p is not None]
        if offline_only is True:
            out = [p for p in out if p["offline_capable"]]
        elif offline_only is False:
            out = [p for p in out if p["requires_internet"]]
        if category:
            out = [p for p in out if p["category"] == category]
        return out

    def _enforce_capabilities(self, caps: list[str], *, agent_id: str, plugin_id: str) -> None:
        allowed_caps: set[Any] = set(
            getattr(self._policy, "allowed_capabilities", None) or getattr(self._policy, "_allowed", set())
        )
        per_agent: dict[str, set[Any]] = dict(
            getattr(self._policy, "per_agent_grants", None) or getattr(self._policy, "_per_agent", {})
        )
        if agent_id and agent_id in per_agent:
            effective = allowed_caps & set(per_agent[agent_id])
        else:
            effective = allowed_caps

        effective_strs = {getattr(c, "value", str(c)) for c in effective}
        missing = [cap for cap in caps if cap not in effective_strs]
        if missing:
            self._audit.log(
                SecurityEvent(
                    event_type=SecurityEventType.CAPABILITY_DENIED,
                    content_preview=f"plugin.execute:{plugin_id}:agent={agent_id}:missing={','.join(missing)}",
                    action_taken="capability_denied",
                )
            )
            raise PluginPermissionError(
                f"Plugin '{plugin_id}' denied by central CapabilityPolicy (missing: {', '.join(missing)})."
            )

    def _is_pre_approved(self, approved_id: str | None) -> bool:
        if not approved_id:
            return False
        row = self._db.fetchone(
            "SELECT status FROM pending_actions WHERE id = ?",
            (approved_id,),
        )
        return bool(row and row["status"] == "approved")

    def execute(
        self,
        plugin_id: str,
        arguments: dict[str, Any] | None = None,
        *,
        agent_id: str = "user",
        approved_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate, authorize, audit, and execute a plugin without bypassing central policies."""
        with self._lock:
            defn = self._plugins.get(plugin_id)
        if defn is None:
            raise KeyError(f"Unknown plugin: {plugin_id}")

        enabled, cfg = self._row_state(plugin_id)
        if not enabled:
            raise PluginDisabledError(f"Plugin '{plugin_id}' is currently disabled.")

        if (
            defn.manifest.requires_internet
            and self._connectivity is not None
            and self._connectivity.offline_only
        ):
            self._audit.log(
                SecurityEvent(
                    event_type=SecurityEventType.BLOCK,
                    content_preview=f"plugin.execute:{plugin_id}",
                    action_taken="blocked_offline_only",
                )
            )
            self._record_activity(
                plugin_id,
                "blocked_offline_only",
                summary=f"Blocked offline-only execution for '{plugin_id}'",
                error="Requires internet access while offline-only mode is active.",
            )
            raise OfflineModeError(f"Plugin '{plugin_id}' requires internet access and is blocked offline.")

        args = dict(arguments or {})
        defn.validate_args(args)

        req_caps = (
            defn.required_capabilities_fn(args)
            if defn.required_capabilities_fn is not None
            else list(defn.manifest.required_capabilities)
        )
        try:
            self._enforce_capabilities(req_caps, agent_id=agent_id, plugin_id=plugin_id)
        except PluginPermissionError as exc:
            self._record_activity(plugin_id, "capability_denied", error=str(exc))
            raise

        needs_approval = defn.manifest.requires_approval or defn.manifest.destructive
        if defn.requires_approval_fn is not None:
            needs_approval = needs_approval or bool(defn.requires_approval_fn(args))

        approved_now = self._is_pre_approved(approved_id)
        if needs_approval and not approved_now:
            action_key = str(args.get("action") or args.get("operation") or args.get("app") or "execute")
            # App launcher & destructive operations always require fresh HITL confirmation.
            fresh_ops = {
                "delete",
                "launch",
                "terminate_process",
                "close_window",
                "run_workflow",
                "write_clipboard",
                "clear_clipboard",
                "screenshot",
            }
            perm_key = (
                f"plugin:{plugin_id}:{action_key}:{datetime.now(UTC).timestamp()}"
                if (defn.manifest.destructive or action_key in fresh_ops)
                else f"plugin:{plugin_id}:{action_key}"
            )
            req = self._approvals.request_approval(
                action_type=f"plugin:{plugin_id}",
                description=f"Plugin '{defn.manifest.name}' requested sensitive action '{action_key}'.",
                payload={"plugin_id": plugin_id, "arguments": args},
                permission_key=perm_key,
            )
            if req["status"] != "approved":
                self._audit.log(
                    SecurityEvent(
                        event_type=SecurityEventType.ALERT,
                        content_preview=f"plugin.execute:{plugin_id}:{action_key}:id={req['id']}",
                        action_taken="approval_required",
                    )
                )
                raise PluginApprovalRequiredError(
                    f"Approval required before executing '{plugin_id}' ({action_key}).",
                    action=req,
                )
            approved_now = True

        ctx = PluginContext(
            config=self._config,
            home=self._home,
            tool_executor=self._tool_executor,
            approval_store=self._approvals,
            hardware=self._hardware,
            pipeline=self._pipeline,
            memory_store=self._memory_store,
            fact_store=self._fact_store,
            connectivity=self._connectivity,
            credentials=self._credentials,
            security_research=self._security_research,
            knowledge_service=self._knowledge_service,
            desktop_service=self._desktop_service,
            persist_config_fn=self.configure,
            agent_id=agent_id,
            approved_action=approved_now,
        )

        merged_cfg = {**defn.manifest.default_config, **cfg}
        if defn.handler is None:
            # Declarative custom plugin executes cleanly against central metadata/dry-run contract
            output = {
                "ok": True,
                "plugin_id": plugin_id,
                "declarative": True,
                "arguments": args,
            }
        else:
            try:
                output = defn.handler(args, merged_cfg, ctx)
            except ApprovalRequiredError as exc:
                self._audit.log(
                    SecurityEvent(
                        event_type=SecurityEventType.ALERT,
                        content_preview=f"plugin.tool_approval:{plugin_id}:id={exc.action.get('id')}",
                        action_taken="approval_required",
                    )
                )
                self._record_activity(
                    plugin_id,
                    "approval_required",
                    summary=f"Waiting approval id={exc.action.get('id')}",
                )
                raise PluginApprovalRequiredError(str(exc), action=exc.action) from exc
            except Exception as exc:  # noqa: BLE001
                err_txt = f"{type(exc).__name__}: {str(exc)[:200]}"
                self._audit.log(
                    SecurityEvent(
                        event_type=SecurityEventType.ALERT,
                        content_preview=f"plugin.error:{plugin_id}:{type(exc).__name__}:{str(exc)[:80]}",
                        action_taken="error",
                    )
                )
                self._record_activity(plugin_id, "error", error=err_txt)
                if self._failure_hook is not None:
                    try:
                        self._failure_hook(plugin_id, err_txt)
                    except Exception:  # noqa: BLE001
                        pass
                raise

        if defn.manifest.output_schema.get("properties"):
            validate_json_schema(output, defn.manifest.output_schema, label="output")

        self._record_activity(
            plugin_id,
            "success",
            summary=f"Executed action='{args.get('action', 'default')}' by {agent_id}",
        )
        self._audit.log(
            SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTION,
                content_preview=f"plugin.execute:{plugin_id}:agent={agent_id}",
                action_taken="allowed",
            )
        )
        if self._bus is not None:
            self._bus.publish(
                EventType.PLUGIN_EXECUTED,
                {"plugin_id": plugin_id, "agent_id": agent_id, "ok": True},
            )
        return {"plugin_id": plugin_id, "ok": True, "result": output}
