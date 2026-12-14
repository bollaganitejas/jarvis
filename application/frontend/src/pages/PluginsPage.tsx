import { Activity, Play, Plus, Puzzle, Settings, ShieldCheck, ToggleLeft, ToggleRight, Trash2, Wifi, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { PluginItem } from "../lib/types";
import { useAppStore } from "../store";

export function PluginsPage() {
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [filter, setFilter] = useState<"all" | "offline" | "online">("all");
  const [selected, setSelected] = useState<PluginItem | null>(null);
  const [argsJson, setArgsJson] = useState("{}");
  const [configOpen, setConfigOpen] = useState(false);
  const [configJson, setConfigJson] = useState("{}");
  const [waToken, setWaToken] = useState("");
  const [waPhoneId, setWaPhoneId] = useState("");
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [execResult, setExecResult] = useState<string>("");
  const [pendingApprovalId, setPendingApprovalId] = useState<string | null>(null);
  const [installOpen, setInstallOpen] = useState(false);
  const [newId, setNewId] = useState("");
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [err, setErr] = useState("");

  const refreshApprovals = useAppStore((s) => s.refreshApprovals);

  const load = async () => {
    try {
      const res = await jarvisApi.plugins();
      setPlugins(res.plugins);
      if (!selected && res.plugins.length > 0) {
        setSelected(res.plugins[0]);
        setConfigJson(JSON.stringify(res.plugins[0].config ?? {}, null, 2));
      } else if (selected) {
        const nextSel = res.plugins.find((p) => p.id === selected.id) ?? null;
        setSelected(nextSel);
        if (nextSel) setConfigJson(JSON.stringify(nextSel.config ?? {}, null, 2));
      }
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed loading plugin marketplace");
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const visible = plugins.filter((p) => {
    if (filter === "offline") return p.offline_capable;
    if (filter === "online") return p.requires_internet;
    return true;
  });

  const handleToggle = async (p: PluginItem) => {
    setErr("");
    try {
      if (p.enabled) await jarvisApi.disablePlugin(p.id);
      else await jarvisApi.enablePlugin(p.id);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed toggling plugin");
    }
  };

  const handleExecute = async (approvedId?: string) => {
    if (!selected) return;
    setErr("");
    setExecResult("");
    try {
      const parsed = JSON.parse(argsJson || "{}") as Record<string, unknown>;
      const res = await jarvisApi.executePlugin(selected.id, parsed, approvedId);
      if (res.approval_required && res.approval_id) {
        setPendingApprovalId(res.approval_id);
        setExecResult(
          `Confirmation required (approval ID: ${res.approval_id}). Approve to continue execution.`
        );
        await refreshApprovals();
        return;
      }
      setPendingApprovalId(null);
      setExecResult(JSON.stringify(res.result ?? res, null, 2));
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Plugin execution failed");
      await load();
    }
  };

  const handleSaveConfig = async () => {
    if (!selected) return;
    setErr("");
    setStatusMsg("");
    try {
      const parsed = JSON.parse(configJson || "{}") as Record<string, unknown>;
      await jarvisApi.configurePlugin(selected.id, parsed);
      setConfigOpen(false);
      setStatusMsg(`Saved configuration for ${selected.name}.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving plugin configuration");
    }
  };

  const handleSaveAndTestWhatsApp = async () => {
    setErr("");
    setStatusMsg("");
    try {
      if (waToken.trim()) {
        await jarvisApi.setToolCredential("whatsapp", "WHATSAPP_ACCESS_TOKEN", waToken.trim());
      }
      if (waPhoneId.trim()) {
        await jarvisApi.setToolCredential("whatsapp", "WHATSAPP_PHONE_NUMBER_ID", waPhoneId.trim());
        await jarvisApi.configurePlugin("whatsapp_notifications", { phone_number_id: waPhoneId.trim() });
      }
      await jarvisApi.enablePlugin("whatsapp_notifications");
      const res = await jarvisApi.executePlugin("whatsapp_notifications", { action: "test_connection" });
      setWaToken("");
      setStatusMsg(
        res.result?.connected
          ? "Official Meta WhatsApp Business API connection verified."
          : "WhatsApp configuration updated."
      );
      setExecResult(JSON.stringify(res.result ?? res, null, 2));
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "WhatsApp connection test failed");
      await load();
    }
  };

  const handleApproveAndRun = async () => {
    if (!pendingApprovalId) return;
    try {
      await jarvisApi.resolveApproval(pendingApprovalId, true);
      await handleExecute(pendingApprovalId);
      await refreshApprovals();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Approval resolution failed");
    }
  };

  const handleInstallCustom = async () => {
    setErr("");
    try {
      await jarvisApi.installPlugin({
        id: newId.trim(),
        name: newName.trim(),
        description: newDesc.trim(),
        offline_capable: true,
        required_capabilities: ["file_read"],
      });
      setInstallOpen(false);
      setNewId("");
      setNewName("");
      setNewDesc("");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Install failed");
    }
  };

  const handleUninstall = async (id: string) => {
    setErr("");
    try {
      await jarvisApi.uninstallPlugin(id);
      setSelected(null);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Uninstall failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Plugin Manager</h1>
          <p className="text-sm text-slate-400">
            Manage local &amp; online plugins, permissions, configuration, activity, and error logs.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(["all", "offline", "online"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setFilter(tab)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium capitalize ${
                filter === tab
                  ? "bg-cyan-600 text-white"
                  : "border border-slate-700 bg-slate-900 text-slate-300"
              }`}
            >
              {tab}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setInstallOpen((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-300"
          >
            <Plus className="h-3.5 w-3.5" /> Install Custom
          </button>
        </div>
      </div>

      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          {statusMsg}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-300">
          {err}
        </div>
      )}

      {installOpen && (
        <div className="rounded-xl border border-slate-700 bg-slate-900/90 p-4 space-y-3">
          <div className="text-sm font-semibold text-slate-200">Install Custom Plugin Manifest</div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              value={newId}
              onChange={(e) => setNewId(e.target.value)}
              placeholder="id (e.g. my_helper)"
              className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
            />
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Display Name"
              className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
            />
            <input
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="Description"
              className="rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
            />
          </div>
          <button
            type="button"
            onClick={() => void handleInstallCustom()}
            className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white"
          >
            Install Plugin
          </button>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2 grid gap-3 sm:grid-cols-2">
          {visible.map((p) => (
            <div
              key={p.id}
              onClick={() => {
                setSelected(p);
                setArgsJson("{}");
                setConfigJson(JSON.stringify(p.config ?? {}, null, 2));
                setConfigOpen(false);
                setStatusMsg("");
                setExecResult("");
                setPendingApprovalId(null);
              }}
              className={`cursor-pointer rounded-xl border p-4 text-xs transition ${
                selected?.id === p.id
                  ? "border-cyan-500/60 bg-cyan-500/10"
                  : "border-slate-800 bg-slate-900/80 hover:border-slate-700"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
                    <Puzzle className="h-4 w-4 text-cyan-400" />
                    {p.name}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    v{p.version} · {p.category} · {p.source}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    void handleToggle(p);
                  }}
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] ${
                    p.enabled ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {p.enabled ? <ToggleRight className="h-3.5 w-3.5" /> : <ToggleLeft className="h-3.5 w-3.5" />}
                  {p.enabled ? "On" : "Off"}
                </button>
              </div>
              <p className="mt-2 text-slate-300">{p.description}</p>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[10px]">
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold ${
                    p.offline_capable
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-sky-500/15 text-sky-300"
                  }`}
                >
                  {p.offline_capable ? <WifiOff className="h-3 w-3" /> : <Wifi className="h-3 w-3" />}
                  {p.offline_capable ? "Works Offline" : "Requires Internet"}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 font-semibold ${
                    !p.enabled
                      ? "bg-slate-800 text-slate-400"
                      : p.blocked_by_offline_mode
                      ? "bg-rose-500/15 text-rose-300"
                      : p.connection_status && !p.connection_status.verified
                      ? "bg-amber-500/15 text-amber-300"
                      : "bg-cyan-500/15 text-cyan-300"
                  }`}
                >
                  {!p.enabled
                    ? "Disabled"
                    : p.blocked_by_offline_mode
                    ? "Blocked Offline"
                    : p.connection_status
                    ? `Status: ${p.connection_status.status}`
                    : p.activity_summary?.error_count
                    ? `Active (${p.activity_summary.error_count} err)`
                    : "Active"}
                </span>
                {p.requires_approval && (
                  <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-amber-300">HITL Gate</span>
                )}
                {p.source === "custom" && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleUninstall(p.id);
                    }}
                    className="ml-auto text-rose-400 hover:underline inline-flex items-center gap-0.5"
                  >
                    <Trash2 className="h-3 w-3" /> Remove
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>

        {/* Selected Plugin Inspector & Execution */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          {!selected ? (
            <p className="text-slate-400">Select a plugin to inspect permissions and run it.</p>
          ) : (
            <>
              <div className="flex items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-100">{selected.name}</div>
                <button
                  type="button"
                  onClick={() => setConfigOpen((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-200 hover:bg-cyan-500/20"
                >
                  <Settings className="h-3 w-3" /> Configure
                </button>
              </div>
              {selected.connection_status && (
                <div className="rounded-lg border border-slate-700 bg-slate-950/70 p-2.5 text-[11px] text-slate-300 space-y-2">
                  <div>
                    Connection: <span className="font-semibold text-cyan-300">{selected.connection_status.status}</span>
                  </div>
                  <div className="text-slate-400">
                    {selected.connection_status.configured
                      ? selected.connection_status.verified
                        ? "Official Meta Cloud API verified."
                        : "Credentials set — click Save & Test Meta Connection to verify."
                      : "Not configured (enter WHATSAPP_ACCESS_TOKEN & WHATSAPP_PHONE_NUMBER_ID below)."}
                  </div>
                  <div className="space-y-1.5 pt-1 border-t border-slate-800">
                    <input
                      type="password"
                      aria-label="WhatsApp Access Token"
                      value={waToken}
                      onChange={(e) => setWaToken(e.target.value)}
                      placeholder="Meta WHATSAPP_ACCESS_TOKEN"
                      className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-100"
                    />
                    <input
                      type="text"
                      aria-label="WhatsApp Phone Number ID"
                      value={waPhoneId}
                      onChange={(e) => setWaPhoneId(e.target.value)}
                      placeholder="Meta WHATSAPP_PHONE_NUMBER_ID"
                      className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={() => void handleSaveAndTestWhatsApp()}
                      className="w-full rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                    >
                      Save &amp; Test Meta Connection
                    </button>
                  </div>
                </div>
              )}
              {configOpen && (
                <div className="rounded-lg border border-cyan-500/30 bg-slate-950/80 p-2.5 space-y-2">
                  <div className="font-semibold text-cyan-200">Plugin Configuration JSON</div>
                  <textarea
                    rows={4}
                    aria-label="Plugin Configuration JSON"
                    value={configJson}
                    onChange={(e) => setConfigJson(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-slate-900 p-2 font-mono text-[11px] text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => void handleSaveConfig()}
                    className="rounded bg-cyan-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-cyan-500"
                  >
                    Save Config
                  </button>
                </div>
              )}
              <div>
                <div className="font-semibold text-slate-300 flex items-center gap-1 mb-1">
                  <ShieldCheck className="h-3.5 w-3.5 text-cyan-400" /> Permissions
                </div>
                <ul className="list-disc pl-4 text-slate-400 space-y-0.5">
                  {selected.permissions.map((perm) => (
                    <li key={perm}>{perm}</li>
                  ))}
                </ul>
              </div>
              <div>
                <div className="font-semibold text-slate-300 mb-1">Arguments JSON</div>
                <textarea
                  rows={5}
                  value={argsJson}
                  onChange={(e) => setArgsJson(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 font-mono text-xs text-slate-100"
                />
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void handleExecute()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 font-semibold text-white hover:bg-cyan-500"
                >
                  <Play className="h-3.5 w-3.5" /> Run Plugin
                </button>
                {pendingApprovalId && (
                  <button
                    type="button"
                    onClick={() => void handleApproveAndRun()}
                    className="rounded-lg bg-amber-600 px-3 py-1.5 font-semibold text-white hover:bg-amber-500"
                  >
                    Approve & Continue
                  </button>
                )}
              </div>
              {execResult && (
                <pre className="max-h-60 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] text-emerald-200">
                  {execResult}
                </pre>
              )}
              <div className="border-t border-slate-800 pt-2 space-y-1.5">
                <div className="flex items-center justify-between text-slate-300 font-semibold">
                  <span className="inline-flex items-center gap-1">
                    <Activity className="h-3.5 w-3.5 text-cyan-400" /> Activity &amp; Errors
                  </span>
                  <span className="text-[11px] font-normal text-slate-400">
                    Runs: {selected.activity_summary?.total_runs ?? 0} · Errors: {selected.activity_summary?.error_count ?? 0}
                  </span>
                </div>
                {selected.activity_summary?.last_error && (
                  <div className="rounded border border-rose-500/30 bg-rose-950/30 px-2 py-1 text-[11px] text-rose-200">
                    Last Error: {selected.activity_summary.last_error}
                  </div>
                )}
                {(selected.recent_activity?.length ?? 0) === 0 ? (
                  <p className="text-[11px] text-slate-400">No recent plugin activity recorded.</p>
                ) : (
                  <ul className="space-y-1 max-h-36 overflow-auto">
                    {selected.recent_activity?.map((act) => (
                      <li key={act.id} className="rounded border border-slate-800 bg-slate-950/60 px-2 py-1 text-[11px]">
                        <span className="font-mono text-cyan-300">[{act.status}]</span>{" "}
                        <span className="text-slate-300">{act.summary || act.error}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
