import { BellRing, CheckCheck, ShieldAlert, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import { useAppStore } from "../store";

export function NotificationBell() {
  const notifications = useAppStore((s) => s.recentNotifications);
  const unread = useAppStore((s) => s.unreadNotifications);
  const refreshNotifications = useAppStore((s) => s.refreshNotifications);
  const [open, setOpen] = useState(false);

  const markAll = async () => {
    try {
      await jarvisApi.markAllNotificationsRead();
      await refreshNotifications();
    } catch {
      // Ignore errors cleanly
    }
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          void refreshNotifications();
        }}
        aria-label="Notification center"
        className="relative inline-flex items-center justify-center rounded-lg border border-slate-700/70 bg-slate-900/80 p-2 text-slate-300 transition hover:border-cyan-500/50 hover:text-cyan-300"
      >
        <BellRing className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute -top-1.5 -right-1.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-cyan-500 px-1 text-[10px] font-bold text-slate-950">
            {unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 sm:w-96 rounded-xl border border-slate-700/80 bg-slate-900/95 p-3 shadow-2xl backdrop-blur">
          <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Notifications ({unread} unread)
            </span>
            <div className="flex items-center gap-1">
              {unread > 0 && (
                <button
                  type="button"
                  onClick={() => void markAll()}
                  className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-cyan-400 hover:bg-slate-800"
                >
                  <CheckCheck className="h-3 w-3" /> Read all
                </button>
              )}
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {notifications.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-400">No recent notifications.</p>
          ) : (
            <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
              {notifications.slice(0, 6).map((item) => (
                <div
                  key={item.id}
                  className={`rounded-lg border p-2 text-xs ${
                    item.read ? "border-slate-800 bg-slate-950/40" : "border-cyan-500/40 bg-slate-950/90"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-slate-100 flex items-center gap-1">
                      {item.confidential && <ShieldAlert className="h-3 w-3 text-amber-400" />}
                      {item.title}
                    </span>
                    <span className="text-[10px] text-slate-400">{item.event_type}</span>
                  </div>
                  <p className="mt-0.5 text-slate-300 line-clamp-2">{item.message}</p>
                </div>
              ))}
            </div>
          )}

          <div className="mt-2 border-t border-slate-800 pt-2 text-right">
            <Link
              to="/notifications"
              onClick={() => setOpen(false)}
              className="text-xs font-medium text-cyan-400 hover:underline"
            >
              Open Notification Center →
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
