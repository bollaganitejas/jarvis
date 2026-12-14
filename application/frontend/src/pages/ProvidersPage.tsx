import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cloud,
  KeyRound,
  PlugZap,
  Search,
  ShieldAlert,
  Sparkles,
  ToggleLeft,
  ToggleRight,
} from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ModelItem, ProviderInfo } from "../lib/types";
import { useAppStore } from "../store";

const STATUS_BADGE_CLASS: Record<string, string> = {
  ready: "bg-emerald-500/15 text-emerald-300 border-emerald-500/35",
  offline_ready: "bg-cyan-500/15 text-cyan-300 border-cyan-500/35",
  credentials_saved: "bg-sky-500/15 text-sky-300 border-sky-500/35",
  not_configured: "bg-amber-500/15 text-amber-300 border-amber-500/35",
  quota_exceeded: "bg-rose-500/15 text-rose-300 border-rose-500/35",
  auth_error: "bg-rose-500/15 text-rose-300 border-rose-500/35",
  disabled: "bg-slate-800 text-slate-400 border-slate-700",
  blocked_offline: "bg-amber-500/20 text-amber-300 border-amber-500/35",
  unavailable: "bg-rose-500/15 text-rose-300 border-rose-500/35",
};

export function ProvidersPage() {
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [modelsByProv, setModelsByProv] = useState<Record<string, ModelItem[]>>({});
  const [verifyModelChoice, setVerifyModelChoice] = useState<Record<string, string>>({});
  const [apiKeys, setApiKeys] = useState<Record<string, string>>({});
  const [perf, setPerf] = useState<Record<string, number>>({});
  const [testResults, setTestResults] = useState<
    Record<string, { ok: boolean; message: string; models?: string[] }>
  >({});
  const [busyId, setBusyId] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);

  const load = async () => {
    try {
      const [res, modRes, perfRes] = await Promise.all([
        jarvisApi.providers(),
        jarvisApi.models().catch(() => ({ data: [] as ModelItem[] })),
        jarvisApi.performanceStats().catch(() => ({ pipeline: {}, usage: {} })),
      ]);
      setProviders(res.providers);
      setPerf((perfRes.pipeline as Record<string, number>) ?? {});
      const grouped: Record<string, ModelItem[]> = {};
      for (const m of modRes.data) {
        if (!grouped[m.owned_by]) grouped[m.owned_by] = [];
        grouped[m.owned_by].push(m);
      }
      setModelsByProv(grouped);
      setVerifyModelChoice((prev) => {
        const next = { ...prev };
        for (const p of res.providers) {
          if (!next[p.id] && grouped[p.id]?.length) {
            const preferred = grouped[p.id].find((x) => !x.legacy) ?? grouped[p.id][0];
            next[p.id] = preferred.id;
          }
        }
        return next;
      });
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load providers");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleToggle = async (id: string, enabled: boolean) => {
    setErr("");
    try {
      await jarvisApi.toggleProvider(id, enabled);
      await load();
      await refreshRuntimeStatus();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Toggle failed");
    }
  };

  const handleSaveKey = async (id: string) => {
    const val = (apiKeys[id] ?? "").trim();
    if (!val) return;
    setMsg("");
    setErr("");
    try {
      await jarvisApi.setProviderCredentials(id, val);
      setApiKeys((prev) => ({ ...prev, [id]: "" }));
      setMsg(`Saved official API key for '${id}' into local encrypted vault.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving credential");
    }
  };

  const handleTest = async (id: string, verifyModel?: string) => {
    setErr("");
    setBusyId(`${id}:${verifyModel ? "model" : "conn"}`);
    try {
      const res = await jarvisApi.testProvider(id, verifyModel);
      setTestResults((prev) => ({
        ...prev,
        [id]: { ok: res.ok, message: res.message, models: res.models },
      }));
      await load();
    } catch (e) {
      setTestResults((prev) => ({
        ...prev,
        [id]: { ok: false, message: e instanceof Error ? e.message : "Test failed" },
      }));
    } finally {
      setBusyId("");
    }
  };

  const handleDiscover = async (id: string) => {
    setMsg("");
    setErr("");
    setBusyId(`${id}:discover`);
    try {
      const res = await jarvisApi.discoverProvider(id);
      setMsg(`Discovered ${res.count} model(s) from official '${id}' API.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Discovery failed");
    } finally {
      setBusyId("");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Four AI Providers & Official Authentication</h1>
        <p className="text-sm text-slate-400">
          Priority order: Google Gemini (#1), OpenAI (#2), Anthropic Claude (#3 optional), and Ollama Local (#4 fallback). No extra providers auto-discovered.
        </p>
      </div>

      <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-xs text-amber-200">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div>
          <strong>Authentication Notice:</strong> Official API keys and billing are required per cloud provider (
          <span className="font-mono">GEMINI_API_KEY</span>, <span className="font-mono">OPENAI_API_KEY</span>,{" "}
          <span className="font-mono">ANTHROPIC_API_KEY</span>). Consumer Gemini or Claude subscriptions do not grant programmatic API access.
        </div>
      </div>

      {/* Pipeline Performance Counters */}
      <div className="grid gap-3 sm:grid-cols-5">
        {[
          { label: "Model Calls", value: perf.model_calls ?? 0 },
          { label: "Cache Hits", value: perf.cache_hits ?? 0 },
          { label: "Cache Hit Rate", value: `${Math.round((perf.cache_hit_rate ?? 0) * 100)}%` },
          { label: "Fallbacks Triggered", value: perf.fallbacks ?? 0 },
          { label: "API Failures", value: perf.api_failures ?? 0 },
        ].map((stat) => (
          <div key={stat.label} className="rounded-xl border border-slate-800 bg-slate-900/75 px-3.5 py-2.5">
            <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
              <Activity className="h-3 w-3 text-cyan-400" /> {stat.label}
            </div>
            <div className="mt-1 font-mono text-sm font-semibold text-slate-100">{stat.value}</div>
          </div>
        ))}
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

      <div className="grid gap-4 md:grid-cols-2">
        {providers.map((p) => {
          const test = testResults[p.id];
          const badgeClass =
            STATUS_BADGE_CLASS[p.connection_status ?? ""] ?? "bg-slate-800 text-slate-300 border-slate-700";
          const provModels = modelsByProv[p.id] ?? [];
          const verifiedCount = p.verified_models?.length ?? 0;
          const discoveredCount = p.discovered_models?.length ?? 0;

          return (
            <div key={p.id} className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <Cloud className="h-4 w-4 text-cyan-400" />
                    {p.name}
                    {p.priority ? (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                        Priority #{p.priority}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-400">{p.auth_note}</p>
                </div>

                <button
                  type="button"
                  onClick={() => void handleToggle(p.id, !p.enabled)}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium ${
                    p.enabled ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {p.enabled ? <ToggleRight className="h-4 w-4" /> : <ToggleLeft className="h-4 w-4" />}
                  {p.enabled ? "Enabled" : "Disabled"}
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 ${badgeClass}`}>
                  <CheckCircle2 className="h-3 w-3" />
                  {p.connection_label || (p.has_credential ? "Credential Ready" : "Not configured")}
                </span>
                <span className="rounded bg-slate-950 px-2 py-0.5">
                  {p.has_credential ? "Key Present" : "API Credentials Required"}
                </span>
                {p.offline_blocked && (
                  <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">Blocked Offline</span>
                )}
                <span className="ml-auto font-mono">
                  {p.usage?.calls ?? 0} calls · {(p.usage?.tokens ?? 0).toLocaleString()} tok · $
                  {(p.usage?.cost_usd ?? 0).toFixed(4)}
                </span>
              </div>

              {(p.last_success_at || p.last_error) && (
                <div className="space-y-1 rounded-lg border border-slate-800 bg-slate-950/75 p-2.5 text-[11px]">
                  {p.last_success_at && (
                    <div className="text-emerald-300">
                      Last success: <span className="font-mono">{p.last_success_model || "connection"}</span> at{" "}
                      {new Date(p.last_success_at).toLocaleTimeString()}
                    </div>
                  )}
                  {p.last_error && (
                    <div className="flex items-start gap-1.5 text-rose-300">
                      <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                      <span className="break-all">Last error: {p.last_error}</span>
                    </div>
                  )}
                </div>
              )}

              <div className="flex flex-wrap gap-2 text-[11px] text-slate-400">
                <span>Catalog: {provModels.length}</span>
                <span>· API Listed: {discoveredCount}</span>
                <span>· Verified Ready: {verifiedCount}</span>
              </div>

              {!p.local_only && (
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <KeyRound className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                    <input
                      type="password"
                      value={apiKeys[p.id] ?? ""}
                      onChange={(e) => setApiKeys({ ...apiKeys, [p.id]: e.target.value })}
                      placeholder={`Enter official ${p.id} API key...`}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-100"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleSaveKey(p.id)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-500/50"
                  >
                    Save Key
                  </button>
                </div>
              )}

              {provModels.length > 0 && (
                <div className="flex items-center gap-2">
                  <select
                    value={verifyModelChoice[p.id] ?? ""}
                    onChange={(e) => setVerifyModelChoice({ ...verifyModelChoice, [p.id]: e.target.value })}
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-[11px] text-slate-200"
                  >
                    {provModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.display_name || m.id} ({m.availability_status || "unverified"})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={p.offline_blocked || busyId === `${p.id}:model`}
                    onClick={() => void handleTest(p.id, verifyModelChoice[p.id])}
                    className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1.5 text-xs text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-40"
                  >
                    <Sparkles className="h-3 w-3" /> Verify Model
                  </button>
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busyId === `${p.id}:conn`}
                  onClick={() => void handleTest(p.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/50 disabled:opacity-40"
                >
                  <PlugZap className="h-3.5 w-3.5 text-cyan-400" /> Test Connection
                </button>
                <button
                  type="button"
                  disabled={p.offline_blocked || busyId === `${p.id}:discover`}
                  onClick={() => void handleDiscover(p.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/50 disabled:opacity-40"
                >
                  <Search className="h-3.5 w-3.5 text-cyan-400" /> Discover Models
                </button>
              </div>

              {test && (
                <div
                  className={`rounded-lg border px-3 py-2 text-xs ${
                    test.ok
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-200"
                  }`}
                >
                  {test.message}
                  {test.models && test.models.length > 0 && (
                    <div className="mt-1 font-mono text-[10px] opacity-80">
                      Models: {test.models.slice(0, 6).join(", ")}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
