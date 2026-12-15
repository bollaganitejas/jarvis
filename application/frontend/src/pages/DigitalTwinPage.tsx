import {
  Activity,
  Cpu,
  Database,
  Eye,
  Lock,
  Mic,
  Network,
  Puzzle,
  RefreshCw,
  Server,
  Thermometer,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { DigitalTwinNodeState, DigitalTwinSnapshot } from "../lib/types";

const STATE_STYLES: Record<
  DigitalTwinNodeState,
  { border: string; bg: string; badge: string; dot: string; label: string }
> = {
  healthy: {
    border: "border-emerald-500/45",
    bg: "bg-emerald-500/10",
    badge: "bg-emerald-500/20 text-emerald-300",
    dot: "#34d399",
    label: "Healthy",
  },
  idle: {
    border: "border-slate-700",
    bg: "bg-slate-900/75",
    badge: "bg-slate-800 text-slate-300",
    dot: "#94a3b8",
    label: "Idle",
  },
  active: {
    border: "border-cyan-400/70",
    bg: "bg-cyan-500/15",
    badge: "bg-cyan-500/25 text-cyan-200",
    dot: "#22d3ee",
    label: "Active",
  },
  waiting: {
    border: "border-amber-400/60",
    bg: "bg-amber-500/15",
    badge: "bg-amber-500/20 text-amber-200",
    dot: "#fbbf24",
    label: "Waiting",
  },
  warning: {
    border: "border-orange-500/60",
    bg: "bg-orange-500/15",
    badge: "bg-orange-500/20 text-orange-200",
    dot: "#fb923c",
    label: "Warning",
  },
  failed: {
    border: "border-rose-500/60",
    bg: "bg-rose-500/15",
    badge: "bg-rose-500/20 text-rose-200",
    dot: "#fb7185",
    label: "Failed",
  },
  offline: {
    border: "border-slate-600/70",
    bg: "bg-slate-950/85",
    badge: "bg-slate-800 text-amber-300",
    dot: "#64748b",
    label: "Offline",
  },
};

function Sparkline({
  values,
  color,
  unit = "%",
  label,
}: {
  values: Array<number | null | undefined>;
  color: string;
  unit?: string;
  label: string;
}) {
  const nums = values.map((v) => (typeof v === "number" && Number.isFinite(v) ? v : 0));
  const latest = values.length > 0 ? values[values.length - 1] : null;
  const maxVal = Math.max(100, ...nums, 1);

  const points = useMemo(() => {
    if (nums.length === 0) return "";
    if (nums.length === 1) return `0,${34 - (nums[0] / maxVal) * 28} 180,${34 - (nums[0] / maxVal) * 28}`;
    return nums
      .map((v, i) => {
        const x = (i / (nums.length - 1)) * 180;
        const y = 34 - Math.min(30, (Math.max(0, v) / maxVal) * 28);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }, [nums, maxVal]);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
      <div className="mb-1 flex items-center justify-between text-[11px]">
        <span className="text-slate-400">{label}</span>
        <span className="font-mono font-semibold text-cyan-200">
          {typeof latest === "number" ? `${latest}${unit}` : "N/A"}
        </span>
      </div>
      <svg viewBox="0 0 180 38" className="h-9 w-full overflow-visible" aria-label={`${label} history chart`}>
        <line x1="0" y1="34" x2="180" y2="34" stroke="rgba(148,163,184,0.2)" strokeWidth="1" />
        {points && (
          <polyline
            fill="none"
            stroke={color}
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            points={points}
          />
        )}
      </svg>
    </div>
  );
}

export function DigitalTwinPage() {
  const [snap, setSnap] = useState<DigitalTwinSnapshot | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string>("ai_router");
  const [tab, setTab] = useState<"overview" | "processes" | "plugins" | "agents">("overview");
  const [livePoll, setLivePoll] = useState<boolean>(true);
  const [pollIntervalMs, setPollIntervalMs] = useState<number>(12000);
  const [loading, setLoading] = useState<boolean>(false);
  const [err, setErr] = useState<string>("");
  const inFlightRef = useRef(false);

  const loadSnapshot = useCallback(async (refreshGpu = false) => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setLoading(true);
    try {
      const res = await jarvisApi.digitalTwinSnapshot(refreshGpu);
      setSnap(res);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load Digital Twin telemetry.");
    } finally {
      inFlightRef.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot(false);
  }, [loadSnapshot]);

  useEffect(() => {
    if (!livePoll) return;
    const onVisibility = () => {
      if (typeof document !== "undefined" && !document.hidden) {
        void loadSnapshot(false);
      }
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibility);
    }
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      void loadSnapshot(false);
    }, pollIntervalMs);
    return () => {
      window.clearInterval(timer);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibility);
      }
    };
  }, [livePoll, pollIntervalMs, loadSnapshot]);

  const nodes = snap?.architecture_map.nodes ?? [];
  const selectedNode = nodes.find((n) => n.id === selectedNodeId) ?? nodes[0] ?? null;

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      {/* Header & Strict Read-Only Guardrail Banner */}
      <div className="jarvis-hud-panel flex flex-wrap items-center justify-between gap-3 rounded-2xl p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Network className="h-5 w-5 text-cyan-400" />
            <h1 className="text-lg font-bold tracking-wide text-cyan-100">JARVIS Digital Twin</h1>
            <span className="inline-flex items-center gap-1 rounded-full border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-cyan-200">
              <Lock className="h-3 w-3" /> Read-Only Mode
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Live Windows 11 PC &amp; Jarvis pipeline telemetry using lightweight 2D SVG polling (GTX 1650 safe, zero process/service mutations).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            aria-label="Digital Twin polling interval"
            value={pollIntervalMs}
            onChange={(e) => setPollIntervalMs(Number(e.target.value))}
            className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-300"
          >
            <option value={10000}>Every 10s</option>
            <option value={12000}>Every 12s</option>
            <option value={30000}>Every 30s</option>
          </select>
          <button
            type="button"
            onClick={() => setLivePoll((p) => !p)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 font-medium ${
              livePoll
                ? "border-emerald-500/45 bg-emerald-500/15 text-emerald-200"
                : "border-slate-700 bg-slate-900 text-slate-300"
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            {livePoll ? `Auto-Poll (${pollIntervalMs / 1000}s)` : "Auto-Poll Paused"}
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadSnapshot(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh Twin
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {err}
        </div>
      )}

      {!snap ? (
        <div className="rounded-2xl border border-cyan-500/20 bg-slate-900/60 p-8 text-center text-xs text-slate-400">
          Collecting live telemetry from Windows host &amp; Jarvis runtime...
        </div>
      ) : (
        <>
          {/* Interactive Pipeline Architecture Map (SVG + Clickable State Nodes) */}
          <section className="jarvis-hud-panel rounded-2xl p-4 space-y-3" aria-label="Interactive Digital System Map">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
                Interactive System Architecture Flow
              </h2>
              <div className="flex flex-wrap gap-2 text-[10px]">
                {(["healthy", "active", "waiting", "warning", "failed", "offline", "idle"] as DigitalTwinNodeState[]).map(
                  (st) => (
                    <span key={st} className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${STATE_STYLES[st].badge}`}>
                      <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: STATE_STYLES[st].dot }} />
                      {STATE_STYLES[st].label}
                    </span>
                  )
                )}
              </div>
            </div>

            <div className="overflow-x-auto pb-1">
              <div className="flex min-w-[780px] items-center justify-between gap-1.5">
                {nodes.map((node, idx) => {
                  const st = STATE_STYLES[node.state] ?? STATE_STYLES.idle;
                  const isSel = selectedNode?.id === node.id;
                  return (
                    <div key={node.id} className="flex flex-1 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => setSelectedNodeId(node.id)}
                        data-node-state={node.state}
                        className={`w-full rounded-xl border p-2.5 text-left transition ${st.border} ${st.bg} ${
                          isSel ? "ring-2 ring-cyan-400/70" : "hover:border-cyan-400/50"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[11px] font-semibold text-slate-100 truncate">{node.label}</span>
                          <span className={`rounded px-1.5 py-0.5 text-[9px] uppercase font-mono ${st.badge}`}>
                            {node.state}
                          </span>
                        </div>
                        <div className="mt-1 truncate font-mono text-[10px] text-cyan-200/90">{node.metric}</div>
                      </button>
                      {idx < nodes.length - 1 && (
                        <svg width="20" height="16" viewBox="0 0 20 16" className="shrink-0" aria-hidden="true">
                          <line x1="0" y1="8" x2="14" y2="8" stroke={st.dot} strokeWidth="2" />
                          <polygon points="13,4 20,8 13,12" fill={st.dot} />
                        </svg>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {selectedNode && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan-500/20 bg-slate-950/70 px-3.5 py-2 text-xs">
                <div>
                  <span className="font-semibold text-cyan-200">{selectedNode.label}:</span>{" "}
                  <span className="text-slate-300">{selectedNode.detail}</span>
                </div>
                <span className="font-mono text-[11px] text-slate-400">
                  Live Metric: {selectedNode.metric}
                </span>
              </div>
            )}
          </section>

          {/* Navigation Sub-Tabs */}
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["overview", "Hardware, Services & Graphs"],
                ["processes", `Processes (${snap.processes.relevant_count} Jarvis)`],
                ["plugins", `Plugin Dependencies (${snap.services.plugins.total})`],
                ["agents", `Agents & Task Flow (${snap.agents.managed_total + snap.agents.specialists_total})`],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setTab(k)}
                className={`rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                  tab === k
                    ? "border-cyan-400 bg-cyan-500/20 text-cyan-100"
                    : "border-slate-800 bg-slate-900/70 text-slate-400 hover:border-cyan-500/40"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          {tab === "overview" && (
            <div className="space-y-4">
              {/* Resource Graphs (Real Historical Samples) */}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Sparkline
                  label="CPU Load History"
                  color="#22d3ee"
                  values={snap.history.map((h) => h.cpu_load_pct)}
                />
                <Sparkline
                  label="System RAM History"
                  color="#34d399"
                  values={snap.history.map((h) => h.memory_load_pct)}
                />
                <Sparkline
                  label="GPU Utilization History"
                  color="#60a5fa"
                  values={snap.history.map((h) => h.gpu_utilization_pct)}
                />
                <Sparkline
                  label="GPU Temperature"
                  color="#fbbf24"
                  unit="°C"
                  values={snap.history.map((h) => h.gpu_temp_c)}
                />
              </div>

              {/* Hardware Telemetry Grid */}
              <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4 text-xs">
                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-1.5">
                  <div className="flex items-center gap-2 font-semibold text-cyan-300">
                    <Cpu className="h-4 w-4" /> CPU Telemetry
                  </div>
                  <div className="font-mono text-base font-bold text-white">
                    {snap.hardware.cpu.load_pct ?? "N/A"}%
                  </div>
                  <div className="text-[11px] text-slate-400">
                    {snap.hardware.cpu.cores ?? "?"} physical cores · {snap.hardware.cpu.threads} threads
                  </div>
                  <div className="truncate text-[10px] text-slate-500">{snap.hardware.cpu.brand}</div>
                </div>

                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-1.5">
                  <div className="flex items-center gap-2 font-semibold text-cyan-300">
                    <Server className="h-4 w-4" /> RAM Pressure
                  </div>
                  <div className="font-mono text-base font-bold text-white">
                    {snap.hardware.ram.available_gb ?? "?"} / {snap.hardware.ram.total_gb} GB free
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Used: {snap.hardware.ram.used_gb ?? "?"} GB ({snap.hardware.ram.load_pct ?? "?"}%)
                  </div>
                  {snap.memory_diagnostics && (
                    <div className="font-mono text-[10px] text-cyan-200/80">
                      Backend {snap.memory_diagnostics.backend_memory_mb} MB · Ollama{" "}
                      {snap.memory_diagnostics.ollama_memory_mb} MB · Workers{" "}
                      {snap.memory_diagnostics.active_workers}
                    </div>
                  )}
                  {snap.ram_warning && (
                    <div className="text-[10px] font-semibold text-amber-300">High RAM pressure detected</div>
                  )}
                </div>

                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-1.5">
                  <div className="flex items-center justify-between font-semibold text-cyan-300">
                    <span className="flex items-center gap-2">
                      <Activity className="h-4 w-4" /> NVIDIA GPU
                    </span>
                    {snap.hardware.gpu.temperature_c !== null && (
                      <span className="inline-flex items-center gap-0.5 font-mono text-[11px] text-amber-300">
                        <Thermometer className="h-3 w-3" /> {snap.hardware.gpu.temperature_c}°C
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-base font-bold text-white">
                    {snap.hardware.gpu.available
                      ? `${snap.hardware.gpu.vram_used_gb ?? "?"} / ${snap.hardware.gpu.vram_total_gb} GB VRAM`
                      : "No Discrete GPU"}
                  </div>
                  <div className="truncate text-[11px] text-slate-400">
                    {snap.hardware.gpu.name || "CPU Compute"} · Util: {snap.hardware.gpu.utilization_pct ?? "N/A"}%
                  </div>
                </div>

                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-1.5">
                  <div className="flex items-center gap-2 font-semibold text-cyan-300">
                    {snap.network.offline_only ? <WifiOff className="h-4 w-4" /> : <Wifi className="h-4 w-4" />}
                    Network &amp; Disk
                  </div>
                  <div className="font-mono text-base font-bold uppercase text-white">
                    {snap.network.status.replace("_", " ")}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    {snap.hardware.disks
                      .slice(0, 2)
                      .map((d) => `${d.drive} ${d.free_gb}GB free (${d.used_pct}%)`)
                      .join(" · ") || "No disk metrics"}
                  </div>
                </div>
              </div>

              {/* Services, Ollama, Models, Databases & Voice Status */}
              <div className="grid gap-3 md:grid-cols-3 text-xs">
                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-2">
                  <div className="font-semibold text-cyan-300">Ollama &amp; Loaded AI Models</div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Ollama Engine</span>
                    <span className="font-mono text-slate-200">
                      {snap.ollama.running ? "ONLINE" : "STANDBY / OFFLINE"} ({snap.ollama.installed_count} installed)
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Loaded in VRAM</span>
                    <span className="font-mono text-cyan-200">
                      {snap.ollama.loaded_models.join(", ") || "None currently resident"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Active Default</span>
                    <span className="font-mono text-slate-200">{snap.models.default_model}</span>
                  </div>
                </div>

                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-2">
                  <div className="flex items-center gap-2 font-semibold text-cyan-300">
                    <Database className="h-4 w-4" /> Core Subsystems
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Backend &amp; Uptime</span>
                    <span className="font-mono text-emerald-300">
                      {snap.services.backend.state} ({snap.services.backend.uptime_seconds}s)
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Frontend Bundle</span>
                    <span className="font-mono text-slate-200">{snap.services.frontend.state}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">SQLite Databases</span>
                    <span className="font-mono text-emerald-300">
                      {snap.services.database.connected
                        ? `${Object.keys(snap.services.database.stores).length} WAL stores OK`
                        : "Disconnected"}
                    </span>
                  </div>
                </div>

                <div className="jarvis-hud-panel rounded-xl p-3.5 space-y-2">
                  <div className="flex items-center gap-2 font-semibold text-cyan-300">
                    <Mic className="h-4 w-4" /> Voice &amp; Plugins
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Voice Pipeline</span>
                    <span className="font-mono text-slate-200">
                      {snap.services.voice.stt_backend} / {snap.services.voice.tts_backend} ({snap.services.voice.engine_state})
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Plugins Enabled</span>
                    <span className="font-mono text-slate-200">
                      {snap.services.plugins.enabled}/{snap.services.plugins.total} ({snap.services.plugins.error_count} errors)
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400">Active / Scheduled Tasks</span>
                    <span className="font-mono text-cyan-200">
                      {snap.tasks.running} running · {snap.tasks.scheduled_total} scheduled
                    </span>
                  </div>
                </div>
              </div>
            </div>
          )}

          {tab === "processes" && (
            <div className="grid gap-4 lg:grid-cols-2 text-xs">
              <div className="jarvis-hud-panel rounded-xl p-4 space-y-2">
                <h3 className="font-semibold text-cyan-300">Jarvis-Relevant Processes (Read-Only)</h3>
                <div className="max-h-80 overflow-auto space-y-1.5">
                  {snap.processes.relevant.length === 0 ? (
                    <p className="text-slate-400">No matching local Jarvis/runtime processes reported.</p>
                  ) : (
                    snap.processes.relevant.map((p) => (
                      <div key={`${p.pid}-${p.name}`} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5">
                        <div>
                          <span className="font-mono font-semibold text-slate-200">{p.name}</span>{" "}
                          <span className="text-[10px] text-slate-500">PID {p.pid}</span>
                        </div>
                        <span className="font-mono text-cyan-200">{p.memory_mb > 0 ? `${p.memory_mb} MB` : "—"}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div className="jarvis-hud-panel rounded-xl p-4 space-y-2">
                <h3 className="font-semibold text-cyan-300">Top Host RAM Consumers</h3>
                <div className="max-h-80 overflow-auto space-y-1.5">
                  {snap.processes.top_ram.map((p) => (
                    <div key={`${p.pid}-top-${p.name}`} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5">
                      <div>
                        <span className="font-mono font-semibold text-slate-200">{p.name}</span>{" "}
                        <span className="text-[10px] text-slate-500">PID {p.pid}</span>
                      </div>
                      <span className="font-mono text-emerald-300">{p.memory_mb > 0 ? `${p.memory_mb} MB` : "—"}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {tab === "plugins" && (
            <div className="jarvis-hud-panel rounded-xl p-4 text-xs space-y-2.5">
              <div className="flex items-center gap-2 font-semibold text-cyan-300">
                <Puzzle className="h-4 w-4" /> Plugin Dependency &amp; Network Boundary Map
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {snap.architecture_map.plugin_dependencies.map((p) => {
                  const st = STATE_STYLES[p.state] ?? STATE_STYLES.idle;
                  return (
                    <div key={p.id} className={`rounded-xl border p-3 ${st.border} ${st.bg}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-100">{p.name}</span>
                        <span className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${st.badge}`}>
                          {p.state}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap gap-1.5 text-[10px]">
                        <span className="rounded bg-slate-900 px-1.5 py-0.5 text-slate-300">
                          {p.requires_internet ? "Requires Internet" : "Offline Capable"}
                        </span>
                        <span className="rounded bg-slate-900 px-1.5 py-0.5 text-slate-400">
                          {p.enabled ? "Enabled" : "Disabled"}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {tab === "agents" && (
            <div className="grid gap-4 lg:grid-cols-2 text-xs">
              <div className="jarvis-hud-panel rounded-xl p-4 space-y-2">
                <h3 className="font-semibold text-cyan-300">
                  Agent Activity Map ({snap.agents.managed_active + snap.agents.specialists_active} Active)
                </h3>
                <div className="max-h-80 overflow-auto space-y-1.5">
                  {snap.agents.managed.map((a) => (
                    <div key={a.id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5">
                      <div>
                        <div className="font-semibold text-slate-200">{a.name}</div>
                        <div className="font-mono text-[10px] text-slate-400">{a.model}</div>
                      </div>
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-cyan-200">{a.status}</span>
                    </div>
                  ))}
                  {snap.agents.specialists.slice(0, 12).map((s) => (
                    <div key={s.id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-1.5">
                      <div>
                        <div className="font-semibold text-slate-200">{s.name}</div>
                        <div className="font-mono text-[10px] text-slate-400">{s.preferred_model}</div>
                      </div>
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">{s.execution_status}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="jarvis-hud-panel rounded-xl p-4 space-y-2">
                <h3 className="font-semibold text-cyan-300">Autonomous &amp; Background Task Flow</h3>
                <div className="max-h-80 overflow-auto space-y-2">
                  {snap.tasks.items.length === 0 ? (
                    <p className="text-slate-400">No autonomous background tasks recorded yet.</p>
                  ) : (
                    snap.tasks.items.map((t) => (
                      <div key={t.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-slate-100 truncate">{t.goal}</span>
                          <span className="font-mono text-[10px] uppercase text-cyan-300">{t.status}</span>
                        </div>
                        <div className="flex items-center justify-between font-mono text-[10px] text-slate-400">
                          <span>{t.selected_agent} · {t.selected_model}</span>
                          <span>{t.progress}%</span>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
