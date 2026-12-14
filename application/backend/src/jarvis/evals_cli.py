"""Standalone evaluation CLI (`jarvis-eval`) entry point (F051)."""

from __future__ import annotations

import json

import click

from jarvis.evals import BUILTIN_BENCHMARKS, ExactMatchScorer, comparison_report, reparse_results
from jarvis.services.runtime import build_runtime


@click.group(help="Jarvis Evaluation Harness CLI.")
def eval_cli() -> None:
    """Evaluation command group."""


@eval_cli.command("benchmarks")
def list_benchmarks() -> None:
    click.echo(json.dumps({"benchmarks": list(BUILTIN_BENCHMARKS.keys())}, indent=2))


@eval_cli.command("run")
@click.argument("benchmark", default="math_basic")
@click.option("--model", default=None)
@click.option("--engine", default=None)
def run_eval(benchmark: str, model: str | None, engine: str | None) -> None:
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


@eval_cli.command("reparse")
@click.argument("jsonl_path")
def reparse(jsonl_path: str) -> None:
    click.echo(json.dumps(reparse_results(jsonl_path, scorer=ExactMatchScorer()), indent=2))


@eval_cli.command("compare")
@click.argument("summary_files", nargs=-1, required=True)
def compare(summary_files: tuple[str, ...]) -> None:
    from pathlib import Path

    summaries = [json.loads(Path(p).read_text(encoding="utf-8")) for p in summary_files]
    click.echo(json.dumps(comparison_report(summaries), indent=2))


def main() -> None:
    eval_cli()


if __name__ == "__main__":
    main()
