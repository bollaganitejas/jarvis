import {
  Activity,
  AppWindow,
  Camera,
  Clipboard,
  Cpu,
  DollarSign,
  FolderSearch,
  Globe,
  HardDrive,
  Monitor,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  TerminalSquare,
  Zap,
} from "lucide-react";
import { useEffect, useState } from "react";
import { SelfDiagnosticsPanel } from "../components/SelfDiagnosticsPanel";
import { jarvisApi } from "../lib/api";
import type {
  DesktopFileMatch,
  DesktopMetrics,
  DesktopProcessItem,
  DesktopStatus,
  DesktopWindowItem,
  DigestItem,
  SavingsSummary,
  TelemetrySummary,
} from "../lib/types";
import { formatBytes, formatCurrency } from "../lib/utils";

export function DashboardPage() {
  const [summary, setSummary] = useState<TelemetrySummary | null>(null);
  const [savings, setSavings] = useState<SavingsSummary | null>(null);
  const [digests, setDigests] = useState<DigestItem[]>([]);
  const [learningHist, setLearningHist] = useState<Array<Record<string, unknown>>>([]);
  const [busyMsg, setBusyMsg] = useState("");
  const [err, setErr] = useState("");

  // Windows 11 Desktop Intelligence state
  const [deskStatus, setDeskStatus] = useState<DesktopStatus | null>(null);
  const [deskMetrics, setDeskMetrics] = useState<DesktopMetrics | null>(null);
  const [processes, setProcesses] = useState<DesktopProcessItem[]>([]);
  const [windows, setWindows] = useState<DesktopWindowItem[]>([]);
  const [sysNotifs, setSysNotifs] = useState<Array<Record<string, unknown>>>([]);
  const [fileQuery, setFileQuery] = useState("");
  const [fileExt, setFileExt] = useState("");
  const [fileMatches, setFileMatches] = useState<DesktopFileMatch[]>([]);
  const [clipText, setClipText] = useState("");
  const [shotResult, setShotResult] = useState("");
  const [pendingAction, setPendingAction] = useState<{
    approvalId: string;
    description: string;
    retryFn: () => Promise<void>;
  } | null>(null);

  const loadDesktop = async () => {
    const [stRes, metRes, procRes, winRes, notifRes] = await Promise.allSettled([
      jarvisApi.desktopStatus(),
      jarvisApi.desktopMetrics(),
      jarvisApi.desktopProcesses(),
      jarvisApi.desktopWindows(),
      jarvisApi.desktopNotifications(),
    ]);
    if (stRes.status === "fulfilled" && stRes.value) setDeskStatus(stRes.value);
    if (metRes.status === "fulfilled" && metRes.value) setDeskMetrics(metRes.value);
    if (procRes.status === "fulfilled" && procRes.value) setProcesses(procRes.value.processes);
    if (winRes.status === "fulfilled" && winRes.value) setWindows(winRes.value.windows);
    if (notifRes.status === "fulfilled" && notifRes.value) setSysNotifs(notifRes.value.notifications);
  };

  const loadAll = async () => {
    try {
      const [sumRes, savRes, digRes, lhRes] = await Promise.allSettled([
        jarvisApi.telemetrySummary(),
        jarvisApi.savings(),
        jarvisApi.digests(),
        jarvisApi.learningHistory(),
      ]);
      if (sumRes.status === "fulfilled") setSummary(sumRes.value);
      if (savRes.status === "fulfilled") setSavings(savRes.value);
      if (digRes.status === "fulfilled") setDigests(digRes.value.digests);
      if (lhRes.status === "fulfilled") setLearningHist(lhRes.value.history);
      await loadDesktop();
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load telemetry dashboard");
    }
  };

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

  const handleEmergencyStop = async () => {
    setErr("");
    try {
      const res = await jarvisApi.desktopEmergencyStop("Emergency stop clicked on System Monitor");
      setBusyMsg(
        `EMERGENCY STOP ACTIVATED (${res.terminated_pids.length} workflow(s) terminated).`
      );
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Emergency stop failed");
    }
  };

  const handleResetEmergency = async () => {
    setErr("");
    try {
      await jarvisApi.resetDesktopEmergencyStop();
      setBusyMsg("Desktop emergency stop cleared.");
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Reset failed");
    }
  };

  const handleOpenApp = async (app: string) => {
    setErr("");
    try {
      const res = await jarvisApi.openDesktopApp(app);
      setBusyMsg(`Launched allowlisted app '${res.app}' (PID ${String(res.pid ?? "")}).`);
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "App launch denied");
    }
  };

  const handleOpenWebsite = async (site: string) => {
    setErr("");
    try {
      const res = await jarvisApi.openDesktopWebsite(site);
      setBusyMsg(`Opened configured site ${res.url}.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Website blocked");
    }
  };

  const handleSearchFiles = async () => {
    setErr("");
    try {
      const res = await jarvisApi.searchDesktopFiles(fileQuery, fileExt);
      setFileMatches(res.matches);
      setBusyMsg(`Found ${res.matches.length} authorized file match(es).`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "File search failed");
    }
  };

  const handleTogglePerm = async (kind: "clipboard" | "screenshots", nextVal: boolean) => {
    setErr("");
    try {
      await jarvisApi.updateDesktopPolicy(
        kind === "clipboard" ? { allow_clipboard: nextVal } : { allow_screenshots: nextVal }
      );
      setBusyMsg(`${kind} permission updated cleanly.`);
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed updating policy");
    }
  };

  const handleReadClipboard = async (approved = false) => {
    setErr("");
    try {
      const res = await jarvisApi.desktopClipboard(
        "read",
        "",
        approved || Boolean(deskStatus?.allow_clipboard)
      );
      if (res.approval_required) {
        setPendingAction({
          approvalId: String(res.approval_id ?? ""),
          description: String(res.detail ?? "Allow reading the Windows clipboard"),
          retryFn: () => handleReadClipboard(true),
        });
        return;
      }
      setPendingAction(null);
      setClipText(String(res.content ?? ""));
      setBusyMsg("Read Windows clipboard with explicit permission.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Clipboard read denied");
    }
  };

  const handleCaptureScreenshot = async (approved = false) => {
    setErr("");
    try {
      const res = await jarvisApi.desktopScreenshot("", approved || Boolean(deskStatus?.allow_screenshots));
      if (res.approval_required) {
        setPendingAction({
          approvalId: String(res.approval_id ?? ""),
          description: String(res.detail ?? "Capture local desktop screenshot"),
          retryFn: () => handleCaptureScreenshot(true),
        });
        return;
      }
      setPendingAction(null);
      setShotResult(`Saved local capture: ${String(res.path ?? "")}`);
      setBusyMsg(`Screenshot saved locally (${String(res.width ?? 0)}x${String(res.height ?? 0)}).`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Screenshot failed");
    }
  };

  const handleRunWorkflow = async (workflowId: string, approved = false) => {
    setErr("");
    try {
      const res = await jarvisApi.runDesktopWorkflow(workflowId, "", approved);
      if (res.approval_required) {
        setPendingAction({
          approvalId: String(res.approval_id ?? ""),
          description: String(res.detail ?? `Run approved development workflow '${workflowId}'`),
          retryFn: () => handleRunWorkflow(workflowId, true),
        });
        return;
      }
      setPendingAction(null);
      setBusyMsg(`Workflow '${workflowId}' completed (exit ${String(res.returncode ?? 0)}).`);
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Workflow execution failed");
    }
  };

  const handleWindowAction = async (
    hwnd: number,
    action: "focus" | "minimize" | "close",
    approved = false
  ) => {
    setErr("");
    try {
      const res = await jarvisApi.controlDesktopWindow(hwnd, action, approved);
      if (res.approval_required) {
        setPendingAction({
          approvalId: String(res.approval_id ?? ""),
          description: String(res.detail ?? `Close window handle ${hwnd}`),
          retryFn: () => handleWindowAction(hwnd, action, true),
        });
        return;
      }
      setPendingAction(null);
      setBusyMsg(`Applied window action '${action}' cleanly.`);
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Window control failed");
    }
  };

  const handleStopProcess = async (pid: number, name: string, approved = false) => {
    setErr("");
    try {
      const res = await jarvisApi.stopDesktopProcess(pid, approved);
      if (res.approval_required) {
        setPendingAction({
          approvalId: String(res.approval_id ?? ""),
          description: String(res.detail ?? `Terminate process ${name} (PID ${pid})`),
          retryFn: () => handleStopProcess(pid, name, true),
        });
        return;
      }
      setPendingAction(null);
      setBusyMsg(`Terminated process ${name} (PID ${pid}) cleanly.`);
      await loadDesktop();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Process termination denied");
    }
  };

  const modelsEntries = Object.entries(summary?.by_model ?? {});

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">X-Ray Telemetry, Digest &amp; Learning</h1>
          <p className="text-xs text-slate-400">
            Local vs. cloud cost savings, live Windows 11 desktop controls, and hardware telemetry.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {deskStatus?.emergency_stop ? (
            <button
              type="button"
              onClick={() => void handleResetEmergency()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/20 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30"
            >
              <ShieldCheck className="h-3.5 w-3.5" /> Reset Emergency Stop
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleEmergencyStop()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/50 bg-rose-600/20 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-600/35"
            >
              <ShieldAlert className="h-3.5 w-3.5" /> Emergency Stop Desktop
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {deskStatus?.emergency_stop && (
        <div className="rounded-xl border border-rose-500/60 bg-rose-950/60 px-4 py-3 text-xs text-rose-200">
          <strong>DESKTOP EMERGENCY STOP ACTIVE:</strong> {deskStatus.emergency_reason || "Manual halt"}.
          All desktop app launches, file operations, clipboard/screenshots, and workflows are locked.
        </div>
      )}

      <SelfDiagnosticsPanel />

      {pendingAction && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/50 bg-amber-500/15 px-4 py-2.5 text-xs text-amber-100">
          <span>
            <strong>Approval Required:</strong> {pendingAction.description} ({pendingAction.approvalId})
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void pendingAction.retryFn()}
              className="rounded-lg bg-amber-500 px-3 py-1 font-semibold text-slate-950"
            >
              Approve &amp; Execute
            </button>
            <button
              type="button"
              onClick={() => setPendingAction(null)}
              className="rounded-lg border border-amber-400/40 px-3 py-1 text-amber-200"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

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
            <span>Throughput &amp; TTFT</span>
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

      {/* Windows 11 Desktop Intelligence Layer (Prompt 6) */}
      <div className="rounded-2xl border border-cyan-500/30 bg-slate-900/75 p-5 space-y-5 shadow-[0_0_24px_rgba(34,211,238,0.06)]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Monitor className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-bold uppercase tracking-wider text-white">
              Windows 11 Desktop Intelligence
            </h2>
          </div>
          <span className="text-[11px] text-cyan-300">
            {deskStatus?.authorized_dirs.length ?? 0} authorized dir(s) • Offline-ready
          </span>
        </div>

        {/* Hardware: CPU, RAM, GPU & Disks */}
        {deskMetrics && (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="flex items-center justify-between text-slate-400">
                <span>CPU Usage</span>
                <Cpu className="h-3.5 w-3.5 text-cyan-400" />
              </div>
              <div className="mt-1 text-lg font-bold text-white">
                {deskMetrics.cpu_load_pct !== null ? `${deskMetrics.cpu_load_pct}%` : `${deskMetrics.cpu_cores} cores`}
              </div>
              <div className="truncate text-[11px] text-slate-500">{deskMetrics.cpu_brand}</div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="flex items-center justify-between text-slate-400">
                <span>Host Memory (RAM)</span>
                <Activity className="h-3.5 w-3.5 text-emerald-400" />
              </div>
              <div className="mt-1 text-lg font-bold text-white">
                {deskMetrics.ram_available_gb ?? deskMetrics.ram_total_gb} GB free
              </div>
              <div className="text-[11px] text-slate-500">
                of {deskMetrics.ram_total_gb} GB ({deskMetrics.memory_load_pct ?? 0}% load)
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="flex items-center justify-between text-slate-400">
                <span>GPU Telemetry</span>
                <Sparkles className="h-3.5 w-3.5 text-blue-400" />
              </div>
              {deskMetrics.gpu ? (
                <>
                  <div className="mt-1 text-lg font-bold text-white">
                    {deskMetrics.gpu.utilization_pct ?? 0}% • {deskMetrics.gpu.vram_used_gb ?? 0}/
                    {deskMetrics.gpu.vram_total_gb} GB
                  </div>
                  <div className="truncate text-[11px] text-slate-500">{deskMetrics.gpu.name}</div>
                </>
              ) : (
                <div className="mt-2 text-xs text-slate-400">CPU fallback active</div>
              )}
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="flex items-center justify-between text-slate-400">
                <span>Disk Volumes</span>
                <HardDrive className="h-3.5 w-3.5 text-amber-400" />
              </div>
              {deskMetrics.disks.slice(0, 2).map((d) => (
                <div key={d.drive} className="mt-1 flex justify-between text-[11px]">
                  <span className="font-mono text-slate-200">{d.drive}</span>
                  <span className="text-slate-400">
                    {d.free_gb}/{d.total_gb} GB free
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Quick Apps, Websites & Authorized Directory File Search */}
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
            <div className="text-xs font-semibold text-slate-200">
              Allowlisted Apps &amp; Configured Websites
            </div>
            <div className="flex flex-wrap gap-1.5">
              {Object.keys(deskStatus?.allowed_apps ?? {}).map((app) => (
                <button
                  key={app}
                  type="button"
                  onClick={() => void handleOpenApp(app)}
                  className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] text-cyan-200 hover:bg-cyan-500/20"
                >
                  Open {app}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-1.5 pt-1 border-t border-slate-800/80">
              {Object.keys(deskStatus?.configured_websites ?? {}).map((site) => (
                <button
                  key={site}
                  type="button"
                  onClick={() => void handleOpenWebsite(site)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                >
                  <Globe className="h-3 w-3 text-blue-400" /> {site}
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
              <FolderSearch className="h-3.5 w-3.5 text-emerald-400" /> Search Authorized Directories
            </div>
            <div className="flex gap-2">
              <input
                value={fileQuery}
                onChange={(e) => setFileQuery(e.target.value)}
                placeholder="Query (e.g. report)..."
                className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
              />
              <input
                value={fileExt}
                onChange={(e) => setFileExt(e.target.value)}
                placeholder=".pdf"
                className="w-20 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-white"
              />
              <button
                type="button"
                onClick={() => void handleSearchFiles()}
                className="rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950"
              >
                Find
              </button>
            </div>
            {fileMatches.length > 0 && (
              <div className="max-h-28 overflow-y-auto space-y-1 text-[11px]">
                {fileMatches.slice(0, 5).map((m) => (
                  <div key={m.path} className="flex items-center justify-between gap-2 rounded bg-slate-900 px-2 py-1">
                    <span className="truncate text-slate-200">{m.name}</span>
                    <span className="text-slate-500">{formatBytes(m.size_bytes)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Clipboard, Screenshot, Windows, Processes & Dev Workflows */}
        <div className="grid gap-4 lg:grid-cols-3 text-xs">
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
            <div className="flex items-center justify-between font-semibold text-slate-200">
              <span className="inline-flex items-center gap-1.5">
                <Clipboard className="h-3.5 w-3.5 text-cyan-400" /> Clipboard &amp; Capture
              </span>
            </div>
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(deskStatus?.allow_clipboard)}
                onChange={(e) => void handleTogglePerm("clipboard", e.target.checked)}
              />
              Allow clipboard read access
            </label>
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(deskStatus?.allow_screenshots)}
                onChange={(e) => void handleTogglePerm("screenshots", e.target.checked)}
              />
              Allow local screenshot capture
            </label>
            <div className="flex flex-wrap gap-1.5 pt-1">
              <button
                type="button"
                onClick={() => void handleReadClipboard()}
                className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200"
              >
                Read Clipboard
              </button>
              <button
                type="button"
                onClick={() => void handleCaptureScreenshot()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200"
              >
                <Camera className="h-3 w-3" /> Screenshot
              </button>
            </div>
            {clipText && (
              <div className="rounded bg-slate-900 p-2 font-mono text-[10px] text-cyan-200">{clipText}</div>
            )}
            {shotResult && <div className="text-[10px] text-emerald-300">{shotResult}</div>}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
            <div className="flex items-center gap-1.5 font-semibold text-slate-200">
              <AppWindow className="h-3.5 w-3.5 text-blue-400" /> Windows &amp; Processes ({processes.length})
            </div>
            <div className="max-h-36 overflow-y-auto space-y-1 text-[11px]">
              {windows.slice(0, 4).map((w) => (
                <div key={w.hwnd} className="flex items-center justify-between gap-1 rounded bg-slate-900 px-2 py-1">
                  <span className="truncate text-slate-200">{w.title}</span>
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => void handleWindowAction(w.hwnd, "focus")}
                      className="rounded bg-cyan-500/20 px-1.5 py-0.5 text-[10px] text-cyan-200"
                    >
                      Focus
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleWindowAction(w.hwnd, "minimize")}
                      className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300"
                    >
                      Min
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleWindowAction(w.hwnd, "close")}
                      className="rounded border border-rose-500/40 px-1.5 py-0.5 text-[10px] text-rose-300"
                    >
                      Close
                    </button>
                  </div>
                </div>
              ))}
              {processes.slice(0, 4).map((p) => (
                <div key={p.pid} className="flex items-center justify-between gap-2 rounded bg-slate-900/60 px-2 py-1">
                  <span className="truncate font-mono text-slate-300">{p.name}</span>
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-500">PID {p.pid}</span>
                    {!p.protected && (
                      <button
                        type="button"
                        onClick={() => void handleStopProcess(p.pid, p.name)}
                        className="rounded border border-rose-500/30 px-1.5 py-0.5 text-[10px] text-rose-300"
                      >
                        Stop
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
            <div className="flex items-center gap-1.5 font-semibold text-slate-200">
              <TerminalSquare className="h-3.5 w-3.5 text-emerald-400" /> Approved Workflows &amp; Toasts
            </div>
            <div className="space-y-1.5">
              {(deskStatus?.workflows ?? []).map((wf) => (
                <div key={wf.id} className="flex items-center justify-between gap-2 rounded bg-slate-900 px-2 py-1.5">
                  <span className="font-medium text-slate-200">{wf.name}</span>
                  <button
                    type="button"
                    onClick={() => void handleRunWorkflow(wf.id)}
                    className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-300"
                  >
                    <Play className="h-2.5 w-2.5" /> Run
                  </button>
                </div>
              ))}
            </div>
            {sysNotifs.length > 0 && (
              <div className="pt-1 border-t border-slate-800 text-[10px] text-slate-400">
                Latest alert: {String(sysNotifs[0].title ?? "")}
              </div>
            )}
          </div>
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
              Model Utilization &amp; Optimization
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
