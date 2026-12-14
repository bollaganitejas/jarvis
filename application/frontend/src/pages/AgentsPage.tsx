import { Bot, Cpu, Layers, Pause, Play, Plus, RotateCcw, Send, Shield, Users, Wrench, X } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type {
  CollaborationRun,
  ManagedAgent,
  ModelItem,
  SpecialistAgentItem,
  ToolItem,
} from "../lib/types";

const SPECIALIST_CATEGORIES = ["all", "core", "research", "development", "knowledge", "system", "security"];

export function AgentsPage() {
  const [tab, setTab] = useState<"specialists" | "collaborate" | "managed">("specialists");
  const [specialists, setSpecialists] = useState<SpecialistAgentItem[]>([]);
  const [models, setModels] = useState<ModelItem[]>([]);
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [selectedSpecialistId, setSelectedSpecialistId] = useState<string | null>(null);
  const [editModel, setEditModel] = useState("");

  const [collabGoal, setCollabGoal] = useState(
    "Analyze my Python project and explain its architecture."
  );
  const [collabWorkflow, setCollabWorkflow] = useState("auto");
  const [collabBusy, setCollabBusy] = useState(false);
  const [collabRuns, setCollabRuns] = useState<CollaborationRun[]>([]);

  // Managed Agents state preserved
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [toolsCatalog, setToolsCatalog] = useState<ToolItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [agentMessages, setAgentMessages] = useState<Array<Record<string, unknown>>>([]);
  const [agentTasks, setAgentTasks] = useState<Array<Record<string, unknown>>>([]);
  const [checkpoints, setCheckpoints] = useState<Array<Record<string, unknown>>>([]);
  const [msgInput, setMsgInput] = useState("");
  const [wizardOpen, setWizardOpen] = useState(false);

  const [newName, setNewName] = useState("");
  const [newType, setNewType] = useState("native_react");
  const [newSchedule, setNewSchedule] = useState("manual");
  const [newTools, setNewTools] = useState<string[]>(["calculator", "memory_search"]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadAll = async () => {
    try {
      const [spRes, agRes, toolRes, modRes, runRes] = await Promise.all([
        jarvisApi.specialists().catch(() => ({ specialists: [] as SpecialistAgentItem[], total: 0, categories: {} })),
        jarvisApi.managedAgents(),
        jarvisApi.toolsCatalog().catch(() => ({ tools: [] as ToolItem[] })),
        jarvisApi.models().catch(() => ({ data: [] as ModelItem[] })),
        jarvisApi.collaborations().catch(() => ({ runs: [] as CollaborationRun[] })),
      ]);
      setSpecialists(spRes.specialists);
      setAgents(agRes.agents);
      setToolsCatalog(toolRes.tools);
      setModels(modRes.data);
      setCollabRuns(runRes.runs);
      if (!selectedSpecialistId && spRes.specialists.length > 0) {
        setSelectedSpecialistId(spRes.specialists[0].id);
        setEditModel(spRes.specialists[0].preferred_model);
      }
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
    void loadAll();
  }, []);

  const handleSaveSpecialistModel = async (agentId: string) => {
    setErr("");
    setMsg("");
    try {
      const updated = await jarvisApi.updateSpecialistAssignment(agentId, { model: editModel.trim() });
      setSpecialists((prev) => prev.map((s) => (s.id === agentId ? updated : s)));
      setMsg(`Assigned '${updated.preferred_model}' (${updated.preferred_provider}) to ${updated.name}.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed updating specialist assignment");
    }
  };

  const handleRunCollaboration = async () => {
    if (!collabGoal.trim()) return;
    setCollabBusy(true);
    setErr("");
    setMsg("");
    try {
      const res = await jarvisApi.runCollaboration({
        goal: collabGoal.trim(),
        workflow: collabWorkflow,
        max_parallel: 2,
        use_cache: true,
      });
      setCollabRuns((prev) => [res, ...prev.filter((r) => r.run_id !== res.run_id)]);
      setMsg(`Collaboration completed (${res.metrics.agent_calls} agent call(s), ${res.metrics.duration_ms} ms).`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Collaboration failed");
    } finally {
      setCollabBusy(false);
    }
  };

  const handleAction = async (id: string, action: "pause" | "resume" | "recover" | "run") => {
    try {
      await jarvisApi.agentAction(id, action);
      await loadAll();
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
      await loadAll();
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
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Send failed");
    }
  };

  const filteredSpecialists = specialists.filter(
    (s) => categoryFilter === "all" || s.category === categoryFilter
  );
  const selectedSpec = specialists.find((s) => s.id === selectedSpecialistId) ?? null;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Specialist Agents & Multi-Agent Intelligence</h1>
          <p className="text-xs text-slate-400">
            29 specialist agents sharing the unified 4-provider model router, controlled handoffs & managed workers.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-xl border border-slate-800 bg-slate-900/90 p-1 text-xs">
            <button
              type="button"
              onClick={() => setTab("specialists")}
              className={`rounded-lg px-2.5 py-1 font-medium ${
                tab === "specialists" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400"
              }`}
            >
              Specialists ({specialists.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("collaborate")}
              className={`rounded-lg px-2.5 py-1 font-medium ${
                tab === "collaborate" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400"
              }`}
            >
              Collaborate
            </button>
            <button
              type="button"
              onClick={() => setTab("managed")}
              className={`rounded-lg px-2.5 py-1 font-medium ${
                tab === "managed" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400"
              }`}
            >
              Managed Workers ({agents.length})
            </button>
          </div>
          <button
            type="button"
            onClick={() => setWizardOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950"
          >
            <Plus className="h-4 w-4" /> Launch Agent
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-200">
          {msg}
        </div>
      )}
      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      {tab === "specialists" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-1.5">
            {SPECIALIST_CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategoryFilter(cat)}
                className={`rounded-lg border px-2.5 py-1 text-xs capitalize ${
                  categoryFilter === cat
                    ? "border-cyan-500/60 bg-cyan-500/15 text-cyan-200"
                    : "border-slate-800 bg-slate-900/70 text-slate-400"
                }`}
              >
                {cat}
              </button>
            ))}
          </div>

          <div className="grid gap-5 lg:grid-cols-12">
            <div className="max-h-[560px] space-y-2.5 overflow-y-auto pr-1 lg:col-span-7">
              {filteredSpecialists.map((sp) => (
                <div
                  key={sp.id}
                  onClick={() => {
                    setSelectedSpecialistId(sp.id);
                    setEditModel(sp.preferred_model);
                  }}
                  className={`cursor-pointer rounded-xl border p-3.5 transition ${
                    selectedSpecialistId === sp.id
                      ? "border-cyan-500/60 bg-slate-900"
                      : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2 text-sm font-semibold text-white">
                        <Users className="h-3.5 w-3.5 text-cyan-400" />
                        {sp.name}
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] capitalize text-cyan-300">
                          {sp.category}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs text-slate-400">{sp.description}</p>
                    </div>
                    <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                      {sp.execution_status}
                    </span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-300">
                    <span className="rounded bg-slate-950 px-2 py-0.5 text-cyan-300">
                      {sp.preferred_provider}: {sp.preferred_model}
                    </span>
                    <span className="text-slate-500">route: {sp.task_route}</span>
                    <span className="ml-auto text-slate-500">{sp.allowed_tools.length} tool(s)</span>
                  </div>
                </div>
              ))}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 lg:col-span-5">
              {!selectedSpec ? (
                <div className="py-12 text-center text-xs text-slate-400">
                  Select any specialist agent to configure its provider/model and inspect permissions.
                </div>
              ) : (
                <div className="space-y-4 text-xs">
                  <div>
                    <h2 className="text-base font-semibold text-white">{selectedSpec.name}</h2>
                    <div className="text-[11px] text-cyan-300">
                      {selectedSpec.role} · ID: <span className="font-mono">{selectedSpec.id}</span>
                    </div>
                    <p className="mt-2 text-slate-300">{selectedSpec.instructions}</p>
                  </div>

                  <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-200">
                      <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                      Model Assignment (Shared Router)
                    </div>
                    <select
                      value={editModel}
                      onChange={(e) => setEditModel(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] text-slate-100"
                    >
                      {!models.some((m) => m.id === editModel) && editModel && (
                        <option value={editModel}>{editModel}</option>
                      )}
                      {models.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.owned_by}: {m.display_name || m.id}
                        </option>
                      ))}
                    </select>
                    <div className="text-[11px] text-slate-400">
                      Fallbacks: <span className="font-mono">{selectedSpec.fallback_models.join(" → ")}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleSaveSpecialistModel(selectedSpec.id)}
                      className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
                    >
                      Save Assignment
                    </button>
                  </div>

                  <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-200">
                      <Shield className="h-3.5 w-3.5 text-cyan-400" />
                      Permitted Tools & Safety Policy
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {selectedSpec.allowed_tools.map((t) => (
                        <span key={t} className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-200">
                          {t}
                        </span>
                      ))}
                    </div>
                    <div className="text-[11px] text-slate-400">
                      Central ToolExecutor enforced · Offline capable:{" "}
                      {selectedSpec.permissions.offline_capable ? "Yes" : "Requires Online"}
                    </div>
                  </div>

                  {selectedSpec.task_history.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="font-semibold text-slate-300">Recent Specialist History</div>
                      {selectedSpec.task_history.slice(-3).map((h, i) => (
                        <div key={i} className="rounded-lg border border-slate-800 bg-slate-950 p-2 text-[11px]">
                          <div className="font-medium text-slate-200">{h.goal}</div>
                          <div className="font-mono text-[10px] text-slate-400">
                            {h.provider_used}:{h.model_used} · {h.duration_ms}ms · {h.status}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === "collaborate" && (
        <div className="space-y-4">
          <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Layers className="h-4 w-4 text-cyan-400" />
              Multi-Agent Collaboration Runner
            </div>
            <div className="grid gap-3 md:grid-cols-4">
              <input
                value={collabGoal}
                onChange={(e) => setCollabGoal(e.target.value)}
                placeholder="Describe a project analysis or research goal..."
                className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white md:col-span-2"
              />
              <select
                value={collabWorkflow}
                onChange={(e) => setCollabWorkflow(e.target.value)}
                className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              >
                <option value="auto">Auto Select Minimal Workflow</option>
                <option value="project_analysis">Project & Architecture Analysis</option>
                <option value="research_report">Research & Verification Report</option>
                <option value="security_audit">Security Analysis & Validation</option>
              </select>
              <button
                type="button"
                disabled={collabBusy}
                onClick={() => void handleRunCollaboration()}
                className="rounded-xl bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {collabBusy ? "Collaborating..." : "Run Collaboration"}
              </button>
            </div>
          </div>

          {collabRuns.map((run) => (
            <div key={run.run_id} className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/75 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-white">{run.goal}</div>
                <div className="flex flex-wrap gap-2 font-mono text-[11px] text-cyan-300">
                  <span>{run.metrics.agent_calls} agents</span>
                  <span>· {run.metrics.model_calls} calls</span>
                  <span>· {run.metrics.duration_ms}ms</span>
                  <span>· {run.metrics.tokens_consumed} tok</span>
                  {run.cache_hit && <span className="text-emerald-300">· Cache Hit</span>}
                </div>
              </div>
              <div className="grid gap-2 md:grid-cols-2">
                {run.handoffs.map((h, idx) => (
                  <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950/70 p-2.5">
                    <div className="flex items-center justify-between text-[11px] font-semibold text-cyan-200">
                      <span>
                        {idx + 1}. {h.agent_name}
                      </span>
                      <span className="font-mono text-[10px] text-slate-400">
                        {h.provider_used}:{h.model_used} ({h.duration_ms}ms)
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-3 text-[11px] text-slate-300">{h.content}</p>
                  </div>
                ))}
              </div>
              {run.final_output && (
                <div className="rounded-xl border border-cyan-500/30 bg-cyan-950/20 p-3 text-slate-100 whitespace-pre-wrap">
                  {run.final_output}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "managed" && (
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
      )}

      {wizardOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-lg space-y-4 overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5">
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
