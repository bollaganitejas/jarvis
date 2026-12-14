"""Core CLI commands: init, ask, chat, model, scan, auth, doctor (F001, F046, F053)."""

from __future__ import annotations

import json
import sys
from typing import Any

import click
from rich.console import Console
from rich.table import Table

from jarvis.core.config import (
    available_presets,
    clear_config_cache,
    generate_default_toml,
    generate_minimal_toml,
    load_config,
)
from jarvis.core.credentials import CLOUD_KEY_ENV_MAP, CredentialStore, generate_api_key
from jarvis.core.hardware import detect_hardware, recommend_engine, recommend_model
from jarvis.core.paths import ensure_home_structure, get_config_path, get_jarvis_home
from jarvis.core.types import AgentContext
from jarvis.engines.catalog import discover_running_engines, get_engine_instance
from jarvis.security import build_data_boundary_report
from jarvis.services.runtime import build_runtime
from jarvis.speech import speech_health_summary

console = Console()


def register_core_commands(cli: click.Group) -> None:
    """Attach core user workflow commands cleanly to the root Click group."""

    @cli.command("init")
    @click.option("--preset", default="", help="Optional preset profile name.")
    @click.option("--minimal", is_flag=True, help="Write minimal hardware-tailored config.")
    @click.option("--engine", default="", help="Override recommended inference engine.")
    @click.option("--host", default="", help="Override inference engine host URL.")
    @click.option("--force", is_flag=True, help="Overwrite existing jarvis.toml.")
    @click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
    def cmd_init(preset: str, minimal: bool, engine: str, host: str, force: bool, as_json: bool) -> None:
        """Initialize `$JARVIS_HOME`, detect hardware, and generate `jarvis.toml`."""
        home = get_jarvis_home(create=True)
        ensure_home_structure(home)
        cfg_path = get_config_path()
        hw = detect_hardware()

        for fname, default_txt in (
            ("SOUL.md", "# Jarvis Persona\nCalm, concise, factual, local-first assistant.\n"),
            ("MEMORY.md", "# Long-Term Memory\n"),
            ("USER.md", "# User Preferences\n"),
        ):
            target = home / fname
            if not target.exists():
                target.write_text(default_txt, encoding="utf-8")

        presets = available_presets()
        if preset and preset in presets:
            content = presets[preset].read_text(encoding="utf-8")
        elif minimal:
            content = generate_minimal_toml(hw, engine=engine or None, host=host or None)
        else:
            content = generate_default_toml(hw, engine=engine or None, host=host or None)

        if force or not cfg_path.exists():
            cfg_path.write_text(content, encoding="utf-8")
            written = True
        else:
            written = False

        clear_config_cache()
        rec_eng = engine or recommend_engine(hw)
        rec_mod = recommend_model(hw, rec_eng)
        result = {
            "home": str(home),
            "config_path": str(cfg_path),
            "written": written,
            "recommended_engine": rec_eng,
            "recommended_model": rec_mod,
            "hardware": {
                "platform": hw.platform,
                "ram_gb": hw.ram_gb,
                "gpu": hw.gpu.name if hw.gpu else None,
            },
        }
        if as_json:
            click.echo(json.dumps(result, indent=2))
            return
        console.print(f"[bold green]Initialized Jarvis[/bold green] in {home}")
        console.print(
            f"Hardware: {hw.platform} ({hw.cpu_brand}) | RAM {hw.ram_gb:.1f} GB | "
            f"Recommended: {rec_eng} / {rec_mod}"
        )

    @cli.command("ask")
    @click.argument("prompt", nargs=-1, required=True)
    @click.option("--model", default=None, help="Model override.")
    @click.option("--engine", default=None, help="Engine override.")
    @click.option("--agent", default=None, help="Agent key override.")
    @click.option("--json", "as_json", is_flag=True, help="Emit JSON output.")
    def cmd_ask(
        prompt: tuple[str, ...],
        model: str | None,
        engine: str | None,
        agent: str | None,
        as_json: bool,
    ) -> None:
        """Execute a single prompt synchronously through the Jarvis runtime."""
        text = " ".join(prompt).strip()
        rt = build_runtime()
        try:
            agent_key = agent or rt.config.agent.default
            runner = rt.agent_factory(agent_key)
            res = runner.run(
                text,
                context=AgentContext(metadata={"model": model, "engine": engine}),
            )
            payload = {
                "content": res.content,
                "agent": agent_key,
                "turns": res.turns,
                "metadata": res.metadata,
            }
            if as_json:
                click.echo(json.dumps(payload, indent=2, default=str))
            else:
                click.echo(res.content)
        except Exception as exc:
            if as_json:
                click.echo(json.dumps({"error": str(exc)}))
            else:
                console.print(f"[red]Error:[/red] {exc}")
            sys.exit(1)
        finally:
            rt.close()

    @cli.command("chat")
    @click.option("--model", default=None)
    @click.option("--engine", default=None)
    @click.option("--agent", default="simple")
    def cmd_chat(model: str | None, engine: str | None, agent: str) -> None:
        """Interactive multi-turn terminal chat REPL."""
        rt = build_runtime()
        active_model = model or rt.config.intelligence.default_model
        active_agent = agent
        sess = rt.session_store.get_or_create("cli_user", channel="cli", channel_user_id="local")
        console.print(
            f"[bold cyan]Jarvis REPL[/bold cyan] (agent={active_agent}, "
            f"model={active_model}). Type /exit to quit."
        )
        try:
            while True:
                try:
                    line = input("\nyou> ").strip()
                except EOFError:
                    break
                if not line:
                    continue
                if line in {"/exit", "/quit"}:
                    break
                if line.startswith("/model "):
                    active_model = line.split(" ", 1)[1].strip()
                    console.print(f"Switched model -> {active_model}")
                    continue
                if line.startswith("/agent "):
                    active_agent = line.split(" ", 1)[1].strip()
                    console.print(f"Switched agent -> {active_agent}")
                    continue
                if line == "/help":
                    console.print("Commands: /model <id>, /agent <name>, /exit")
                    continue
                rt.session_store.append_message(sess.session_id, "user", line, channel="cli")
                res = rt.agent_factory(active_agent).run(
                    line,
                    context=AgentContext(
                        session_id=sess.session_id,
                        metadata={"model": active_model, "engine": engine},
                    ),
                )
                rt.session_store.append_message(sess.session_id, "assistant", res.content, channel="cli")
                console.print(f"[green]jarvis>[/green] {res.content}")
        finally:
            rt.close()

    @cli.group("model")
    def grp_model() -> None:
        """Inspect, pull, or delete local/registered models."""

    @grp_model.command("list")
    @click.option("--json", "as_json", is_flag=True)
    def cmd_model_list(as_json: bool) -> None:
        rt = build_runtime()
        try:
            from jarvis.core.registry import ModelRegistry

            items = [ModelRegistry.get(k).__dict__ for k in ModelRegistry.keys()]
            if as_json:
                click.echo(json.dumps({"models": items}, indent=2, default=str))
                return
            tbl = Table(title="Registered Models")
            tbl.add_column("ID")
            tbl.add_column("Engine")
            tbl.add_column("Params (B)")
            tbl.add_column("Tools")
            for m in items:
                tbl.add_row(
                    str(m["model_id"]),
                    str(m["engine"]),
                    str(m["parameter_count_b"]),
                    str(m["supports_tools"]),
                )
            console.print(tbl)
        finally:
            rt.close()

    @grp_model.command("pull")
    @click.argument("model_name")
    @click.option("--engine", default="ollama")
    def cmd_model_pull(model_name: str, engine: str) -> None:
        cfg = load_config()
        try:
            res = get_engine_instance(engine, host=cfg.engine.host).pull_model(model_name)
            click.echo(json.dumps(res, indent=2))
        except Exception as exc:
            console.print(f"[red]Model pull failed:[/red] {exc}")
            sys.exit(1)

    @cli.command("scan")
    @click.option("--data-boundaries", is_flag=True, help="Run privacy & data-boundary audit.")
    @click.option("--verify-audit", is_flag=True, help="Verify tamper-evident Merkle audit log.")
    @click.option("--strict", is_flag=True, help="Exit non-zero if any FAIL finding occurs.")
    @click.option("--json", "as_json", is_flag=True)
    def cmd_scan(data_boundaries: bool, verify_audit: bool, strict: bool, as_json: bool) -> None:
        """Run privacy data-boundary diagnostics and Merkle security audit verification (F044, F046)."""
        cfg = load_config()
        home = get_jarvis_home(create=True)
        report = build_data_boundary_report(cfg, home).to_dict()
        audit_info: dict[str, Any] | None = None
        if verify_audit or not data_boundaries:
            rt = build_runtime(config=cfg, home=home)
            try:
                valid, count_or_fail = rt.audit_logger.verify_chain()
                audit_info = {"valid": valid, "checked_or_failed_id": count_or_fail}
            finally:
                rt.close()

        payload: dict[str, Any] = {"data_boundaries": report}
        if audit_info is not None:
            payload["merkle_audit"] = audit_info

        if as_json:
            click.echo(json.dumps(payload, indent=2))
        else:
            console.print(f"[bold]Boundary Verdict:[/bold] {report['verdict'].upper()}")
            for f in report["findings"]:
                console.print(f" - [{f['status'].upper()}] {f['title']} ({f['location']})")
            if audit_info is not None:
                valid_flag = audit_info["valid"]
                chk_id = audit_info["checked_or_failed_id"]
                console.print(f"[bold]Merkle Audit:[/bold] valid={valid_flag} (count/id={chk_id})")

        failed_audit = audit_info is not None and not audit_info["valid"]
        if strict and (report["verdict"] == "fail" or failed_audit):
            sys.exit(1)

    @cli.group("auth")
    def grp_auth() -> None:
        """Manage bearer server API keys and local cloud credentials."""

    @grp_auth.command("generate-key")
    def cmd_auth_gen() -> None:
        click.echo(generate_api_key())

    @grp_auth.command("set-cloud")
    @click.argument("provider", type=click.Choice(sorted(CLOUD_KEY_ENV_MAP.keys())))
    @click.argument("api_key")
    def cmd_auth_set_cloud(provider: str, api_key: str) -> None:
        store = CredentialStore()
        store.set_cloud_key(provider, api_key)
        click.echo(json.dumps({"provider": provider, "saved": True, "vault": str(store.path)}))

    @grp_auth.command("status")
    def cmd_auth_status() -> None:
        store = CredentialStore()
        click.echo(json.dumps({"cloud": store.cloud_key_status(), "vault": str(store.path)}, indent=2))

    @cli.command("doctor")
    @click.option("--json", "as_json", is_flag=True)
    def cmd_doctor(as_json: bool) -> None:
        """Verify runtime health across hardware, 5 SQLite DBs, engines, Merkle log & speech (F053)."""
        rt = build_runtime()
        try:
            merkle_ok, merkle_val = rt.audit_logger.verify_chain()
            running = discover_running_engines(timeout=0.3)
            hw = rt.hardware
            report = {
                "status": "ok" if merkle_ok else "degraded",
                "home": str(rt.home),
                "hardware": {"platform": hw.platform, "ram_gb": hw.ram_gb, "cpu_cores": hw.cpu_count},
                "databases": rt.db_manager.stats(),
                "merkle_audit": {"valid": merkle_ok, "checked_or_failed_id": merkle_val},
                "running_engines": running,
                "speech": speech_health_summary(rt.credentials),
                "skills_loaded": len(rt.skill_manager.list_skills()),
            }
            if as_json:
                click.echo(json.dumps(report, indent=2))
                return
            tbl = Table(title="Jarvis Doctor")
            tbl.add_column("Subsystem")
            tbl.add_column("State")
            tbl.add_row("Home", str(rt.home))
            tbl.add_row("Hardware", f"{hw.platform} ({hw.cpu_count} cores, {hw.ram_gb:.1f} GB RAM)")
            tbl.add_row("SQLite Stores", ", ".join(report["databases"].keys()))
            tbl.add_row("Merkle Chain", f"valid={merkle_ok} (rows/id={merkle_val})")
            tbl.add_row("Running Local Engines", ", ".join(running) or "none detected on localhost ports")
            tbl.add_row("Skills Loaded", str(report["skills_loaded"]))
            console.print(tbl)
        finally:
            rt.close()
