"""Operational CLI commands: daemon, memory, agents, connectors, digest, optimize, eval & MCP."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console

from jarvis.cli.daemon import read_pid_status, spawn_daemon, stop_daemon
from jarvis.core.config import load_config
from jarvis.core.registry import ConnectorRegistry, MinerRegistry
from jarvis.mcp import MCPServer
from jarvis.memory import get_connector_catalog
from jarvis.mining import inspect_pearl_artifact
from jarvis.security.auth import check_bind_safety
from jarvis.services.runtime import build_runtime
from jarvis.workflow import NodeType, WorkflowEngine, WorkflowGraph, WorkflowNode

console = Console()


def register_ops_commands(cli: click.Group) -> None:
    """Attach server lifecycle, data, agent, learning, workflow, eval & MCP subcommands."""

    # Server & Daemon Supervision (F053) -------------------------------------
    @cli.command("serve")
    @click.option("--host", default=None)
    @click.option("--port", type=int, default=None)
    @click.option("--daemon", is_flag=True, help="Start server detached in the background.")
    @click.option("--a2a", is_flag=True, help="Also expose Google A2A JSON-RPC router.")
    def cmd_serve(host: str | None, port: int | None, daemon: bool, a2a: bool) -> None:
        """Start the Jarvis FastAPI control center and API server."""
        cfg = load_config()
        bind_host = host or cfg.server.host
        bind_port = port or cfg.server.port
        try:
            check_bind_safety(bind_host, cfg.server.auth.api_key)
        except RuntimeError as exc:
            console.print(f"[red]Bind blocked:[/red] {exc}")
            sys.exit(1)

        if daemon:
            res = spawn_daemon(host=bind_host, port=bind_port, a2a=a2a)
            click.echo(json.dumps(res, indent=2))
            return

        import uvicorn

        from jarvis.api.app import create_app

        if a2a:
            cfg.a2a.enabled = True
        cfg.server.host = bind_host
        cfg.server.port = bind_port
        app = create_app(config=cfg)
        uvicorn.run(app, host=bind_host, port=bind_port)

    @cli.command("start")
    @click.option("--host", default=None)
    @click.option("--port", type=int, default=None)
    @click.option("--a2a", is_flag=True)
    def cmd_start(host: str | None, port: int | None, a2a: bool) -> None:
        """Start Jarvis server in detached background mode."""
        cfg = load_config()
        bind_host = host or cfg.server.host
        bind_port = port or cfg.server.port
        try:
            check_bind_safety(bind_host, cfg.server.auth.api_key)
        except RuntimeError as exc:
            console.print(f"[red]Bind blocked:[/red] {exc}")
            sys.exit(1)
        click.echo(json.dumps(spawn_daemon(host=bind_host, port=bind_port, a2a=a2a), indent=2))

    @cli.command("stop")
    def cmd_stop() -> None:
        """Stop the detached background Jarvis server using PID-verified termination."""
        click.echo(json.dumps(stop_daemon(), indent=2))

    @cli.command("status")
    def cmd_status() -> None:
        """Inspect background Jarvis server PID and endpoint status."""
        click.echo(json.dumps(read_pid_status(), indent=2))

    # Memory (F025, F026, F029) ----------------------------------------------
    @cli.group("memory")
    def grp_memory() -> None:
        """Manage memory chunks, hybrid search, and trusted user facts."""

    @grp_memory.command("store")
    @click.argument("content")
    @click.option("--source", default="memory")
    def cmd_mem_store(content: str, source: str) -> None:
        rt = build_runtime()
        try:
            doc_id = rt.memory_store.store(content, source=source)
            click.echo(json.dumps({"doc_id": doc_id, "stored": True}))
        finally:
            rt.close()

    @grp_memory.command("search")
    @click.argument("query")
    @click.option("--limit", type=int, default=5)
    def cmd_mem_search(query: str, limit: int) -> None:
        rt = build_runtime()
        try:
            hits = rt.hybrid_search.search(query, limit=limit)
            click.echo(json.dumps({"hits": hits}, indent=2, default=str))
        finally:
            rt.close()

    @grp_memory.command("add-fact")
    @click.argument("fact")
    @click.option("--trust", default="trusted", type=click.Choice(["auto", "trusted", "untrusted"]))
    def cmd_mem_add_fact(fact: str, trust: str) -> None:
        rt = build_runtime()
        try:
            fid = rt.fact_store.add_fact(fact, trust=trust)
            click.echo(json.dumps({"id": fid, "fact": fact, "trust": trust}))
        finally:
            rt.close()

    # Managed Agents (F019) --------------------------------------------------
    @cli.group("agents")
    def grp_agents() -> None:
        """Create, list, pause, resume, tick, and inspect managed background agents."""

    @grp_agents.command("list")
    def cmd_agents_list() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps({"agents": rt.agent_manager.list_agents()}, indent=2))
        finally:
            rt.close()

    @grp_agents.command("create")
    @click.argument("name")
    @click.option("--agent-type", default="native_react")
    @click.option("--model", default="qwen3.5:2b")
    def cmd_agents_create(name: str, agent_type: str, model: str) -> None:
        rt = build_runtime()
        try:
            ag = rt.agent_manager.create_agent(name=name, agent_type=agent_type, model=model)
            click.echo(json.dumps(ag, indent=2))
        finally:
            rt.close()

    @grp_agents.command("run")
    @click.argument("agent_id")
    @click.option("--prompt", default=None)
    def cmd_agents_run(agent_id: str, prompt: str | None) -> None:
        rt = build_runtime()
        try:
            res = rt.agent_executor.execute_tick(agent_id, prompt_override=prompt, trigger="cli")
            click.echo(json.dumps(res, indent=2, default=str))
        finally:
            rt.close()

    # Connectors & Ingestion (F027, F028) ------------------------------------
    @cli.group("connect")
    def grp_connect() -> None:
        """Inspect 27 connectors, sync feeds/folders, and ingest documents."""

    @grp_connect.command("catalog")
    def cmd_connect_catalog() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps({"connectors": get_connector_catalog(rt.credentials)}, indent=2))
        finally:
            rt.close()

    @grp_connect.command("sync")
    @click.argument("connector_id")
    @click.option("--path", default="", help="Optional folder/vault path config.")
    def cmd_connect_sync(connector_id: str, path: str) -> None:
        rt = build_runtime()
        try:
            if not ConnectorRegistry.contains(connector_id):
                raise click.ClickException(f"Unknown connector: {connector_id}")
            cls = ConnectorRegistry.get(connector_id)
            try:
                inst = cls(credentials=rt.credentials)
            except TypeError:
                inst = cls()
            cfg = {"path": path, "vault_path": path} if path else {}
            click.echo(json.dumps(rt.sync_engine.sync_connector(inst, config=cfg), indent=2))
        finally:
            rt.close()

    @grp_connect.command("ingest")
    @click.argument("file_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    def cmd_connect_ingest(file_path: Path) -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.ingestion_pipeline.ingest_file(file_path), indent=2))
        finally:
            rt.close()

    # Morning Digest (F023) --------------------------------------------------
    @cli.group("digest")
    def grp_digest() -> None:
        """Generate and inspect morning digest briefings."""

    @grp_digest.command("generate")
    def cmd_digest_gen() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.digest_store.generate_digest(), indent=2))
        finally:
            rt.close()

    # Telemetry (F047) -------------------------------------------------------
    @cli.group("telemetry")
    def grp_telemetry() -> None:
        """Inspect inference latency, tokens, cost savings, and traces."""

    @grp_telemetry.command("summary")
    def cmd_telemetry_summary() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.telemetry_store.summary(), indent=2))
        finally:
            rt.close()

    @grp_telemetry.command("savings")
    def cmd_telemetry_savings() -> None:
        rt = build_runtime()
        try:
            click.echo(
                json.dumps(
                    rt.telemetry_store.savings_summary(
                        monthly_budget_usd=rt.config.telemetry.monthly_budget_usd
                    ),
                    indent=2,
                )
            )
        finally:
            rt.close()

    # Optimization & Self-Learning (F048, F049, F050) ------------------------
    @cli.group("optimize")
    def grp_optimize() -> None:
        """Run self-learning cycles, hyperparameter Pareto search & personal workflow optimization."""

    @grp_optimize.command("personal")
    @click.option("--workflow-id", default="default")
    @click.option("--max-trials", type=int, default=4)
    def cmd_optimize_personal(workflow_id: str, max_trials: int) -> None:
        """Synthesize personal benchmark samples from high-rated traces and run Pareto optimization (F049)."""
        rt = build_runtime()
        try:
            res = rt.personal_synthesizer.run_personal_optimization(
                workflow_id=workflow_id, max_trials=max_trials
            )
            click.echo(json.dumps(res, indent=2, default=str))
        finally:
            rt.close()

    @grp_optimize.command("cycle")
    def cmd_optimize_cycle() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.learning_orchestrator.run_cycle(), indent=2, default=str))
        finally:
            rt.close()

    # Eval Harness (F051) ----------------------------------------------------
    @cli.group("eval")
    def grp_eval() -> None:
        """Run benchmarks and inspect evaluation scores."""

    @grp_eval.command("benchmarks")
    def cmd_eval_benchmarks() -> None:
        from jarvis.evals import BUILTIN_BENCHMARKS

        click.echo(json.dumps({"benchmarks": list(BUILTIN_BENCHMARKS.keys())}, indent=2))

    @grp_eval.command("run")
    @click.argument("benchmark", default="math_basic")
    @click.option("--model", default=None)
    @click.option("--engine", default=None)
    def cmd_eval_run(benchmark: str, model: str | None, engine: str | None) -> None:
        rt = build_runtime()
        try:
            res = rt.eval_runner.run_benchmark(
                benchmark,
                model=model or rt.config.intelligence.default_model,
                engine=engine or rt.config.engine.default,
                output_dir=rt.home / "eval_runs",
            )
            click.echo(json.dumps(res, indent=2))
        finally:
            rt.close()

    # Scheduler & Workflows (F034, F035) -------------------------------------
    @cli.group("scheduler")
    def grp_scheduler() -> None:
        """Inspect, create, and run scheduled cron/interval tasks."""

    @grp_scheduler.command("list")
    def cmd_sched_list() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps({"tasks": rt.task_scheduler.store.list_tasks()}, indent=2))
        finally:
            rt.close()

    @grp_scheduler.command("add")
    @click.argument("name")
    @click.argument("prompt")
    @click.option("--schedule", default="1h")
    def cmd_sched_add(name: str, prompt: str, schedule: str) -> None:
        rt = build_runtime()
        try:
            click.echo(
                json.dumps(
                    rt.task_scheduler.create_task(name=name, prompt=prompt, schedule=schedule), indent=2
                )
            )
        finally:
            rt.close()

    @cli.group("workflow")
    def grp_workflow() -> None:
        """Run JSON DAG workflows."""

    @grp_workflow.command("run")
    @click.argument("workflow_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    def cmd_wf_run(workflow_file: Path) -> None:
        rt = build_runtime()
        try:
            spec = json.loads(workflow_file.read_text(encoding="utf-8"))
            graph = WorkflowGraph(str(spec.get("name") or workflow_file.stem))
            for n in spec.get("nodes", []):
                graph.add_node(
                    WorkflowNode(
                        id=n["id"],
                        node_type=NodeType(n.get("type", "transform")),
                        target=str(n.get("target") or ""),
                        config=dict(n.get("config") or {}),
                    )
                )
            for edge in spec.get("edges", []):
                graph.add_edge(edge["from"], edge["to"])
            eng = WorkflowEngine(
                tool_executor=rt.tool_executor,
                agent_runner=lambda ag, prompt: rt.agent_factory(ag).run(prompt).content,
            )
            res = eng.execute(graph)
            click.echo(
                json.dumps(
                    {
                        "workflow_name": res.workflow_name,
                        "success": res.success,
                        "total_duration_ms": res.total_duration_ms,
                        "outputs": res.outputs,
                        "steps": [
                            {
                                "node_id": st.node_id,
                                "success": st.success,
                                "duration_ms": st.duration_ms,
                            }
                            for st in res.steps
                        ],
                    },
                    indent=2,
                    default=str,
                )
            )
        finally:
            rt.close()

    # Compute Mining (F052) --------------------------------------------------
    @cli.group("mine")
    def grp_mine() -> None:
        """Inspect compute mining providers and Pearl artifacts."""

    @grp_mine.command("list")
    def cmd_mine_list() -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps({"miners": MinerRegistry.keys()}, indent=2))
        finally:
            rt.close()

    @grp_mine.command("inspect")
    @click.argument("model_dir")
    def cmd_mine_inspect(model_dir: str) -> None:
        click.echo(json.dumps(inspect_pearl_artifact(model_dir), indent=2))

    # Skills & MCP (F032, F033) ----------------------------------------------
    @cli.group("skill")
    def grp_skill() -> None:
        """List and import AgentSkills."""

    @grp_skill.command("list")
    def cmd_skill_list() -> None:
        rt = build_runtime()
        try:
            items = [{"name": s.name, "description": s.description} for s in rt.skill_manager.list_skills()]
            click.echo(json.dumps({"skills": items}, indent=2))
        finally:
            rt.close()

    @cli.group("mcp")
    def grp_mcp() -> None:
        """Expose or inspect Model Context Protocol JSON-RPC tools."""

    @grp_mcp.command("list-tools")
    def cmd_mcp_tools() -> None:
        rt = build_runtime()
        try:
            srv = MCPServer(tool_executor=rt.tool_executor)
            resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            click.echo(json.dumps(resp, indent=2))
        finally:
            rt.close()

    @grp_mcp.command("serve")
    def cmd_mcp_serve() -> None:
        """Serve JSON-RPC 2.0 MCP tools over line-delimited stdio."""
        rt = build_runtime()
        srv = MCPServer(tool_executor=rt.tool_executor)
        try:
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                req = json.loads(line)
                resp = srv.handle_request(req)
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        finally:
            rt.close()

    # Local-First Mode & Model Routing ---------------------------------------
    @cli.group("mode")
    def grp_mode() -> None:
        """Inspect or switch local-first offline mode and inspect model routing."""

    @grp_mode.command("status")
    @click.option("--refresh", is_flag=True, help="Probe live internet reachability.")
    def cmd_mode_status(refresh: bool) -> None:
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.connectivity.status_snapshot(force_probe=refresh), indent=2))
        finally:
            rt.close()

    @grp_mode.command("offline")
    def cmd_mode_offline() -> None:
        """Switch Jarvis into strict offline-only mode (zero cloud requests)."""
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.connectivity.set_offline_only(True), indent=2))
        finally:
            rt.close()

    @grp_mode.command("online")
    def cmd_mode_online() -> None:
        """Allow online cloud routing when enabled providers have credentials."""
        rt = build_runtime()
        try:
            click.echo(json.dumps(rt.connectivity.set_offline_only(False), indent=2))
        finally:
            rt.close()

    @grp_mode.command("route-preview")
    @click.argument("prompt", default="")
    @click.option("--model", default=None)
    @click.option("--engine", default=None)
    @click.option("--agent", default="simple")
    @click.option("--task-type", default=None)
    @click.option("--override", is_flag=True, help="Force the explicitly provided model.")
    def cmd_mode_route_preview(
        prompt: str,
        model: str | None,
        engine: str | None,
        agent: str,
        task_type: str | None,
        override: bool,
    ) -> None:
        rt = build_runtime()
        try:
            res = rt.pipeline.preview_route(
                query=prompt,
                model=model,
                engine=engine,
                agent=agent,
                task_type=task_type,
                model_override=override,
            )
            click.echo(json.dumps(res, indent=2))
        finally:
            rt.close()
