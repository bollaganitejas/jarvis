import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Cpu,
  OctagonAlert,
  Pause,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Wrench,
  XCircle,
} from "lucide-react";
import { jarvisApi } from "../lib/api";
import type { AutonomousTask, AutonomousTaskStatus, OrchestratorControls } from "../lib/types";

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: "", label: "All" },
  { value: "pending", label: "Pending" },
  { value: "planning", label: "Planning" },
  { value: "running", label: "Running" },
  { value: "waiting_for_approval", label: "Waiting Approval" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
];

const AGENT_OPTIONS = [
  { value: "", label: "Auto-select Agent" },
  { value: "native_react", label: "Native ReAct" },
  { value: "claude_code", label: "Coding Agent" },
  { value: "deep_research", label: "Deep Research" },
  { value: "orchestrator", label: "Orchestrator" },
  { value: "rlm", label: "RLM Sandbox" },
  { value: "morning_digest", label: "Morning Digest" },
  { value: "simple", label: "Simple Assistant" },
];

function statusStyle(status: AutonomousTaskStatus): string {
  switch (status) {
    case "completed":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "running":
    case "planning":
      return "border-cyan-500/40 bg-cyan-500/15 text-cyan-300";
    case "waiting_for_approval":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    case "failed":
      return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    case "cancelled":
      return "border-slate-500/40 bg-slate-500/15 text-slate-300";
    default:
      return "border-blue-500/30 bg-blue-500/10 text-blue-300";
  }
}

