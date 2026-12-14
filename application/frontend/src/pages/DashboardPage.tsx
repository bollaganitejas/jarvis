import { Cpu, DollarSign, RefreshCw, Sparkles, Sun, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { DigestItem, SavingsSummary, TelemetrySummary } from "../lib/types";
import { formatCurrency } from "../lib/utils";

export function DashboardPage() {
  const [summary, setSummary] = useState<TelemetrySummary | null>(null);
  const [savings, setSavings] = useState<SavingsSummary | null>(null);
  const [digests, setDigests] = useState<DigestItem[]>([]);
  const [learningHist, setLearningHist] = useState<Array<Record<string, unknown>>>([]);
  const [busyMsg, setBusyMsg] = useState("");
  const [err, setErr] = useState("");

  const loadAll = async () => {
    try {
      const [sum, sav, dig, lh] = await Promise.all([
        jarvisApi.telemetrySummary(),
        jarvisApi.savings(),
        jarvisApi.digests(),
        jarvisApi.learningHistory(),
      ]);
      setSummary(sum);
      setSavings(sav);
      setDigests(dig.digests);
      setLearningHist(lh.history);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load telemetry dashboard");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleGenerateDigest = async () => {
    setBusyMsg("Generating evidence-grounded digest...");
    try {
      const d = await jarvisApi.generateDigest();
      setBusyMsg(`Digest saved (quality score ${(d.quality_score * 100).toFixed(0)}%).`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Digest failed");
      setBusyMsg("");
    }
  };

  const handleRunPersonalOpt = async () => {
    setBusyMsg("Running Personal Workflow Optimizer...");
    try {
      const res = await jarvisApi.runPersonalOptimize("dashboard");
      setBusyMsg(`Personal optimizer: ${String(res.status)} (${String(res.samples ?? 0)} samples).`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Optimization failed");
      setBusyMsg("");
    }
  };

  const handleRunLearning = async () => {
    setBusyMsg("Running learning & skill evolution cycle...");
    try {
      const res = await jarvisApi.runLearningCycle();
      setBusyMsg(`Learning cycle complete: ${String(res.sft_pairs ?? 0)} SFT pair(s) mined.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Learning run failed");
      setBusyMsg("");
    }
  };

  const modelsEntries = Object.entries(summary?.by_model ?? {});

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">X-Ray Telemetry, Digest & Learning</h1>
          <p className="text-xs text-slate-400">
            Local vs. cloud cost savings, latency, honest energy reporting, and autonomous optimization.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {busyMsg && (
        <div className="rounded-xl border border-cyan-500/40 bg-cyan-500/10 px-4 py-2 text-xs text-cyan-200">
          {busyMsg}
        </div>
      )}
      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Local Inference Share</span>
            <Cpu className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {((summary?.local_ratio ?? 0) * 100).toFixed(0)}%
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {summary?.local_calls ?? 0} local / {summary?.cloud_calls ?? 0} cloud
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Estimated Cloud Savings</span>
            <DollarSign className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-emerald-300">
            {formatCurrency(savings?.estimated_savings_usd ?? 0)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Monthly spend: {formatCurrency(savings?.monthly_spend_usd ?? 0)}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Throughput & TTFT</span>
            <Sparkles className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {(summary?.avg_throughput_tok_per_sec ?? 0).toFixed(1)} <span className="text-xs">tok/s</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Avg TTFT: {(summary?.avg_ttft ?? 0).toFixed(3)}s
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Measured Energy</span>
            <Zap className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-2 text-2xl font-bold text-white">
            {(summary?.total_energy_joules ?? 0).toFixed(1)} J
          </div>
          <div className="mt-1 text-[11px] text-slate-500">Total tokens: {summary?.total_tokens ?? 0}</div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 lg:col-span-6">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <Sun className="h-4 w-4 text-amber-400" /> Morning Digest Briefings
            </h2>
            <button
              type="button"
              onClick={() => void handleGenerateDigest()}
              className="rounded-lg bg-amber-500 px-3 py-1 text-xs font-semibold text-slate-950"
            >
              Generate Now
            </button>
          </div>
          {digests.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-500">
              No briefings generated yet. Click Generate Now to synthesize and score one.
            </p>
          ) : (
            <div className="space-y-2">
              {digests.slice(0, 3).map((d, i) => (
                <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="flex items-center justify-between text-[11px] text-slate-400">
                    <span>Quality: {(d.quality_score * 100).toFixed(0)}%</span>
                    <span>{d.evaluator_feedback}</span>
                  </div>
                  <p className="mt-1.5 text-slate-100 leading-relaxed">{d.text}</p>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-4 lg:col-span-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Model Utilization & Optimization
            </h2>
            <div className="flex gap-1.5">
              <button
                type="button"
                onClick={() => void handleRunLearning()}
                className="rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1 text-[11px] text-cyan-300"
              >
                Run Learning Cycle
              </button>
              <button
                type="button"
                onClick={() => void handleRunPersonalOpt()}
                className="rounded-lg bg-emerald-500 px-2.5 py-1 text-[11px] font-semibold text-slate-950"
              >
                Optimize Personal
              </button>
            </div>
          </div>

          {modelsEntries.length === 0 ? (
            <p className="py-4 text-center text-xs text-slate-500">No inference calls logged yet.</p>
          ) : (
            <div className="space-y-2">
              {modelsEntries.map(([mid, stats]) => (
                <div key={mid} className="space-y-1 text-xs">
                  <div className="flex justify-between">
                    <span className="font-mono text-slate-200">{mid}</span>
                    <span className="text-slate-400">
                      {stats.calls} calls • {stats.tokens} tok • {stats.avg_latency.toFixed(2)}s
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-emerald-400"
                      style={{
                        width: `${Math.min(
                          100,
                          Math.round((stats.calls / Math.max(1, summary?.total_calls ?? 1)) * 100)
                        )}%`,
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="border-t border-slate-800 pt-2 text-[11px] text-slate-400">
            Learning history entries recorded: {learningHist.length}
          </div>
        </div>
      </div>
    </div>
  );
}
