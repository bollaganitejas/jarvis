"""Observability storage: telemetry analytics, execution traces, ITL percentiles, and energy accounting."""

from __future__ import annotations

import json
import math
import re
import statistics
import time
from contextlib import contextmanager
from typing import Any

from jarvis.core.registry import ModelRegistry
from jarvis.core.types import StepType, TelemetryRecord, Trace, TraceStep
from jarvis.db.observability_db import ObservabilityDatabase

# USD pricing per 1M tokens: (input_per_1m, output_per_1m)
CLOUD_PRICING: dict[str, tuple[float, float]] = {
    "openai/gpt-4o": (2.50, 10.00),
    "gpt-4o": (2.50, 10.00),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
    "anthropic/claude-sonnet-4-6": (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "anthropic/claude-haiku-4-5": (0.80, 4.00),
    "google/gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "google/gemini-2.5-flash": (0.15, 0.60),
    "deepseek/deepseek-chat": (0.27, 1.10),
}

_LOCAL_ENGINES = {
    "ollama",
    "vllm",
    "sglang",
    "llamacpp",
    "mlx",
    "lmstudio",
    "exo",
    "nexa",
    "uzu",
    "apple_fm",
    "lemonade",
}


def estimate_flops(model_id: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate transformer FLOPs using `2 * P * total_tokens`."""
    total_tokens = max(0, prompt_tokens + completion_tokens)
    if total_tokens == 0:
        return 0.0
    params_b = 0.0
    if model_id in ModelRegistry:
        params_b = float(ModelRegistry.get(model_id).parameter_count_b or 0.0)
    if params_b <= 0.0:
        match = re.search(r"(\d+(?:\.\d+)?)b\b", model_id.lower())
        if match:
            params_b = float(match.group(1))
    if params_b <= 0.0:
        return 0.0
    return 2.0 * params_b * 1e9 * float(total_tokens)


def compute_cost_usd(
    model_id: str,
    engine: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> tuple[float, float]:
    """Return `(actual_cost_usd, cloud_equivalent_savings_usd)`."""
    pricing = CLOUD_PRICING.get(model_id)
    if pricing is None and model_id in ModelRegistry:
        spec = ModelRegistry.get(model_id)
        if spec.input_cost_per_1m > 0 or spec.output_cost_per_1m > 0:
            pricing = (spec.input_cost_per_1m, spec.output_cost_per_1m)

    if engine in _LOCAL_ENGINES:
        ref_in, ref_out = pricing if pricing is not None else (2.50, 10.00)
        saved = (prompt_tokens * ref_in + completion_tokens * ref_out) / 1_000_000.0
        return 0.0, round(saved, 6)

    in_rate, out_rate = pricing if pricing is not None else (2.50, 10.00)
    cost = (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0
    return round(cost, 6), 0.0


def compute_itl_stats(itl_samples_ms: list[float]) -> dict[str, float]:
    """Compute mean, median, p90, p95, p99, and stdev of inter-token latency in ms."""
    if not itl_samples_ms:
        return {
            "mean_itl_ms": 0.0,
            "median_itl_ms": 0.0,
            "p90_itl_ms": 0.0,
            "p95_itl_ms": 0.0,
            "p99_itl_ms": 0.0,
            "std_itl_ms": 0.0,
        }
    ordered = sorted(itl_samples_ms)
    n = len(ordered)

    def pct(p: float) -> float:
        idx = min(n - 1, max(0, math.ceil(p * n) - 1))
        return round(ordered[idx], 3)

    return {
        "mean_itl_ms": round(statistics.fmean(ordered), 3),
        "median_itl_ms": round(statistics.median(ordered), 3),
        "p90_itl_ms": pct(0.90),
        "p95_itl_ms": pct(0.95),
        "p99_itl_ms": pct(0.99),
        "std_itl_ms": round(statistics.pstdev(ordered), 3) if n > 1 else 0.0,
    }


class TelemetryStore:
    """Persists and aggregates latency, cost, FLOPs, and energy telemetry."""

    def __init__(self, db: ObservabilityDatabase) -> None:
        self._db = db

    def record(self, rec: TelemetryRecord) -> int:
        decode_lat = max(0.0, rec.latency_seconds - rec.ttft)
        tps = rec.throughput_tok_per_sec
        if tps <= 0.0 and rec.completion_tokens > 0 and rec.latency_seconds > 0:
            tps = rec.completion_tokens / rec.latency_seconds
        tokens_per_j = (rec.completion_tokens / rec.energy_joules) if rec.energy_joules > 0 else 0.0
        energy_per_tok = (
            (rec.energy_joules / rec.completion_tokens)
            if rec.energy_joules > 0 and rec.completion_tokens > 0
            else 0.0
        )
        tp_per_watt = (tps / rec.power_watts) if rec.power_watts > 0 else 0.0

        itl_meta = rec.metadata.get("itl_stats", {}) if isinstance(rec.metadata, dict) else {}
        cur = self._db.execute(
            """
            INSERT INTO telemetry(
                timestamp, model_id, engine, agent,
                prompt_tokens, completion_tokens, total_tokens,
                latency_seconds, ttft, cost_usd, energy_joules, power_watts,
                throughput_tok_per_sec, prefill_latency_seconds, decode_latency_seconds,
                energy_method, cpu_energy_joules, gpu_energy_joules, dram_energy_joules,
                ane_energy_joules, soc_energy_joules, energy_basis,
                tokens_per_joule, energy_per_output_token_j, throughput_per_watt,
                mean_itl_ms, median_itl_ms, p90_itl_ms, p95_itl_ms, p99_itl_ms, std_itl_ms,
                is_streaming, token_counting_version, metadata
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                rec.timestamp,
                rec.model_id,
                rec.engine,
                rec.agent,
                rec.prompt_tokens,
                rec.completion_tokens,
                rec.total_tokens,
                rec.latency_seconds,
                rec.ttft,
                rec.cost_usd,
                rec.energy_joules,
                rec.power_watts,
                round(tps, 2),
                rec.ttft,
                decode_lat,
                rec.energy_method,
                rec.cpu_energy_joules,
                rec.gpu_energy_joules,
                rec.dram_energy_joules,
                rec.ane_energy_joules,
                rec.soc_energy_joules,
                rec.energy_basis,
                round(tokens_per_j, 4),
                round(energy_per_tok, 6),
                round(tp_per_watt, 4),
                itl_meta.get("mean_itl_ms", rec.mean_itl_ms),
                itl_meta.get("median_itl_ms", 0.0),
                itl_meta.get("p90_itl_ms", 0.0),
                itl_meta.get("p95_itl_ms", rec.p95_itl_ms),
                itl_meta.get("p99_itl_ms", 0.0),
                itl_meta.get("std_itl_ms", 0.0),
                1 if rec.is_streaming else 0,
                rec.token_counting_version,
                json.dumps(rec.metadata),
            ),
        )
        return int(cur.lastrowid or 0)

    def summary(self, *, since_ts: float = 0.0) -> dict[str, Any]:
        rows = self._db.fetchall(
            "SELECT * FROM telemetry WHERE timestamp >= ? ORDER BY id DESC",
            (since_ts,),
        )
        if not rows:
            return {
                "total_calls": 0,
                "local_calls": 0,
                "cloud_calls": 0,
                "local_ratio": 0.0,
                "total_tokens": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_cost_usd": 0.0,
                "estimated_savings_usd": 0.0,
                "total_energy_joules": 0.0,
                "avg_latency_seconds": 0.0,
                "avg_ttft": 0.0,
                "avg_throughput_tok_per_sec": 0.0,
                "by_model": {},
                "by_engine": {},
            }

        total_calls = len(rows)
        local_calls = sum(1 for r in rows if r["engine"] in _LOCAL_ENGINES)
        cloud_calls = total_calls - local_calls
        prompt_tokens = sum(int(r["prompt_tokens"]) for r in rows)
        completion_tokens = sum(int(r["completion_tokens"]) for r in rows)
        total_tokens = sum(int(r["total_tokens"]) for r in rows)
        total_cost = sum(float(r["cost_usd"]) for r in rows)
        total_energy = sum(float(r["energy_joules"]) for r in rows)

        estimated_savings = 0.0
        by_model: dict[str, dict[str, Any]] = {}
        by_engine: dict[str, dict[str, Any]] = {}
        for r in rows:
            m = r["model_id"]
            eng = r["engine"]
            _, saved = compute_cost_usd(m, eng, int(r["prompt_tokens"]), int(r["completion_tokens"]))
            estimated_savings += saved

            bm = by_model.setdefault(
                m,
                {"calls": 0, "tokens": 0, "cost_usd": 0.0, "avg_latency": 0.0},
            )
            bm["calls"] += 1
            bm["tokens"] += int(r["total_tokens"])
            bm["cost_usd"] += float(r["cost_usd"])
            bm["avg_latency"] += float(r["latency_seconds"])

            be = by_engine.setdefault(eng, {"calls": 0, "tokens": 0})
            be["calls"] += 1
            be["tokens"] += int(r["total_tokens"])

        for bm in by_model.values():
            bm["avg_latency"] = round(bm["avg_latency"] / bm["calls"], 4)
            bm["cost_usd"] = round(bm["cost_usd"], 6)

        return {
            "total_calls": total_calls,
            "local_calls": local_calls,
            "cloud_calls": cloud_calls,
            "local_ratio": round(local_calls / total_calls, 4),
            "total_tokens": total_tokens,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_cost_usd": round(total_cost, 6),
            "estimated_savings_usd": round(estimated_savings, 6),
            "total_energy_joules": round(total_energy, 3),
            "avg_latency_seconds": round(sum(float(r["latency_seconds"]) for r in rows) / total_calls, 4),
            "avg_ttft": round(sum(float(r["ttft"]) for r in rows) / total_calls, 4),
            "avg_throughput_tok_per_sec": round(
                sum(float(r["throughput_tok_per_sec"]) for r in rows) / total_calls, 2
            ),
            "by_model": by_model,
            "by_engine": by_engine,
        }

    def monthly_cloud_spend(self) -> float:
        since = time.time() - 30 * 86400
        row = self._db.fetchone(
            "SELECT COALESCE(SUM(cost_usd), 0.0) AS spend FROM telemetry WHERE timestamp >= ?",
            (since,),
        )
        return float(row["spend"]) if row else 0.0

    def savings_summary(self, *, monthly_budget_usd: float = 0.0) -> dict[str, Any]:
        stats = self.summary()
        monthly_spend = self.monthly_cloud_spend()
        util = (monthly_spend / monthly_budget_usd) if monthly_budget_usd > 0 else 0.0
        return {
            "local_calls": stats["local_calls"],
            "cloud_calls": stats["cloud_calls"],
            "local_ratio": stats["local_ratio"],
            "actual_spend_usd": stats["total_cost_usd"],
            "monthly_spend_usd": round(monthly_spend, 6),
            "monthly_budget_usd": monthly_budget_usd,
            "budget_utilization_pct": round(util * 100.0, 2),
            "budget_exceeded": bool(monthly_budget_usd > 0 and monthly_spend >= monthly_budget_usd),
            "estimated_savings_usd": stats["estimated_savings_usd"],
        }

    def list_recent(self, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM telemetry ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["metadata"] = json.loads(item.get("metadata") or "{}")
            except json.JSONDecodeError:
                item["metadata"] = {}
            out.append(item)
        return out


class TraceStore:
    """Stores, indexes, and queries full execution traces and step timelines."""

    def __init__(self, db: ObservabilityDatabase) -> None:
        self._db = db

    def save_trace(self, trace: Trace) -> str:
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO traces(
                    trace_id, query, agent, model, engine, result, outcome,
                    feedback, started_at, ended_at, total_tokens,
                    total_latency_seconds, metadata, messages
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trace_id) DO UPDATE SET
                    result = excluded.result,
                    outcome = excluded.outcome,
                    feedback = COALESCE(excluded.feedback, traces.feedback),
                    ended_at = excluded.ended_at,
                    total_tokens = excluded.total_tokens,
                    total_latency_seconds = excluded.total_latency_seconds,
                    metadata = excluded.metadata,
                    messages = excluded.messages
                """,
                (
                    trace.trace_id,
                    trace.query,
                    trace.agent,
                    trace.model,
                    trace.engine,
                    trace.result,
                    trace.outcome,
                    trace.feedback,
                    trace.started_at,
                    trace.ended_at,
                    trace.total_tokens,
                    trace.total_latency_seconds,
                    json.dumps(trace.metadata),
                    json.dumps(trace.messages),
                ),
            )
            conn.execute("DELETE FROM trace_steps WHERE trace_id = ?", (trace.trace_id,))
            for idx, step in enumerate(trace.steps):
                conn.execute(
                    """
                    INSERT INTO trace_steps(
                        trace_id, step_index, step_type, timestamp,
                        duration_seconds, input, output, metadata
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trace.trace_id,
                        idx,
                        step.step_type.value,
                        step.timestamp,
                        step.duration_seconds,
                        json.dumps(step.input),
                        json.dumps(step.output),
                        json.dumps(step.metadata),
                    ),
                )
        return trace.trace_id

    def get_trace(self, trace_id: str) -> Trace | None:
        row = self._db.fetchone("SELECT * FROM traces WHERE trace_id = ?", (trace_id,))
        if row is None:
            return None
        step_rows = self._db.fetchall(
            "SELECT * FROM trace_steps WHERE trace_id = ? ORDER BY step_index ASC",
            (trace_id,),
        )
        steps = [
            TraceStep(
                step_type=StepType(sr["step_type"]),
                timestamp=float(sr["timestamp"]),
                duration_seconds=float(sr["duration_seconds"]),
                input=json.loads(sr["input"] or "{}"),
                output=json.loads(sr["output"] or "{}"),
                metadata=json.loads(sr["metadata"] or "{}"),
            )
            for sr in step_rows
        ]
        return Trace(
            trace_id=row["trace_id"],
            query=row["query"],
            agent=row["agent"],
            model=row["model"],
            engine=row["engine"],
            result=row["result"],
            outcome=row["outcome"],
            feedback=row["feedback"],
            started_at=float(row["started_at"]),
            ended_at=float(row["ended_at"]),
            total_tokens=int(row["total_tokens"]),
            total_latency_seconds=float(row["total_latency_seconds"]),
            metadata=json.loads(row["metadata"] or "{}"),
            messages=json.loads(row["messages"] or "[]"),
            steps=steps,
        )

    def list_traces(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            "SELECT * FROM traces ORDER BY started_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [self._row_summary(r) for r in rows]

    def search_traces(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        cleaned = re.sub(r"[^\w\s]", " ", query).strip()
        if not cleaned:
            return self.list_traces(limit=limit)
        fts_query = " OR ".join(cleaned.split())
        rows = self._db.fetchall(
            """
            SELECT t.* FROM traces_fts f
            JOIN traces t ON t.rowid = f.rowid
            WHERE traces_fts MATCH ?
            ORDER BY rank LIMIT ?
            """,
            (fts_query, limit),
        )
        return [self._row_summary(r) for r in rows]

    def record_feedback(
        self,
        trace_id: str,
        feedback: float,
        *,
        outcome: str | None = None,
    ) -> bool:
        cur = self._db.execute(
            """
            UPDATE traces
            SET feedback = ?, outcome = COALESCE(?, outcome)
            WHERE trace_id = ?
            """,
            (float(feedback), outcome, trace_id),
        )
        return cur.rowcount > 0

    @staticmethod
    def _row_summary(row: Any) -> dict[str, Any]:
        return {
            "trace_id": row["trace_id"],
            "query": row["query"],
            "agent": row["agent"],
            "model": row["model"],
            "engine": row["engine"],
            "result": row["result"],
            "outcome": row["outcome"],
            "feedback": row["feedback"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "total_tokens": row["total_tokens"],
            "total_latency_seconds": row["total_latency_seconds"],
        }


class TraceCollector:
    """Ergonomic step collector producing a finalized Trace."""

    def __init__(self, *, query: str, agent: str, model: str, engine: str) -> None:
        self.trace = Trace(
            query=query,
            agent=agent,
            model=model,
            engine=engine,
            started_at=time.time(),
        )

    @contextmanager
    def step(self, step_type: StepType, *, input_data: dict[str, Any] | None = None):
        start = time.perf_counter()
        step_obj = TraceStep(
            step_type=step_type,
            timestamp=time.time(),
            input=dict(input_data or {}),
        )
        try:
            yield step_obj
        finally:
            step_obj.duration_seconds = round(time.perf_counter() - start, 6)
            self.trace.steps.append(step_obj)

    def finish(
        self,
        *,
        result: str,
        outcome: str = "success",
        total_tokens: int = 0,
        messages: list[dict[str, Any]] | None = None,
    ) -> Trace:
        self.trace.result = result
        self.trace.outcome = outcome
        self.trace.ended_at = time.time()
        self.trace.total_latency_seconds = round(max(0.0, self.trace.ended_at - self.trace.started_at), 6)
        self.trace.total_tokens = total_tokens
        if messages is not None:
            self.trace.messages = messages
        return self.trace