export function AutonomousOrchestratorPanel() {
  const [tasks, setTasks] = useState<AutonomousTask[]>([]);
  const [controls, setControls] = useState<OrchestratorControls | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [goal, setGoal] = useState("");
  const [preferredAgent, setPreferredAgent] = useState("");
  const [maxRetries, setMaxRetries] = useState(1);
  const [requireApproval, setRequireApproval] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [expandedId, setExpandedId] = useState<string>("");

  const loadData = useCallback(async () => {
    try {
      const res = await jarvisApi.orchestratorTasks(statusFilter || undefined);
      setTasks(res.tasks || []);
      setControls(res.controls || null);
      if (res.tasks?.length) {
        const firstId = res.tasks[0].id;
        setExpandedId((prev) => prev || firstId);
      }
      setError("");
    } catch (err) {
      setError((err as Error).message || "Failed to load autonomous tasks");
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateGoal = async (autoRun: boolean) => {
    if (!goal.trim()) return;
    setBusy(true);
    setError("");
    try {
      const created = await jarvisApi.createAutonomousTask({
        goal: goal.trim(),
        preferred_agent: preferredAgent,
        max_retries: maxRetries,
        require_approval: requireApproval,
        auto_run: autoRun,
      });
      setGoal("");
      setExpandedId(created.id);
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleControl = async (
    action: "global_pause" | "global_resume" | "emergency_stop" | "reset_emergency_stop"
  ) => {
    setBusy(true);
    setError("");
    try {
      const updated = await jarvisApi.orchestratorControls({
        action,
        reason: action === "emergency_stop" ? "Emergency stop clicked in Task Manager" : "",
      });
      setControls(updated);
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleTaskAction = async (fn: () => Promise<AutonomousTask>) => {
    setBusy(true);
    setError("");
    try {
      const updated = await fn();
      setExpandedId(updated.id);
      await loadData();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const isHalted = Boolean(controls?.emergency_stop);
  const isPaused = Boolean(controls?.global_paused);

  return (
    <section
      aria-label="Autonomous Goal Orchestrator"
      className="rounded-2xl border border-cyan-500/25 bg-[var(--j-surface-elevated)] p-5 shadow-lg shadow-cyan-950/20"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-cyan-500/15 pb-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-[var(--j-text)]">
              Autonomous Task Orchestrator
            </h2>
            <p className="text-xs text-[var(--j-text-muted)]">
              Goal decomposition, verified step execution &amp; human approval checkpoints ·{" "}
              {controls?.sequential_mode !== false
                ? `Sequential Mode (Max ${controls?.max_concurrent_tasks ?? 1} on 8 GB RAM)`
                : `Concurrency Limit: ${controls?.max_concurrent_tasks}`}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleControl(isPaused ? "global_resume" : "global_pause")}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              isPaused
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
                : "border-amber-500/40 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25"
            }`}
          >
            {isPaused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            {isPaused ? "Resume Orchestrator" : "Global Pause"}
          </button>

          {!isHalted ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleControl("emergency_stop")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/50 bg-rose-600/20 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-600/35"
            >
              <OctagonAlert className="h-3.5 w-3.5" />
              Emergency Stop All
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleControl("reset_emergency_stop")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reset Emergency Stop
            </button>
          )}
        </div>
      </div>

      {isHalted && (
        <div
          role="alert"
          className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-rose-500/50 bg-rose-950/40 px-4 py-2.5 text-xs text-rose-200"
        >
          <span className="flex items-center gap-2 font-semibold">
            <OctagonAlert className="h-4 w-4 text-rose-400" />
            ORCHESTRATOR EMERGENCY STOP ACTIVE: {controls?.emergency_reason || "Halted by user"}
          </span>
        </div>
      )}

      {isPaused && !isHalted && (
        <div className="mt-3 rounded-xl border border-amber-500/40 bg-amber-950/30 px-4 py-2 text-xs text-amber-200">
          Global pause enabled — pending tasks will not start until resumed.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-2 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {/* Goal Submission Form */}
      <div className="mt-4 grid gap-3 rounded-xl border border-cyan-500/15 bg-slate-950/45 p-3.5">
        <div className="flex flex-col gap-2 md:flex-row">
          <input
            type="text"
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="Describe a goal for Jarvis to decompose, verify, and execute..."
            className="flex-1 rounded-lg border border-cyan-500/25 bg-slate-900/80 px-3 py-2 text-sm text-[var(--j-text)] placeholder:text-slate-400 focus:border-cyan-400 focus:outline-none"
          />
          <select
            aria-label="Preferred Agent"
            value={preferredAgent}
            onChange={(e) => setPreferredAgent(e.target.value)}
            className="rounded-lg border border-cyan-500/25 bg-slate-900/80 px-3 py-2 text-xs text-[var(--j-text)]"
          >
            {AGENT_OPTIONS.map((opt) => (
              <option key={opt.value || "auto"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Max Retries"
            value={maxRetries}
            onChange={(e) => setMaxRetries(Number(e.target.value))}
            className="rounded-lg border border-cyan-500/25 bg-slate-900/80 px-3 py-2 text-xs text-[var(--j-text)]"
          >
            <option value={0}>0 retries</option>
            <option value={1}>1 retry</option>
            <option value={2}>2 retries</option>
            <option value={3}>3 retries</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--j-text-muted)]">
            <input
              type="checkbox"
              checked={requireApproval}
              onChange={(e) => setRequireApproval(e.target.checked)}
              className="rounded border-cyan-500/40 bg-slate-900"
            />
            Require approval checkpoint before executing
          </label>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy || !goal.trim() || isHalted}
              onClick={() => void handleCreateGoal(false)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Plan Only
            </button>
            <button
              type="button"
              disabled={busy || !goal.trim() || isHalted || isPaused}
              onClick={() => void handleCreateGoal(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              Plan &amp; Execute
            </button>
          </div>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="mt-4 flex flex-wrap gap-1.5">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.value || "all"}
            type="button"
            onClick={() => setStatusFilter(f.value)}
            className={`rounded-full border px-2.5 py-1 text-xs transition ${
              statusFilter === f.value
                ? "border-cyan-400 bg-cyan-500/20 text-cyan-200"
                : "border-cyan-500/15 bg-slate-900/40 text-[var(--j-text-muted)] hover:border-cyan-500/35"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Autonomous Tasks & History */}
      <div className="mt-4 space-y-3">
        {tasks.length === 0 ? (
          <p className="rounded-xl border border-dashed border-cyan-500/20 p-4 text-center text-xs text-[var(--j-text-muted)]">
            No autonomous tasks matching filter. Submit a goal above to plan and run permitted work.
          </p>
        ) : (
          tasks.map((task) => {
            const expanded = expandedId === task.id;
            const cancellable =
              task.status === "pending" ||
              task.status === "planning" ||
              task.status === "running" ||
              task.status === "waiting_for_approval";
            return (
              <div
                key={task.id}
                className="rounded-xl border border-cyan-500/20 bg-slate-950/50 p-3.5 transition hover:border-cyan-400/35"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setExpandedId(expanded ? "" : task.id)}
                    className="flex-1 text-left"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium uppercase ${statusStyle(
                          task.status
                        )}`}
                      >
                        {task.status.replace(/_/g, " ")}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">{task.id}</span>
                      <span className="text-sm font-medium text-[var(--j-text)]">{task.goal}</span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px] text-[var(--j-text-muted)]">
                      <span className="inline-flex items-center gap-1">
                        <Bot className="h-3 w-3 text-cyan-400" />
                        {task.selected_agent}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Cpu className="h-3 w-3 text-cyan-400" />
                        {task.selected_model}
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Wrench className="h-3 w-3 text-cyan-400" />
                        {task.selected_tools.slice(0, 4).join(", ") || "none"}
                      </span>
                      <span>
                        Steps: {task.completed_steps}/{task.total_steps} ({task.progress}%)
                      </span>
                      {task.retries_used > 0 && <span>Retries used: {task.retries_used}</span>}
                    </div>
                  </button>

                  <div className="flex flex-wrap items-center gap-1.5">
                    {task.status === "pending" && (
                      <button
                        type="button"
                        disabled={busy || isHalted || isPaused}
                        onClick={() =>
                          void handleTaskAction(() => jarvisApi.runAutonomousTask(task.id))
                        }
                        className="inline-flex items-center gap-1 rounded-lg bg-cyan-500/20 px-2.5 py-1 text-xs font-medium text-cyan-200 hover:bg-cyan-500/30 disabled:opacity-50"
                      >
                        <Play className="h-3 w-3" />
                        Run
                      </button>
                    )}
                    {cancellable && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void handleTaskAction(() =>
                            jarvisApi.cancelAutonomousTask(task.id, "Cancelled from Task Manager")
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/20"
                      >
                        <XCircle className="h-3 w-3" />
                        Cancel
                      </button>
                    )}
                  </div>
                </div>

                {/* Progress Bar */}
                <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full transition-all ${
                      task.status === "failed"
                        ? "bg-rose-500"
                        : task.status === "completed"
                        ? "bg-emerald-400"
                        : "bg-cyan-400"
                    }`}
                    style={{ width: `${Math.max(4, Math.min(100, task.progress))}%` }}
                  />
                </div>

                {/* Approval Checkpoint Banner */}
                {task.status === "waiting_for_approval" && (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                    <span className="flex items-center gap-1.5">
                      <ShieldAlert className="h-4 w-4 text-amber-400" />
                      Waiting for Approval Checkpoint ({task.approval_id || "pending"})
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={busy || isHalted}
                        onClick={() =>
                          void handleTaskAction(() =>
                            jarvisApi.approveAutonomousTask(task.id, true, "Approved in UI")
                          )
                        }
                        className="rounded-md bg-emerald-500 px-2.5 py-1 font-semibold text-slate-950 hover:bg-emerald-400"
                      >
                        Approve &amp; Resume
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void handleTaskAction(() =>
                            jarvisApi.approveAutonomousTask(task.id, false, "Denied in UI")
                          )
                        }
                        className="rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-rose-200 hover:bg-rose-500/25"
                      >
                        Deny
                      </button>
                    </div>
                  </div>
                )}

                {expanded && (
                  <div className="mt-3 space-y-3 border-t border-cyan-500/15 pt-3 text-xs">
                    {task.plan?.summary && (
                      <p className="text-[var(--j-text-muted)]">{task.plan.summary}</p>
                    )}

                    {/* Step Breakdown */}
                    <div className="space-y-1.5">
                      {task.steps.map((s) => (
                        <div
                          key={s.id}
                          className="rounded-lg border border-cyan-500/15 bg-slate-900/60 p-2"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-medium text-[var(--j-text)]">
                              {s.step_index + 1}. {s.title}
                              {s.requires_approval ? " [Approval Gate]" : ""}
                            </span>
                            <span className="text-[11px] text-[var(--j-text-muted)]">
                              {s.status} {s.verified ? "· Verified" : ""}{" "}
                              {s.attempt > 0 ? `· Attempt ${s.attempt}` : ""}
                            </span>
                          </div>
                          {s.output && (
                            <p className="mt-1 whitespace-pre-wrap text-[11px] text-slate-300">
                              {s.output}
                            </p>
                          )}
                          {s.error && <p className="mt-1 text-[11px] text-rose-300">{s.error}</p>}
                        </div>
                      ))}
                    </div>

                    {/* Completion Summary & Verified Result */}
                    {task.completion_summary && (
                      <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-2.5">
                        <div className="flex items-center gap-1.5 font-semibold text-emerald-300">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Verified Completion Summary
                        </div>
                        <p className="mt-1 text-slate-200">{task.completion_summary}</p>
                        {task.result && (
                          <pre className="mt-2 max-h-40 overflow-auto rounded bg-slate-950/70 p-2 text-[11px] text-cyan-100">
                            {task.result}
                          </pre>
                        )}
                      </div>
                    )}

                    {/* Recorded Errors */}
                    {task.errors.length > 0 && (
                      <div className="rounded-lg border border-rose-500/30 bg-rose-950/20 p-2.5 text-rose-200">
                        <div className="font-semibold">Recorded Errors</div>
                        <ul className="mt-1 list-disc pl-4 text-[11px]">
                          {task.errors.map((e, i) => (
                            <li key={`${e.step_id}-${i}`}>
                              [{e.step_id}] {e.error}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-4 text-[11px] text-slate-400">
                      <span>Created: {task.created_at}</span>
                      {task.started_at && <span>Started: {task.started_at}</span>}
                      {task.completed_at && <span>Completed: {task.completed_at}</span>}
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
