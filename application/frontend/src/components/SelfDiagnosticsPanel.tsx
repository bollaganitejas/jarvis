import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Cpu,
  HardDrive,
  Mic,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Volume2,
  Wifi,
  WifiOff,
  Wrench,
} from "lucide-react";
import { jarvisApi } from "../lib/api";
import type { DiagnosticsReport } from "../lib/types";
import { useAppStore } from "../store";

const CHECK_LABELS: Array<{ key: string; label: string }> = [
  { key: "backend", label: "Backend API" },
  { key: "frontend", label: "Frontend UI" },
  { key: "database", label: "SQLite Databases" },
  { key: "ollama", label: "Ollama Engine" },
  { key: "current_model", label: "Current Model" },
  { key: "gpu", label: "NVIDIA GPU" },
  { key: "ram", label: "System RAM" },
  { key: "cpu", label: "CPU Load" },
  { key: "disk", label: "Disk Storage" },
  { key: "microphone", label: "Microphone" },
  { key: "speaker", label: "Speaker / Audio Out" },
  { key: "voice_engine", label: "Voice Engine" },
  { key: "plugins", label: "Plugin Health" },
  { key: "agents", label: "Agent Health" },
  { key: "background_tasks", label: "Background Tasks" },
  { key: "recent_errors", label: "Recent Errors" },
];

function statusBadge(st: string): string {
  if (st === "ok" || st === "healthy") {
    return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
  }
  if (st === "warning") {
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  }
  return "border-rose-500/40 bg-rose-500/15 text-rose-300";
}

function summarizeCheck(key: string, info: Record<string, unknown>): string {
  if (key === "backend") return `Uptime ${String(info.uptime_seconds ?? 0)}s`;
  if (key === "frontend") return info.built ? "Production bundle ready" : "Not built yet";
  if (key === "database") {
    const stores = (info.stores as Record<string, unknown>) || {};
    return info.connected ? `${Object.keys(stores).length} WAL DBs connected` : "DB connection issue";
  }
  if (key === "ollama") {
    return info.running
      ? `${String(info.installed_count ?? 0)} model(s) ready`
      : "Ollama unreachable";
  }
  if (key === "current_model") return `${String(info.assistant_model ?? "none")} (${String(info.recommended_device ?? "")})`;
  if (key === "gpu") {
    return info.available
      ? `${String(info.name ?? "GPU")} (${String(info.vram_used_gb ?? 0)}/${String(info.vram_total_gb ?? 0)} GB VRAM)`
      : "No dedicated GPU";
  }
  if (key === "ram") {
    return `${String(info.ram_available_gb ?? "?")} / ${String(info.ram_total_gb ?? "?")} GB free (${String(info.memory_load_pct ?? "?")}% used)`;
  }
  if (key === "cpu") return `${String(info.cpu_cores ?? 0)} cores · ${String(info.cpu_load_pct ?? "?")}% load`;
  if (key === "disk") return `${String(info.disk_free_gb ?? "?")} GB free (${String(info.disk_used_pct ?? 0)}% used)`;
  if (key === "microphone") return `${String(info.count ?? 0)} input device(s)`;
  if (key === "speaker") return `${String(info.count ?? 0)} output device(s)`;
  if (key === "voice_engine") return `${String(info.stt_backend ?? "stt")} / ${String(info.tts_backend ?? "tts")} (${String(info.state ?? "idle")})`;
  if (key === "plugins") return `${String(info.enabled ?? 0)}/${String(info.total ?? 0)} enabled · ${String(info.error_count ?? 0)} err`;
  if (key === "agents") return `${String(info.active ?? 0)} active / ${String(info.total ?? 0)} total · ${String(info.error_count ?? 0)} err`;
  if (key === "background_tasks") return `${String(info.orchestrator_running ?? 0)} running · ${String(info.scheduled_tasks ?? 0)} scheduled`;
  if (key === "recent_errors") return `${String(info.count ?? 0)} recent error(s)`;
  return String(info.status ?? "unknown");
}

