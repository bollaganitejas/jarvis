import { CheckCircle2, Mic, Play, Radio, Sliders, Volume2, VolumeX } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import type { VoiceStatus } from "../lib/types";
import { useAppStore } from "../store";

export function VoicePage() {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [speed, setSpeed] = useState(1.0);
  const [sensitivity, setSensitivity] = useState(0.5);
  const [followUp, setFollowUp] = useState(15);
  const [voiceName, setVoiceName] = useState("en_US-lessac-medium");
  const [ttsBackend, setTtsBackend] = useState("piper");
  const [sttBackend, setSttBackend] = useState("faster_whisper");
  const [bargeIn, setBargeIn] = useState(true);
  const [speakReplies, setSpeakReplies] = useState(true);
  const [cmdText, setCmdText] = useState("Hey Jarvis, activate offline mode");
  const [cmdResult, setCmdResult] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const navigate = useNavigate();
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);

  const load = async () => {
    try {
      const s = await jarvisApi.voiceStatus();
      setStatus(s);
      setSpeed(s.settings.speed);
      setSensitivity(s.settings.wake_sensitivity);
      setFollowUp(s.settings.follow_up_window_seconds);
      setVoiceName(s.settings.voice);
      setTtsBackend(s.settings.tts_backend);
      setSttBackend(s.settings.stt_backend);
      setBargeIn(s.settings.barge_in_enabled);
      setSpeakReplies(s.settings.speak_responses);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load voice pipeline");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const saveSettings = async () => {
    setErr("");
    setMsg("");
    try {
      const updated = await jarvisApi.updateVoiceSettings({
        speed,
        wake_sensitivity: sensitivity,
        follow_up_window_seconds: followUp,
        voice: voiceName,
        tts_backend: ttsBackend,
        stt_backend: sttBackend,
        barge_in_enabled: bargeIn,
        speak_responses: speakReplies,
      });
      setStatus(updated);
      await refreshVoiceStatus();
      setMsg("Saved offline voice configuration.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving settings");
    }
  };

  const runVoiceCmd = async () => {
    setErr("");
    try {
      const res = await jarvisApi.voiceCommand(cmdText, false, speakReplies);
      setCmdResult(res.response);
      await refreshVoiceStatus();
      await refreshRuntimeStatus();
      if (res.ui_action?.type === "navigate" && res.ui_action.route) {
        navigate(res.ui_action.route);
      }
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Voice command failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Offline Voice Pipeline & Settings</h1>
          <p className="text-sm text-slate-400">
            Configure OpenWakeWord ("Hey Jarvis"), Faster-Whisper STT, Piper TTS voice speed, follow-up mode & barge-in.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void jarvisApi.voiceWake("hey jarvis").then(load)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-300"
          >
            <Radio className="h-3.5 w-3.5" /> Wake ("Hey Jarvis")
          </button>
          <button
            type="button"
            onClick={() => void jarvisApi.voiceInterrupt().then(load)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-300"
          >
            <VolumeX className="h-3.5 w-3.5" /> Interrupt Speech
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

      {/* Offline Engine Readiness */}
      {status && (
        <div className="grid gap-3 md:grid-cols-3 text-xs">
          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              OpenWakeWord
              <span className={status.readiness.openwakeword.installed ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.openwakeword.installed ? "Package Ready" : "Phrase Match Ready"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              Phrases: {status.readiness.openwakeword.phrases.join(", ")}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              Faster-Whisper STT
              <span className={status.readiness.faster_whisper.installed ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.faster_whisper.installed ? "Installed" : "Optional Extra Missing"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              Backend registered: {String(status.readiness.faster_whisper.registered)}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              Piper Offline TTS
              <span className={status.readiness.piper.ready ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.piper.ready ? "ONNX Ready" : "Using Local WAV Fallback"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              Local voices found: {status.readiness.piper.voices.length}
            </div>
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Sliders className="h-4 w-4 text-cyan-400" /> Voice Configuration
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="text-slate-400">Offline STT Backend</span>
              <select
                value={sttBackend}
                onChange={(e) => setSttBackend(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                <option value="faster_whisper">faster_whisper (Offline)</option>
                <option value="openai_whisper">openai_whisper (Cloud)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">TTS Engine</span>
              <select
                value={ttsBackend}
                onChange={(e) => setTtsBackend(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                <option value="piper">piper (Offline Neural ONNX)</option>
                <option value="local">local (Built-in Offline WAV)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Voice Profile</span>
              <input
                value={voiceName}
                onChange={(e) => setVoiceName(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Speaking Speed ({speed.toFixed(2)}x)</span>
              <input
                type="range"
                min="0.5"
                max="2.0"
                step="0.05"
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
                className="w-full accent-cyan-500"
              />
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Wake Sensitivity ({sensitivity.toFixed(2)})</span>
              <input
                type="range"
                min="0.1"
                max="0.95"
                step="0.05"
                value={sensitivity}
                onChange={(e) => setSensitivity(Number(e.target.value))}
                className="w-full accent-cyan-500"
              />
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Follow-up Window ({followUp}s)</span>
              <input
                type="range"
                min="0"
                max="60"
                step="5"
                value={followUp}
                onChange={(e) => setFollowUp(Number(e.target.value))}
                className="w-full accent-cyan-500"
              />
            </label>
          </div>

          <div className="flex flex-wrap gap-4 pt-1">
            <label className="flex items-center gap-2 text-slate-300">
              <input type="checkbox" checked={bargeIn} onChange={(e) => setBargeIn(e.target.checked)} />
              Enable Voice Interruption (Barge-In)
            </label>
            <label className="flex items-center gap-2 text-slate-300">
              <input type="checkbox" checked={speakReplies} onChange={(e) => setSpeakReplies(e.target.checked)} />
              Speak Responses with Offline TTS
            </label>
          </div>

          <button
            type="button"
            onClick={() => void saveSettings()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
          >
            <CheckCircle2 className="h-3.5 w-3.5" /> Save Voice Settings
          </button>
        </div>

        {/* Voice Command Runner */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Mic className="h-4 w-4 text-cyan-400" /> Natural Voice Command Tester
          </div>
          <p className="text-slate-400">
            Try: "Hey Jarvis, open my files", "Hey Jarvis, switch to Gemini", "Hey Jarvis, read my notifications", or
            "Hey Jarvis, start an approved research job" (confirmation-gated).
          </p>
          <div className="flex gap-2">
            <input
              value={cmdText}
              onChange={(e) => setCmdText(e.target.value)}
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            />
            <button
              type="button"
              onClick={() => void runVoiceCmd()}
              className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
            >
              <Play className="h-3.5 w-3.5" /> Dispatch
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {[
              "Hey Jarvis, open my files",
              "Hey Jarvis, activate offline mode",
              "Hey Jarvis, read my notifications",
              "Hey Jarvis, start an approved research job",
            ].map((sample) => (
              <button
                key={sample}
                type="button"
                onClick={() => setCmdText(sample)}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-300 hover:border-cyan-500/40"
              >
                {sample}
              </button>
            ))}
          </div>
          {cmdResult && (
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-slate-200 flex items-start gap-2">
              <Volume2 className="h-4 w-4 shrink-0 text-cyan-400 mt-0.5" />
              <span>{cmdResult}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
