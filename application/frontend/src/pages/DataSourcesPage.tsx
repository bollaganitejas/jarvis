import {
  Bookmark,
  Brain,
  CheckCircle2,
  Copy,
  Database,
  ExternalLink,
  FileText,
  FileUp,
  Folder,
  FolderSync,
  Globe,
  Link2,
  Pencil,
  Plug,
  RefreshCw,
  Search,
  Sparkles,
  StickyNote,
  Tag,
  Trash2,
  WifiOff,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type {
  BookmarkItem,
  ConnectorItem,
  IndexedDirectoryItem,
  IndexedDocumentItem,
  KnowledgeOverview,
  KnowledgeSearchResponse,
  PersonalMemoryItem,
} from "../lib/types";
import { formatBytes } from "../lib/utils";

type KbTab = "overview" | "bookmarks" | "memories" | "documents" | "connectors";

const MEMORY_CATS = [
  "note",
  "fact",
  "preference",
  "project",
  "project_knowledge",
  "instruction",
  "research",
  "conversation_context",
];

function bookmarkBadge(status: string) {
  switch (status) {
    case "content_indexed":
      return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    case "metadata_retrieved":
      return "border-cyan-500/40 bg-cyan-500/15 text-cyan-300";
    case "retrieval_failed":
      return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    case "outdated":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    default:
      return "border-slate-700 bg-slate-800/80 text-slate-300";
  }
}

export function DataSourcesPage() {
  const [tab, setTab] = useState<KbTab>("overview");
  const [overview, setOverview] = useState<KnowledgeOverview | null>(null);
  const [bookmarks, setBookmarks] = useState<BookmarkItem[]>([]);
  const [memories, setMemories] = useState<PersonalMemoryItem[]>([]);
  const [documents, setDocuments] = useState<IndexedDocumentItem[]>([]);
  const [directories, setDirectories] = useState<IndexedDirectoryItem[]>([]);
  const [connectors, setConnectors] = useState<ConnectorItem[]>([]);
  const [files, setFiles] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [statusMsg, setStatusMsg] = useState("");
  const [errMsg, setErrMsg] = useState("");

  // Search & multi-filter state
  const [searchQuery, setSearchQuery] = useState("");
  const [filterCollection, setFilterCollection] = useState("");
  const [filterTag, setFilterTag] = useState("");
  const [filterProject, setFilterProject] = useState("");
  const [filterDomain, setFilterDomain] = useState("");
  const [searchResult, setSearchResult] = useState<KnowledgeSearchResponse | null>(null);
  const [sortBookmarks, setSortBookmarks] = useState<"saved_at" | "updated">("saved_at");

  // Bookmark creation, preview & edit state
  const [bmUrl, setBmUrl] = useState("");
  const [bmTitle, setBmTitle] = useState("");
  const [bmCollection, setBmCollection] = useState("general");
  const [bmProject, setBmProject] = useState("");
  const [bmTags, setBmTags] = useState("");
  const [bmNotes, setBmNotes] = useState("");
  const [bmFetch, setBmFetch] = useState(false);
  const [selectedBm, setSelectedBm] = useState<BookmarkItem | null>(null);
  const [editingBm, setEditingBm] = useState<BookmarkItem | null>(null);
  const [editBmTitle, setEditBmTitle] = useState("");
  const [editBmCollection, setEditBmCollection] = useState("");
  const [editBmProject, setEditBmProject] = useState("");
  const [editBmTags, setEditBmTags] = useState("");
  const [editBmNotes, setEditBmNotes] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [importRaw, setImportRaw] = useState("");
  const [importAuthorized, setImportAuthorized] = useState(false);

  // Personal Memory form & filter state
  const [memCategoryFilter, setMemCategoryFilter] = useState("");
  const [memCat, setMemCat] = useState("note");
  const [memTitle, setMemTitle] = useState("");
  const [memProject, setMemProject] = useState("");
  const [memTags, setMemTags] = useState("");
  const [memContent, setMemContent] = useState("");
  const [memRequireApproval, setMemRequireApproval] = useState(false);
  const [editingMem, setEditingMem] = useState<PersonalMemoryItem | null>(null);
  const [editMemTitle, setEditMemTitle] = useState("");
  const [editMemCategory, setEditMemCategory] = useState("note");
  const [editMemProject, setEditMemProject] = useState("");
  const [editMemTags, setEditMemTags] = useState("");
  const [editMemContent, setEditMemContent] = useState("");

  // Folder indexer + upload + paste + connector wizard
  const [dirPath, setDirPath] = useState("");
  const [dirProject, setDirProject] = useState("");
  const [dirApproved, setDirApproved] = useState(false);
  const [pasteTitle, setPasteTitle] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [wizardTarget, setWizardTarget] = useState<ConnectorItem | null>(null);
  const [wizardConfig, setWizardConfig] = useState<Record<string, string>>({});
  const [wizardToken, setWizardToken] = useState("");

  const loadAll = async () => {
    setLoading(true);
    try {
      const [ovRes, bmRes, memRes, docRes, dirRes, catRes, upRes] = await Promise.allSettled([
        jarvisApi.knowledgeOverview(),
        jarvisApi.knowledgeBookmarks({
          domain: filterDomain || undefined,
          collection: filterCollection || undefined,
          tag: filterTag || undefined,
          project: filterProject || undefined,
          sort_by: sortBookmarks,
        }),
        jarvisApi.knowledgeMemories({
          category: memCategoryFilter || undefined,
          project: filterProject || undefined,
        }),
        jarvisApi.knowledgeDocuments(),
        jarvisApi.knowledgeDirectories(),
        jarvisApi.connectorsCatalog(),
        jarvisApi.uploadedFiles(),
      ]);
      if (ovRes.status === "fulfilled" && ovRes.value) setOverview(ovRes.value);
      if (bmRes.status === "fulfilled" && bmRes.value) setBookmarks(bmRes.value.bookmarks);
      if (memRes.status === "fulfilled" && memRes.value) setMemories(memRes.value.memories);
      if (docRes.status === "fulfilled" && docRes.value) setDocuments(docRes.value.documents);
      if (dirRes.status === "fulfilled" && dirRes.value) setDirectories(dirRes.value.directories);
      if (catRes.status === "fulfilled" && catRes.value) setConnectors(catRes.value.connectors);
      if (upRes.status === "fulfilled" && upRes.value) setFiles(upRes.value.files);
      setErrMsg("");
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to load Knowledge Base");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterCollection, filterTag, filterProject, filterDomain, memCategoryFilter, sortBookmarks]);

  const handleGlobalSearch = async (askMode = false) => {
    setErrMsg("");
    try {
      const res =
        askMode && searchQuery.trim()
          ? await jarvisApi.knowledgeAsk(searchQuery)
          : await jarvisApi.knowledgeSearch({
              q: searchQuery,
              domain: filterDomain || undefined,
              collection: filterCollection || undefined,
              tag: filterTag || undefined,
              project: filterProject || undefined,
            });
      setSearchResult(res);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Search failed");
    }
  };

  const handleSaveBookmark = async () => {
    if (!bmUrl.trim()) return;
    setErrMsg("");
    try {
      const tags = bmTags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const res = await jarvisApi.saveBookmark({
        url: bmUrl.trim(),
        title: bmTitle.trim(),
        collection: bmCollection.trim() || "general",
        project: bmProject.trim(),
        tags,
        user_notes: bmNotes.trim(),
        fetch: bmFetch,
      });
      if (res.duplicate) {
        setStatusMsg(`Duplicate URL already stored (${res.bookmark.original_url}).`);
      } else if (res.offline_skipped) {
        setStatusMsg(`Saved bookmark offline (${res.bookmark.original_url}); web fetch deferred cleanly.`);
      } else {
        setStatusMsg(`Saved hyperlink ${res.bookmark.original_url} [${res.bookmark.status}].`);
      }
      setBmUrl("");
      setBmTitle("");
      setBmTags("");
      setBmNotes("");
      setSelectedBm(res.bookmark);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to save hyperlink");
    }
  };

  const handleOpenBookmark = async (bm: BookmarkItem) => {
    try {
      const updated = await jarvisApi.updateBookmark(bm.id, { mark_visited: true });
      setBookmarks((prev) => prev.map((x) => (x.id === bm.id ? updated : x)));
      if (selectedBm?.id === bm.id) setSelectedBm(updated);
    } catch {
      // Non-fatal if mark_visited fails while opening original link
    }
    window.open(bm.original_url, "_blank", "noopener,noreferrer");
  };

  const handleCopyUrl = async (url: string) => {
    try {
      await navigator.clipboard?.writeText(url);
      setStatusMsg(`Copied exact original URL: ${url}`);
    } catch {
      setStatusMsg(`Original URL: ${url}`);
    }
  };

  const startEditBookmark = (bm: BookmarkItem) => {
    setEditingBm(bm);
    setEditBmTitle(bm.title);
    setEditBmCollection(bm.collection);
    setEditBmProject(bm.project);
    setEditBmTags(bm.tags.join(", "));
    setEditBmNotes(bm.user_notes);
  };

  const handleUpdateBookmark = async () => {
    if (!editingBm) return;
    setErrMsg("");
    try {
      const updated = await jarvisApi.updateBookmark(editingBm.id, {
        title: editBmTitle,
        collection: editBmCollection || "general",
        project: editBmProject,
        tags: editBmTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        user_notes: editBmNotes,
      });
      setEditingBm(null);
      setSelectedBm(updated);
      setStatusMsg(`Updated bookmark '${updated.title}'.`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to update bookmark");
    }
  };

  const handleRefreshBookmark = async (bm: BookmarkItem, markOutdated = false) => {
    setErrMsg("");
    try {
      const refreshed = await jarvisApi.refreshBookmark(bm.id, markOutdated);
      setSelectedBm(refreshed);
      setStatusMsg(
        markOutdated
          ? `Marked '${refreshed.title}' as outdated.`
          : `Refreshed '${refreshed.title}' -> status: ${refreshed.status}.`
      );
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Refresh unavailable");
    }
  };

  const handleDeleteBookmark = async (bm: BookmarkItem) => {
    setErrMsg("");
    try {
      await jarvisApi.deleteBookmark(bm.id);
      if (selectedBm?.id === bm.id) setSelectedBm(null);
      setStatusMsg(`Deleted bookmark '${bm.title}' and purged search index entries.`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Delete failed");
    }
  };

  const handleImportBookmarks = async () => {
    setErrMsg("");
    try {
      const res = await jarvisApi.importBookmarks({
        raw_content: importRaw,
        collection: bmCollection || "imported",
        project: bmProject,
        authorized: importAuthorized,
      });
      setStatusMsg(
        `Imported ${res.imported} bookmark(s), skipped ${res.duplicates} duplicate(s), rejected ${res.rejected_unsafe} unsafe URL(s).`
      );
      setImportOpen(false);
      setImportRaw("");
      setImportAuthorized(false);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Bookmark import failed");
    }
  };

  const handleExportBookmarks = async (fmt: "json" | "html") => {
    try {
      const text = await jarvisApi.exportBookmarks(fmt);
      const blob = new Blob([text], { type: fmt === "html" ? "text/html" : "application/json" });
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = `jarvis-bookmarks.${fmt}`;
      a.click();
      URL.revokeObjectURL(href);
      setStatusMsg(`Exported ${bookmarks.length} bookmark(s) as ${fmt.toUpperCase()}.`);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Export failed");
    }
  };

  const handleCreateMemory = async () => {
    if (!memContent.trim()) return;
    setErrMsg("");
    try {
      const created = await jarvisApi.createKnowledgeMemory({
        content: memContent.trim(),
        category: memCat,
        title: memTitle.trim(),
        project: memProject.trim(),
        tags: memTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        require_approval: memRequireApproval,
      });
      setStatusMsg(
        created.approved
          ? `Saved & indexed personal ${created.category} (${created.id}).`
          : `Saved pending approval (${created.id}); approve to index.`
      );
      setMemTitle("");
      setMemContent("");
      setMemTags("");
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to save memory");
    }
  };

  const handleApproveMemory = async (id: string) => {
    try {
      await jarvisApi.approveKnowledgeMemory(id);
      setStatusMsg(`Approved & indexed memory ${id}.`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Approval failed");
    }
  };

  const startEditMemory = (m: PersonalMemoryItem) => {
    setEditingMem(m);
    setEditMemTitle(m.title);
    setEditMemCategory(m.category);
    setEditMemProject(m.project);
    setEditMemTags(m.tags.join(", "));
    setEditMemContent(m.content);
  };

  const handleUpdateMemory = async () => {
    if (!editingMem || !editMemContent.trim()) return;
    setErrMsg("");
    try {
      const updated = await jarvisApi.updateKnowledgeMemory(editingMem.id, {
        title: editMemTitle,
        category: editMemCategory,
        project: editMemProject,
        tags: editMemTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        content: editMemContent.trim(),
      });
      setEditingMem(null);
      setStatusMsg(`Updated & reindexed memory '${updated.title || updated.id}'.`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Memory update failed");
    }
  };

  const handleDeleteMemory = async (id: string) => {
    try {
      await jarvisApi.deleteKnowledgeMemory(id);
      setStatusMsg(`Deleted memory ${id} and purged search index chunks.`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Delete failed");
    }
  };

  const handleIndexDirectory = async () => {
    if (!dirPath.trim()) return;
    setErrMsg("");
    try {
      const res = await jarvisApi.indexKnowledgeDirectory({
        path: dirPath.trim(),
        project: dirProject.trim(),
        approved: dirApproved,
      });
      setStatusMsg(
        `Folder indexed (${String(res.indexed ?? 0)} new/updated, ${String(res.unchanged ?? 0)} unchanged).`
      );
      setDirPath("");
      setDirApproved(false);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Directory indexing failed");
    }
  };

  const handleDeleteDocument = async (docId: string) => {
    try {
      const res = await jarvisApi.deleteKnowledgeDocument(docId);
      setStatusMsg(`Deleted document '${docId}' (${res.chunks_removed} chunk(s) removed).`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Document delete failed");
    }
  };

  const handleUpload = async (fileList: FileList | null) => {
    if (!fileList?.length) return;
    setErrMsg("");
    try {
      for (const f of Array.from(fileList)) {
        const res = await jarvisApi.uploadFile(f);
        setStatusMsg(`Ingested ${f.name} (${String(res.chunks_written ?? 0)} chunks).`);
      }
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Upload failed");
    }
  };

  const handlePaste = async () => {
    if (!pasteText.trim()) return;
    try {
      const res = await jarvisApi.pasteNote(pasteTitle || "Quick Note", pasteText);
      setStatusMsg(`Saved pasted note (${String(res.chunks_written ?? 0)} chunks).`);
      setPasteTitle("");
      setPasteText("");
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Paste failed");
    }
  };

  const handleSaveWizard = async () => {
    if (!wizardTarget) return;
    setErrMsg("");
    try {
      await jarvisApi.connectConnector(wizardTarget.id, {
        config: wizardConfig,
        tokens: wizardToken ? { access_token: wizardToken } : {},
      });
      const syncRes = await jarvisApi.syncConnector(wizardTarget.id, wizardConfig);
      setStatusMsg(
        `Configured & synced ${wizardTarget.name}: ${String(syncRes.ingested ?? 0)} new item(s).`
      );
      setWizardTarget(null);
      setWizardConfig({});
      setWizardToken("");
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Connector setup failed");
    }
  };

  const handleSyncOne = async (c: ConnectorItem) => {
    setErrMsg("");
    try {
      const res = await jarvisApi.syncConnector(c.id);
      setStatusMsg(`${c.name}: ${String(res.status)} (${String(res.ingested ?? 0)} ingested).`);
      await loadAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Sync failed");
    }
  };

  const onlineNow = Boolean(overview?.online && !overview?.offline_only);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header + Local/Online availability */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-white">
            Knowledge Base &amp; Hyperlink Engine
          </h1>
          <p className="text-xs text-slate-400">
            Local-first personal memory, approved document library, bookmark intelligence &amp;{" "}
            {connectors.length} connectors
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-medium ${
              onlineNow
                ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                : "border-amber-500/40 bg-amber-500/15 text-amber-200"
            }`}
          >
            {onlineNow ? <Globe className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
            {overview?.offline_only
              ? "Offline Mode (Local Index Only)"
              : onlineNow
                ? "Online (Local Search + Web Indexing)"
                : "Offline Fallback (Local Search Ready)"}
          </span>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {/* Global Hybrid Search & Filters */}
      <div className="rounded-2xl border border-cyan-500/25 bg-slate-900/70 p-4 space-y-3 shadow-[0_0_24px_rgba(34,211,238,0.06)]">
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-cyan-400" />
            <input
              aria-label="Global Knowledge Search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleGlobalSearch(false);
              }}
              placeholder="Search local memories, hyperlinks, docs, code, tags — or ask Jarvis..."
              className="w-full rounded-xl border border-slate-700 bg-slate-950/90 py-2 pl-9 pr-3 text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <button
            type="button"
            onClick={() => void handleGlobalSearch(false)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400"
          >
            <Search className="h-3.5 w-3.5" /> Search Local Index
          </button>
          <button
            type="button"
            onClick={() => void handleGlobalSearch(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/40 bg-cyan-500/10 px-3 py-2 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20"
          >
            <Sparkles className="h-3.5 w-3.5" /> Ask Relationship Engine
          </button>
        </div>

        <div className="grid gap-2 sm:grid-cols-4">
          <input
            value={filterCollection}
            onChange={(e) => setFilterCollection(e.target.value)}
            placeholder="Filter collection (e.g. development)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-[11px] text-slate-200"
          />
          <input
            value={filterTag}
            onChange={(e) => setFilterTag(e.target.value)}
            placeholder="Filter tag (e.g. fastapi)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-[11px] text-slate-200"
          />
          <input
            value={filterProject}
            onChange={(e) => setFilterProject(e.target.value)}
            placeholder="Filter project (e.g. jarvis)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-[11px] text-slate-200"
          />
          <input
            value={filterDomain}
            onChange={(e) => setFilterDomain(e.target.value)}
            placeholder="Filter domain (e.g. fastapi.tiangolo.com)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-[11px] text-slate-200"
          />
        </div>

        {searchResult && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/90 p-3 space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-cyan-300">
                Search Results ({searchResult.bookmarks.length} links, {searchResult.memories.length}{" "}
                memories, {searchResult.hits.length} indexed chunks)
              </span>
              <button
                type="button"
                onClick={() => setSearchResult(null)}
                className="text-slate-400 hover:text-white"
              >
                Clear
              </button>
            </div>
            {searchResult.bookmarks.map((b) => (
              <div
                key={b.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-900/60 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="font-medium text-white">{b.title}</div>
                  <div className="truncate font-mono text-[11px] text-cyan-400">{b.original_url}</div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleOpenBookmark(b)}
                    className="rounded-md bg-cyan-500/20 px-2 py-1 text-[11px] text-cyan-200"
                  >
                    Open
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedBm(b);
                      setTab("bookmarks");
                    }}
                    className="rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-300"
                  >
                    Preview
                  </button>
                </div>
              </div>
            ))}
            {searchResult.hits.map((h, idx) => (
              <div key={idx} className="rounded-lg border border-slate-800/70 bg-slate-900/40 px-3 py-2">
                <div className="text-[11px] font-semibold text-slate-200">
                  {String(h.title || h.source || "Chunk")} ({String(h.doc_type || "")})
                </div>
                <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-400">
                  {String(h.content || "").slice(0, 220)}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {statusMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-200">
          {statusMsg}
        </div>
      )}
      {errMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {errMsg}
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {(
          [
            { id: "overview", label: "Overview & Activity", icon: Database },
            { id: "bookmarks", label: `Bookmarks & Links (${bookmarks.length})`, icon: Bookmark },
            { id: "memories", label: `Memories & Notes (${memories.length})`, icon: Brain },
            { id: "documents", label: `Documents & Folders (${documents.length})`, icon: FileText },
            { id: "connectors", label: `Data Sources & Connectors (${connectors.length})`, icon: Plug },
          ] as Array<{ id: KbTab; label: string; icon: typeof Database }>
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "border border-cyan-500/50 bg-cyan-500/15 text-cyan-200 shadow-[0_0_15px_rgba(34,211,238,0.18)]"
                  : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200"
              }`}
            >
              <Icon className="h-3.5 w-3.5" /> {item.label}
            </button>
          );
        })}
      </div>

      {/* TAB 1: OVERVIEW */}
      {tab === "overview" && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Personal Memories</div>
              <div className="mt-1 text-2xl font-bold text-white">{overview?.counts.memories ?? memories.length}</div>
              <div className="mt-1 text-[11px] text-cyan-300">
                {overview?.counts.pending_memories ?? 0} pending approval
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Saved Hyperlinks</div>
              <div className="mt-1 text-2xl font-bold text-white">{overview?.counts.bookmarks ?? bookmarks.length}</div>
              <div className="mt-1 text-[11px] text-emerald-300">
                {overview?.counts.bookmarks_indexed ?? 0} webpage contents indexed
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Indexed Documents</div>
              <div className="mt-1 text-2xl font-bold text-white">{overview?.counts.documents ?? documents.length}</div>
              <div className="mt-1 text-[11px] text-slate-400">PDF, DOCX, MD, source code</div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-[11px] uppercase tracking-wider text-slate-400">Approved Folders</div>
              <div className="mt-1 text-2xl font-bold text-white">
                {overview?.counts.directories ?? directories.length}
              </div>
              <div className="mt-1 text-[11px] text-slate-400">Incremental hash verified</div>
            </div>
          </div>

          {/* Collections, Tags & Projects */}
          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                <Folder className="h-3.5 w-3.5 text-cyan-400" /> Collections
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(overview?.collections ?? []).length === 0 ? (
                  <span className="text-xs text-slate-500">No collections yet.</span>
                ) : (
                  overview?.collections.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => {
                        setFilterCollection(c);
                        setTab("bookmarks");
                      }}
                      className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-0.5 text-[11px] text-cyan-200 hover:bg-cyan-500/20"
                    >
                      {c}
                    </button>
                  ))
                )}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                <Tag className="h-3.5 w-3.5 text-emerald-400" /> Tags
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(overview?.tags ?? []).length === 0 ? (
                  <span className="text-xs text-slate-500">No tags yet.</span>
                ) : (
                  overview?.tags.map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => {
                        setFilterTag(t);
                        setTab("bookmarks");
                      }}
                      className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] text-emerald-200"
                    >
                      #{t}
                    </button>
                  ))
                )}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                <Sparkles className="h-3.5 w-3.5 text-blue-400" /> Projects
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(overview?.projects ?? []).length === 0 ? (
                  <span className="text-xs text-slate-500">No linked projects yet.</span>
                ) : (
                  overview?.projects.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => {
                        setFilterProject(p);
                        setTab("memories");
                      }}
                      className="rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-0.5 text-[11px] text-blue-200"
                    >
                      {p}
                    </button>
                  ))
                )}
              </div>
            </div>
          </div>

          {/* Recently Added Bookmarks & Memories */}
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Recently Saved Links
              </h2>
              {(overview?.recent_bookmarks ?? bookmarks.slice(0, 5)).length === 0 ? (
                <p className="text-xs text-slate-500">No saved links yet.</p>
              ) : (
                (overview?.recent_bookmarks ?? bookmarks.slice(0, 5)).map((b) => (
                  <div
                    key={b.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-white">{b.title}</div>
                      <div className="truncate font-mono text-[10px] text-cyan-400">{b.original_url}</div>
                    </div>
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] ${bookmarkBadge(b.status)}`}>
                      {b.status}
                    </span>
                  </div>
                ))
              )}
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Recently Updated Memories
              </h2>
              {(overview?.recent_memories ?? memories.slice(0, 5)).length === 0 ? (
                <p className="text-xs text-slate-500">No personal memories stored yet.</p>
              ) : (
                (overview?.recent_memories ?? memories.slice(0, 5)).map((m) => (
                  <div
                    key={m.id}
                    className="rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-white">{m.title || m.category}</span>
                      <span className="text-[10px] text-cyan-300">{m.category}</span>
                    </div>
                    <p className="mt-0.5 line-clamp-1 text-[11px] text-slate-400">{m.content}</p>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: BOOKMARKS & HYPERLINK INTELLIGENCE */}
      {tab === "bookmarks" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-white">
                <Link2 className="h-4 w-4 text-cyan-400" /> Save Hyperlink (Exact Original URL Preserved)
              </div>
              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="Sort bookmarks"
                  value={sortBookmarks}
                  onChange={(e) => setSortBookmarks(e.target.value as "saved_at" | "updated")}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200"
                >
                  <option value="saved_at">Recently Added</option>
                  <option value="updated">Recently Updated</option>
                </select>
                <button
                  type="button"
                  onClick={() => setImportOpen((v) => !v)}
                  className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                >
                  Import Bookmarks
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportBookmarks("json")}
                  className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                >
                  Export JSON
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportBookmarks("html")}
                  className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                >
                  Export HTML
                </button>
              </div>
            </div>

            <div className="grid gap-2 md:grid-cols-2">
              <input
                aria-label="Bookmark URL"
                value={bmUrl}
                onChange={(e) => setBmUrl(e.target.value)}
                placeholder="https://fastapi.tiangolo.com/tutorial/"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={bmTitle}
                onChange={(e) => setBmTitle(e.target.value)}
                placeholder="Optional title (auto-extracted when online)..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={bmCollection}
                onChange={(e) => setBmCollection(e.target.value)}
                placeholder="Collection (e.g. development)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={bmProject}
                onChange={(e) => setBmProject(e.target.value)}
                placeholder="Related Project (e.g. jarvis)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <div className="grid gap-2 md:grid-cols-2">
              <input
                value={bmTags}
                onChange={(e) => setBmTags(e.target.value)}
                placeholder="Tags (comma separated, e.g. fastapi, docs, python)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={bmNotes}
                onChange={(e) => setBmNotes(e.target.value)}
                placeholder="Personal notes..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={bmFetch}
                  disabled={!onlineNow}
                  onChange={(e) => setBmFetch(e.target.checked)}
                />
                Extract webpage title &amp; content automatically {onlineNow ? "" : "(disabled offline)"}
              </label>
              <button
                type="button"
                onClick={() => void handleSaveBookmark()}
                disabled={!bmUrl.trim()}
                className="rounded-xl bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Save Hyperlink
              </button>
            </div>
          </div>

          {importOpen && (
            <div className="rounded-2xl border border-cyan-500/30 bg-slate-900/80 p-4 space-y-2">
              <div className="text-xs font-semibold text-white">
                Authorized Browser Bookmark Import (Netscape HTML or JSON)
              </div>
              <textarea
                rows={3}
                value={importRaw}
                onChange={(e) => setImportRaw(e.target.value)}
                placeholder='<DT><A HREF="https://example.org/docs">Example Docs</A>'
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 font-mono text-xs text-white"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-xs text-amber-200">
                  <input
                    type="checkbox"
                    checked={importAuthorized}
                    onChange={(e) => setImportAuthorized(e.target.checked)}
                  />
                  I explicitly authorize importing these browser bookmarks locally
                </label>
                <button
                  type="button"
                  onClick={() => void handleImportBookmarks()}
                  disabled={!importRaw.trim() || !importAuthorized}
                  className="rounded-lg bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
                >
                  Run Authorized Import
                </button>
              </div>
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-3">
            <div className="space-y-2 lg:col-span-2">
              {bookmarks.length === 0 ? (
                <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-400">
                  No bookmarks match the active filters cleanly. Save any HTTPS link above or via voice.
                </div>
              ) : (
                bookmarks.map((bm) => (
                  <div
                    key={bm.id}
                    className={`rounded-2xl border p-4 space-y-2 transition ${
                      selectedBm?.id === bm.id
                        ? "border-cyan-400/60 bg-slate-900/90"
                        : "border-slate-800 bg-slate-900/65"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-white">{bm.title}</span>
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] ${bookmarkBadge(bm.status)}`}>
                            {bm.status}
                          </span>
                          <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                            {bm.collection}
                          </span>
                          {bm.project && (
                            <span className="rounded-full bg-blue-500/20 px-2 py-0.5 text-[10px] text-blue-300">
                              {bm.project}
                            </span>
                          )}
                        </div>
                        <div className="mt-1 truncate font-mono text-[11px] text-cyan-300">
                          {bm.original_url}
                        </div>
                      </div>
                    </div>
                    {bm.user_notes && <p className="text-xs text-slate-300">{bm.user_notes}</p>}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2">
                      <div className="flex flex-wrap gap-1">
                        {bm.tags.map((t) => (
                          <span key={t} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                            #{t}
                          </span>
                        ))}
                      </div>
                      <div className="flex flex-wrap gap-1.5 text-[11px]">
                        <button
                          type="button"
                          onClick={() => void handleOpenBookmark(bm)}
                          className="inline-flex items-center gap-1 rounded-lg bg-cyan-500/20 px-2 py-1 text-cyan-200 hover:bg-cyan-500/30"
                        >
                          <ExternalLink className="h-3 w-3" /> Open
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleCopyUrl(bm.original_url)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
                        >
                          <Copy className="h-3 w-3" /> Copy
                        </button>
                        <button
                          type="button"
                          onClick={() => setSelectedBm(bm)}
                          className="rounded-lg border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
                        >
                          Preview
                        </button>
                        <button
                          type="button"
                          onClick={() => startEditBookmark(bm)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
                        >
                          <Pencil className="h-3 w-3" /> Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleRefreshBookmark(bm, false)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
                        >
                          <RefreshCw className="h-3 w-3" /> Refresh
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDeleteBookmark(bm)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 px-2 py-1 text-rose-300 hover:bg-rose-500/20"
                        >
                          <Trash2 className="h-3 w-3" /> Delete
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>

            {/* Link Preview Inspector */}
            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 space-y-3 h-fit">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-cyan-300">Link Preview</h3>
              {!selectedBm ? (
                <p className="text-xs text-slate-500">
                  Select Preview on any bookmark to inspect its preserved URL, canonical link, headings, and offline indexed extract.
                </p>
              ) : (
                <div className="space-y-2 text-xs">
                  <div className="font-semibold text-white">{selectedBm.title}</div>
                  <div>
                    <span className="text-slate-400">Original URL: </span>
                    <span className="break-all font-mono text-[11px] text-cyan-300">
                      {selectedBm.original_url}
                    </span>
                  </div>
                  {selectedBm.canonical_url && (
                    <div>
                      <span className="text-slate-400">Canonical: </span>
                      <span className="break-all font-mono text-[11px] text-slate-300">
                        {selectedBm.canonical_url}
                      </span>
                    </div>
                  )}
                  <div className="text-[11px] text-slate-400">
                    Domain: {selectedBm.domain} • Saved: {selectedBm.saved_at.slice(0, 19)}
                  </div>
                  {selectedBm.last_metadata_update && (
                    <div className="text-[11px] text-slate-400">
                      Last retrieved: {selectedBm.last_metadata_update.slice(0, 19)}
                    </div>
                  )}
                  {selectedBm.last_error && (
                    <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] text-rose-200">
                      Retrieval issue: {selectedBm.last_error}
                    </div>
                  )}
                  {selectedBm.description && <p className="text-slate-300">{selectedBm.description}</p>}
                  {selectedBm.headings.length > 0 && (
                    <div>
                      <div className="font-medium text-slate-300">Headings</div>
                      <ul className="mt-1 list-disc pl-4 text-[11px] text-slate-400">
                        {selectedBm.headings.slice(0, 6).map((h, i) => (
                          <li key={i}>{h}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {selectedBm.extracted_text && (
                    <div className="max-h-48 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-2 text-[11px] text-slate-300">
                      {selectedBm.extracted_text}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: PERSONAL MEMORIES & NOTES */}
      {tab === "memories" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold text-white">
                Add Personal Memory, Note, Fact or Project Instruction (Never Stores Secrets)
              </div>
              <select
                aria-label="Filter memory category"
                value={memCategoryFilter}
                onChange={(e) => setMemCategoryFilter(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200"
              >
                <option value="">All Categories</option>
                {MEMORY_CATS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid gap-2 md:grid-cols-4">
              <select
                aria-label="Memory Category"
                value={memCat}
                onChange={(e) => setMemCat(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              >
                {MEMORY_CATS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <input
                value={memTitle}
                onChange={(e) => setMemTitle(e.target.value)}
                placeholder="Memory title..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={memProject}
                onChange={(e) => setMemProject(e.target.value)}
                placeholder="Project..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={memTags}
                onChange={(e) => setMemTags(e.target.value)}
                placeholder="Tags (comma separated)"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <textarea
              rows={2}
              value={memContent}
              onChange={(e) => setMemContent(e.target.value)}
              placeholder="Write note, preference, reusable instruction, or approved personal fact..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={memRequireApproval}
                  onChange={(e) => setMemRequireApproval(e.target.checked)}
                />
                Hold for explicit confirmation before indexing
              </label>
              <button
                type="button"
                onClick={() => void handleCreateMemory()}
                disabled={!memContent.trim()}
                className="rounded-xl bg-cyan-500 px-4 py-2 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Save Personal Memory
              </button>
            </div>
          </div>

          <div className="space-y-2">
            {memories.length === 0 ? (
              <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-400">
                No personal memories recorded yet. Conversations are never saved permanently without intent or approval.
              </div>
            ) : (
              memories.map((m) => (
                <div key={m.id} className="rounded-2xl border border-slate-800 bg-slate-900/65 p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-white">{m.title || m.category}</span>
                      <span className="rounded-full bg-cyan-500/15 px-2 py-0.5 text-[10px] text-cyan-200">
                        {m.category}
                      </span>
                      {m.project && (
                        <span className="rounded-full bg-blue-500/20 px-2 py-0.5 text-[10px] text-blue-200">
                          {m.project}
                        </span>
                      )}
                      {!m.approved && (
                        <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] text-amber-300">
                          Pending Approval
                        </span>
                      )}
                    </div>
                    <div className="flex gap-1.5 text-[11px]">
                      {!m.approved && (
                        <button
                          type="button"
                          onClick={() => void handleApproveMemory(m.id)}
                          className="rounded-lg bg-emerald-500/20 px-2.5 py-1 text-emerald-200"
                        >
                          Approve &amp; Index
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => startEditMemory(m)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-slate-300 hover:bg-slate-800"
                      >
                        <Pencil className="h-3 w-3" /> Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteMemory(m.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 px-2 py-1 text-rose-300"
                      >
                        <Trash2 className="h-3 w-3" /> Delete
                      </button>
                    </div>
                  </div>
                  <p className="text-xs text-slate-300">{m.content}</p>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 4: DOCUMENTS, APPROVED DIRECTORIES & UPLOADS */}
      {tab === "documents" && (
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed border-cyan-500/40 bg-slate-900/50 p-6 text-center transition hover:border-cyan-400 hover:bg-slate-900">
              <FileUp className="mb-2 h-6 w-6 text-cyan-400" />
              <div className="text-sm font-medium text-white">Upload Documents &amp; Source Code</div>
              <p className="mt-1 text-xs text-slate-400">
                PDF, DOCX, Markdown, HTML, CSV, JSON, TXT, Python/TS/JS/Rust/Go/SQL
              </p>
              <input
                type="file"
                multiple
                className="hidden"
                onChange={(e) => void handleUpload(e.target.files)}
              />
            </label>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
                <StickyNote className="h-4 w-4 text-emerald-400" /> Quick Paste Note
              </div>
              <input
                value={pasteTitle}
                onChange={(e) => setPasteTitle(e.target.value)}
                placeholder="Title..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
              />
              <textarea
                rows={2}
                value={pasteText}
                onChange={(e) => setPasteText(e.target.value)}
                placeholder="Paste meeting notes, snippets, or decisions..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
              />
              <button
                type="button"
                onClick={() => void handlePaste()}
                disabled={!pasteText.trim()}
                className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Index Note
              </button>
            </div>
          </div>

          {/* Explicitly Approved Directory Indexer */}
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <div className="text-xs font-semibold text-white">
              Index Explicitly Approved Local Project Folder (Incremental SHA-256)
            </div>
            <div className="grid gap-2 md:grid-cols-3">
              <input
                value={dirPath}
                onChange={(e) => setDirPath(e.target.value)}
                placeholder="D:\\projects\\my-docs"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white md:col-span-2"
              />
              <input
                value={dirProject}
                onChange={(e) => setDirProject(e.target.value)}
                placeholder="Project name..."
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={dirApproved}
                  onChange={(e) => setDirApproved(e.target.checked)}
                />
                Explicitly approve local folder indexing (full system drives blocked for safety)
              </label>
              <button
                type="button"
                onClick={() => void handleIndexDirectory()}
                disabled={!dirPath.trim() || !dirApproved}
                className="rounded-xl bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Index Folder
              </button>
            </div>
            {directories.length > 0 && (
              <div className="space-y-1.5 pt-2 border-t border-slate-800">
                {directories.map((d) => (
                  <div
                    key={d.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <span className="font-mono text-slate-200">{d.path}</span>
                    <span className="text-[11px] text-emerald-300">
                      {d.file_count} file(s) • {d.last_status}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Indexed Documents & Attachments */}
          <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Indexed Documents &amp; Search Chunks ({documents.length})
            </h2>
            {documents.length === 0 ? (
              <p className="text-xs text-slate-500">No indexed documents yet.</p>
            ) : (
              documents.map((d) => (
                <div
                  key={d.doc_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="font-medium text-white">{d.title || d.doc_id}</div>
                    <div className="text-[11px] text-slate-400">
                      {d.doc_type} • {d.source} • {d.chunk_count} chunk(s)
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDeleteDocument(d.doc_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 px-2 py-1 text-[11px] text-rose-300"
                  >
                    <Trash2 className="h-3 w-3" /> Delete Index
                  </button>
                </div>
              ))
            )}
          </div>

          {files.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Uploaded &amp; Deduplicated Attachments ({files.length})
              </h2>
              <div className="grid gap-2 sm:grid-cols-2">
                {files.map((f, i) => (
                  <div
                    key={i}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <span className="truncate font-medium text-slate-200">{String(f.filename)}</span>
                    <span className="text-slate-500">{formatBytes(Number(f.size_bytes ?? 0))}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 5: CONNECTORS CATALOG */}
      {tab === "connectors" && (
        <div>
          {loading ? (
            <div className="py-12 text-center text-xs text-slate-400">Loading 27-connector catalog...</div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {connectors.map((c) => (
                <div
                  key={c.id}
                  className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/70 p-4"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-semibold text-white">{c.name}</div>
                        <div className="text-[11px] text-slate-400">
                          {c.category} • {c.auth_type}
                        </div>
                      </div>
                      {c.configured ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" /> Ready
                        </span>
                      ) : (
                        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">
                          {c.os_supported ? "Unconfigured" : `${c.platform_requirement} only`}
                        </span>
                      )}
                    </div>
                    <p className="mt-2 text-xs text-slate-400">{c.description}</p>
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3 text-xs">
                    <span className="text-[11px] text-slate-500">{c.items_synced} synced</span>
                    <div className="flex gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setWizardTarget(c);
                          setWizardConfig({});
                          setWizardToken("");
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                      >
                        <Plug className="h-3 w-3" /> Setup
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleSyncOne(c)}
                        className="inline-flex items-center gap-1 rounded-lg bg-cyan-500/20 px-2.5 py-1 text-[11px] font-medium text-cyan-300 hover:bg-cyan-500/30"
                      >
                        <FolderSync className="h-3 w-3" /> Sync
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Bookmark Metadata Edit Modal */}
      {editingBm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Edit Bookmark Metadata</h3>
              <button type="button" onClick={() => setEditingBm(null)} className="text-slate-400 hover:text-white">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="truncate font-mono text-[11px] text-cyan-300">{editingBm.original_url}</div>
            <input
              value={editBmTitle}
              onChange={(e) => setEditBmTitle(e.target.value)}
              placeholder="Title"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                value={editBmCollection}
                onChange={(e) => setEditBmCollection(e.target.value)}
                placeholder="Collection"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
              <input
                value={editBmProject}
                onChange={(e) => setEditBmProject(e.target.value)}
                placeholder="Project"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <input
              value={editBmTags}
              onChange={(e) => setEditBmTags(e.target.value)}
              placeholder="Tags (comma separated)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <textarea
              rows={2}
              value={editBmNotes}
              onChange={(e) => setEditBmNotes(e.target.value)}
              placeholder="Notes"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingBm(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleUpdateBookmark()}
                className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950"
              >
                Save Metadata
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Personal Memory Edit Modal */}
      {editingMem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Edit Personal Memory</h3>
              <button
                type="button"
                onClick={() => setEditingMem(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <input
              aria-label="Edit Memory Title"
              value={editMemTitle}
              onChange={(e) => setEditMemTitle(e.target.value)}
              placeholder="Title"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                aria-label="Edit Memory Category"
                value={editMemCategory}
                onChange={(e) => setEditMemCategory(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              >
                {MEMORY_CATS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <input
                aria-label="Edit Memory Project"
                value={editMemProject}
                onChange={(e) => setEditMemProject(e.target.value)}
                placeholder="Project"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              />
            </div>
            <input
              aria-label="Edit Memory Tags"
              value={editMemTags}
              onChange={(e) => setEditMemTags(e.target.value)}
              placeholder="Tags (comma separated)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <textarea
              aria-label="Edit Memory Content"
              rows={3}
              value={editMemContent}
              onChange={(e) => setEditMemContent(e.target.value)}
              placeholder="Memory content..."
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingMem(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleUpdateMemory()}
                disabled={!editMemContent.trim()}
                className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950 disabled:opacity-40"
              >
                Save Memory
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Existing Connector Wizard Modal */}
      {wizardTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-white">Setup {wizardTarget.name}</h3>
              <button
                type="button"
                onClick={() => setWizardTarget(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-xs text-slate-400">{wizardTarget.description}</p>
            {wizardTarget.config_fields.map((cf) => (
              <div key={cf.name} className="space-y-1">
                <label className="block text-xs font-medium text-slate-300">{cf.label}</label>
                <input
                  value={wizardConfig[cf.name] ?? ""}
                  onChange={(e) =>
                    setWizardConfig((prev) => ({ ...prev, [cf.name]: e.target.value }))
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
            ))}
            {(wizardTarget.auth_type === "oauth2" || wizardTarget.auth_type === "token") && (
              <div className="space-y-1">
                <label className="block text-xs font-medium text-slate-300">
                  Access / User Token {wizardTarget.id === "slack" ? "(must start with xoxp-)" : ""}
                </label>
                <input
                  type="password"
                  value={wizardToken}
                  onChange={(e) => setWizardToken(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setWizardTarget(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleSaveWizard()}
                className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950"
              >
                Save &amp; Test Sync
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
