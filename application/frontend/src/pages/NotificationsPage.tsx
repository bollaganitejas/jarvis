import { Bell, Check, CheckCheck, Lock, Mail, Send, ShieldAlert, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { NotificationItem, NotificationSettings } from "../lib/types";
import { useAppStore } from "../store";

export function NotificationsPage() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [settings, setSettings] = useState<NotificationSettings | null>(null);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const refreshNotifications = useAppStore((s) => s.refreshNotifications);

  const load = async () => {
    try {
      const [nRes, sRes] = await Promise.all([
        jarvisApi.notifications(unreadOnly, 60),
        jarvisApi.notificationSettings(),
      ]);
      setItems(nRes.notifications);
      setSettings(sRes);
      await refreshNotifications();
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed loading notifications");
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unreadOnly]);

  const markOne = async (id: string) => {
    await jarvisApi.markNotificationRead(id);
    await load();
  };

  const markAll = async () => {
    await jarvisApi.markAllNotificationsRead();
    await load();
  };

  const saveSettings = async () => {
    if (!settings) return;
    setErr("");
    setMsg("");
    try {
      const updated = await jarvisApi.updateNotificationSettings(settings);
      setSettings(updated);
      setMsg("Saved notification preferences.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed updating preferences");
    }
  };

  const sendTest = async () => {
    setErr("");
    try {
      await jarvisApi.sendTestNotification({
        event_type: "task_finished",
        title: "Test Task Complete",
        message: "Sample local notification delivered cleanly.",
      });
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed dispatching test notification");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Notification Center</h1>
          <p className="text-sm text-slate-400">
            Task start/completion/failure, approval alerts, reports, and redacted security notifications.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void sendTest()}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-500/50"
          >
            <Send className="h-3.5 w-3.5 text-cyan-400" /> Test Alert
          </button>
          <button
            type="button"
            onClick={() => void markAll()}
            className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            <CheckCheck className="h-3.5 w-3.5" /> Mark All Read
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          {msg}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-300">
          {err}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Bell className="h-4 w-4 text-cyan-400" /> Activity Feed ({items.length})
            </div>
            <label className="flex items-center gap-1.5 text-xs text-slate-400">
              <input
                type="checkbox"
                checked={unreadOnly}
                onChange={(e) => setUnreadOnly(e.target.checked)}
              />
              Unread only
            </label>
          </div>

          {items.length === 0 ? (
            <p className="py-10 text-center text-xs text-slate-400">No notifications recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {items.map((n) => (
                <div
                  key={n.id}
                  className={`rounded-lg border p-3 text-xs ${
                    n.read ? "border-slate-800 bg-slate-950/50" : "border-cyan-500/40 bg-slate-950"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-100 flex items-center gap-1.5">
                      {n.confidential && <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />}
                      {n.title}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                        {n.event_type}
                      </span>
                      {!n.read && (
                        <button
                          type="button"
                          onClick={() => void markOne(n.id)}
                          className="inline-flex items-center gap-0.5 text-cyan-400 hover:underline"
                        >
                          <Check className="h-3 w-3" /> Read
                        </button>
                      )}
                    </div>
                  </div>
                  <p className="mt-1 text-slate-300">{n.message}</p>
                  <div className="mt-1.5 text-[10px] text-slate-400">
                    Channels: {Object.entries(n.channels).map(([k, v]) => `${k}=${v}`).join(" · ")}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Channel Settings */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="text-sm font-semibold text-slate-200">Delivery Channels</div>
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-[11px] text-amber-200 flex items-start gap-2">
            <Lock className="h-3.5 w-3.5 shrink-0 text-amber-400 mt-0.5" />
            Confidential security findings are always redacted in external Telegram and email notifications.
          </div>

          {settings && (
            <div className="space-y-2.5">
              <label className="flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={settings.in_app_enabled}
                  onChange={(e) => setSettings({ ...settings, in_app_enabled: e.target.checked })}
                />
                In-App Notification Feed
              </label>
              <label className="flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={settings.desktop_enabled}
                  onChange={(e) => setSettings({ ...settings, desktop_enabled: e.target.checked })}
                />
                Desktop Alert Payload
              </label>
              <label className="flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={settings.tts_announce}
                  onChange={(e) => setSettings({ ...settings, tts_announce: e.target.checked })}
                />
                <Volume2 className="h-3.5 w-3.5 text-cyan-400" /> Announce via Offline TTS
              </label>

              <div className="border-t border-slate-800 pt-2 space-y-1.5">
                <label className="flex items-center gap-2 text-slate-300">
                  <input
                    type="checkbox"
                    checked={settings.telegram_enabled}
                    onChange={(e) => setSettings({ ...settings, telegram_enabled: e.target.checked })}
                  />
                  Optional Telegram Alerts (Online Only)
                </label>
                <input
                  value={settings.telegram_chat_id}
                  onChange={(e) => setSettings({ ...settings, telegram_chat_id: e.target.value })}
                  placeholder="Telegram Chat ID"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                />
              </div>

              <div className="border-t border-slate-800 pt-2 space-y-1.5">
                <label className="flex items-center gap-2 text-slate-300">
                  <input
                    type="checkbox"
                    checked={settings.email_enabled}
                    onChange={(e) => setSettings({ ...settings, email_enabled: e.target.checked })}
                  />
                  <Mail className="h-3.5 w-3.5 text-cyan-400" /> Optional Email Alerts
                </label>
                <input
                  value={settings.email_to}
                  onChange={(e) => setSettings({ ...settings, email_to: e.target.value })}
                  placeholder="Recipient email"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                />
                <input
                  value={settings.smtp_host}
                  onChange={(e) => setSettings({ ...settings, smtp_host: e.target.value })}
                  placeholder="SMTP host (e.g. smtp.gmail.com)"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                />
              </div>

              <button
                type="button"
                onClick={() => void saveSettings()}
                className="w-full rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
              >
                Save Notification Settings
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
