import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Download,
  FileSearch,
  FileText,
  FolderOpen,
  Globe,
  HelpCircle,
  History,
  Link2,
  Save,
  Search,
  Send,
  Trash2,
  WifiOff,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ResearchEvent, ResearchProjectItem } from "../lib/types";
import { useAppStore } from "../store";

export function ResearchPage() {
  const selectedModel = useAppStore((s) => s.selectedModel);
  const runtimeStatus = useAppStore((s) => s.runtimeStatus);
  const offlineOnly = Boolean(runtimeStatus?.offline_only);

  const [modeTab, setModeTab] = useState<"department" | "stream">("department");
  const [projects, setProjects] = useState<ResearchProjectItem[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detailTab, setDetailTab] = useState<"report" | "sources" | "facts" | "notes">("report");

  // Composer inputs
  const [topic, setTopic] = useState("");
  const [webUrlsInput, setWebUrlsInput] = useState("");
  const [localPathsInput, setLocalPathsInput] = useState("");
  const [useWeb, setUseWeb] = useState(true);
  const [creating, setCreating] = useState(false);
  const [deptErr, setDeptErr] = useState("");
  const [deptMsg, setDeptMsg] = useState("");
  const [notesDraft, setNotesDraft] = useState("");

  // Preserved live SSE hybrid-search stream state
  const [query, setQuery] = useState("");
  const [events, setEvents] = useState<ResearchEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [clarifyQuestion, setClarifyQuestion] = useState("");
  const [clarifyReply, setClarifyReply] = useState("");

  const loadProjects = useCallback(async (selectId?: string) => {
    try {
      const res = await jarvisApi.researchProjects(50);
      setProjects(res.projects);
      const nextId = selectId || (res.projects[0]?.id ?? "");
      if (nextId) {
        setActiveId(nextId);
        const match = res.projects.find((p) => p.id === nextId);
        if (match) setNotesDraft(match.notes || "");
      }
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Failed loading research history.");
    }
  }, []);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const activeProj = projects.find((p) => p.id === activeId) ?? projects[0] ?? null;

  useEffect(() => {
    if (activeProj) setNotesDraft(activeProj.notes || "");
  }, [activeProj]);

  const handleStartResearch = async () => {
    const clean = topic.trim();
    if (!clean || creating) return;
    setCreating(true);
    setDeptErr("");
    setDeptMsg("");
    try {
      const urls = webUrlsInput
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const localPaths = localPathsInput
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const created = await jarvisApi.createResearchProject({
        topic: clean,
        web_urls: urls,
        local_paths: localPaths,
        use_web: !offlineOnly && useWeb,
        run_now: true,
      });
      setTopic("");
      setWebUrlsInput("");
      setLocalPathsInput("");
      setDeptMsg(`Completed research project '${created.title}' (${created.mode} mode).`);
      await loadProjects(created.id);
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Research workflow failed.");
    } finally {
      setCreating(false);
    }
  };

  const handleSaveNotes = async () => {
    if (!activeProj) return;
    try {
      await jarvisApi.updateResearchProjectNotes(activeProj.id, { notes: notesDraft });
      setDeptMsg("Research notes saved locally.");
      await loadProjects(activeProj.id);
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Failed saving research notes.");
    }
  };

  const handleSaveKnowledge = async () => {
    if (!activeProj) return;
    try {
      await jarvisApi.saveResearchToKnowledge(activeProj.id);
      setDeptMsg("Saved structured report and summary to Jarvis Knowledge Base.");
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Failed saving to Knowledge Base.");
    }
  };

  const handleExport = async (fmt: "markdown" | "pdf" | "text" | "sources") => {
    if (!activeProj) return;
    try {
      const blob = await jarvisApi.exportResearchBlob(activeProj.id, fmt);
      const url = URL.createObjectURL(blob);
      const ext = fmt === "markdown" ? "md" : fmt === "text" ? "txt" : fmt === "sources" ? "json" : "pdf";
      const a = document.createElement("a");
      a.href = url;
      a.download = `${activeProj.id}.${ext}`;
      a.click();
      URL.revokeObjectURL(url);
      setDeptMsg(`Exported research report as ${ext.toUpperCase()}.`);
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Failed exporting research report.");
    }
  };

  const handleDeleteProject = async (id: string) => {
    try {
      await jarvisApi.deleteResearchProject(id);
      setDeptMsg("Research project removed from history.");
      await loadProjects();
    } catch (e) {
      setDeptErr(e instanceof Error ? e.message : "Failed deleting project.");
    }
  };

  const runResearchStream = async (clarificationAnswer = "") => {
    const clean = query.trim();
    if (!clean || running) return;
    setRunning(true);
    setError("");
    setClarifyQuestion("");
    if (!clarificationAnswer) setEvents([]);

    try {
      await jarvisApi.streamResearch(
        { query: clean, model: selectedModel, clarification_answer: clarificationAnswer },
        (ev) => {
          setEvents((prev) => [...prev, ev]);
          if (ev.type === "clarify_call" && ev.question) {
            setClarifyQuestion(ev.question);
          } else if (ev.type === "error" && ev.message) {
            setError(ev.message);
          }
        }
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Research stream failed");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="jarvis-hud-panel flex flex-wrap items-center justify-between gap-3 rounded-2xl p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <BookOpen className="h-5 w-5 text-cyan-400" />
            <h1 className="text-lg font-bold text-cyan-100">JARVIS Research Department</h1>
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] uppercase ${
                offlineOnly
                  ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
                  : "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
              }`}
            >
              {offlineOnly ? <WifiOff className="h-3 w-3" /> : <Globe className="h-3 w-3" />}
              {offlineOnly ? "Offline Local Docs Mode" : "Online + Local Hybrid Mode"}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Dedicated research planning, local &amp; cited web synthesis, multi-source comparisons, and Markdown/PDF reports (isolated from Jarvis Security).
          </p>
        </div>

        <div className="flex gap-2 text-xs">
          <button
            type="button"
            onClick={() => setModeTab("department")}
            className={`rounded-xl border px-3 py-1.5 font-semibold ${
              modeTab === "department"
                ? "border-cyan-400 bg-cyan-500/20 text-cyan-100"
                : "border-slate-800 bg-slate-900 text-slate-400"
            }`}
          >
            Research Projects &amp; Reports
          </button>
          <button
            type="button"
            onClick={() => setModeTab("stream")}
            className={`rounded-xl border px-3 py-1.5 font-semibold ${
              modeTab === "stream"
                ? "border-cyan-400 bg-cyan-500/20 text-cyan-100"
                : "border-slate-800 bg-slate-900 text-slate-400"
            }`}
          >
            Deep Search Stream
          </button>
        </div>
      </div>

      {modeTab === "department" ? (
        <div className="grid gap-4 lg:grid-cols-12">
          {/* Left Rail: New Research & History */}
          <aside className="space-y-4 lg:col-span-4">
            <div className="jarvis-hud-panel rounded-2xl p-4 space-y-3 text-xs">
              <div className="font-semibold uppercase tracking-wider text-cyan-300">
                New Research Topic
              </div>
              <input
                aria-label="Research topic"
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleStartResearch();
                }}
                placeholder="e.g. Local quantized LLM memory optimization on 8 GB Windows hosts"
                className="w-full rounded-xl border border-cyan-500/25 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-400 focus:outline-none"
              />
              <textarea
                rows={2}
                value={webUrlsInput}
                onChange={(e) => setWebUrlsInput(e.target.value)}
                placeholder="Optional reference URLs (one per line or comma-separated)..."
                disabled={offlineOnly}
                className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 placeholder:text-slate-500 disabled:opacity-50"
              />
              <input
                value={localPathsInput}
                onChange={(e) => setLocalPathsInput(e.target.value)}
                placeholder="Optional authorized local PDF/Markdown path(s)..."
                className="w-full rounded-xl border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 placeholder:text-slate-500"
              />
              <label className="flex items-center justify-between text-[11px] text-slate-300">
                <span>Discover public web sources when online</span>
                <input
                  type="checkbox"
                  checked={!offlineOnly && useWeb}
                  disabled={offlineOnly}
                  onChange={(e) => setUseWeb(e.target.checked)}
                />
              </label>
              <button
                type="button"
                disabled={creating || !topic.trim()}
                onClick={() => void handleStartResearch()}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-4 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                <FileSearch className="h-4 w-4" />
                {creating ? "Investigating & Synthesizing..." : "Start Research & Generate Report"}
              </button>
              {deptMsg && (
                <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] text-emerald-200">
                  {deptMsg}
                </div>
              )}
              {deptErr && (
                <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
                  {deptErr}
                </div>
              )}
            </div>

            <div className="jarvis-hud-panel rounded-2xl p-4 space-y-2 text-xs">
              <div className="flex items-center gap-2 font-semibold uppercase tracking-wider text-cyan-300">
                <History className="h-4 w-4" /> Saved Research History ({projects.length})
              </div>
              <div className="max-h-96 space-y-1.5 overflow-auto">
                {projects.length === 0 ? (
                  <p className="text-slate-400">No saved research projects yet.</p>
                ) : (
                  projects.map((p) => (
                    <div
                      key={p.id}
                      className={`flex items-start justify-between gap-2 rounded-xl border p-2.5 ${
                        activeProj?.id === p.id
                          ? "border-cyan-400/60 bg-cyan-500/15"
                          : "border-slate-800 bg-slate-950/60 hover:border-cyan-500/30"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setActiveId(p.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="truncate font-semibold text-slate-100">{p.title}</div>
                        <div className="mt-0.5 flex items-center gap-2 font-mono text-[10px] text-slate-400">
                          <span className="uppercase">{p.mode}</span>
                          <span>· {p.sources.length} source(s)</span>
                        </div>
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete project ${p.title}`}
                        onClick={() => void handleDeleteProject(p.id)}
                        className="rounded p-1 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </aside>

          {/* Main Project Workspace */}
          <section className="jarvis-hud-panel rounded-2xl p-5 lg:col-span-8 space-y-4">
            {!activeProj ? (
              <div className="py-16 text-center text-xs text-slate-400">
                Start a topic on the left to plan, verify sources, compare perspectives, and generate a Markdown or PDF report.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-cyan-500/15 pb-3">
                  <div>
                    <h2 className="text-base font-bold text-white">{activeProj.title}</h2>
                    <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                      {activeProj.topic} · Model: {activeProj.model_used || "local"} · Mode:{" "}
                      <span className="uppercase text-cyan-300">{activeProj.mode}</span>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 text-xs">
                    <button
                      type="button"
                      onClick={() => void handleExport("markdown")}
                      className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 text-[11px] text-cyan-200 hover:bg-cyan-500/20"
                    >
                      <Download className="h-3 w-3" /> Markdown
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleExport("pdf")}
                      className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 text-[11px] text-cyan-200 hover:bg-cyan-500/20"
                    >
                      <FileText className="h-3 w-3" /> PDF
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleExport("text")}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
                    >
                      Summary .txt
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleSaveKnowledge()}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1 text-[11px] text-emerald-200 hover:bg-emerald-500/25"
                    >
                      <Save className="h-3 w-3" /> Save to KB
                    </button>
                  </div>
                </div>

                {/* Research Plan Strip */}
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  {activeProj.plan.map((st) => (
                    <div key={st.id} className="rounded-xl border border-slate-800 bg-slate-950/60 p-2.5 text-[11px]">
                      <div className="font-semibold text-cyan-200 truncate">{st.title}</div>
                      <div className="mt-0.5 font-mono text-[10px] uppercase text-slate-400">{st.status}</div>
                    </div>
                  ))}
                </div>

                <div className="flex flex-wrap gap-2 text-xs">
                  {(
                    [
                      ["report", "Structured Report"],
                      ["sources", `Citations (${activeProj.sources.length})`],
                      ["facts", `Facts & Comparison (${activeProj.facts.length})`],
                      ["notes", "Research Notes"],
                    ] as const
                  ).map(([k, lbl]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setDetailTab(k)}
                      className={`rounded-lg border px-3 py-1 font-medium ${
                        detailTab === k
                          ? "border-cyan-400 bg-cyan-500/15 text-cyan-200"
                          : "border-slate-800 bg-slate-950/60 text-slate-400"
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>

                {detailTab === "report" && (
                  <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap rounded-xl border border-slate-800 bg-slate-950/80 p-4 text-xs leading-relaxed text-slate-200">
                    {activeProj.report_markdown || activeProj.summary_text}
                  </pre>
                )}

                {detailTab === "sources" && (
                  <div className="space-y-2 text-xs">
                    {activeProj.sources.length === 0 ? (
                      <p className="text-slate-400">No local documents or external URLs collected yet.</p>
                    ) : (
                      activeProj.sources.map((s) => (
                        <div key={s.id} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-1">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-cyan-200">
                              [{s.id}] {s.title}
                            </span>
                            <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] uppercase text-slate-300">
                              {s.source_type}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 font-mono text-[11px] text-slate-400 break-all">
                            {s.url ? <Link2 className="h-3 w-3 shrink-0" /> : <FolderOpen className="h-3 w-3 shrink-0" />}
                            <span>{s.url || s.location || "local knowledge base"}</span>
                          </div>
                          <p className="text-slate-300">{s.excerpt}</p>
                          <div className="font-mono text-[10px] text-slate-500">Retrieved: {s.retrieved_at}</div>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {detailTab === "facts" && (
                  <div className="space-y-3 text-xs">
                    <div className="space-y-2">
                      <h3 className="font-semibold text-emerald-300">Grounded Facts</h3>
                      {activeProj.facts.map((f, idx) => (
                        <div key={idx} className="rounded-lg border border-emerald-500/25 bg-emerald-500/5 p-2.5">
                          <span className="text-slate-100">{f.claim}</span>{" "}
                          <span className="font-mono text-[10px] text-cyan-300">[{f.citations.join(", ")}]</span>
                        </div>
                      ))}
                    </div>
                    {activeProj.comparisons.length > 0 && (
                      <div className="space-y-2">
                        <h3 className="font-semibold text-cyan-300">Multi-Source Comparison</h3>
                        {activeProj.comparisons.map((c, idx) => (
                          <div key={idx} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-1">
                            <div className="font-semibold text-slate-200">{c.topic}</div>
                            <div className="text-emerald-300/90">Agree: {c.agree}</div>
                            <div className="text-amber-300/90">Differences: {c.differences}</div>
                          </div>
                        ))}
                      </div>
                    )}
                    {activeProj.uncertain_claims.length > 0 && (
                      <div className="space-y-1.5">
                        <h3 className="flex items-center gap-1.5 font-semibold text-amber-300">
                          <AlertCircle className="h-3.5 w-3.5" /> Uncertain Claims &amp; Verification Gaps
                        </h3>
                        {activeProj.uncertain_claims.map((u, idx) => (
                          <div key={idx} className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-amber-200">
                            {u}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {detailTab === "notes" && (
                  <div className="space-y-2 text-xs">
                    <textarea
                      rows={8}
                      aria-label="Research project notes"
                      value={notesDraft}
                      onChange={(e) => setNotesDraft(e.target.value)}
                      placeholder="Add personal observations, methodology notes, or follow-up questions..."
                      className="w-full rounded-xl border border-cyan-500/25 bg-slate-950 p-3 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => void handleSaveNotes()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
                    >
                      <Save className="h-3.5 w-3.5" /> Save Research Notes
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      ) : (
        /* Preserved Deep Research Hybrid-Search SSE Stream Tab */
        <div className="space-y-4">
          <div className="flex gap-2 rounded-2xl border border-slate-800 bg-slate-900/70 p-3">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void runResearchStream();
              }}
              placeholder="Ask a cross-source research question (e.g. Q3 revenue changes and key risks)..."
              className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
            />
            <button
              type="button"
              disabled={running || !query.trim()}
              onClick={() => void runResearchStream()}
              className="inline-flex items-center gap-2 rounded-xl bg-cyan-500 px-4 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-40"
            >
              <FileSearch className="h-4 w-4" />
              <span>{running ? "Researching..." : "Investigate"}</span>
            </button>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          {clarifyQuestion && (
            <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
                <HelpCircle className="h-4 w-4" /> Clarification Needed
              </div>
              <p className="text-sm text-slate-200">{clarifyQuestion}</p>
              <div className="flex gap-2">
                <input
                  value={clarifyReply}
                  onChange={(e) => setClarifyReply(e.target.value)}
                  placeholder="Provide clarification to resume research..."
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                />
                <button
                  type="button"
                  onClick={() => void runResearchStream(clarifyReply)}
                  className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950"
                >
                  <Send className="h-3.5 w-3.5" /> Resume
                </button>
              </div>
            </div>
          )}

          <div className="space-y-3">
            {events.length === 0 && !running && (
              <div className="rounded-2xl border border-dashed border-slate-800 p-10 text-center text-xs text-slate-400">
                Enter a question above to trace live hybrid search hops, retrieved chunks, and cited synthesis.
              </div>
            )}

            {events.map((ev, idx) => {
              if (ev.type === "search_call") {
                return (
                  <div
                    key={idx}
                    className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-2.5 text-xs text-cyan-300"
                  >
                    <Search className="h-3.5 w-3.5" />
                    <span>Searching knowledge index:</span>
                    <span className="font-mono text-slate-100">{ev.query}</span>
                  </div>
                );
              }
              if (ev.type === "search_result") {
                return (
                  <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                    <div className="mb-2 flex items-center gap-2 font-semibold text-slate-300">
                      <BookOpen className="h-3.5 w-3.5 text-emerald-400" />
                      Retrieved {ev.count ?? 0} evidence chunk(s)
                    </div>
                    <div className="space-y-2">
                      {(ev.hits ?? []).slice(0, 4).map((h, i) => (
                        <div key={i} className="rounded-lg border border-slate-800/80 bg-slate-900/60 p-2">
                          <div className="font-medium text-cyan-200">
                            [{i + 1}] {h.title || h.source || "Document"}
                          </div>
                          <p className="mt-0.5 line-clamp-3 text-slate-400">{h.content}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              }
              if (ev.type === "final_answer") {
                return (
                  <div
                    key={idx}
                    className="rounded-2xl border border-emerald-500/40 bg-slate-900/90 p-5 space-y-3"
                  >
                    <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-emerald-400">
                      <CheckCircle2 className="h-4 w-4" /> Cited Research Synthesis
                    </div>
                    <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-100">
                      {ev.content}
                    </div>
                  </div>
                );
              }
              return null;
            })}
          </div>
        </div>
      )}
    </div>
  );
}
