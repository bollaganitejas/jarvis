"""Parallel & sequential evaluation runner, scorers, built-in suites & comparisons (F051)."""

from __future__ import annotations

import json
import re
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.core.registry import BenchmarkRegistry
from jarvis.core.types import Message, Role


@dataclass(slots=True)
class EvalSample:
    id: str
    prompt: str
    expected: str
    checklist: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class ExactMatchScorer:
    """Normalizes `<think>` tags, whitespace, and casing before exact/substring check."""

    @staticmethod
    def _clean(text: str) -> str:
        no_think = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL)
        return " ".join(no_think.strip().lower().split())

    def score(self, prediction: str, sample: EvalSample) -> dict[str, Any]:
        norm_pred = self._clean(prediction)
        norm_exp = self._clean(sample.expected)
        passed = bool(norm_exp and (norm_pred == norm_exp or norm_exp in norm_pred))
        return {"score": 1.0 if passed else 0.0, "passed": passed, "method": "exact_match"}


class ChecklistScorer:
    """Scores multi-point analytical outputs against factual checklist items."""

    def score(self, prediction: str, sample: EvalSample) -> dict[str, Any]:
        if not sample.checklist:
            return ExactMatchScorer().score(prediction, sample)
        low = prediction.lower()
        hits = sum(1 for item in sample.checklist if item.lower() in low)
        ratio = hits / len(sample.checklist)
        return {"score": round(ratio, 4), "passed": ratio >= 0.7, "method": "checklist"}


class LLMJudgeScorer:
    """Evaluates free-form answers via a judge callable over `InferencePipeline`."""

    def __init__(self, judge_fn: Callable[[str], str]) -> None:
        self._judge_fn = judge_fn

    def score(self, prediction: str, sample: EvalSample) -> dict[str, Any]:
        verdict = self._judge_fn(
            f"Question: {sample.prompt}\nExpected: {sample.expected}\n"
            f"Answer: {prediction}\nRespond PASS or FAIL."
        )
        passed = "PASS" in verdict.upper()
        return {"score": 1.0 if passed else 0.0, "passed": passed, "method": "llm_judge"}


BUILTIN_BENCHMARKS: dict[str, list[EvalSample]] = {
    "math_basic": [
        EvalSample("m1", "What is 17 * 24?", "408"),
        EvalSample("m2", "Solve 3x + 9 = 30 for x.", "7"),
    ],
    "reasoning_qa": [
        EvalSample(
            "r1",
            "Compare FTS5 BM25 and dense cosine embeddings in two short bullets.",
            "BM25",
            checklist=["BM25", "cosine"],
        ),
    ],
    "coding_task": [
        EvalSample(
            "c1",
            "Write a Python expression returning even squares from 0..4.",
            "[0, 4, 16]",
            checklist=["0", "4", "16"],
        ),
    ],
    "tool_use": [
        EvalSample("t1", "Call calculator to compute 12 * 12.", "144"),
    ],
}


def ensure_builtin_evals() -> None:
    for name, samples in BUILTIN_BENCHMARKS.items():
        BenchmarkRegistry.register_value(name, samples)


class EvalRunner:
    """Executes benchmark suites across models/agents capturing accuracy, latency & efficiency metrics."""

    def __init__(self, pipeline: Any | None = None) -> None:
        self._pipeline = pipeline

    def run_benchmark(
        self,
        benchmark_name: str,
        *,
        samples: list[EvalSample] | None = None,
        scorer: Any | None = None,
        model: str | None = None,
        engine: str | None = None,
        max_samples: int | None = None,
        output_dir: Path | None = None,
    ) -> dict[str, Any]:
        ensure_builtin_evals()
        dataset = samples if samples is not None else list(BenchmarkRegistry.get(benchmark_name))
        if max_samples is not None:
            dataset = dataset[:max_samples]
        eff_scorer = scorer or (
            ChecklistScorer() if any(s.checklist for s in dataset) else ExactMatchScorer()
        )

        records: list[dict[str, Any]] = []
        started = time.perf_counter()
        for sample in dataset:
            t0 = time.perf_counter()
            error = ""
            pred = ""
            telemetry: dict[str, Any] = {}
            try:
                if self._pipeline is None:
                    raise RuntimeError("No InferencePipeline configured for EvalRunner.")
                res = self._pipeline.generate(
                    [Message(role=Role.USER, content=sample.prompt)],
                    model=model,
                    engine=engine,
                    agent="eval",
                )
                pred = str(res.get("content") or "")
                telemetry = dict(res.get("telemetry") or {})
            except Exception as exc:  # noqa: BLE001
                error = str(exc)

            graded = (
                eff_scorer.score(pred, sample)
                if not error
                else {"score": 0.0, "passed": False, "method": "error"}
            )
            records.append(
                {
                    "id": sample.id,
                    "prompt": sample.prompt,
                    "expected": sample.expected,
                    "checklist": sample.checklist,
                    "prediction": pred,
                    "error": error,
                    "latency_seconds": round(time.perf_counter() - t0, 4),
                    "telemetry": telemetry,
                    **graded,
                }
            )

        accuracy = statistics.fmean(r["score"] for r in records) if records else 0.0
        avg_lat = statistics.fmean(r["latency_seconds"] for r in records) if records else 0.0
        summary = {
            "benchmark": benchmark_name,
            "model": model or "",
            "engine": engine or "",
            "total_samples": len(records),
            "passed": sum(1 for r in records if r["passed"]),
            "accuracy": round(accuracy, 4),
            "avg_latency_seconds": round(avg_lat, 4),
            "duration_seconds": round(time.perf_counter() - started, 4),
            "records": records,
        }
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            jsonl = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
            (output_dir / f"{benchmark_name}.jsonl").write_text(jsonl, encoding="utf-8")
            (output_dir / f"{benchmark_name}.summary.json").write_text(
                json.dumps(summary, indent=2), encoding="utf-8"
            )
        return summary


def reparse_results(jsonl_path: Path, *, scorer: Any | None = None) -> dict[str, Any]:
    """Re-score saved evaluation `.jsonl` outputs without re-running expensive LLM inference."""
    eff_scorer = scorer or ChecklistScorer()
    updated: list[dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        sample = EvalSample(
            id=str(rec.get("id") or ""),
            prompt=str(rec.get("prompt") or ""),
            expected=str(rec.get("expected") or ""),
            checklist=list(rec.get("checklist") or []),
        )
        graded = eff_scorer.score(str(rec.get("prediction") or ""), sample)
        rec.update(graded)
        updated.append(rec)
    accuracy = statistics.fmean(r["score"] for r in updated) if updated else 0.0
    return {"total_samples": len(updated), "accuracy": round(accuracy, 4), "records": updated}


def comparison_report(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """Produce cross-model / cross-framework comparison rows (`F051`, `/comparison`)."""
    rows = [
        {
            "benchmark": s.get("benchmark"),
            "model": s.get("model"),
            "engine": s.get("engine"),
            "accuracy": s.get("accuracy", 0.0),
            "passed": s.get("passed", 0),
            "total_samples": s.get("total_samples", 0),
            "avg_latency_seconds": s.get("avg_latency_seconds", 0.0),
        }
        for s in summaries
    ]
    return {"count": len(rows), "comparisons": rows}
