import { Activity, Bot, CalendarClock, Play, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ManagedAgent, ScheduledTaskItem } from "../lib/types";
import { useAppStore } from "../store";

import { AutonomousOrchestratorPanel } from "../components/AutonomousOrchestratorPanel";

export function TasksPage() {
  const [tasks, setTasks] = useState<ScheduledTaskItem[]>([]);
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [schedule, setSchedule] = useState("1h");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const liveEvents = useAppStore((s) => s.liveEvents);

  const load = async () => {
    try {
      const [tRes, aRes] = await Promise.all([jarvisApi.scheduledTasks(), jarvisApi.managedAgents()]);
      setTasks(tRes.tasks);
      setAgents(aRes.agents);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed loading tasks & agents");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const createTask = async () => {
    if (!name.trim() || !prompt.trim()) return;
    setErr("");
    setMsg("");
    try {
      await jarvisApi.createScheduledTask({ name: name.trim(), prompt: prompt.trim(), schedule });
      setName("");
      setPrompt("");
      setMsg("Created scheduled task.");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed creating task");
    }
  };

  const runDue = async () => {
    setErr("");
    try {
      const res = await jarvisApi.runDueTasks();
      setMsg(`Executed ${res.task_runs.length} task(s) and ${res.agent_runs.length} agent(s).`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed running due tasks");
    }
  };

  return (
    <div className="space-y-6">
      <AutonomousOrchestratorPanel />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Task Manager & Agent Activity</h1>
          <p className="text-sm text-slate-400">
            Schedule local/autonomous tasks, trigger due runs, and inspect live agent runtime events.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void runDue()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
        >
          <Play className="h-3.5 w-3.5" /> Run Due Tasks
        </button>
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

      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
          <Plus className="h-4 w-4 text-cyan-400" /> Schedule New Task
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Task name"
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Task prompt / instruction"
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
          />
          <div className="flex gap-2">
            <input
              value={schedule}
              onChange={(e) => setSchedule(e.target.value)}
              placeholder="e.g. 1h or */15 * * * *"
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            />
            <button
              type="button"
              onClick={() => void createTask()}
              className="rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white"
            >
              Add
            </button>
          </div>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2 text-xs">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <CalendarClock className="h-4 w-4 text-cyan-400" /> Scheduled Tasks ({tasks.length})
          </div>
          {tasks.length === 0 ? (
            <p className="py-6 text-center text-slate-400">No scheduled tasks defined.</p>
          ) : (
            <div className="space-y-2">
              {tasks.map((t) => (
                <div key={t.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-100">{t.name}</span>
                    <span className="font-mono text-cyan-300">{t.schedule}</span>
                  </div>
                  <p className="mt-1 text-slate-300">{t.prompt}</p>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Bot className="h-4 w-4 text-cyan-400" /> Managed Agents & Live Activity ({agents.length})
          </div>
          {agents.length === 0 ? (
            <p className="py-4 text-slate-400">No background agents registered yet.</p>
          ) : (
            <div className="space-y-2">
              {agents.map((ag) => (
                <div key={ag.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 flex items-center justify-between">
                  <div>
                    <div className="font-semibold text-slate-100">{ag.name}</div>
                    <div className="text-[11px] text-slate-400">
                      {ag.agent_type} · {ag.model}
                    </div>
                  </div>
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] uppercase text-cyan-300">
                    {ag.status}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="border-t border-slate-800 pt-2">
            <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-300">
              <Activity className="h-3.5 w-3.5 text-cyan-400" /> Real-Time Event Feed
            </div>
            {liveEvents.length === 0 ? (
              <p className="text-slate-400">Waiting for live events...</p>
            ) : (
              <div className="max-h-40 space-y-1 overflow-y-auto">
                {liveEvents.slice(0, 12).map((ev, i) => (
                  <div key={`${ev.timestamp}-${i}`} className="font-mono text-[11px] text-slate-300">
                    <span className="text-cyan-400">{ev.event_type}</span> · {JSON.stringify(ev.payload).slice(0, 90)}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
