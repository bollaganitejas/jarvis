import { Check, Edit3, Play, PlusCircle, RefreshCw, ShieldAlert, Sparkles, ToggleLeft, ToggleRight, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { jarvisApi } from "../lib/api";
import type { PersonalSkill, SkillItem } from "../lib/types";
import { useAppStore } from "../store";

export function SkillsPage() {
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [personalSkills, setPersonalSkills] = useState<PersonalSkill[]>([]);
  const [teachInstruction, setTeachInstruction] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editTrigger, setEditTrigger] = useState("");
  const [editStepsJson, setEditStepsJson] = useState("[]");
  const [pendingApproval, setPendingApproval] = useState<{ skillId: string; approvalId: string; detail: string } | null>(null);
  const [githubUrl, setGithubUrl] = useState("");
  const [loading, setLoading] = useState(true);
  const [statusMsg, setStatusMsg] = useState("");
  const [err, setErr] = useState("");
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);

  const loadSkills = async () => {
    setLoading(true);
    setErr("");
    try {
      const [regRes, persRes] = await Promise.all([jarvisApi.skills(), jarvisApi.personalSkills()]);
      setSkills(regRes.skills);
      setPersonalSkills(persRes.skills || []);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load skills registry");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSkills();
  }, []);

  const handleTeachSkill = async (e: FormEvent) => {
    e.preventDefault();
    if (!teachInstruction.trim()) return;
    setErr("");
    setStatusMsg("");
    try {
      const created = await jarvisApi.createPersonalSkill({ instruction: teachInstruction.trim() });
      setTeachInstruction("");
      setStatusMsg(`Saved personal skill "${created.name}" for trigger "${created.trigger_phrase}".`);
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed teaching workflow skill");
    }
  };

  const handleTogglePersonal = async (sk: PersonalSkill) => {
    setErr("");
    try {
      if (sk.enabled) await jarvisApi.disablePersonalSkill(sk.id);
      else await jarvisApi.enablePersonalSkill(sk.id);
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed toggling skill");
    }
  };

  const handleSaveEdit = async (skillId: string) => {
    setErr("");
    try {
      const steps = JSON.parse(editStepsJson || "[]");
      await jarvisApi.updatePersonalSkill(skillId, { trigger_phrase: editTrigger.trim(), steps });
      setEditingId("");
      setStatusMsg("Updated personal workflow skill.");
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Invalid workflow steps JSON");
    }
  };

  const handleRunPersonal = async (skillId: string, approvedId = "") => {
    setErr("");
    setStatusMsg("");
    try {
      const res = await jarvisApi.runPersonalSkill(skillId, approvedId);
      if (res.approval_required && res.approval_id) {
        setPendingApproval({
          skillId,
          approvalId: res.approval_id,
          detail: res.detail || "Approval required before executing sensitive skill steps.",
        });
        await refreshApprovals();
        return;
      }
      setPendingApproval(null);
      if (res.ok) setStatusMsg("Personal skill workflow completed.");
      else setErr(res.error || "Personal skill execution failed.");
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed running personal skill");
    }
  };

  const handleApproveAndRun = async () => {
    if (!pendingApproval) return;
    await jarvisApi.resolveApproval(pendingApproval.approvalId, true);
    await handleRunPersonal(pendingApproval.skillId, pendingApproval.approvalId);
    await refreshApprovals();
  };

  const handleDeletePersonal = async (skillId: string) => {
    setErr("");
    try {
      await jarvisApi.deletePersonalSkill(skillId);
      setStatusMsg("Deleted personal workflow skill.");
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed deleting skill");
    }
  };

  const handleImport = async (e: FormEvent) => {
    e.preventDefault();
    const url = githubUrl.trim();
    if (!url) return;
    setErr("");
    setStatusMsg("");
    try {
      const res = await jarvisApi.importSkill({ url });
      setStatusMsg(`Imported skill "${res.imported}".`);
      setGithubUrl("");
      await loadSkills();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Skill import failed");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-cyan-100">Skills Registry</h1>
          <p className="text-sm text-slate-400">
            Inspect active local skills (`SKILL.md`, Hermes & OpenClaw schemas) or import from a verified URL.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSkills()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <form
        onSubmit={(e) => void handleImport(e)}
        className="jarvis-hud-panel flex flex-wrap items-center gap-2 rounded-2xl p-3"
      >
        <input
          value={githubUrl}
          onChange={(e) => setGithubUrl(e.target.value)}
          placeholder="Import skill URL (e.g. GitHub raw SKILL.md URL)..."
          className="min-w-60 flex-1 rounded-lg border border-cyan-500/25 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-400"
        />
        <button
          type="submit"
          disabled={!githubUrl.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
        >
          <PlusCircle className="h-3.5 w-3.5" /> Import Skill
        </button>
      </form>

      {statusMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200">
          {statusMsg}
        </div>
      )}
      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {err}
        </div>
      )}

      {pendingApproval && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          <span className="flex items-center gap-1.5">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            {pendingApproval.detail}
          </span>
          <button
            type="button"
            onClick={() => void handleApproveAndRun()}
            className="rounded-lg bg-amber-500 px-3 py-1 font-semibold text-slate-950 hover:bg-amber-400"
          >
            Approve &amp; Execute Skill
          </button>
        </div>
      )}

      {/* Personal Teachable Workflow Skills */}
      <section className="jarvis-hud-panel rounded-2xl p-4 space-y-3">
        <div>
          <h2 className="text-sm font-semibold text-cyan-200">Personal Workflow Skills</h2>
          <p className="text-xs text-slate-400">
            Teach Jarvis repeatable workflows with natural voice phrases, inspect/edit steps, and enforce approval on sensitive actions.
          </p>
        </div>

        <form onSubmit={(e) => void handleTeachSkill(e)} className="flex flex-wrap items-center gap-2">
          <input
            value={teachInstruction}
            onChange={(e) => setTeachInstruction(e.target.value)}
            placeholder="e.g. When I say prepare my development workspace, open VS Code, open my Jarvis project folder and check the backend"
            className="min-w-60 flex-1 rounded-lg border border-cyan-500/25 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-400"
          />
          <button
            type="submit"
            disabled={!teachInstruction.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
          >
            <PlusCircle className="h-3.5 w-3.5" /> Teach Skill
          </button>
        </form>

        {personalSkills.length === 0 ? (
          <p className="text-xs text-slate-400">No personal workflow skills saved yet.</p>
        ) : (
          <div className="space-y-2.5">
            {personalSkills.map((sk) => (
              <div key={sk.id} className="rounded-xl border border-cyan-500/20 bg-slate-950/60 p-3 text-xs space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2 font-semibold text-cyan-200">
                      {sk.name}
                      {sk.requires_approval && (
                        <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-300">
                          Approval Required
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-slate-400">
                      Trigger phrase: <span className="font-mono text-slate-200">&quot;{sk.trigger_phrase}&quot;</span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => void handleTogglePersonal(sk)}
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] ${
                        sk.enabled ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"
                      }`}
                    >
                      {sk.enabled ? <ToggleRight className="h-3.5 w-3.5" /> : <ToggleLeft className="h-3.5 w-3.5" />}
                      {sk.enabled ? "Enabled" : "Disabled"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (editingId === sk.id) {
                          setEditingId("");
                        } else {
                          setEditingId(sk.id);
                          setEditTrigger(sk.trigger_phrase);
                          setEditStepsJson(JSON.stringify(sk.steps, null, 2));
                        }
                      }}
                      className="inline-flex items-center gap-1 rounded border border-cyan-500/30 px-2 py-1 text-[11px] text-cyan-200"
                    >
                      <Edit3 className="h-3 w-3" /> Edit
                    </button>
                    <button
                      type="button"
                      disabled={!sk.enabled}
                      onClick={() => void handleRunPersonal(sk.id)}
                      className="inline-flex items-center gap-1 rounded bg-cyan-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                    >
                      <Play className="h-3 w-3" /> Run
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDeletePersonal(sk.id)}
                      className="inline-flex items-center gap-1 rounded border border-rose-500/30 px-2 py-1 text-[11px] text-rose-300 hover:bg-rose-500/15"
                    >
                      <Trash2 className="h-3 w-3" /> Delete
                    </button>
                  </div>
                </div>

                {editingId === sk.id ? (
                  <div className="space-y-2 border-t border-slate-800 pt-2">
                    <input
                      value={editTrigger}
                      onChange={(e) => setEditTrigger(e.target.value)}
                      placeholder="Trigger phrase"
                      className="w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                    />
                    <textarea
                      rows={4}
                      value={editStepsJson}
                      onChange={(e) => setEditStepsJson(e.target.value)}
                      className="w-full rounded border border-slate-700 bg-slate-900 p-2 font-mono text-[11px] text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={() => void handleSaveEdit(sk.id)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600 px-3 py-1 text-xs font-semibold text-white"
                    >
                      <Check className="h-3.5 w-3.5" /> Save Changes
                    </button>
                  </div>
                ) : (
                  <ol className="list-decimal pl-5 text-[11px] text-slate-300 space-y-0.5">
                    {sk.steps.map((st, idx) => (
                      <li key={idx}>
                        <span className="font-mono text-cyan-300">[{st.type}]</span> {st.label}
                        {st.requires_approval ? " (approval required)" : ""}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {loading ? (
        <div className="jarvis-hud-panel rounded-2xl p-8 text-center text-xs text-slate-400">
          Loading installed skills...
        </div>
      ) : skills.length === 0 ? (
        <div className="jarvis-hud-panel rounded-2xl p-8 text-center text-xs text-slate-400">
          No skills registered yet in your local Jarvis skills directory.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {skills.map((sk) => (
            <div key={sk.name} className="jarvis-hud-panel rounded-2xl p-4 space-y-2 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-semibold text-cyan-200">
                  <Sparkles className="h-4 w-4 text-cyan-400" />
                  {sk.name}
                </span>
                <span className="rounded border border-cyan-500/25 bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                  {sk.source_format}
                </span>
              </div>
              <p className="text-slate-300">{sk.description || "No description provided."}</p>
              {sk.capabilities.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {sk.capabilities.map((cap) => (
                    <span
                      key={cap}
                      className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                    >
                      {cap}
                    </span>
                  ))}
                </div>
              )}
              {sk.tools.length > 0 && (
                <div className="text-[11px] font-mono text-slate-400">
                  Tools: {sk.tools.join(", ")}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
