import { PlusCircle, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { jarvisApi } from "../lib/api";
import type { SkillItem } from "../lib/types";

export function SkillsPage() {
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [githubUrl, setGithubUrl] = useState("");
  const [loading, setLoading] = useState(true);
  const [statusMsg, setStatusMsg] = useState("");
  const [err, setErr] = useState("");

  const loadSkills = async () => {
    setLoading(true);
    setErr("");
    try {
      const res = await jarvisApi.skills();
      setSkills(res.skills);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load skills registry");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSkills();
  }, []);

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
