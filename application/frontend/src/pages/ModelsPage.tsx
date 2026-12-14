import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  Download,
  HardDrive,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import type { ModelItem, ModelsHealthReport, ProviderInfo, RuntimeStatus } from "../lib/types";
import { useAppStore } from "../store";

const ALL_16_TASK_ROUTES: Array<{ key: string; label: string }> = [
  { key: "general", label: "General Assistant" },
  { key: "coding", label: "Coding" },
  { key: "complex", label: "Complex Reasoning" },
  { key: "classification", label: "Classification" },
  { key: "voice", label: "Voice" },
  { key: "research", label: "Research" },
  { key: "deep_research", label: "Deep Research" },
  { key: "document_analysis", label: "Document Analysis" },
  { key: "pdf_analysis", label: "PDF Analysis" },
  { key: "planning", label: "Planning" },
  { key: "agent_workers", label: "Agent Workers" },
  { key: "code_review", label: "Code Review" },
  { key: "debugging", label: "Debugging" },
  { key: "vision", label: "Vision" },
  { key: "security_research", label: "Security Research" },
  { key: "knowledge_retrieval", label: "Knowledge Retrieval" },
];

const PROVIDER_GROUPS: Array<{ id: string; title: string; subtitle: string }> = [
  { id: "google", title: "Google Gemini", subtitle: "Preferred primary cloud provider (Hydrogen, Neon & Gemini 3.1)" },
  { id: "openai", title: "OpenAI", subtitle: "Independent cloud provider (GPT-6.3 Astra, 6.2 Sol, 6.1 Terra, 6 Luna)" },
  { id: "anthropic", title: "Anthropic Claude", subtitle: "Optional provider (Sonnet 5.5, Opus 5.5, Haiku 5.5 & legacy Sonnet 4)" },
  { id: "ollama", title: "Ollama (Local)", subtitle: "Retained offline models for private, zero-cost local inference" },
];

function availabilityBadge(m: ModelItem): { label: string; cls: string } {
  const st = m.availability_status;
  if (m.installed_local || st === "installed_local") {
    return { label: "Installed Local", cls: "bg-emerald-500/15 text-emerald-300" };
  }
  if (st === "verified_ready") return { label: "Verified Ready", cls: "bg-emerald-500/15 text-emerald-300" };
  if (st === "listed_in_api") return { label: "API Listed", cls: "bg-sky-500/15 text-sky-300" };
  if (st === "quota_exceeded") return { label: "Quota Exhausted", cls: "bg-rose-500/15 text-rose-300" };
  if (st === "auth_error") return { label: "Auth Error", cls: "bg-rose-500/15 text-rose-300" };
  if (st === "credentials_required") {
    return { label: "Credentials Required", cls: "bg-amber-500/15 text-amber-300" };
  }
  return m.offline_capable
    ? { label: "Local (Not Pulled)", cls: "bg-slate-800 text-slate-300" }
    : { label: "Unverified Cloud", cls: "bg-slate-800 text-slate-300" };
}

