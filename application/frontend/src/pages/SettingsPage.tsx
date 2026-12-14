import { CheckCircle2, RefreshCw, ShieldAlert, SunMoon, WifiOff } from "lucide-react";
import { useEffect, useState } from "react";
import { getApiConfig, jarvisApi, saveApiConfig } from "../lib/api";
import { useAppStore } from "../store";

export function SettingsPage() {
  const initial = getApiConfig();
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl);
  const [apiKey, setApiKey] = useState(initial.apiKey);
  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [offlineOnly, setOfflineOnly] = useState(false);
  const [autoFallback, setAutoFallback] = useState(true);
  const [fallbackModel, setFallbackModel] = useState("qwen3.5:2b");
  const [updateMsg, setUpdateMsg] = useState("");
  const [msg, setMsg] = useState("");

  const theme = useAppStore((s) => s.theme);
  const setTheme = useAppStore((s) => s.setTheme);
  const systemInfo = useAppStore((s) => s.systemInfo);
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);

  useEffect(() => {
    jarvisApi
      .analyticsStatus()
      .then((s) => setAnalyticsEnabled(s.enabled))
      .catch(() => {});
    jarvisApi
      .runtimeStatus()
      .then((r) => {
        setOfflineOnly(Boolean(r.offline_only));
        setAutoFallback(r.auto_fallback_local ?? true);
        setFallbackModel(r.fallback_model ?? "qwen3.5:2b");
      })
      .catch(() => {});
  }, []);

  const saveConn = async () => {
    saveApiConfig(baseUrl, apiKey);
    await refreshInfo();
    setMsg("Saved API endpoint & bearer settings.");
  };

  const saveRuntimePrefs = async () => {
    await jarvisApi.setRuntimeMode({
      offline_only: offlineOnly,
      auto_fallback_local: autoFallback,
      fallback_model: fallbackModel,
    });
    await refreshRuntimeStatus();
    setMsg("Saved local-first runtime mode preferences.");
  };

  const toggleAnalytics = async (next: boolean) => {
    await jarvisApi.setAnalyticsConsent(next);
    setAnalyticsEnabled(next);
  };

  const checkUpdates = async () => {
    const res = await jarvisApi.checkUpdates();
    setUpdateMsg(
      `Status: ${res.status} · current v${res.current_version} (verified=${String(res.verified)})`
    );
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">System Settings</h1>
        <p className="text-sm text-slate-400">
          Configure appearance, local-first offline guarantees, connection auth, privacy telemetry, and updates.
        </p>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2 text-xs">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <SunMoon className="h-4 w-4 text-cyan-400" /> Appearance & Connection
          </div>
          <div className="flex items-center gap-2">
            <span className="text-slate-400">Theme:</span>
            {(["dark", "light"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTheme(t)}
                className={`rounded-lg px-3 py-1 capitalize font-medium ${
                  theme === t ? "bg-cyan-600 text-white" : "border border-slate-700 bg-slate-950 text-slate-300"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
          <label className="block space-y-1">
            <span className="text-slate-400">API Base URL (optional override)</span>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="Same origin (leave empty) or http://127.0.0.1:8000"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-400">Server Bearer API Key</span>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="Optional when loopback-only"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            />
          </label>
          <button
            type="button"
            onClick={() => void saveConn()}
            className="rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
          >
            Save Connection
          </button>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <WifiOff className="h-4 w-4 text-cyan-400" /> Local-First Mode & Fallback
          </div>
          <label className="flex items-center gap-2 text-slate-300">
            <input
              type="checkbox"
              checked={offlineOnly}
              onChange={(e) => setOfflineOnly(e.target.checked)}
            />
            Strict Offline-Only Mode (never send any cloud requests)
          </label>
          <label className="flex items-center gap-2 text-slate-300">
            <input
              type="checkbox"
              checked={autoFallback}
              onChange={(e) => setAutoFallback(e.target.checked)}
            />
            Auto-Fallback to Local Ollama When Cloud/Internet Unavailable
          </label>
          <label className="block space-y-1">
            <span className="text-slate-400">Fallback Local Model</span>
            <input
              value={fallbackModel}
              onChange={(e) => setFallbackModel(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
          </label>
          <button
            type="button"
            onClick={() => void saveRuntimePrefs()}
            className="rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
          >
            Apply Mode Policy
          </button>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <ShieldAlert className="h-4 w-4 text-cyan-400" /> Privacy & Signed Updates
          </div>
          <label className="flex items-center gap-2 text-slate-300">
            <input
              type="checkbox"
              checked={analyticsEnabled}
              onChange={(e) => void toggleAnalytics(e.target.checked)}
            />
            Opt-in Anonymous Performance Analytics (strict PII/secret allowlist)
          </label>
          <button
            type="button"
            onClick={() => void checkUpdates()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-200 hover:border-cyan-500/50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Check Signed Release Updates
          </button>
          {updateMsg && <div className="font-mono text-slate-300">{updateMsg}</div>}
        </div>

        {systemInfo && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-2">
            <div className="text-sm font-semibold text-slate-200">Host Environment</div>
            <div className="text-slate-300 space-y-1 font-mono">
              <div>Platform: {systemInfo.hardware.platform}</div>
              <div>
                CPU: {systemInfo.hardware.cpu_brand} ({systemInfo.hardware.cpu_cores} cores)
              </div>
              <div>
                RAM: {systemInfo.hardware.ram_gb} GB · GPU: {systemInfo.hardware.gpu_name ?? "None"}
              </div>
              <div>Running Engines: {systemInfo.running_engines.join(", ") || "none"}</div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
