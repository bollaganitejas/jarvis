import { Activity, Bell, Check, CheckCheck, Clock, Lock, Mail, MessageCircle, Plus, Send, ShieldAlert, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { NotificationItem, NotificationSettings, ProactiveReminder } from "../lib/types";
import { useAppStore } from "../store";

export function NotificationsPage() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [settings, setSettings] = useState<NotificationSettings | null>(null);
  const [reminders, setReminders] = useState<ProactiveReminder[]>([]);
  const [remTitle, setRemTitle] = useState("");
  const [remKind, setRemKind] = useState("task");
  const [remProject, setRemProject] = useState("");
  const [remPriority, setRemPriority] = useState("normal");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const refreshNotifications = useAppStore((s) => s.refreshNotifications);

  const load = async () => {
    try {
      const [nRes, sRes, rRes] = await Promise.all([
        jarvisApi.notifications(unreadOnly, 60),
        jarvisApi.notificationSettings(),
        jarvisApi.proactiveReminders().catch(() => ({ reminders: [] as ProactiveReminder[] })),
      ]);
      setItems(nRes.notifications);
      setSettings(sRes);
      setReminders(rRes.reminders || []);
      await refreshNotifications();
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed loading notifications");
    }
  };

  const handleCreateReminder = async () => {
    if (!remTitle.trim()) return;
    setErr("");
    try {
      await jarvisApi.createProactiveReminder({
        title: remTitle.trim(),
        kind: remKind,
        project: remProject.trim(),
        priority: remPriority,
      });
      setRemTitle("");
      setRemProject("");
      setMsg("Saved proactive reminder.");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving reminder");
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

              <div className="border-t border-slate-800 pt-2 space-y-1.5">
                <label className="flex items-center gap-2 text-slate-300">
                  <input
                    type="checkbox"
                    checked={Boolean(settings.whatsapp_enabled)}
                    onChange={(e) => setSettings({ ...settings, whatsapp_enabled: e.target.checked })}
                  />
                  <MessageCircle className="h-3.5 w-3.5 text-emerald-400" /> Official Meta WhatsApp (Online Only)
                </label>
                <input
                  value={settings.whatsapp_to || ""}
                  onChange={(e) => setSettings({ ...settings, whatsapp_to: e.target.value })}
                  placeholder="Recipient phone (e.g. +14155551234)"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
                />
              </div>

              <div className="border-t border-slate-800 pt-2 space-y-1.5">
                <label className="flex items-center gap-2 text-slate-300">
                  <input
                    type="checkbox"
                    checked={Boolean(settings.quiet_hours_enabled)}
                    onChange={(e) => setSettings({ ...settings, quiet_hours_enabled: e.target.checked })}
                  />
                  <Clock className="h-3.5 w-3.5 text-cyan-400" /> Quiet Hours
                </label>
                <div className="grid grid-cols-2 gap-1.5">
                  <input
                    value={settings.quiet_hours_start || "22:00"}
                    onChange={(e) => setSettings({ ...settings, quiet_hours_start: e.target.value })}
                    placeholder="Start HH:MM"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  />
                  <input
                    value={settings.quiet_hours_end || "07:00"}
                    onChange={(e) => setSettings({ ...settings, quiet_hours_end: e.target.value })}
                    placeholder="End HH:MM"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  />
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    aria-label="Minimum external priority"
                    value={settings.min_priority_external || "normal"}
                    onChange={(e) => setSettings({ ...settings, min_priority_external: e.target.value })}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  >
                    <option value="low">External Min: low</option>
                    <option value="normal">External Min: normal</option>
                    <option value="high">External Min: high</option>
                    <option value="critical">External Min: critical</option>
                  </select>
                  <input
                    type="number"
                    min={0}
                    value={settings.dedup_window_seconds ?? 300}
                    onChange={(e) =>
                      setSettings({ ...settings, dedup_window_seconds: Number(e.target.value) })
                    }
                    placeholder="Dedup sec"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-100"
                  />
                </div>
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

      {/* Proactive Reminders, Health Check & Daily Summary */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Activity className="h-4 w-4 text-cyan-400" /> Proactive Assistant &amp; Reminders
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() =>
                void jarvisApi.checkProactiveReminders().then((r) => {
                  setMsg(`Checked reminders: ${r.triggered_count} triggered.`);
                  void load();
                })
              }
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200 hover:border-cyan-500/40"
            >
              Check Due Reminders
            </button>
            <button
              type="button"
              onClick={() =>
                void jarvisApi.runProactiveHealthCheck().then((h) => {
                  setMsg(h.healthy ? "System health check: nominal." : `Health alerts: ${h.alerts.join("; ")}`);
                  void load();
                })
              }
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200 hover:border-cyan-500/40"
            >
              Run Health Check
            </button>
            <button
              type="button"
              onClick={() =>
                void jarvisApi.runProactiveDailySummary().then((s) => {
                  setMsg(s.summary);
                  void load();
                })
              }
              className="rounded-lg bg-cyan-600/80 px-2.5 py-1 font-medium text-white hover:bg-cyan-500"
            >
              Generate Daily Summary
            </button>
          </div>
        </div>

        <div className="grid gap-2 md:grid-cols-5">
          <input
            value={remTitle}
            onChange={(e) => setRemTitle(e.target.value)}
            placeholder="Reminder title..."
            className="md:col-span-2 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          />
          <select
            aria-label="Reminder kind"
            value={remKind}
            onChange={(e) => setRemKind(e.target.value)}
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
          >
            <option value="task">Task Reminder</option>
            <option value="project">Project Reminder</option>
            <option value="scheduled">Scheduled Task</option>
          </select>
          <input
            value={remProject}
            onChange={(e) => setRemProject(e.target.value)}
            placeholder="Project (optional)"
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
          />
          <div className="flex gap-1.5">
            <select
              aria-label="Reminder priority"
              value={remPriority}
              onChange={(e) => setRemPriority(e.target.value)}
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
            >
              <option value="low">low</option>
              <option value="normal">normal</option>
              <option value="high">high</option>
              <option value="critical">critical</option>
            </select>
            <button
              type="button"
              onClick={() => void handleCreateReminder()}
              className="inline-flex items-center gap-1 rounded bg-cyan-600 px-3 py-1.5 font-semibold text-white hover:bg-cyan-500"
            >
              <Plus className="h-3.5 w-3.5" /> Add
            </button>
          </div>
        </div>

        {reminders.length > 0 && (
          <div className="space-y-1.5">
            {reminders.map((r) => (
              <div
                key={r.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2"
              >
                <div>
                  <span className="font-semibold text-slate-100">{r.title}</span>{" "}
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-cyan-300">{r.kind}</span>{" "}
                  <span className="text-[10px] text-slate-400">
                    ({r.priority} · {r.status}{r.project ? ` · ${r.project}` : ""})
                  </span>
                </div>
                <div className="flex gap-2">
                  {r.status === "pending" && (
                    <button
                      type="button"
                      onClick={() => void jarvisApi.dismissProactiveReminder(r.id).then(() => load())}
                      className="text-amber-300 hover:underline"
                    >
                      Dismiss
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => void jarvisApi.deleteProactiveReminder(r.id).then(() => load())}
                    className="text-rose-400 hover:underline"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
