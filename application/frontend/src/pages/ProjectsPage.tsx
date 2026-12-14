import { Bot, FileSearch, FolderKanban, PlugZap, RefreshCw, Wrench } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import type { ConnectorItem, ManagedAgent, ToolItem } from "../lib/types";

export function ProjectsPage() {
  const [connectors, setConnectors] = useState<ConnectorItem[]>([]);
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const load = async () => {
    setLoading(true);
    setErr("");
    try {
      const [cRes, aRes, tRes] = await Promise.all([
        jarvisApi.connectors(),
        jarvisApi.managedAgents(),
        jarvisApi.toolsCatalog(),
      ]);
      setConnectors(cRes.connectors);
      setAgents(aRes.agents);
      setTools(tRes.tools);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load project contexts");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const configuredConnectors = connectors.filter((c) => c.configured);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-cyan-100">Projects & Workstreams</h1>
          <p className="text-sm text-slate-400">
            Active connector pipelines, autonomous research workstreams, and managed project agents.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
          <Link
            to="/research"
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            <FileSearch className="h-3.5 w-3.5" /> Deep Research
          </Link>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {err}
        </div>
      )}

      {loading ? (
        <div className="jarvis-hud-panel rounded-2xl p-8 text-center text-xs text-slate-400">
          Loading workspace workstreams...
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="jarvis-hud-panel rounded-2xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-cyan-300">
                <Bot className="h-4 w-4" /> Managed Workstreams ({agents.length})
              </h2>
              <Link to="/agents" className="text-[11px] text-cyan-400 hover:underline">
                Open Agents
              </Link>
            </div>
            {agents.length === 0 ? (
              <p className="text-xs text-slate-400">No managed project agents created yet.</p>
            ) : (
              <div className="space-y-2">
                {agents.map((ag) => (
                  <div key={ag.id} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                    <div className="flex items-center justify-between font-medium text-slate-100">
                      <span>{ag.name}</span>
                      <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 text-[10px] text-cyan-300">
                        {ag.status}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-400">
                      {ag.agent_type} · {ag.model}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="jarvis-hud-panel rounded-2xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-cyan-300">
                <PlugZap className="h-4 w-4" /> Linked Data Connectors ({configuredConnectors.length})
              </h2>
              <Link to="/knowledge" className="text-[11px] text-cyan-400 hover:underline">
                Configure
              </Link>
            </div>
            {configuredConnectors.length === 0 ? (
              <p className="text-xs text-slate-400">
                No external project connectors configured yet ({connectors.length} templates available).
              </p>
            ) : (
              <div className="space-y-2">
                {configuredConnectors.map((c) => (
                  <div key={c.id} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                    <div className="flex items-center justify-between font-medium text-slate-100">
                      <span>{c.name}</span>
                      <span className="text-[10px] text-emerald-300">{c.sync_status}</span>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-400">{c.items_synced} synced items</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="jarvis-hud-panel rounded-2xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-cyan-300">
                <Wrench className="h-4 w-4" /> Workspace Toolset ({tools.length})
              </h2>
              <Link to="/plugins" className="text-[11px] text-cyan-400 hover:underline">
                Plugins
              </Link>
            </div>
            <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
              {tools.map((t) => (
                <div key={t.name} className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                  <div className="flex items-center justify-between font-mono text-cyan-200">
                    <span className="flex items-center gap-1.5">
                      <FolderKanban className="h-3 w-3 text-cyan-400" /> {t.name}
                    </span>
                    {t.requires_approval && (
                      <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                        Guarded
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{t.description}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
