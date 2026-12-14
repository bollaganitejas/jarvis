import { Bot, Pause, Play, Plus, RotateCcw, Send, Wrench, X } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ManagedAgent, ToolItem } from "../lib/types";

export function AgentsPage() {
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [toolsCatalog, setToolsCatalog] = useState<ToolItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [agentMessages, setAgentMessages] = useState<Array<Record<string, unknown>>>([]);
  const [agentTasks, setAgentTasks] = useState<Array<Record<string, unknown>>>([]);
  const [checkpoints, setCheckpoints] = useState<Array<Record<string, unknown>>>([]);
  const [msgInput, setMsgInput] = useState("");
  const [wizardOpen, setWizardOpen] = useState(false);

  // Launch Wizard form state
  const [newName, setNewName] = useState("");
  const [newType, setNewType] = useState("native_react");
  const [newSchedule, setNewSchedule] = useState("manual");
  const [newTools, setNewTools] = useState<string[]>(["calculator", "memory_search"]);
  const [err, setErr] = useState("");

  const loadList = async () => {
    try {
      const [agRes, toolRes] = await Promise.all([jarvisApi.managedAgents(), jarvisApi.toolsCatalog()]);
      setAgents(agRes.agents);
      setToolsCatalog(toolRes.tools);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load agents");
    }
  };

  const loadDetail = async (id: string) => {
    setSelectedId(id);
    try {
      const [st, tk, ms] = await Promise.all([
        jarvisApi.agentState(id),
        jarvisApi.agentTasks(id),
        jarvisApi.agentMessages(id),
      ]);
      setCheckpoints(st.checkpoints);
      setAgentTasks(tk.tasks);
      setAgentMessages(ms.messages);
    } catch {
      /* ignore detail load errors */
    }
  };

  useEffect(() => {
    void loadList();
  }, []);

  const handleAction = async (id: string, action: "pause" | "resume" | "recover" | "run") => {
    try {
      await jarvisApi.agentAction(id, action);
      await loadList();
      if (selectedId === id) await loadDetail(id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Action failed");
    }
  };

  const handleLaunch = async () => {
    if (!newName.trim()) return;
    try {
      const created = await jarvisApi.createManagedAgent({
        name: newName,
        agent_type: newType,
        schedule_type: newSchedule,
        tools: newTools,
      });
      setWizardOpen(false);
      setNewName("");
      await loadList();
      await loadDetail(created.id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Create failed");
    }
  };

  const handleSendAgentMsg = async () => {
    if (!selectedId || !msgInput.trim()) return;
    try {
      await jarvisApi.sendAgentMessage(selectedId, msgInput);
      setMsgInput("");
      await loadDetail(selectedId);
      await loadList();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Send failed");
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Managed Agents & Launch Wizard</h1>
          <p className="text-xs text-slate-400">
            Persistent autonomous workers with pause/resume/recover lifecycle & dynamic tool selection.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setWizardOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950"
        >
          <Plus className="h-4 w-4" /> Launch Agent
        </button>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-5">
          {agents.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 p-8 text-center text-xs text-slate-400">
              No managed agents yet. Click Launch Agent to create a persistent worker.
            </div>
          ) : (
            agents.map((ag) => (
              <div
                key={ag.id}
                onClick={() => void loadDetail(ag.id)}
                className={`cursor-pointer rounded-2xl border p-4 transition ${
                  selectedId === ag.id
                    ? "border-cyan-500/50 bg-slate-900"
                    : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Bot className="h-4 w-4 text-cyan-400" />
                    <span className="font-semibold text-white">{ag.name}</span>
                  </div>
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-300">
                    {ag.status}
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-slate-400">
                  {ag.agent_type} • {ag.model} • {ag.tools.length} tool(s)
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5" onClick={(e) => e.stopPropagation()}>
                  <button
                    type="button"
                    onClick={() => void handleAction(ag.id, "run")}
                    className="inline-flex items-center gap-1 rounded bg-cyan-500/20 px-2 py-1 text-[11px] text-cyan-300 hover:bg-cyan-500/30"
                  >
                    <Play className="h-3 w-3" /> Tick
                  </button>
                  {ag.status === "paused" ? (
                    <button
                      type="button"
                      onClick={() => void handleAction(ag.id, "resume")}
                      className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-1 text-[11px] text-emerald-300"
                    >
                      <Play className="h-3 w-3" /> Resume
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void handleAction(ag.id, "pause")}
                      className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-2 py-1 text-[11px] text-amber-300"
                    >
                      <Pause className="h-3 w-3" /> Pause
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleAction(ag.id, "recover")}
                    className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 text-[11px] text-slate-300"
                  >
                    <RotateCcw className="h-3 w-3" /> Recover
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 lg:col-span-7">
          {!selectedId ? (
            <div className="py-16 text-center text-xs text-slate-400">
              Select a managed agent to inspect live checkpoints, tasks, and interactive messages.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between border-b border-slate-800 pb-2 text-xs text-slate-400">
                <span>Checkpoints: {checkpoints.length}</span>
                <span>Tasks: {agentTasks.length}</span>
              </div>

              <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                {agentMessages.map((m, idx) => (
                  <div
                    key={idx}
                    className={`rounded-xl p-2.5 text-xs ${
                      m.direction === "inbound"
                        ? "border border-cyan-500/20 bg-cyan-950/20 text-cyan-100"
                        : "border border-slate-800 bg-slate-950/70 text-slate-200"
                    }`}
                  >
                    <span className="font-mono text-[10px] uppercase text-slate-500">
                      {String(m.direction)} ({String(m.status)})
                    </span>
                    <div className="mt-1 whitespace-pre-wrap">{String(m.content)}</div>
                  </div>
                ))}
              </div>

              <div className="flex gap-2">
                <input
                  value={msgInput}
                  onChange={(e) => setMsgInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void handleSendAgentMsg();
                  }}
                  placeholder="Send task/instruction to agent and trigger tick..."
                  className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
                <button
                  type="button"
                  onClick={() => void handleSendAgentMsg()}
                  className="inline-flex items-center gap-1 rounded-xl bg-cyan-500 px-3 text-xs font-semibold text-slate-950"
                >
                  <Send className="h-3.5 w-3.5" /> Run
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {wizardOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Launch Managed Agent</h3>
              <button type="button" onClick={() => setWizardOpen(false)} className="text-slate-400">
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-300">Agent Name</label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g. Daily Inbox Triage"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-300">Architecture</label>
                  <select
                    value={newType}
                    onChange={(e) => setNewType(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-white"
                  >
                    <option value="native_react">native_react</option>
                    <option value="simple">simple</option>
                    <option value="deep_research">deep_research</option>
                    <option value="orchestrator">orchestrator</option>
                    <option value="proactive">proactive</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-300">Schedule Mode</label>
                  <select
                    value={newSchedule}
                    onChange={(e) => setNewSchedule(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-white"
                  >
                    <option value="manual">Manual trigger</option>
                    <option value="interval">Interval</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1.5 flex items-center gap-1.5 font-medium text-slate-300">
                  <Wrench className="h-3.5 w-3.5 text-cyan-400" /> Tools Catalog ({toolsCatalog.length})
                </label>
                <div className="max-h-44 space-y-1 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-2">
                  {toolsCatalog.map((t) => {
                    const checked = newTools.includes(t.name);
                    return (
                      <label
                        key={t.name}
                        className="flex cursor-pointer items-center justify-between rounded px-2 py-1 hover:bg-slate-900"
                      >
                        <div className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              setNewTools((prev) =>
                                e.target.checked ? [...prev, t.name] : prev.filter((x) => x !== t.name)
                              );
                            }}
                          />
                          <span className="font-mono text-slate-200">{t.name}</span>
                        </div>
                        <span className="text-[10px] text-slate-500">{t.category}</span>
                      </label>
                    );
                  })}
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setWizardOpen(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleLaunch()}
                disabled={!newName.trim()}
                className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Create Agent
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
