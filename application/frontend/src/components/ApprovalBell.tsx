import { Bell, Check, CheckCheck, ShieldAlert, X } from "lucide-react";
import { useState } from "react";
import { jarvisApi } from "../lib/api";
import { useAppStore } from "../store";

export function ApprovalBell() {
  const pending = useAppStore((s) => s.pendingApprovals);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);
  const [open, setOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [err, setErr] = useState("");

  const handleResolve = async (id: string, approve: boolean, remember = false) => {
    setBusyId(id);
    setErr("");
    try {
      await jarvisApi.resolveApproval(id, approve, remember);
      await refreshApprovals();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to resolve approval");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          void refreshApprovals();
        }}
        aria-label="Pending human approvals"
        className="relative inline-flex items-center justify-center rounded-lg border border-slate-700/70 bg-slate-900/80 p-2 text-slate-300 transition hover:border-cyan-500/50 hover:text-cyan-300"
      >
        <Bell className="h-4 w-4" />
        {pending.length > 0 && (
          <span className="absolute -top-1.5 -right-1.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-slate-950">
            {pending.length}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 sm:w-96 rounded-xl border border-slate-700/80 bg-slate-900/95 p-3 shadow-2xl backdrop-blur">
          <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              Approval Queue ({pending.length})
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {err && <p className="mb-2 text-xs text-rose-400">{err}</p>}
          {pending.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">
              No pending sensitive tool actions.
            </p>
          ) : (
            <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {pending.map((act) => (
                <div
                  key={act.id}
                  className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-amber-300">{act.action_type}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
                      {act.tier}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-300">{act.description}</p>
                  <div className="mt-2 flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={busyId === act.id}
                      onClick={() => handleResolve(act.id, true, false)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600/80 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <Check className="h-3 w-3" /> Approve
                    </button>
                    <button
                      type="button"
                      disabled={busyId === act.id}
                      onClick={() => handleResolve(act.id, true, true)}
                      className="inline-flex items-center gap-1 rounded bg-cyan-600/80 px-2 py-1 text-[11px] font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
                    >
                      <CheckCheck className="h-3 w-3" /> Always
                    </button>
                    <button
                      type="button"
                      disabled={busyId === act.id}
                      onClick={() => handleResolve(act.id, false, false)}
                      className="inline-flex items-center gap-1 rounded bg-rose-600/80 px-2 py-1 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                    >
                      <X className="h-3 w-3" /> Deny
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
