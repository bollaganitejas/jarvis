import type { OrbState } from "./JarvisOrb";

export function WaveformVisualizer({
  levels,
  orbState,
}: {
  levels: number[];
  orbState: OrbState;
}) {
  const barCount = 24;
  const activeAudio = levels.length > 0;

  const barColor =
    orbState === "error"
      ? "bg-rose-400"
      : orbState === "executing"
      ? "bg-amber-400"
      : orbState === "offline"
      ? "bg-slate-600"
      : "bg-cyan-400";

  return (
    <div
      aria-label="Voice acoustic waveform visualizer"
      className="flex h-10 w-full max-w-sm items-center justify-center gap-1 rounded-xl border border-cyan-500/20 bg-slate-950/60 px-3"
    >
      {Array.from({ length: barCount }).map((_, idx) => {
        let ratio = 0.14;
        if (activeAudio) {
          ratio = Math.max(0.14, Math.min(1, levels[idx] ?? 0.14));
        } else if (orbState === "speaking" || orbState === "listening") {
          const centerDist = Math.abs(idx - barCount / 2) / (barCount / 2);
          ratio = Math.max(0.22, 0.78 - centerDist * 0.5);
        } else if (orbState === "processing" || orbState === "executing") {
          ratio = idx % 3 === 0 ? 0.55 : 0.25;
        } else if (orbState === "offline") {
          ratio = 0.08;
        }
        const pct = Math.round(ratio * 100);
        return (
          <span
            key={idx}
            className={`w-1 rounded-full transition-all duration-150 ${barColor}`}
            style={{ height: `${pct}%`, opacity: orbState === "offline" ? 0.35 : 0.85 }}
          />
        );
      })}
    </div>
  );
}
