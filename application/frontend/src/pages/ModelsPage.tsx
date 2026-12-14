import { ArrowRight, CheckCircle2, Cpu, Download, HardDrive, RefreshCw, ShieldCheck, Sparkles, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import type { ModelItem, ModelsHealthReport, RuntimeStatus } from "../lib/types";
import { useAppStore } from "../store";

const TASK_KEYS = ["general", "coding", "complex", "classification", "voice", "security_research"];

export function ModelsPage() {
  const [models, setModels] = useState<ModelItem[]>([]);
  const [status, setStatus] = useState<RuntimeStatus | null>(null);
  const [health, setHealth] = useState<ModelsHealthReport | null>(null);
  const [routes, setRoutes] = useState<Record<string, string>>({});
  const [pullName, setPullName] = useState("qwen2.5-coder:3b");
  const [previewPrompt, setPreviewPrompt] = useState("Refactor this Python module and explain complexity");
  const [previewOut, setPreviewOut] = useState<{
    engine: string;
    model: string;
    reason: string;
    fallback_used: boolean;
  } | null>(null);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const selectedModel = useAppStore((s) => s.selectedModel);
  const setSelectedModel = useAppStore((s) => s.setSelectedModel);
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);

  const load = async () => {
    try {
      const [mRes, rRes, hRes] = await Promise.all([
        jarvisApi.models(),
        jarvisApi.runtimeStatus(),
        jarvisApi.modelsHealth().catch(() => null),
      ]);
      setModels(mRes.data);
      setStatus(rRes);
      if (hRes) setHealth(hRes);
      setRoutes(rRes.task_routes ?? {});
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load models");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handlePull = async () => {
    if (!pullName.trim()) return;
    setBusy("pull");
    setMsg("");
    setErr("");
    try {
      await jarvisApi.pullModel(pullName.trim(), "ollama");
      setMsg(`Pulled local Ollama model '${pullName.trim()}'.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Model pull failed");
    } finally {
      setBusy("");
    }
  };

  const handleDelete = async (modelId: string) => {
    setBusy(`del:${modelId}`);
    setErr("");
    try {
      await jarvisApi.deleteModel(modelId, "ollama");
      setMsg(`Deleted '${modelId}'.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Delete failed");
    } finally {
      setBusy("");
    }
  };

  const handleSaveRoutes = async () => {
    setBusy("routes");
    setMsg("");
    setErr("");
    try {
      const next = await jarvisApi.updateRouter({ task_routes: routes });
      setStatus(next);
      setMsg("Saved intelligent task-routing table.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving routes");
    } finally {
      setBusy("");
    }
  };

  const handleConsentToggle = async (field: "history" | "documents" | "source_code", val: boolean) => {
    setErr("");
    try {
      const next = await jarvisApi.setRuntimeMode({ cloud_consent: { [field]: val } });
      setStatus(next);
      await refreshRuntimeStatus();
      setMsg("Updated cloud privacy & data sharing permissions.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed updating consent permissions");
    }
  };

  const handlePreview = async () => {
    setErr("");
    try {
      const res = await jarvisApi.previewRoute({ prompt: previewPrompt });
      setPreviewOut(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Preview failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Model Management & Intelligent Routing</h1>
          <p className="text-sm text-slate-400">
            Manage local Ollama models (`qwen2.5:3b` / `qwen2.5-coder:3b`), monitor GTX 1650 / RAM health, and control cloud permissions.
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            to="/providers"
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20"
          >
            Providers & Keys
          </Link>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-500/50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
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

      {/* Pull Local Model + Routing Matrix */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <HardDrive className="h-4 w-4 text-cyan-400" />
            Download Local Ollama Model
          </div>
          <p className="text-xs text-slate-400">
            Pull models beforehand so local chat, voice replies, summarization, and coding work cleanly without internet.
          </p>
          <div className="flex gap-2">
            <input
              value={pullName}
              onChange={(e) => setPullName(e.target.value)}
              placeholder="e.g. qwen3.5:2b or qwen2.5-coder:7b"
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
            <button
              type="button"
              disabled={busy === "pull"}
              onClick={() => void handlePull()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-2 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" />
              {busy === "pull" ? "Pulling..." : "Pull"}
            </button>
          </div>
          <div className="text-xs text-slate-400">
            Active global model: <span className="font-mono text-cyan-300">{selectedModel}</span> · Fallback local:{" "}
            <span className="font-mono text-emerald-300">{status?.fallback_model ?? "qwen2.5:3b"}</span>
          </div>

          {health && (
            <div className="rounded-lg border border-cyan-500/20 bg-slate-950/70 p-3 text-xs space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-cyan-200">Local Engine Health & Memory Guard</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    health.ollama.running
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-rose-500/20 text-rose-300"
                  }`}
                >
                  {health.ollama.running ? "Ollama Online" : "Ollama Stopped"}
                </span>
              </div>
              <div className="text-[11px] text-slate-400">
                Guard: single-model residency ({health.ollama.single_model_guard ? "ON" : "OFF"}) · max concurrency{" "}
                {health.ollama.max_concurrent_local} · CPU fallback {health.ollama.cpu_fallback_enabled ? "ON" : "OFF"}
              </div>
              <div className="text-[11px] text-slate-400">
                Hardware: {health.hardware.ram_gb} GB RAM{" "}
                {health.hardware.gpu_name ? `· ${health.hardware.gpu_name} (${health.hardware.vram_gb} GB VRAM)` : "· CPU mode"}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(health.configured_models).map(([role, info]) => (
                  <span
                    key={role}
                    className={`rounded border px-2 py-0.5 font-mono text-[10px] ${
                      info.installed
                        ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
                        : "border-amber-500/35 bg-amber-500/10 text-amber-300"
                    }`}
                  >
                    {role}: {info.model} ({info.installed ? "ready" : "not pulled"} · {info.recommended_device})
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-2">
            <div className="flex items-center gap-1.5 font-semibold text-slate-200">
              <ShieldCheck className="h-3.5 w-3.5 text-cyan-400" />
              Cloud Privacy & Consent Permissions
            </div>
            <p className="text-[11px] text-slate-400">
              Private documents, source code, and conversation history remain local unless explicitly enabled below (disabled automatically in Offline Mode).
            </p>
            <div className="flex flex-wrap gap-4 pt-1 text-[11px] text-slate-300">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={Boolean(status?.cloud_consent?.history)}
                  onChange={(e) => void handleConsentToggle("history", e.target.checked)}
                />
                Allow conversation history
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={Boolean(status?.cloud_consent?.documents)}
                  onChange={(e) => void handleConsentToggle("documents", e.target.checked)}
                />
                Allow private documents
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={Boolean(status?.cloud_consent?.source_code)}
                  onChange={(e) => void handleConsentToggle("source_code", e.target.checked)}
                />
                Allow source code
              </label>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Sparkles className="h-4 w-4 text-cyan-400" />
              Intelligent Task Router
            </div>
            <button
              type="button"
              disabled={busy === "routes"}
              onClick={() => void handleSaveRoutes()}
              className="rounded-lg bg-cyan-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-cyan-500"
            >
              Save Routes
            </button>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            {TASK_KEYS.map((tk) => (
              <label key={tk} className="space-y-1 text-xs">
                <span className="text-slate-400 capitalize">{tk.replace("_", " ")}</span>
                <input
                  value={routes[tk] ?? ""}
                  onChange={(e) => setRoutes({ ...routes, [tk]: e.target.value })}
                  placeholder="Model ID"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-xs text-slate-100"
                />
              </label>
            ))}
          </div>

          <div className="flex gap-2 pt-1">
            <input
              value={previewPrompt}
              onChange={(e) => setPreviewPrompt(e.target.value)}
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              placeholder="Test query routing decision..."
            />
            <button
              type="button"
              onClick={() => void handlePreview()}
              className="inline-flex items-center gap-1 rounded border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1.5 text-xs font-medium text-cyan-300"
            >
              Preview <ArrowRight className="h-3 w-3" />
            </button>
          </div>
          {previewOut && (
            <div className="rounded border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-300">
              Route → <span className="font-mono text-cyan-300">{previewOut.model}</span> ({previewOut.engine}) · reason:{" "}
              <span className="font-mono">{previewOut.reason}</span>
              {previewOut.fallback_used && (
                <span className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                  Local Fallback
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Registered Models Catalog */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
        <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
          <Cpu className="h-4 w-4 text-cyan-400" /> Available Models ({models.length})
        </h2>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {models.map((m) => {
            const isSelected = m.id === selectedModel;
            return (
              <div
                key={m.id}
                className={`rounded-xl border p-3.5 text-xs transition ${
                  isSelected
                    ? "border-cyan-500/60 bg-cyan-500/10"
                    : "border-slate-800 bg-slate-950/70"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-mono font-semibold text-slate-100">{m.id}</div>
                    <div className="text-[11px] text-slate-400">
                      {m.owned_by} · {m.engine}
                    </div>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      m.offline_capable
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-sky-500/15 text-sky-300"
                    }`}
                  >
                    {m.offline_capable ? "Offline Ready" : "Cloud"}
                  </span>
                </div>

                <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-slate-400">
                  {m.parameter_count_b ? <span>{m.parameter_count_b}B params</span> : null}
                  {m.context_length ? <span>· {m.context_length.toLocaleString()} ctx</span> : null}
                  {m.installed_local && <span className="text-emerald-300">· Pulled locally</span>}
                </div>

                <div className="mt-3 flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedModel(m.id)}
                    className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium ${
                      isSelected
                        ? "bg-cyan-600 text-white"
                        : "border border-slate-700 bg-slate-900 text-slate-200 hover:border-cyan-500/50"
                    }`}
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    {isSelected ? "Active" : "Select Model"}
                  </button>
                  {m.engine === "ollama" && (
                    <button
                      type="button"
                      disabled={busy === `del:${m.id}`}
                      onClick={() => void handleDelete(m.id)}
                      className="rounded p-1.5 text-slate-400 hover:bg-slate-800 hover:text-rose-400"
                      title="Delete local model"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
