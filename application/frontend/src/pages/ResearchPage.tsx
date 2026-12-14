import { BookOpen, CheckCircle2, FileSearch, HelpCircle, Search, Send } from "lucide-react";
import { useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ResearchEvent } from "../lib/types";
import { useAppStore } from "../store";

export function ResearchPage() {
  const selectedModel = useAppStore((s) => s.selectedModel);
  const [query, setQuery] = useState("");
  const [events, setEvents] = useState<ResearchEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [clarifyQuestion, setClarifyQuestion] = useState("");
  const [clarifyReply, setClarifyReply] = useState("");

  const runResearch = async (clarificationAnswer = "") => {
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
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl font-bold text-white">Deep Research Workspace</h1>
        <p className="text-xs text-slate-400">
          Multi-step evidence retrieval across your synced knowledge base with interactive clarification.
        </p>
      </div>

      <div className="flex gap-2 rounded-2xl border border-slate-800 bg-slate-900/70 p-3">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void runResearch();
          }}
          placeholder="Ask a cross-source research question (e.g. Q3 revenue changes and key risks)..."
          className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
        />
        <button
          type="button"
          disabled={running || !query.trim()}
          onClick={() => void runResearch()}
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
              onClick={() => void runResearch(clarifyReply)}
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
                {(ev.citations ?? []).length > 0 && (
                  <div className="border-t border-slate-800 pt-2 text-[11px] text-slate-400">
                    Sources referenced: {(ev.citations ?? []).length} retrieved chunk(s).
                  </div>
                )}
              </div>
            );
          }
          return null;
        })}
      </div>
    </div>
  );
}
