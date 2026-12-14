import { CheckCircle2, Lock, Search, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { BoundaryReport } from "../lib/types";
import { formatTimestamp } from "../lib/utils";
import { useAppStore } from "../store";

export function LogsAuditPage() {
  const liveEvents = useAppStore((s) => s.liveEvents);
  const [traceQuery, setTraceQuery] = useState("");
  const [traces, setTraces] = useState<Array<Record<string, unknown>>>([]);
  const [auditEvents, setAuditEvents] = useState<Array<Record<string, unknown>>>([]);
  const [merkleResult, setMerkleResult] = useState<{ valid: boolean; checked_or_failed_id: number } | null>(
    null
  );
  const [scanReport, setScanReport] = useState<BoundaryReport | null>(null);
  const [err, setErr] = useState("");

  const loadAll = async () => {
    try {
      const [tr, au, sc] = await Promise.all([
        jarvisApi.traces(traceQuery),
        jarvisApi.securityAudit(),
        jarvisApi.securityScan(),
      ]);
      setTraces(tr.traces);
      setAuditEvents(au.events);
      setScanReport(sc);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load audit & trace logs");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleVerifyChain = async () => {
    try {
      setMerkleResult(await jarvisApi.verifyAuditChain());
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Verification failed");
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Traces, Merkle Audit & Data-Boundary Scan</h1>
          <p className="text-xs text-slate-400">
            Cryptographic hash-chain audit log, execution traces, live EventBus stream & posture report.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void handleVerifyChain()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950"
        >
          <Lock className="h-3.5 w-3.5" /> Verify Merkle Chain
        </button>
      </div>

      {merkleResult && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs ${
            merkleResult.valid
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/40 bg-rose-500/10 text-rose-200"
          }`}
        >
          <CheckCircle2 className="h-4 w-4" />
          {merkleResult.valid
            ? `Merkle security audit chain intact (${merkleResult.checked_or_failed_id} entries verified).`
            : `Merkle tampering detected at row ID ${merkleResult.checked_or_failed_id}!`}
        </div>
      )}

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      {scanReport && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              {scanReport.verdict === "fail" ? (
                <ShieldAlert className="h-4 w-4 text-rose-400" />
              ) : (
                <ShieldCheck className="h-4 w-4 text-emerald-400" />
              )}
              Application Data-Boundary Posture ({scanReport.verdict.toUpperCase()})
            </h2>
            <span className="text-[11px] text-slate-400">
              Fail: {scanReport.summary.fail} • Warn: {scanReport.summary.warn} • Info:{" "}
              {scanReport.summary.info}
            </span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {scanReport.findings.map((f, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-white">{f.title}</span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] uppercase ${
                      f.status === "fail"
                        ? "bg-rose-500/20 text-rose-300"
                        : f.status === "warn"
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-cyan-500/20 text-cyan-300"
                    }`}
                  >
                    {f.status}
                  </span>
                </div>
                <div className="mt-1 text-slate-400">{f.recommendation}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 lg:col-span-7">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Execution Traces ({traces.length})
            </h2>
            <div className="flex gap-1.5">
              <input
                value={traceQuery}
                onChange={(e) => setTraceQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void loadAll();
                }}
                placeholder="Search FTS5 traces..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
              />
              <button
                type="button"
                onClick={() => void loadAll()}
                className="rounded-lg bg-slate-800 p-1.5 text-slate-200"
              >
                <Search className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
            {traces.map((t, i) => (
              <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="flex justify-between text-[11px] text-cyan-300">
                  <span className="font-mono">{String(t.agent)} • {String(t.model)}</span>
                  <span className="text-slate-500">{Number(t.total_latency_seconds ?? 0).toFixed(2)}s</span>
                </div>
                <div className="mt-1 font-medium text-white">{String(t.query)}</div>
                <div className="mt-1 line-clamp-2 text-slate-400">{String(t.result)}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-4 lg:col-span-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-2 text-xs">
            <h2 className="font-semibold uppercase tracking-wider text-slate-300">
              Merkle Security Events ({auditEvents.length})
            </h2>
            <div className="max-h-44 space-y-1.5 overflow-y-auto">
              {auditEvents.map((ev, i) => (
                <div key={i} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2">
                  <div className="flex justify-between font-mono text-[10px] text-amber-300">
                    <span>{String(ev.event_type)}</span>
                    <span className="text-slate-500">{formatTimestamp(ev.timestamp as number)}</span>
                  </div>
                  <div className="mt-0.5 text-slate-300">
                    {String(ev.action_taken)}: {String(ev.content_preview)}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-2 text-xs">
            <h2 className="font-semibold uppercase tracking-wider text-slate-300">
              Live WebSocket EventBus ({liveEvents.length})
            </h2>
            <div className="max-h-40 space-y-1 overflow-y-auto font-mono text-[11px]">
              {liveEvents.length === 0 ? (
                <p className="text-slate-500">Listening for live agent, sync & approval events...</p>
              ) : (
                liveEvents.map((le, idx) => (
                  <div key={idx} className="rounded bg-slate-950/60 px-2 py-1 text-cyan-200">
                    {le.event_type}: {JSON.stringify(le.payload)}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
