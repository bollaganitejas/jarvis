import { CheckCircle2, FileUp, FolderSync, Plug, RefreshCw, StickyNote, X } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ConnectorItem } from "../lib/types";
import { formatBytes } from "../lib/utils";

export function DataSourcesPage() {
  const [connectors, setConnectors] = useState<ConnectorItem[]>([]);
  const [files, setFiles] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [statusMsg, setStatusMsg] = useState("");
  const [errMsg, setErrMsg] = useState("");

  // 4-Step Setup Wizard state
  const [wizardTarget, setWizardTarget] = useState<ConnectorItem | null>(null);
  const [wizardConfig, setWizardConfig] = useState<Record<string, string>>({});
  const [wizardToken, setWizardToken] = useState("");
  const [pasteTitle, setPasteTitle] = useState("");
  const [pasteText, setPasteText] = useState("");

  const loadAll = async () => {
    setLoading(true);
    try {
      const [cat, up] = await Promise.all([jarvisApi.connectorsCatalog(), jarvisApi.uploadedFiles()]);
      setConnectors(cat.connectors);
      setFiles(up.files);
      setErrMsg("");
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to load data sources");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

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

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Data Sources & Knowledge Connectors</h1>
          <p className="text-xs text-slate-400">
            Configure all {connectors.length} personal connectors, upload PDF/Markdown/HTML files, or paste notes.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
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

      <div className="grid gap-4 md:grid-cols-2">
        <label className="flex cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed border-cyan-500/40 bg-slate-900/50 p-6 text-center transition hover:border-cyan-400 hover:bg-slate-900">
          <FileUp className="mb-2 h-6 w-6 text-cyan-400" />
          <div className="text-sm font-medium text-white">Upload Files to Knowledge Index</div>
          <p className="mt-1 text-xs text-slate-400">PDF, Markdown, HTML, CSV, JSON, plain text</p>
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

      {files.length > 0 && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
          <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Uploaded & Deduplicated Attachments ({files.length})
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
                Save & Test Sync
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
