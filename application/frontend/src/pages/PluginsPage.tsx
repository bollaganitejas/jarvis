import { Play, Plus, Puzzle, ShieldCheck, ToggleLeft, ToggleRight, Trash2, Wifi, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { PluginItem } from "../lib/types";
import { useAppStore } from "../store";

export function PluginsPage() {
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [filter, setFilter] = useState<"all" | "offline" | "online">("all");
  const [selected, setSelected] = useState<PluginItem | null>(null);
  const [argsJson, setArgsJson] = useState("{}");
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
      } else if (selected) {
        setSelected(res.plugins.find((p) => p.id === selected.id) ?? null);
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
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Plugin execution failed");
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
          <h1 className="text-xl font-semibold text-slate-100">Plugin Marketplace</h1>
          <p className="text-sm text-slate-400">
            Least-privilege extensible capabilities with offline readiness badges, JSON schemas, and audit enforcement.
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
              <div className="text-sm font-semibold text-slate-100">{selected.name}</div>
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
            </>
          )}
        </div>
      </div>
    </div>
  );
}