export function ModelsPage() {
  const [models, setModels] = useState<ModelItem[]>([]);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [status, setStatus] = useState<RuntimeStatus | null>(null);
  const [health, setHealth] = useState<ModelsHealthReport | null>(null);
  const [routes, setRoutes] = useState<Record<string, string>>({});
  const [fallbacks, setFallbacks] = useState<Record<string, string>>({});
  const [routeReasoning, setRouteReasoning] = useState<Record<string, string>>({});
  const [routingMode, setRoutingMode] = useState<"auto" | "manual">("auto");
  const [shortMode, setShortMode] = useState(false);
  const [defaultEffort, setDefaultEffort] = useState("");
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
      const [mRes, rRes, hRes, pRes] = await Promise.all([
        jarvisApi.models(),
        jarvisApi.runtimeStatus(),
        jarvisApi.modelsHealth().catch(() => null),
        jarvisApi.providers().catch(() => ({ providers: [] as ProviderInfo[] })),
      ]);
      setModels(mRes.data);
      setProviders(pRes.providers ?? []);
      setStatus(rRes);
      if (hRes) setHealth(hRes);
      setRoutes(rRes.task_routes ?? {});
      const fbMap: Record<string, string> = {};
      for (const [k, v] of Object.entries(rRes.route_fallbacks ?? {})) {
        fbMap[k] = Array.isArray(v) ? v.join(", ") : "";
      }
      setFallbacks(fbMap);
      setRouteReasoning(rRes.route_reasoning ?? {});
      setRoutingMode(rRes.routing_mode === "manual" ? "manual" : "auto");
      setShortMode(Boolean(rRes.short_response_mode));
      setDefaultEffort(rRes.reasoning_effort ?? "");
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
      const parsedFallbacks: Record<string, string[]> = {};
      for (const [k, raw] of Object.entries(fallbacks)) {
        const parts = raw
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        if (parts.length > 0) parsedFallbacks[k] = parts;
      }
      const next = await jarvisApi.updateRouter({
        task_routes: routes,
        route_fallbacks: parsedFallbacks,
        route_reasoning: routeReasoning,
        routing_mode: routingMode,
        short_response_mode: shortMode,
        reasoning_effort: defaultEffort,
      });
      setStatus(next);
      await refreshRuntimeStatus();
      setMsg("Saved 16-route unified router configuration.");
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
          <h1 className="text-xl font-semibold text-slate-100">Unified 4-Provider Model Catalog & Task Router</h1>
          <p className="text-sm text-slate-400">
            Configure Google Gemini, OpenAI, Anthropic Claude & Ollama across 16 task routes with hardware memory guards.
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

      {/* Ollama Control + Privacy + 16-Route Unified Task Router */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="space-y-4 lg:col-span-5">
          <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <HardDrive className="h-4 w-4 text-cyan-400" />
              Download Local Ollama Model
            </div>
            <p className="text-xs text-slate-400">
              Existing downloaded Ollama models (`qwen3.5:2b`, `qwen2.5-coder:3b`) are retained and never deleted automatically.
            </p>
            <div className="flex gap-2">
              <input
                value={pullName}
                onChange={(e) => setPullName(e.target.value)}
                placeholder="e.g. qwen3.5:2b or qwen2.5-coder:3b"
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
              <span className="font-mono text-emerald-300">{status?.fallback_model ?? "qwen3.5:2b"}</span>
            </div>

            {health && (
              <div className="space-y-2 rounded-lg border border-cyan-500/20 bg-slate-950/70 p-3 text-xs">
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

            <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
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
        </div>

        <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Sparkles className="h-4 w-4 text-cyan-400" />
              Intelligent Task Router (16 Routes)
            </div>
            <button
              type="button"
              disabled={busy === "routes"}
              onClick={() => void handleSaveRoutes()}
              className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
            >
              Save Routes
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/75 px-3 py-2 text-xs text-slate-300">
            <label className="flex items-center gap-1.5">
              <span>Routing:</span>
              <select
                value={routingMode}
                onChange={(e) => setRoutingMode(e.target.value === "manual" ? "manual" : "auto")}
                className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-100"
              >
                <option value="auto">Auto Route</option>
                <option value="manual">Manual Only</option>
              </select>
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={shortMode}
                onChange={(e) => setShortMode(e.target.checked)}
              />
              Short Response Mode
            </label>
            <label className="flex items-center gap-1.5">
              <span>Reasoning:</span>
              <select
                value={defaultEffort}
                onChange={(e) => setDefaultEffort(e.target.value)}
                className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-100"
              >
                <option value="">Model default</option>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
            </label>
            <span className="ml-auto font-mono text-[11px] text-cyan-300">
              Priority: {(status?.provider_priority ?? ["google", "openai", "anthropic", "ollama"]).join(" → ")}
            </span>
          </div>

          <datalist id="jarvis-all-models">
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name || m.id}
              </option>
            ))}
          </datalist>

          <div className="grid max-h-[340px] gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
            {ALL_16_TASK_ROUTES.map(({ key, label }) => (
              <div key={key} className="space-y-1 rounded-lg border border-slate-800 bg-slate-950/60 p-2 text-xs">
                <div className="flex items-center justify-between text-[11px] text-slate-300">
                  <span className="font-medium">{label}</span>
                  <select
                    value={routeReasoning[key] ?? ""}
                    onChange={(e) => setRouteReasoning({ ...routeReasoning, [key]: e.target.value })}
                    aria-label={`${label} reasoning`}
                    className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-400"
                  >
                    <option value="">auto effort</option>
                    <option value="low">low</option>
                    <option value="medium">medium</option>
                    <option value="high">high</option>
                  </select>
                </div>
                <input
                  list="jarvis-all-models"
                  value={routes[key] ?? ""}
                  onChange={(e) => setRoutes({ ...routes, [key]: e.target.value })}
                  placeholder="Preferred model ID"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px] text-slate-100"
                />
                <input
                  value={fallbacks[key] ?? ""}
                  onChange={(e) => setFallbacks({ ...fallbacks, [key]: e.target.value })}
                  placeholder="Fallback chain (comma-separated)"
                  className="w-full rounded border border-slate-800 bg-slate-950/80 px-2 py-0.5 font-mono text-[10px] text-slate-400"
                />
              </div>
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
                  Fallback Applied
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 4 Provider Model Catalog Sections */}
      <div className="space-y-4">
        {PROVIDER_GROUPS.map((grp) => {
          const grpModels = models.filter((m) => m.owned_by === grp.id);
          const pInfo = providers.find((p) => p.id === grp.id);
          return (
            <div key={grp.id} className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <Cpu className="h-4 w-4 text-cyan-400" /> {grp.title} ({grpModels.length})
                  </h2>
                  <p className="text-xs text-slate-400">{grp.subtitle}</p>
                </div>
                {pInfo && (
                  <span className="rounded-full border border-slate-700 bg-slate-950 px-2.5 py-0.5 text-[11px] text-cyan-300">
                    {pInfo.connection_label || (pInfo.has_credential ? "Key Configured" : "Credentials Required")}
                  </span>
                )}
              </div>

              {grpModels.length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-800 p-3 text-xs text-slate-400">
                  No catalog entries loaded yet for {grp.title}.
                </div>
              ) : (
                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {grpModels.map((m) => {
                    const isSelected = m.id === selectedModel;
                    const badge = availabilityBadge(m);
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
                            <div className="font-semibold text-slate-100">
                              {m.display_name || m.id}
                              {m.legacy && (
                                <span className="ml-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[9px] font-medium text-amber-300">
                                  Legacy
                                </span>
                              )}
                            </div>
                            <div className="font-mono text-[11px] text-slate-400">{m.id}</div>
                          </div>
                          <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                            {badge.label}
                          </span>
                        </div>

                        <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] text-slate-400">
                          {m.parameter_count_b ? <span>{m.parameter_count_b}B params</span> : null}
                          {m.context_length ? <span>· {m.context_length.toLocaleString()} ctx</span> : null}
                          {m.supports_tools && <span className="text-cyan-300">· Tools</span>}
                          {m.supports_vision && <span className="text-violet-300">· Vision</span>}
                          {m.supports_reasoning_effort && <span className="text-emerald-300">· Reasoning</span>}
                        </div>

                        {m.status_note && <p className="mt-1.5 text-[10px] text-slate-400">{m.status_note}</p>}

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
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
