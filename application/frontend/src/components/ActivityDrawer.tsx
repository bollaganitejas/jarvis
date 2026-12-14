import { Activity, ChevronRight, ShieldCheck, Wrench, X } from "lucide-react";
import { Link } from "react-router-dom";
import { useAppStore } from "../store";

export function ActivityDrawer() {
  const open = useAppStore((s) => s.activityOpen);
  const setOpen = useAppStore((s) => s.setActivityOpen);
  const liveEvents = useAppStore((s) => s.liveEvents);
  const messages = useAppStore((s) => s.messages);
  const streaming = useAppStore((s) => s.streaming);

  if (!open) return null;

  const recentToolCalls = messages
    .flatMap((m) => m.toolCalls ?? [])
    .slice(-8)
    .reverse();

  return (
    <aside
      aria-label="Live Agent Activity Panel"
      className="jarvis-hud-panel fixed right-3 bottom-3 top-16 z-30 flex w-80 sm:w-96 flex-col overflow-hidden rounded-2xl border border-cyan-500/30 shadow-2xl"
    >
      <div className="flex items-center justify-between border-b border-cyan-500/20 px-4 py-3">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
          <Activity className="h-4 w-4" />
          Live Execution Feed
          {streaming && (
            <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
          )}
        </div>
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label="Close activity panel"
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
        <section>
          <h3 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Wrench className="h-3.5 w-3.5 text-amber-400" />
            Recent Tool Calls
          </h3>
          {recentToolCalls.length === 0 ? (
            <p className="rounded-lg border border-slate-800/80 bg-slate-950/50 p-2.5 text-slate-500">
              No tool invocations in the active session yet.
            </p>
          ) : (
            <div className="space-y-1.5">
              {recentToolCalls.map((tc, i) => (
                <div
                  key={`${tc.id}-${i}`}
                  className="rounded-lg border border-amber-500/25 bg-slate-950/70 p-2"
                >
                  <div className="font-mono font-semibold text-amber-300">{tc.name}</div>
                  <div className="mt-0.5 truncate font-mono text-[11px] text-slate-400">
                    {tc.rawArguments}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section>
          <h3 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Activity className="h-3.5 w-3.5 text-cyan-400" />
            Runtime EventBus Stream
          </h3>
          {liveEvents.length === 0 ? (
            <p className="rounded-lg border border-slate-800/80 bg-slate-950/50 p-2.5 text-slate-500">
              Listening to `/v1/agents/events` — runtime actions appear here live.
            </p>
          ) : (
            <div className="space-y-1.5">
              {liveEvents.slice(0, 25).map((ev, i) => (
                <div
                  key={`${ev.timestamp}-${i}`}
                  className="rounded-lg border border-slate-800/90 bg-slate-950/70 p-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-cyan-300">
                      {ev.event_type}
                    </span>
                    <span className="text-[10px] text-slate-500">
                      {new Date(ev.timestamp * 1000).toLocaleTimeString()}
                    </span>
                  </div>
                  {Object.keys(ev.payload).length > 0 && (
                    <pre className="mt-1 max-h-20 overflow-hidden text-[10px] text-slate-400">
                      {JSON.stringify(ev.payload)}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      <div className="flex items-center justify-between border-t border-cyan-500/20 px-4 py-2.5 text-[11px]">
        <Link
          to="/monitor"
          onClick={() => setOpen(false)}
          className="inline-flex items-center gap-1 font-medium text-cyan-300 hover:text-cyan-200"
        >
          System Monitor <ChevronRight className="h-3 w-3" />
        </Link>
        <Link
          to="/logs"
          onClick={() => setOpen(false)}
          className="inline-flex items-center gap-1 font-medium text-slate-300 hover:text-cyan-200"
        >
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" /> Audit Logs
        </Link>
      </div>
    </aside>
  );
}
