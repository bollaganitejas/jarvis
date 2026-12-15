import { useEffect, useState } from "react";

export type OrbState =
  | "idle"
  | "listening"
  | "processing"
  | "speaking"
  | "executing"
  | "offline"
  | "error";

export function deriveOrbState(params: {
  connected: boolean;
  lastError: string | null;
  executingTool: boolean;
  streaming: boolean;
  micListening: boolean;
  speakingNow: boolean;
  voiceState?: string;
  runtimeStatus?: string;
}): OrbState {
  if (!params.connected) return "offline";
  if (params.lastError) return "error";
  if (params.executingTool) return "executing";
  if (params.streaming || params.voiceState === "processing") return "processing";
  if (params.speakingNow || params.voiceState === "speaking") return "speaking";
  if (
    params.micListening ||
    params.voiceState === "listening" ||
    params.voiceState === "follow_up"
  ) {
    return "listening";
  }
  if (params.runtimeStatus === "offline") return "offline";
  return "idle";
}

const ORB_PALETTE: Record<
  OrbState,
  {
    label: string;
    subtitle: string;
    primary: string;
    secondary: string;
    glow: string;
    badgeCls: string;
  }
> = {
  idle: {
    label: "Standby Ready",
    subtitle: "Awaiting voice wake or text directive",
    primary: "#22d3ee",
    secondary: "#3b82f6",
    glow: "rgba(34, 211, 238, 0.35)",
    badgeCls: "border-cyan-500/40 bg-cyan-500/10 text-cyan-300",
  },
  listening: {
    label: "Listening",
    subtitle: "Capturing audio waveform",
    primary: "#38bdf8",
    secondary: "#06b6d4",
    glow: "rgba(56, 189, 248, 0.65)",
    badgeCls: "border-sky-400/60 bg-sky-500/20 text-sky-200",
  },
  processing: {
    label: "Processing",
    subtitle: "Routing and synthesizing inference",
    primary: "#60a5fa",
    secondary: "#22d3ee",
    glow: "rgba(96, 165, 250, 0.6)",
    badgeCls: "border-blue-400/60 bg-blue-500/20 text-blue-200",
  },
  speaking: {
    label: "Speaking",
    subtitle: "Transmitting offline vocal response",
    primary: "#67e8f9",
    secondary: "#0ea5e9",
    glow: "rgba(103, 232, 249, 0.72)",
    badgeCls: "border-cyan-300/60 bg-cyan-400/20 text-cyan-100",
  },
  executing: {
    label: "Executing Task",
    subtitle: "Running guarded tool / agent pipeline",
    primary: "#fbbf24",
    secondary: "#22d3ee",
    glow: "rgba(251, 191, 36, 0.52)",
    badgeCls: "border-amber-400/60 bg-amber-500/20 text-amber-200",
  },
  offline: {
    label: "Offline",
    subtitle: "Disconnected or local air-gapped state",
    primary: "#64748b",
    secondary: "#475569",
    glow: "rgba(100, 116, 139, 0.25)",
    badgeCls: "border-slate-600 bg-slate-800/70 text-slate-300",
  },
  error: {
    label: "Error Alert",
    subtitle: "Runtime action or inference fault",
    primary: "#fb7185",
    secondary: "#ef4444",
    glow: "rgba(251, 113, 133, 0.6)",
    badgeCls: "border-rose-500/60 bg-rose-500/20 text-rose-200",
  },
};

