import { CheckCircle2, Cloud, DownloadCloud, KeyRound, Shield } from "lucide-react";
import { useEffect, useState } from "react";
import { getApiConfig, jarvisApi, saveApiConfig } from "../lib/api";
import { useAppStore } from "../store";

export function SettingsPage() {
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const initial = getApiConfig();
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl);
  const [apiKey, setApiKey] = useState(initial.apiKey);

  const [cloudStatus, setCloudStatus] = useState<Record<string, boolean>>({});
  const [newKeys, setNewKeys] = useState<Record<string, string>>({});

  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [leaderboardEnabled, setLeaderboardEnabled] = useState(false);
  const [allowlist, setAllowlist] = useState<string[]>([]);
  const [updateResult, setUpdateResult] = useState<string>("");
  const [notice, setNotice] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    jarvisApi
      .settingsKeys()
      .then((res) => setCloudStatus(res.cloud))
      .catch(() => {});
    jarvisApi
      .analyticsStatus()
      .then((st) => {
        setAnalyticsEnabled(st.enabled);
        setLeaderboardEnabled(st.leaderboard_enabled);
        setAllowlist(st.allowlisted_fields);
      })
      .catch(() => {});
  }, []);

  const handleSaveEndpoint = async () => {
    saveApiConfig(baseUrl, apiKey);
    await refreshInfo();
    setNotice("API endpoint & bearer key updated in browser storage.");
  };

  const handleSaveCloudKeys = async () => {
    setErr("");
    try {
      const res = await jarvisApi.saveCloudKeys(newKeys);
      setCloudStatus(res.cloud);
      setNewKeys({});
      setNotice("Cloud provider credentials stored cleanly inside local vault (0o600).");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save cloud credentials");
    }
  };

  const handleAnalyticsToggle = async (nextEnabled: boolean, nextBoard: boolean) => {
    try {
      await jarvisApi.setAnalyticsConsent(nextEnabled, nextBoard);
      setAnalyticsEnabled(nextEnabled);
      setLeaderboardEnabled(nextBoard);
      setNotice(`Privacy telemetry preference saved (enabled=${String(nextEnabled)}).`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update analytics consent");
    }
  };

  const handleCheckUpdates = async () => {
    setUpdateResult("Checking signed release manifest...");
    try {
      const res = await jarvisApi.checkUpdates();
      setUpdateResult(
        `Status: ${res.status} | Current: ${res.current_version} | Latest: ${res.latest_version} | Signature Verified: ${String(
          res.verified
        )}`
      );
    } catch (e) {
      setUpdateResult(e instanceof Error ? e.message : "Update check failed");
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-white">Settings, Credentials & Privacy Controls</h1>
        <p className="text-xs text-slate-400">
          Configure server bearer auth, cloud API keys, opt-in telemetry, and Ed25519 signed update checks.
        </p>
      </div>

      {notice && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-200">
          <CheckCircle2 className="h-4 w-4" /> {notice}
        </div>
      )}
      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {err}
        </div>
      )}

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
        <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <KeyRound className="h-4 w-4 text-cyan-400" /> Server Connection & Bearer Auth
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 text-xs">
          <div>
            <label className="mb-1 block text-slate-400">API Base URL (blank = same origin)</label>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://127.0.0.1:8000"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">Bearer API Key (jvs_sk_...)</label>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="Optional on localhost"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
        </div>
        <button
          type="button"
          onClick={() => void handleSaveEndpoint()}
          className="rounded-lg bg-cyan-500 px-4 py-1.5 text-xs font-semibold text-slate-950"
        >
          Save Connection
        </button>
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
        <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <Cloud className="h-4 w-4 text-emerald-400" /> Cloud LLM Provider Vault
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 text-xs">
          {Object.entries(cloudStatus).map(([prov, isSet]) => (
            <div key={prov} className="space-y-1">
              <div className="flex justify-between">
                <span className="font-medium uppercase text-slate-200">{prov}</span>
                <span className={isSet ? "text-emerald-400" : "text-slate-500"}>
                  {isSet ? "Configured" : "Unconfigured"}
                </span>
              </div>
              <input
                type="password"
                value={newKeys[prov] ?? ""}
                onChange={(e) => setNewKeys((prev) => ({ ...prev, [prov]: e.target.value }))}
                placeholder={`Set ${prov} API key...`}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
              />
            </div>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void handleSaveCloudKeys()}
          className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-slate-950"
        >
          Save Cloud Keys
        </button>
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-3 text-xs">
        <h2 className="flex items-center gap-2 font-semibold uppercase tracking-wider text-slate-300">
          <Shield className="h-4 w-4 text-cyan-400" /> Opt-In Anonymous Analytics & Updates
        </h2>
        <label className="flex cursor-pointer items-center gap-2 text-slate-200">
          <input
            type="checkbox"
            checked={analyticsEnabled}
            onChange={(e) => void handleAnalyticsToggle(e.target.checked, leaderboardEnabled)}
          />
          <span>Share anonymous aggregate hardware/benchmark telemetry (opt-in only, disabled by default)</span>
        </label>
        <label className="flex cursor-pointer items-center gap-2 text-slate-200">
          <input
            type="checkbox"
            checked={leaderboardEnabled}
            onChange={(e) => void handleAnalyticsToggle(analyticsEnabled, e.target.checked)}
          />
          <span>Opt-in to public model throughput leaderboard comparison</span>
        </label>
        {allowlist.length > 0 && (
          <div className="text-[11px] text-slate-500">
            Strict field allowlist: {allowlist.join(", ")}
          </div>
        )}

        <div className="border-t border-slate-800 pt-3">
          <button
            type="button"
            onClick={() => void handleCheckUpdates()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
          >
            <DownloadCloud className="h-3.5 w-3.5 text-cyan-400" /> Check Signed Release Updates
          </button>
          {updateResult && <p className="mt-2 font-mono text-[11px] text-slate-300">{updateResult}</p>}
        </div>
      </section>
    </div>
  );
}
