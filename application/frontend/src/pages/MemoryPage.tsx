import { Calendar, Network, Plus, Search, Trash2, UserCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";

export function MemoryPage() {
  const [query, setQuery] = useState("");
  const [person, setPerson] = useState("");
  const [chronological, setChronological] = useState(false);
  const [hits, setHits] = useState<Array<Record<string, unknown>>>([]);
  const [facts, setFacts] = useState<Array<Record<string, unknown>>>([]);
  const [graph, setGraph] = useState<{
    entities: Array<Record<string, unknown>>;
    relations: Array<Record<string, unknown>>;
  }>({ entities: [], relations: [] });

  const [newFact, setNewFact] = useState("");
  const [newCategory, setNewCategory] = useState("preference");
  const [err, setErr] = useState("");

  const loadInitial = async () => {
    try {
      const [fRes, gRes, sRes] = await Promise.all([
        jarvisApi.facts(),
        jarvisApi.memoryGraph(),
        jarvisApi.memorySearch({ q: "" }),
      ]);
      setFacts(fRes.facts);
      setGraph(gRes);
      setHits(sRes.hits);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load memory state");
    }
  };

  useEffect(() => {
    void loadInitial();
  }, []);

  const handleSearch = async () => {
    setErr("");
    try {
      const res = await jarvisApi.memorySearch({
        q: query,
        person,
        chronological,
      });
      setHits(res.hits);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Search failed");
    }
  };

  const handleAddFact = async () => {
    if (!newFact.trim()) return;
    try {
      await jarvisApi.addFact(newFact, newCategory, "trusted");
      setNewFact("");
      await loadInitial();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to add fact");
    }
  };

  const handleDeleteFact = async (id: string) => {
    try {
      await jarvisApi.deleteFact(id);
      await loadInitial();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Delete failed");
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-white">Memory, User Facts & Knowledge Graph</h1>
        <p className="text-xs text-slate-400">
          Hybrid BM25 + vector search with calendar chronology mode, trusted user facts, and graph edges.
        </p>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-800 bg-slate-900/70 p-3">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void handleSearch();
          }}
          placeholder="Search memories & synced corpus..."
          className="min-w-48 flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
        />
        <input
          value={person}
          onChange={(e) => setPerson(e.target.value)}
          placeholder="Filter by author/person..."
          className="w-44 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
        />
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-700 px-3 py-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={chronological}
            onChange={(e) => setChronological(e.target.checked)}
          />
          <Calendar className="h-3.5 w-3.5 text-cyan-400" /> Chronological
        </label>
        <button
          type="button"
          onClick={() => void handleSearch()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950"
        >
          <Search className="h-3.5 w-3.5" /> Search
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-7">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Search Results ({hits.length})
          </h2>
          {hits.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 p-8 text-center text-xs text-slate-400">
              No memory hits matched. Sync a connector or upload a document in Data Sources.
            </div>
          ) : (
            hits.map((h, i) => (
              <div key={i} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-cyan-300">
                    {String(h.title || h.source || "Chunk")}
                  </span>
                  <span className="font-mono text-[10px] text-slate-500">
                    {String(h.source)} • {String(h.timestamp || "")}
                  </span>
                </div>
                <p className="mt-1.5 text-slate-200 leading-relaxed">{String(h.content)}</p>
              </div>
            ))
          )}
        </div>

        <div className="space-y-5 lg:col-span-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <UserCheck className="h-4 w-4 text-emerald-400" /> Trusted User Facts ({facts.length})
            </div>
            <div className="flex gap-2">
              <input
                value={newFact}
                onChange={(e) => setNewFact(e.target.value)}
                placeholder="Add verified preference or fact..."
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
              />
              <select
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2 text-xs text-slate-200"
              >
                <option value="preference">preference</option>
                <option value="project">project</option>
                <option value="bio">bio</option>
              </select>
              <button
                type="button"
                onClick={() => void handleAddFact()}
                className="rounded-lg bg-emerald-500 p-1.5 text-slate-950"
              >
                <Plus className="h-4 w-4" />
              </button>
            </div>
            <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
              {facts.map((f) => (
                <div
                  key={String(f.id)}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
                >
                  <div>
                    <div className="text-slate-100">{String(f.fact)}</div>
                    <div className="text-[10px] text-slate-500">
                      {String(f.category)} • {String(f.trust)}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDeleteFact(String(f.id))}
                    className="text-slate-500 hover:text-rose-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-2 text-xs">
            <div className="flex items-center gap-2 font-semibold uppercase tracking-wider text-slate-300">
              <Network className="h-4 w-4 text-cyan-400" /> Knowledge Graph ({graph.entities.length} entities,{" "}
              {graph.relations.length} edges)
            </div>
            {graph.entities.length === 0 ? (
              <p className="text-slate-500">No entities indexed yet.</p>
            ) : (
              <div className="max-h-48 space-y-1 overflow-y-auto">
                {graph.entities.slice(0, 15).map((e, i) => (
                  <div
                    key={i}
                    className="flex justify-between rounded bg-slate-950/60 px-2.5 py-1.5 text-[11px]"
                  >
                    <span className="font-medium text-cyan-200">{String(e.name)}</span>
                    <span className="text-slate-500">{String(e.entity_type)}</span>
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