export function SelfDiagnosticsPanel() {
  const [report, setReport] = useState<DiagnosticsReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [err, setErr] = useState("");
  const [pendingRestart, setPendingRestart] = useState<{ approvalId: string; detail: string } | null>(
    null
  );
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);

  const loadDiagnostics = useCallback(async () => {
    try {
      const res = await jarvisApi.diagnostics();
      setReport(res);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed running self-diagnostics");
    }
  }, []);

  useEffect(() => {
    void loadDiagnostics();
  }, [loadDiagnostics]);

  const handleAction = async (action: string, approvedId = "") => {
    setBusy(true);
    setErr("");
    setStatusMsg("");
    try {
      const res =
        action === "unload_models"
          ? await jarvisApi.diagnosticsUnloadModels()
          : await jarvisApi.diagnosticsRecover(action, "", approvedId);
      if ("approval_required" in res && res.approval_required && res.approval_id) {
        setPendingRestart({
          approvalId: String(res.approval_id),
          detail: String(res.detail || "Explicit approval required before restarting runtime."),
        });
        await refreshApprovals();
        return;
      }
      setPendingRestart(null);
      setStatusMsg(`Diagnostics action '${action}' completed cleanly.`);
      await loadDiagnostics();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Recovery action failed");
    } finally {
      setBusy(false);
    }
  };

  const handleApproveRestart = async () => {
    if (!pendingRestart) return;
    await jarvisApi.resolveApproval(pendingRestart.approvalId, true);
    await handleAction("refresh_runtime", pendingRestart.approvalId);
    await refreshApprovals();
  };

  const offlineOnly = Boolean(report?.offline_status?.offline_only);
  const errorItems =
    (report?.checks?.recent_errors?.items as Array<{
      source: string;
      message: string;
      timestamp: string;
    }>) || [];

  return (
    <section
      aria-label="Jarvis Self-Diagnostics"
      className="rounded-2xl border border-cyan-500/25 bg-slate-900/75 p-5 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-cyan-500/15 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-cyan-100">
                JARVIS Self-Diagnostics &amp; Reliability
              </h2>
              {report && (
                <span
                  className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase ${statusBadge(
                    report.overall_status
                  )}`}
                >
                  {report.overall_status}
                </span>
              )}
              {report && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                    offlineOnly
                      ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
                      : "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                  }`}
                >
                  {offlineOnly ? <WifiOff className="h-3 w-3" /> : <Wifi className="h-3 w-3" />}
                  {offlineOnly ? "Offline Mode" : "Online Mode"}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400">
              16-point live subsystem health, 8 GB RAM / GTX 1650 resource checks &amp; guarded recovery
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => void loadDiagnostics()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Run Self-Diagnostics
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAction("unload_models")}
            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1.5 text-xs text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
          >
            <Cpu className="h-3.5 w-3.5" /> Unload Models
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAction("recover_tasks")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/40"
          >
            <Wrench className="h-3.5 w-3.5" /> Recover Tasks
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAction("recover_agents")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/40"
          >
            <ShieldCheck className="h-3.5 w-3.5" /> Recover Agents
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAction("restart_voice")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/40"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Restart Voice
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleAction("refresh_runtime")}
            className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1.5 text-xs text-cyan-200 hover:bg-cyan-500/20"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Refresh Runtime
          </button>
        </div>
      </div>

      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
          {statusMsg}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      {pendingRestart && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/45 bg-amber-500/15 px-3 py-2 text-xs text-amber-100">
          <span className="flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4 text-amber-300" />
            {pendingRestart.detail}
          </span>
          <button
            type="button"
            onClick={() => void handleApproveRestart()}
            className="rounded-md bg-amber-500 px-3 py-1 font-semibold text-slate-950 hover:bg-amber-400"
          >
            Approve &amp; Restart Runtime
          </button>
        </div>
      )}

      {report && (
        <>
          {report.warnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/35 bg-amber-950/30 p-3 text-xs text-amber-200 space-y-1">
              <div className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-4 w-4 text-amber-400" />
                Resource &amp; Reliability Warnings ({report.warnings.length})
              </div>
              <ul className="list-disc pl-5 text-[11px] space-y-0.5">
                {report.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          {/* 16 Subsystem Health Grid */}
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {CHECK_LABELS.map(({ key, label }) => {
              const info = report.checks[key] || { status: "warning" };
              const st = String(info.status || "ok");
              return (
                <div
                  key={key}
                  className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-200 flex items-center gap-1.5">
                      {key === "microphone" && <Mic className="h-3.5 w-3.5 text-cyan-400" />}
                      {key === "speaker" && <Volume2 className="h-3.5 w-3.5 text-cyan-400" />}
                      {key === "disk" && <HardDrive className="h-3.5 w-3.5 text-cyan-400" />}
                      {label}
                    </span>
                    <span className={`rounded-full border px-1.5 py-0.5 text-[10px] uppercase ${statusBadge(st)}`}>
                      {st}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400">{summarizeCheck(key, info)}</div>
                </div>
              );
            })}
          </div>

          {/* Performance & Speed Metrics Strip (real measured runtime counters) */}
          {report.performance && Object.keys(report.performance).length > 0 && (
            <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6 rounded-xl border border-cyan-500/20 bg-slate-950/60 p-3 text-xs">
              <div>
                <div className="text-[10px] uppercase text-slate-400">Avg TTFT</div>
                <div className="font-mono text-sm font-semibold text-cyan-200">
                  {Number(report.performance.avg_ttft_ms ?? 0).toFixed(1)} ms
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-slate-400">Avg Latency</div>
                <div className="font-mono text-sm font-semibold text-cyan-200">
                  {Number(report.performance.avg_latency_ms ?? 0).toFixed(1)} ms
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-slate-400">Throughput</div>
                <div className="font-mono text-sm font-semibold text-cyan-200">
                  {Number(report.performance.avg_tokens_per_sec ?? 0).toFixed(1)} tok/s
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-slate-400">Cache Hit Rate</div>
                <div className="font-mono text-sm font-semibold text-emerald-300">
                  {Math.round(Number(report.performance.cache_hit_rate ?? 0) * 100)}%
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-slate-400">Model / Fast Hits</div>
                <div className="font-mono text-sm font-semibold text-slate-200">
                  {Number(report.performance.model_calls ?? 0)} / {Number(report.performance.fast_path_hits ?? 0)}
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase text-slate-400">Errors / Retries</div>
                <div className="font-mono text-sm font-semibold text-amber-300">
                  {Number(report.performance.api_failures ?? 0)} / {Number(report.performance.retries ?? 0)}
                </div>
              </div>
            </div>
          )}

          {/* Suggested Fixes & Recent Error Logs */}
          <div className="grid gap-3 lg:grid-cols-2 text-xs">
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 space-y-2">
              <div className="font-semibold text-slate-200">Suggested Safe Recovery Actions</div>
              {report.suggested_fixes.length === 0 ? (
                <p className="text-[11px] text-slate-400">No corrective actions needed.</p>
              ) : (
                <ul className="space-y-1.5">
                  {report.suggested_fixes.map((fix) => (
                    <li
                      key={fix.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/70 p-2"
                    >
                      <div>
                        <div className="font-medium text-cyan-200">{fix.title}</div>
                        <div className="text-[11px] text-slate-400">{fix.description}</div>
                      </div>
                      {!fix.manual_only && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleAction(fix.action)}
                          className="rounded border border-cyan-500/35 bg-cyan-500/15 px-2.5 py-1 text-[11px] font-medium text-cyan-200 hover:bg-cyan-500/25"
                        >
                          {fix.requires_approval ? "Request Approval" : "Apply"}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 space-y-2">
              <div className="font-semibold text-slate-200">Recent System &amp; Task Errors</div>
              {errorItems.length === 0 ? (
                <p className="text-[11px] text-slate-400">No recent errors logged across plugins, tasks, or audit.</p>
              ) : (
                <ul className="space-y-1 max-h-40 overflow-auto">
                  {errorItems.map((e, i) => (
                    <li
                      key={`${e.source}-${i}`}
                      className="rounded border border-rose-500/25 bg-rose-950/20 px-2 py-1 text-[11px]"
                    >
                      <span className="font-mono text-rose-300">[{e.source}]</span>{" "}
                      <span className="text-slate-300">{e.message}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
