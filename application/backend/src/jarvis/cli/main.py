"""Root Click CLI entry point with Windows UTF-8 safety."""

from __future__ import annotations

import sys

import click

from jarvis.cli.commands_core import register_core_commands
from jarvis.cli.commands_ops import register_ops_commands


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


@click.group(help="Jarvis — Local-first AI runtime, agents, knowledge RAG, and web control center.")
@click.version_option(version="0.1.0", prog_name="jarvis")
def cli() -> None:
    """Jarvis root command group."""


register_core_commands(cli)
register_ops_commands(cli)


def main() -> None:
    """Console script entry point for `jarvis`."""
    _configure_stdio_utf8()
    cli()


if __name__ == "__main__":
    main()
