"""Evaluation harness: datasets, scorers, EvalRunner, reparse & comparison reports (F051)."""

from jarvis.evals.runner import (
    BUILTIN_BENCHMARKS,
    ChecklistScorer,
    EvalRunner,
    EvalSample,
    ExactMatchScorer,
    LLMJudgeScorer,
    comparison_report,
    ensure_builtin_evals,
    reparse_results,
)

__all__ = [
    "BUILTIN_BENCHMARKS",
    "ChecklistScorer",
    "EvalRunner",
    "EvalSample",
    "ExactMatchScorer",
    "LLMJudgeScorer",
    "comparison_report",
    "ensure_builtin_evals",
    "reparse_results",
]