export function JarvisOrb({
  state,
  onClick,
  compact = false,
}: {
  state: OrbState;
  onClick?: () => void;
  compact?: boolean;
}) {
  const cfg = ORB_PALETTE[state];
  const [visible, setVisible] = useState(
    () => typeof document === "undefined" || document.visibilityState !== "hidden"
  );
  useEffect(() => {
    if (typeof document === "undefined") return;
    const onVis = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  const animateActive = visible && state !== "offline";
  const fastSpin = animateActive && (state === "processing" || state === "executing");
  const ringOpacity = state === "offline" ? 0.35 : 0.92;
  const sizeCls = compact ? "h-40 w-40" : "h-52 w-52 sm:h-60 sm:w-60";

  return (
    <div
      role="status"
      aria-label={`JARVIS core state: ${cfg.label}`}
      data-orb-state={state}
      className="flex flex-col items-center justify-center select-none"
    >
      <button
        type="button"
        onClick={onClick}
        title={`${cfg.label} — click to wake or interrupt`}
        className={`group relative flex items-center justify-center rounded-full focus:outline-none ${sizeCls}`}
      >
        <div
          className="absolute inset-6 rounded-full transition-colors duration-300"
          style={{ background: `radial-gradient(circle, ${cfg.glow} 0%, transparent 70%)` }}
        />

        <svg viewBox="0 0 240 240" className="relative h-full w-full">
          <defs>
            <radialGradient id="jarvis-core-grad" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor={cfg.primary} stopOpacity="0.92" />
              <stop offset="55%" stopColor={cfg.secondary} stopOpacity="0.32" />
              <stop offset="100%" stopColor={cfg.secondary} stopOpacity="0.02" />
            </radialGradient>
          </defs>

          {/* Outer segmented telemetry ring */}
          <g
            className={fastSpin ? "jarvis-ring-fast" : animateActive ? "jarvis-ring-cw" : ""}
            opacity={ringOpacity}
          >
            <circle
              cx="120"
              cy="120"
              r="108"
              fill="none"
              stroke={cfg.primary}
              strokeOpacity="0.35"
              strokeWidth="1.5"
              strokeDasharray="18 10 4 10"
            />
            <circle
              cx="120"
              cy="120"
              r="98"
              fill="none"
              stroke={cfg.secondary}
              strokeOpacity="0.55"
              strokeWidth="2.5"
              strokeDasharray="48 24 12 24"
            />
          </g>

          {/* Inner counter-rotating arc */}
          <g className={animateActive ? "jarvis-ring-ccw" : ""} opacity={ringOpacity}>
            <circle
              cx="120"
              cy="120"
              r="82"
              fill="none"
              stroke={cfg.primary}
              strokeOpacity="0.7"
              strokeWidth="2"
              strokeDasharray="34 18 8 18"
            />
            <circle
              cx="120"
              cy="120"
              r="70"
              fill="none"
              stroke={cfg.secondary}
              strokeOpacity="0.3"
              strokeWidth="1"
              strokeDasharray="3 7"
            />
          </g>

          {/* Core arc reactor pulse */}
          <g className={animateActive ? "jarvis-orb-breathe" : ""}>
            <circle cx="120" cy="120" r="54" fill="url(#jarvis-core-grad)" />
            <circle
              cx="120"
              cy="120"
              r="42"
              fill="none"
              stroke={cfg.primary}
              strokeOpacity="0.85"
              strokeWidth="2"
            />
            <circle
              cx="120"
              cy="120"
              r="24"
              fill="none"
              stroke="#e0f2fe"
              strokeOpacity={state === "offline" ? 0.25 : 0.75}
              strokeWidth="1.5"
            />
            <circle
              cx="120"
              cy="120"
              r={state === "listening" || state === "speaking" ? 13 : 9}
              fill={cfg.primary}
              className="transition-all duration-300"
            />
          </g>
        </svg>
      </button>

      <div className="mt-2 flex flex-col items-center text-center">
        <span
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-0.5 text-[11px] font-semibold uppercase tracking-[0.2em] ${cfg.badgeCls}`}
        >
          <span
            className="h-1.5 w-1.5 rounded-full"
            style={{ backgroundColor: cfg.primary }}
          />
          {cfg.label}
        </span>
        <span className="mt-1 text-xs text-slate-400">{cfg.subtitle}</span>
      </div>
    </div>
  );
}
