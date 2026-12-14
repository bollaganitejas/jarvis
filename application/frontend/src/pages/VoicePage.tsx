import {
  Activity,
  CheckCircle2,
  Mic,
  Play,
  Radio,
  ShieldCheck,
  Sliders,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import { listBrowserAudioDevices, playBase64Wav, startMicCapture } from "../lib/audio";
import type { AudioDevicesResponse, VoiceStatus } from "../lib/types";
import { useAppStore } from "../store";

const UK_VOICE_PRESETS = [
  { id: "en_GB-alan-medium", label: "Alan (UK Male · Calm British — Recommended)" },
  { id: "en_GB-northern_english_male-medium", label: "Northern UK Male (Warm British)" },
  { id: "en_GB-alan-low", label: "Alan Low (UK Male · Ultra-light 8 GB RAM)" },
  { id: "en_GB-semaine-medium", label: "Semaine (UK Multi-speaker)" },
  { id: "en_US-lessac-medium", label: "Lessac (US Medium)" },
];

const SAMPLE_COMMANDS = [
  "Hey Jarvis, good morning.",
  "Jarvis, open my development workspace.",
  "Jarvis, how is my computer performing?",
  "Jarvis, what tasks are running?",
  "Jarvis, switch to offline mode.",
  "Jarvis, summarize my notes.",
  "Jarvis, stop speaking.",
  "Jarvis, check your system health.",
];

export function VoicePage() {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [devices, setDevices] = useState<AudioDevicesResponse | null>(null);
  const [browserMics, setBrowserMics] = useState<Array<{ id: string; label: string }>>([]);
  const [browserSpeakers, setBrowserSpeakers] = useState<Array<{ id: string; label: string }>>([]);

  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [wakeEnabled, setWakeEnabled] = useState(true);
  const [wakePhrase, setWakePhrase] = useState("hey jarvis");
  const [speed, setSpeed] = useState(1.0);
  const [volume, setVolume] = useState(1.0);
  const [pauseSeconds, setPauseSeconds] = useState(0.2);
  const [sensitivity, setSensitivity] = useState(0.5);
  const [vadEnabled, setVadEnabled] = useState(true);
  const [vadThreshold, setVadThreshold] = useState(0.012);
  const [pushToTalk, setPushToTalk] = useState(true);
  const [followUp, setFollowUp] = useState(15);
  const [voiceName, setVoiceName] = useState("en_GB-alan-medium");
  const [ttsBackend, setTtsBackend] = useState("piper");
  const [sttBackend, setSttBackend] = useState("faster_whisper");
  const [inputDevice, setInputDevice] = useState("default");
  const [outputDevice, setOutputDevice] = useState("default");
  const [bargeIn, setBargeIn] = useState(true);
  const [speakReplies, setSpeakReplies] = useState(true);
  const [speakNotifications, setSpeakNotifications] = useState(false);
  const [storeConversations, setStoreConversations] = useState(false);

  const [cmdText, setCmdText] = useState("Hey Jarvis, good morning.");
  const [cmdResult, setCmdResult] = useState("");
  const [calibrating, setCalibrating] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const navigate = useNavigate();
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);
  const setSpeakingNow = useAppStore((s) => s.setSpeakingNow);

  const load = async () => {
    try {
      const [s, devRes, brDevs] = await Promise.all([
        jarvisApi.voiceStatus(),
        jarvisApi.voiceDevices().catch(() => null),
        listBrowserAudioDevices(),
      ]);
      setStatus(s);
      if (devRes) setDevices(devRes);
      setBrowserMics(brDevs.microphones);
      setBrowserSpeakers(brDevs.speakers);

      setVoiceEnabled(s.settings.voice_enabled ?? true);
      setWakeEnabled(s.settings.wake_word_enabled);
      setWakePhrase((s.settings.wake_phrases ?? ["hey jarvis"])[0] || "hey jarvis");
      setSpeed(s.settings.speed);
      setVolume(s.settings.volume ?? 1.0);
      setPauseSeconds(s.settings.pause_seconds ?? 0.2);
      setSensitivity(s.settings.wake_sensitivity);
      setVadEnabled(s.settings.vad_enabled ?? true);
      setVadThreshold(s.settings.vad_threshold ?? 0.012);
      setPushToTalk(s.settings.push_to_talk ?? true);
      setFollowUp(s.settings.follow_up_window_seconds);
      setVoiceName(s.settings.voice);
      setTtsBackend(s.settings.tts_backend);
      setSttBackend(s.settings.stt_backend);
      setInputDevice(s.settings.input_device ?? "default");
      setOutputDevice(s.settings.output_device ?? "default");
      setBargeIn(s.settings.barge_in_enabled);
      setSpeakReplies(s.settings.speak_responses);
      setSpeakNotifications(s.settings.speak_notifications ?? false);
      setStoreConversations(s.settings.store_conversations ?? false);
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
        voice_enabled: voiceEnabled,
        wake_word_enabled: wakeEnabled,
        wake_phrases: wakePhrase.trim() ? [wakePhrase.trim().toLowerCase(), "wake up jarvis"] : undefined,
        speed,
        volume,
        pause_seconds: pauseSeconds,
        wake_sensitivity: sensitivity,
        vad_enabled: vadEnabled,
        vad_threshold: vadThreshold,
        push_to_talk: pushToTalk,
        follow_up_window_seconds: followUp,
        voice: voiceName,
        tts_backend: ttsBackend,
        stt_backend: sttBackend,
        input_device: inputDevice,
        output_device: outputDevice,
        barge_in_enabled: bargeIn,
        speak_responses: speakReplies,
        speak_notifications: speakNotifications,
        store_conversations: storeConversations,
      });
      setStatus(updated);
      await refreshVoiceStatus();
      setMsg("Saved offline voice configuration.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed saving settings");
    }
  };

  const handleCalibrate = async () => {
    setErr("");
    setMsg("");
    setCalibrating(true);
    try {
      const session = await startMicCapture(() => {}, 16, inputDevice);
      await new Promise((r) => window.setTimeout(r, 1400));
      const wavBlob = await session.stop();
      const cal = await jarvisApi.voiceCalibrate(wavBlob);
      setVadThreshold(cal.recommended_vad_threshold);
      setMsg(
        `Calibrated noise floor: ${cal.noise_floor_db} dB · recommended VAD threshold ${cal.recommended_vad_threshold}.`
      );
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Microphone calibration failed.");
    } finally {
      setCalibrating(false);
    }
  };

  const handleServiceToggle = async (action: "start" | "stop") => {
    try {
      await jarvisApi.voiceServiceControl(action);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Service control failed");
    }
  };

  const runVoiceCmd = async (overrideText?: string) => {
    setErr("");
    try {
      const text = overrideText ?? cmdText;
      const res = await jarvisApi.voiceCommand(text, false, speakReplies);
      setCmdResult(res.response);
      if (res.audio?.audio_base64) {
        playBase64Wav(
          res.audio.audio_base64,
          { onStart: () => setSpeakingNow(true), onEnd: () => setSpeakingNow(false) },
          { volume, outputDeviceId: outputDevice }
        );
      }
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
          <h1 className="text-xl font-semibold text-slate-100">
            Offline Voice Pipeline & Settings
          </h1>
          <p className="text-sm text-slate-400">
            Configure OpenWakeWord, Faster-Whisper tiny STT, British UK male Piper TTS, Windows devices & VAD calibration.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void jarvisApi.voiceWake(wakePhrase || "hey jarvis").then(load)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-300"
          >
            <Radio className="h-3.5 w-3.5" /> Wake ("{wakePhrase || "Hey Jarvis"}")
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

      {/* Offline Engine Readiness + Bounded Worker */}
      {status && (
        <div className="grid gap-3 md:grid-cols-4 text-xs">
          <div className="jarvis-hud-panel rounded-xl p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              OpenWakeWord
              <span className={status.readiness.openwakeword.installed ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.openwakeword.installed ? "Package Ready" : "Phrase Match"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              Phrases: {status.readiness.openwakeword.phrases.join(", ")}
            </div>
          </div>

          <div className="jarvis-hud-panel rounded-xl p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              Faster-Whisper ({status.readiness.faster_whisper.model_size ?? "tiny"})
              <span className={status.readiness.faster_whisper.installed ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.faster_whisper.installed ? "Installed" : "Optional Missing"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              8 GB RAM safe (`cpu_threads=2`)
            </div>
          </div>

          <div className="jarvis-hud-panel rounded-xl p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              Piper UK TTS
              <span className={status.readiness.piper.ready ? "text-emerald-300" : "text-amber-300"}>
                {status.readiness.piper.ready ? "ONNX Ready" : "Local WAV Fallback"}
              </span>
            </div>
            <div className="mt-1 text-slate-400">
              Voices installed: {status.readiness.piper.voices.length}
            </div>
          </div>

          <div className="jarvis-hud-panel rounded-xl p-3.5">
            <div className="font-semibold text-slate-200 flex items-center justify-between">
              <span className="flex items-center gap-1">
                <Activity className="h-3.5 w-3.5 text-cyan-400" /> Background Worker
              </span>
              <span className={status.worker?.running ? "text-emerald-300" : "text-slate-400"}>
                {status.worker?.running ? "Running" : "Idle/Stopped"}
              </span>
            </div>
            <div className="mt-1 flex items-center justify-between text-slate-400">
              <span>Max buffer: 2 MB · Queue 4</span>
              <div className="flex gap-1">
                <button
                  type="button"
                  onClick={() => void handleServiceToggle("start")}
                  className="rounded border border-cyan-500/30 px-1.5 py-0.5 text-[10px] text-cyan-300 hover:bg-cyan-500/10"
                >
                  Start
                </button>
                <button
                  type="button"
                  onClick={() => void handleServiceToggle("stop")}
                  className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-slate-800"
                >
                  Stop
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="jarvis-hud-panel rounded-xl p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Sliders className="h-4 w-4 text-cyan-400" /> Voice & Audio Configuration
            </div>
            <label className="flex items-center gap-1.5 font-medium text-cyan-200">
              <input
                type="checkbox"
                checked={voiceEnabled}
                onChange={(e) => setVoiceEnabled(e.target.checked)}
              />
              Voice System Enabled
            </label>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="text-slate-400">Wake Word Trigger</span>
              <input
                value={wakePhrase}
                onChange={(e) => setWakePhrase(e.target.value)}
                placeholder="hey jarvis"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">British UK / Piper Voice Profile</span>
              <select
                value={voiceName}
                onChange={(e) => setVoiceName(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                {UK_VOICE_PRESETS.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
                {(status?.readiness.piper.voices ?? [])
                  .filter((v) => !UK_VOICE_PRESETS.some((p) => p.id === v))
                  .map((v) => (
                    <option key={v} value={v}>
                      {v} (Installed ONNX)
                    </option>
                  ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Offline STT Backend</span>
              <select
                value={sttBackend}
                onChange={(e) => setSttBackend(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                <option value="faster_whisper">faster_whisper (tiny · Offline)</option>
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
                <option value="piper">piper (Offline Neural UK/EN)</option>
                <option value="local">local (Built-in Offline WAV)</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Microphone Device (Windows / Web)</span>
              <select
                value={inputDevice}
                onChange={(e) => setInputDevice(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                {(devices?.microphones ?? [{ id: "default", name: "System Default Microphone" }]).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.id})
                  </option>
                ))}
                {browserMics.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label} (WebAudio)
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Speaker Device (Windows / Web)</span>
              <select
                value={outputDevice}
                onChange={(e) => setOutputDevice(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                {(devices?.speakers ?? [{ id: "default", name: "System Default Speaker" }]).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.id})
                  </option>
                ))}
                {browserSpeakers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label} (WebAudio)
                  </option>
                ))}
              </select>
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
              <span className="text-slate-400">Voice Volume ({Math.round(volume * 100)}%)</span>
              <input
                type="range"
                min="0.0"
                max="1.5"
                step="0.05"
                value={volume}
                onChange={(e) => setVolume(Number(e.target.value))}
                className="w-full accent-cyan-500"
              />
            </label>

            <label className="space-y-1">
              <span className="text-slate-400">Sentence Pauses ({pauseSeconds.toFixed(2)}s)</span>
              <input
                type="range"
                min="0.0"
                max="1.0"
                step="0.05"
                value={pauseSeconds}
                onChange={(e) => setPauseSeconds(Number(e.target.value))}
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
              <span className="text-slate-400">VAD Energy Threshold ({vadThreshold.toFixed(3)})</span>
              <input
                type="range"
                min="0.002"
                max="0.2"
                step="0.002"
                value={vadThreshold}
                onChange={(e) => setVadThreshold(Number(e.target.value))}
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

          <div className="grid gap-2 sm:grid-cols-2 pt-1 text-slate-300">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={wakeEnabled} onChange={(e) => setWakeEnabled(e.target.checked)} />
              Local Wake-Word Detection
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={pushToTalk} onChange={(e) => setPushToTalk(e.target.checked)} />
              Push-to-Talk Fallback Mode
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={vadEnabled} onChange={(e) => setVadEnabled(e.target.checked)} />
              Voice Activity Detection (VAD)
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={bargeIn} onChange={(e) => setBargeIn(e.target.checked)} />
              Voice Interruption (Barge-In)
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={speakReplies} onChange={(e) => setSpeakReplies(e.target.checked)} />
              Speak Responses with Offline TTS
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={speakNotifications}
                onChange={(e) => setSpeakNotifications(e.target.checked)}
              />
              Speak Tasks, Errors & Approvals
            </label>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 flex items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <ShieldCheck className="h-3.5 w-3.5 text-cyan-400" />
              <input
                type="checkbox"
                checked={storeConversations}
                onChange={(e) => setStoreConversations(e.target.checked)}
              />
              Retain voice transcripts in memory (off by default for privacy)
            </label>
          </div>

          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              onClick={() => void saveSettings()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-2 font-semibold text-white hover:bg-cyan-500"
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> Save Voice Settings
            </button>
            <button
              type="button"
              disabled={calibrating}
              onClick={() => void handleCalibrate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-3 py-2 font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
            >
              <Mic className="h-3.5 w-3.5" />
              {calibrating ? "Calibrating Room Noise..." : "Calibrate Noise Floor"}
            </button>
          </div>
        </div>

        {/* Voice Command Runner */}
        <div className="jarvis-hud-panel rounded-xl p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
            <Mic className="h-4 w-4 text-cyan-400" /> Natural Voice Command Tester
          </div>
          <p className="text-slate-400">
            Commands route safely through Jarvis agents, tools, and approvals — arbitrary shell commands from speech are blocked.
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
            {SAMPLE_COMMANDS.map((sample) => (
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
