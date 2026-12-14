import { CheckCircle2, Cloud, KeyRound, PlugZap, Search, ShieldAlert, ToggleLeft, ToggleRight } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ProviderInfo } from "../lib/types";
import { useAppStore } from "../store";

export function ProvidersPage() {
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [apiKeys, setApiKeys] = useState<Record<string, string>>({});
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; message: string; models?: string[] }>>({});
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);

  const load = async () => {
    try {
      const res = await jarvisApi.providers();
      setProviders(res.providers);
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
      setMsg(`Saved official API key for '${id}' cleanly into local credential vault.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving credential");
    }
  };

  const handleTest = async (id: string) => {
    setErr("");
    try {
      const res = await jarvisApi.testProvider(id);
      setTestResults((prev) => ({
        ...prev,
        [id]: { ok: res.ok, message: res.message, models: res.models },
      }));
    } catch (e) {
      setTestResults((prev) => ({
        ...prev,
        [id]: { ok: false, message: e instanceof Error ? e.message : "Test failed" },
      }));
    }
  };

  const handleDiscover = async (id: string) => {
    setMsg("");
    setErr("");
    try {
      const res = await jarvisApi.discoverProvider(id);
      setMsg(`Discovered ${res.count} live model(s) from '${id}'.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Discovery failed");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Model Providers & Official Authentication</h1>
        <p className="text-sm text-slate-400">
          Ollama powers default offline execution; official Gemini or optional cloud API keys unlock cloud routing when online.
        </p>
      </div>

      <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-xs text-amber-200">
        <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" />
        <div>
          <strong>Authentication Notice:</strong> Google Gemini API calls require an official{" "}
          <span className="font-mono">GEMINI_API_KEY</span>. Consumer Gemini subscriptions do not automatically grant
          Gemini API quota or programmatic keys.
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

      <div className="grid gap-4 md:grid-cols-2">
        {providers.map((p) => {
          const test = testResults[p.id];
          return (
            <div key={p.id} className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <Cloud className="h-4 w-4 text-cyan-400" />
                    {p.name}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-400">{p.auth_note}</p>
                </div>

                <button
                  type="button"
                  onClick={() => void handleToggle(p.id, !p.enabled)}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium ${
                    p.enabled
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {p.enabled ? <ToggleRight className="h-4 w-4" /> : <ToggleLeft className="h-4 w-4" />}
                  {p.enabled ? "Enabled" : "Disabled"}
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span className="rounded bg-slate-950 px-2 py-0.5">
                  {p.local_only ? "Offline Default" : "Cloud API"}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded px-2 py-0.5 ${
                    p.has_credential ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}
                >
                  <CheckCircle2 className="h-3 w-3" />
                  {p.has_credential ? "Credential Ready" : "No API Key"}
                </span>
                {p.offline_blocked && (
                  <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">Blocked Offline</span>
                )}
                <span className="ml-auto font-mono">
                  {p.usage?.calls ?? 0} calls · {(p.usage?.tokens ?? 0).toLocaleString()} tok · $
                  {(p.usage?.cost_usd ?? 0).toFixed(4)}
                </span>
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
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-8 pr-3 py-1.5 text-xs text-slate-100"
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

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void handleTest(p.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-cyan-500/50"
                >
                  <PlugZap className="h-3.5 w-3.5 text-cyan-400" /> Test Connection
                </button>
                <button
                  type="button"
                  disabled={p.offline_blocked}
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
                      Models: {test.models.slice(0, 5).join(", ")}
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
