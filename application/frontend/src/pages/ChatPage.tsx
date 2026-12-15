import {
  Activity,
  BellRing,
  Check,
  CheckCircle2,
  Cpu,
  HardDrive,
  ImagePlus,
  ListChecks,
  Mic,
  MicOff,
  Radio,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  Wifi,
  WifiOff,
  Wrench,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { JarvisOrb, deriveOrbState } from "../components/JarvisOrb";
import { WaveformVisualizer } from "../components/WaveformVisualizer";
import { jarvisApi } from "../lib/api";
import { playBase64Wav, startMicCapture, type MicSession } from "../lib/audio";
import type { ManagedAgent, ScheduledTaskItem, TelemetrySummary } from "../lib/types";
import { useAppStore } from "../store";

export function ChatPage() {
  const [input, setInput] = useState("");
  const [images, setImages] = useState<string[]>([]);
  const [tasks, setTasks] = useState<ScheduledTaskItem[]>([]);
  const [agents, setAgents] = useState<ManagedAgent[]>([]);
  const [telemetrySummary, setTelemetrySummary] = useState<TelemetrySummary | null>(null);
  const [audioLevels, setAudioLevels] = useState<number[]>([]);
  const [voiceBanner, setVoiceBanner] = useState("");
  const [approvalBusy, setApprovalBusy] = useState<string | null>(null);
  const [bgNotice, setBgNotice] = useState<{ taskId: string; status: string } | null>(null);

  const micRef = useRef<MicSession | null>(null);
  const stopAudioRef = useRef<(() => void) | null>(null);
  const navigate = useNavigate();

  const connected = useAppStore((s) => s.connected);
  const models = useAppStore((s) => s.modelsList);
  const refreshModels = useAppStore((s) => s.refreshModels);
  const systemInfo = useAppStore((s) => s.systemInfo);
  const runtimeStatus = useAppStore((s) => s.runtimeStatus);
  const voiceStatus = useAppStore((s) => s.voiceStatus);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const selectedAgent = useAppStore((s) => s.selectedAgent);
  const taskType = useAppStore((s) => s.taskType);
  const modelOverride = useAppStore((s) => s.modelOverride);
  const responseStyle = useAppStore((s) => s.responseStyle);
  const messages = useAppStore((s) => s.messages);
  const streaming = useAppStore((s) => s.streaming);
  const lastError = useAppStore((s) => s.lastError);
  const micListening = useAppStore((s) => s.micListening);
  const speakingNow = useAppStore((s) => s.speakingNow);
  const activityOpen = useAppStore((s) => s.activityOpen);
  const recentNotifications = useAppStore((s) => s.recentNotifications);
  const unreadNotifications = useAppStore((s) => s.unreadNotifications);
  const pendingApprovals = useAppStore((s) => s.pendingApprovals);

  const setSelectedModel = useAppStore((s) => s.setSelectedModel);
  const setSelectedAgent = useAppStore((s) => s.setSelectedAgent);
  const setTaskType = useAppStore((s) => s.setTaskType);
  const setModelOverride = useAppStore((s) => s.setModelOverride);
  const setResponseStyle = useAppStore((s) => s.setResponseStyle);
  const stopStreaming = useAppStore((s) => s.stopStreaming);
  const setMicListening = useAppStore((s) => s.setMicListening);
  const setSpeakingNow = useAppStore((s) => s.setSpeakingNow);
  const setActivityOpen = useAppStore((s) => s.setActivityOpen);
  const clearError = useAppStore((s) => s.clearError);
  const clearMessages = useAppStore((s) => s.clearMessages);
  const sendChatPrompt = useAppStore((s) => s.sendChatPrompt);
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);
  const refreshNotifications = useAppStore((s) => s.refreshNotifications);

  const loadHudFeeds = async () => {
    await Promise.all([
      models.length === 0 ? refreshModels() : Promise.resolve(),
      jarvisApi.scheduledTasks().then((res) => setTasks(res.tasks)).catch(() => {}),
      jarvisApi.managedAgents().then((res) => setAgents(res.agents)).catch(() => {}),
      jarvisApi.telemetrySummary().then((res) => setTelemetrySummary(res)).catch(() => {}),
    ]);
  };

  useEffect(() => {
    void loadHudFeeds();
    return () => {
      micRef.current?.cancel();
      stopAudioRef.current?.();
    };
  }, []);

  const lastMessage = messages[messages.length - 1];
  const executingTool = Boolean(
    streaming && lastMessage?.toolCalls && lastMessage.toolCalls.length > 0 && !lastMessage.content
  );

  const orbState = deriveOrbState({
    connected,
    lastError,
    executingTool,
    streaming,
    micListening,
    speakingNow,
    voiceState: voiceStatus?.state,
    runtimeStatus: runtimeStatus?.status,
  });

  const handleImagePick = (files: FileList | null) => {
    if (!files) return;
    Array.from(files).forEach((file) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result ?? "");
        const b64 = res.includes(",") ? res.split(",", 2)[1] : res;
        if (b64) setImages((prev) => [...prev, b64]);
      };
      reader.readAsDataURL(file);
    });
  };

  const handleRunInBackground = async () => {
    const prompt = input.trim();
    if (!prompt) return;
    setInput("");
    try {
      const task = await jarvisApi.createAutonomousTask({
        goal: prompt,
        preferred_agent: selectedAgent !== "simple" ? selectedAgent : "",
        preferred_model: modelOverride ? selectedModel : "",
        background: true,
      });
      setBgNotice({ taskId: task.id, status: task.status });
      void loadHudFeeds();
      void refreshNotifications();
    } catch (e) {
      setVoiceBanner(e instanceof Error ? e.message : "Failed to dispatch background task.");
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const prompt = input.trim();
    if (!prompt || streaming) return;
    setInput("");
    const imgs = [...images];
    setImages([]);
    await sendChatPrompt(prompt, imgs);
    void loadHudFeeds();
    void refreshNotifications();
    void refreshApprovals();
  };

  const handleMicToggle = async () => {
    setVoiceBanner("");
    if (speakingNow || voiceStatus?.state === "speaking") {
      stopAudioRef.current?.();
      stopAudioRef.current = null;
      setSpeakingNow(false);
      await jarvisApi.voiceInterrupt().catch(() => {});
      await refreshVoiceStatus();
      return;
    }

    if (micListening && micRef.current) {
      setMicListening(false);
      try {
        const wavBlob = await micRef.current.stop();
        micRef.current = null;
        setVoiceBanner("Transcribing & dispatching voice directive...");
        const res = await jarvisApi.voiceAudio(
          wavBlob,
          !(voiceStatus?.settings.push_to_talk ?? true),
          true
        );
        setVoiceBanner(res.response || res.transcript || "Voice directive processed.");
        if (res.audio?.audio_base64) {
          stopAudioRef.current = playBase64Wav(
            res.audio.audio_base64,
            {
              onStart: () => setSpeakingNow(true),
              onEnd: () => setSpeakingNow(false),
            },
            {
              volume: voiceStatus?.settings.volume ?? 1.0,
              outputDeviceId: voiceStatus?.settings.output_device,
            }
          );
        }
        if (res.ui_action?.type === "navigate" && res.ui_action.route) {
          navigate(res.ui_action.route);
        }
        await refreshVoiceStatus();
      } catch (err) {
        setVoiceBanner(
          err instanceof Error ? err.message : "Voice transcription failed — check Faster-Whisper setup."
        );
      }
      return;
    }

    if (voiceStatus?.settings.voice_enabled === false) {
      setVoiceBanner("Voice pipeline is disabled in Voice Settings.");
      return;
    }

    try {
      await jarvisApi.voiceWake("hey jarvis").catch(() => {});
      micRef.current = await startMicCapture(
        setAudioLevels,
        24,
        voiceStatus?.settings.input_device
      );
      setMicListening(true);
      setVoiceBanner("Listening... click again to send speech.");
      await refreshVoiceStatus();
    } catch (err) {
      setMicListening(false);
      setVoiceBanner(
        err instanceof Error
          ? `${err.message} Type commands below or test text voice directives in Voice Settings.`
          : "Microphone unavailable."
      );
    }
  };

  const handleOrbClick = async () => {
    if (orbState === "speaking") {
      stopAudioRef.current?.();
      stopAudioRef.current = null;
      setSpeakingNow(false);
      await jarvisApi.voiceInterrupt().catch(() => {});
      await refreshVoiceStatus();
      return;
    }
    if (orbState === "error") {
      clearError();
      return;
    }
    await handleMicToggle();
  };

  const resolvePending = async (id: string, approve: boolean) => {
    setApprovalBusy(id);
    try {
      await jarvisApi.resolveApproval(id, approve, false);
      await refreshApprovals();
      await refreshNotifications();
    } catch {
      // Errors surfaced in ApprovalBell if transient
    } finally {
      setApprovalBusy(null);
    }
  };

  const availableAgents = systemInfo?.agents ?? ["simple", "native_react", "deep_research", "coding"];
  const effectiveMode =
    runtimeStatus?.status ?? (runtimeStatus?.offline_only ? "offline_only" : "online");
  const isOffline = effectiveMode !== "online";
  const hw = systemInfo?.hardware;
  const activeModelMeta = models.find((m) => m.id === selectedModel);
  const activeProvider =
    activeModelMeta?.owned_by ??
    (selectedModel.includes("/") ? selectedModel.split("/")[0] : systemInfo?.default_provider ?? "ollama");

  return (
    <div className="mx-auto grid max-w-7xl grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Main Holographic Command Column */}
      <section className="flex min-h-[calc(100vh-7.25rem)] flex-col gap-4 lg:col-span-8">
        {/* Hero Core HUD Card */}
        <div className="jarvis-hud-panel relative overflow-hidden rounded-2xl p-4 sm:p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-cyan-500/15 pb-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] text-cyan-200">
                <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                <span>{selectedModel}</span>
                <span className="text-slate-400">·</span>
                <span className="uppercase text-cyan-300">{activeProvider}</span>
                {modelOverride && (
                  <span className="rounded bg-amber-500/20 px-1 text-[10px] text-amber-300">
                    MANUAL
                  </span>
                )}
              </span>

              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px] uppercase ${
                  isOffline
                    ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                    : "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                }`}
              >
                {isOffline ? <WifiOff className="h-3 w-3" /> : <Wifi className="h-3 w-3" />}
                {runtimeStatus?.offline_only
                  ? "Offline Mode (Local Only)"
                  : isOffline
                  ? "Offline Fallback Ready"
                  : "Online Mode"}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void Promise.all([refreshInfo(), loadHudFeeds()])}
                aria-label="Refresh telemetry"
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/25 bg-slate-950/60 px-2.5 py-1 text-[11px] text-slate-300 hover:border-cyan-400/50 hover:text-cyan-200"
              >
                <RefreshCw className="h-3 w-3" /> Sync
              </button>
              <button
                type="button"
                onClick={() => setActivityOpen(!activityOpen)}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-200 hover:bg-cyan-500/20"
              >
                <Activity className="h-3 w-3" />
                {activityOpen ? "Hide Activity" : "Activity Feed"}
              </button>
            </div>
          </div>

          <div className="flex flex-col items-center justify-center gap-3 py-1">
            <JarvisOrb state={orbState} onClick={() => void handleOrbClick()} />
            <WaveformVisualizer levels={audioLevels} orbState={orbState} />

            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                disabled={voiceStatus?.settings.voice_enabled === false}
                onClick={() => void handleMicToggle()}
                className={`inline-flex items-center gap-2 rounded-full border px-4 py-1.5 text-xs font-semibold transition disabled:opacity-45 ${
                  micListening
                    ? "border-cyan-400 bg-cyan-500/25 text-cyan-100 shadow-[0_0_16px_rgba(34,211,238,0.35)]"
                    : speakingNow
                    ? "border-amber-400/60 bg-amber-500/20 text-amber-200"
                    : "border-cyan-500/35 bg-slate-950/70 text-cyan-200 hover:border-cyan-400/60"
                }`}
              >
                {micListening ? (
                  <>
                    <Square className="h-3.5 w-3.5 fill-current" /> Stop & Send Audio
                  </>
                ) : speakingNow ? (
                  <>
                    <Radio className="h-3.5 w-3.5" /> Interrupt Voice
                  </>
                ) : (
                  <>
                    <Mic className="h-3.5 w-3.5" />{" "}
                    {voiceStatus?.settings.push_to_talk ? "Push to Talk" : "Voice Input"}
                  </>
                )}
              </button>

              {voiceBanner && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/25 bg-slate-950/70 px-3 py-1 text-[11px] text-cyan-200">
                  <MicOff className="h-3 w-3 text-cyan-400" />
                  {voiceBanner}
                </span>
              )}
            </div>

            {lastError && (
              <div className="flex w-full items-center justify-between gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                <span>{lastError}</span>
                <button
                  type="button"
                  onClick={clearError}
                  className="rounded p-0.5 text-rose-300 hover:bg-rose-500/20"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Routing Strip + Transcript Stream + Input Console */}
        <div className="jarvis-hud-panel flex flex-1 flex-col overflow-hidden rounded-2xl">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-cyan-500/20 px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1.5 text-xs text-slate-300">
                <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                <select
                  aria-label="Command model"
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="rounded-lg border border-cyan-500/25 bg-slate-950/90 px-2 py-1 text-xs text-slate-100 outline-none focus:border-cyan-400"
                >
                  {models.length === 0 ? (
                    <option value={selectedModel}>{selectedModel}</option>
                  ) : (
                    models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.id} ({m.offline_capable ? "local" : m.engine})
                      </option>
                    ))
                  )}
                </select>
              </label>

              <label className="flex items-center gap-1.5 text-xs text-slate-300">
                <Sparkles className="h-3.5 w-3.5 text-cyan-400" />
                <select
                  aria-label="Active agent"
                  value={selectedAgent}
                  onChange={(e) => setSelectedAgent(e.target.value)}
                  className="rounded-lg border border-cyan-500/25 bg-slate-950/90 px-2 py-1 text-xs text-slate-100 outline-none focus:border-cyan-400"
                >
                  {availableAgents.map((ag) => (
                    <option key={ag} value={ag}>
                      {ag}
                    </option>
                  ))}
                </select>
              </label>

              <select
                aria-label="Routing intent"
                value={taskType}
                onChange={(e) => setTaskType(e.target.value)}
                className="rounded-lg border border-cyan-500/25 bg-slate-950/90 px-2 py-1 text-xs text-slate-100 outline-none focus:border-cyan-400"
              >
                <option value="">Auto Route</option>
                <option value="general">General</option>
                <option value="coding">Coding</option>
                <option value="complex">Complex</option>
                <option value="classification">Classification</option>
                <option value="voice">Voice</option>
              </select>

              <label className="flex items-center gap-1 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={modelOverride}
                  onChange={(e) => setModelOverride(e.target.checked)}
                />
                Override
              </label>

              <select
                aria-label="Response style"
                value={responseStyle}
                onChange={(e) => setResponseStyle(e.target.value as "brief" | "normal" | "detailed")}
                className="rounded-lg border border-cyan-500/25 bg-slate-950/90 px-2 py-1 text-xs text-slate-100 outline-none focus:border-cyan-400"
              >
                <option value="brief">Brief</option>
                <option value="normal">Normal</option>
                <option value="detailed">Detailed</option>
              </select>
            </div>

            <div className="flex items-center gap-2">
              {streaming && (
                <button
                  type="button"
                  onClick={stopStreaming}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-200 hover:bg-amber-500/25"
                >
                  <Square className="h-3 w-3 fill-current" />
                  Stop Stream
                </button>
              )}
              <button
                type="button"
                onClick={clearMessages}
                className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/25 px-2.5 py-1 text-xs text-slate-300 hover:border-rose-500/40 hover:text-rose-300"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Clear Chat
              </button>
            </div>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-4 min-h-48 max-h-[26rem]">
            {messages.length === 0 ? (
              <div className="flex h-full min-h-40 flex-col items-center justify-center text-center text-slate-400">
                <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-cyan-200">
                  J.A.R.V.I.S. Command Console Ready
                </h2>
                <p className="mt-1 max-w-md text-xs text-slate-400">
                  Issue a text prompt or voice directive. All requests honor offline-only boundaries, local Ollama fallback, and tool approvals.
                </p>
              </div>
            ) : (
              messages.slice(-50).map((m) => (
                <div key={m.id} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                      m.role === "user"
                        ? "border border-cyan-400/35 bg-cyan-500/15 text-slate-100"
                        : "border border-cyan-500/20 bg-slate-950/80 text-slate-100"
                    }`}
                  >
                    <div className="whitespace-pre-wrap break-words">
                      {m.content || (streaming ? "Thinking & streaming response..." : "")}
                    </div>

                    {m.toolCalls && m.toolCalls.length > 0 && (
                      <div className="mt-2 space-y-1.5 border-t border-slate-800 pt-2">
                        {m.toolCalls.map((tc, idx) => (
                          <div key={`${tc.id}-${idx}`} className="rounded-lg bg-slate-900/90 px-2.5 py-1.5 text-xs">
                            <div className="flex items-center gap-1.5 font-mono font-semibold text-amber-300">
                              <Wrench className="h-3 w-3" /> {tc.name}
                            </div>
                            <pre className="mt-1 overflow-x-auto text-[11px] text-slate-400">
                              {JSON.stringify(tc.parsedArguments, null, 2)}
                            </pre>
                          </div>
                        ))}
                      </div>
                    )}

                    {m.telemetry && (
                      <div className="mt-2 flex flex-wrap gap-2 border-t border-slate-800/80 pt-1.5 font-mono text-[10px] text-slate-400">
                        <span>{m.telemetry.model ?? selectedModel}</span>
                        {m.telemetry.provider && (
                          <span className="uppercase text-cyan-300">{m.telemetry.provider}</span>
                        )}
                        {m.telemetry.execution_device && (
                          <span className="rounded bg-slate-800 px-1.5 text-slate-300">
                            {m.telemetry.execution_device}
                          </span>
                        )}
                        {m.telemetry.cpu_fallback_used && (
                          <span className="rounded bg-sky-500/20 px-1.5 text-sky-300">
                            CPU Fallback
                          </span>
                        )}
                        {m.telemetry.fallback_used && (
                          <span className="rounded bg-amber-500/20 px-1.5 text-amber-300">
                            Local Fallback
                          </span>
                        )}
                        <span>· {m.telemetry.total_tokens ?? 0} tok</span>
                        <span>· {(m.telemetry.throughput_tok_per_sec ?? 0).toFixed(1)} tok/s</span>
                        {typeof m.telemetry.ttft === "number" && (
                          <span>· {Math.round(m.telemetry.ttft * 1000)} ms TTFT</span>
                        )}
                        {typeof m.telemetry.context_tokens === "number" && (
                          <span>· ctx {m.telemetry.context_tokens}</span>
                        )}
                        {m.telemetry.thinking_level && (
                          <span className="rounded bg-cyan-500/15 px-1.5 text-cyan-300">
                            {m.telemetry.thinking_level}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <form
            onSubmit={(e) => void handleSubmit(e)}
            className="border-t border-cyan-500/20 bg-slate-950/60 p-3 space-y-2"
          >
            {images.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {images.map((b64, i) => (
                  <div key={i} className="relative h-12 w-12 overflow-hidden rounded-lg border border-cyan-500/30">
                    <img src={`data:image/png;base64,${b64}`} alt="Attachment" className="h-full w-full object-cover" />
                  </div>
                ))}
              </div>
            )}
              {bgNotice && (
                <div className="flex items-center justify-between rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-200">
                  <span>
                    Background task dispatched (ID: <span className="font-mono">{bgNotice.taskId}</span> · {bgNotice.status})
                  </span>
                  <Link to="/tasks" className="font-semibold underline">
                    View Tasks
                  </Link>
                </div>
              )}
              <div className="flex items-center gap-2">
                <label
                  title="Attach image"
                  className="cursor-pointer rounded-xl border border-cyan-500/25 bg-slate-900/90 p-2.5 text-slate-400 hover:border-cyan-400/50 hover:text-cyan-300"
                >
                  <ImagePlus className="h-4 w-4" />
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    className="hidden"
                    onChange={(e) => handleImagePick(e.target.files)}
                  />
                </label>
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Enter command or query for J.A.R.V.I.S. (Ctrl+K Spotlight)..."
                  className="flex-1 bg-transparent px-2 py-2 text-sm text-slate-100 placeholder:text-slate-500 outline-none"
                />
                <button
                  type="button"
                  disabled={!input.trim()}
                  onClick={() => void handleRunInBackground()}
                  title="Queue heavy task asynchronously without blocking chat"
                  className="inline-flex items-center gap-1 rounded-xl border border-cyan-500/30 bg-slate-900/80 px-3 py-2 text-xs text-cyan-200 hover:border-cyan-400/60 disabled:opacity-45"
                >
                  Background
                </button>
                <button
                  type="submit"
                  disabled={streaming || !input.trim()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-cyan-600 px-4 py-2 text-xs font-semibold text-white shadow-[0_0_16px_rgba(6,182,212,0.28)] transition hover:bg-cyan-500 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  Execute
                </button>
              </div>
          </form>
        </div>
      </section>

      {/* Right Holographic Telemetry Rail */}
      <aside className="space-y-4 lg:col-span-4">
        {/* System Health HUD */}
        <div className="jarvis-hud-panel rounded-2xl p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
              <HardDrive className="h-4 w-4" />
              System Health
            </h3>
            <Link to="/monitor" className="text-[11px] text-cyan-400 hover:underline">
              Monitor
            </Link>
          </div>

          {!hw ? (
            <p className="text-xs text-slate-400">Waiting for `/v1/info` telemetry...</p>
          ) : (
            <div className="space-y-2.5 text-xs">
              <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2">
                <span className="text-slate-400">CPU</span>
                <span className="font-mono text-slate-200">{hw.cpu_cores} logical cores</span>
              </div>
              <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2">
                <span className="text-slate-400">RAM</span>
                <span className="font-mono text-slate-200">
                  {hw.ram_available_gb != null
                    ? `${hw.ram_available_gb} / ${hw.ram_gb} GB free (${hw.memory_load_pct ?? 0}% used)`
                    : `${hw.ram_gb} GB total`}
                </span>
              </div>
              <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2">
                <span className="text-slate-400">GPU</span>
                <span className="truncate max-w-48 font-mono text-slate-200">
                  {hw.gpu_name
                    ? `${hw.gpu_name} (${
                        hw.gpu_vram_used_gb != null
                          ? `${hw.gpu_vram_used_gb}/${hw.vram_gb}`
                          : hw.vram_gb
                      } GB)`
                    : "No dedicated GPU"}
                </span>
              </div>
              <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2">
                <span className="text-slate-400">Engines Ready</span>
                <span className="font-mono text-cyan-300">
                  {systemInfo.running_engines.length > 0
                    ? systemInfo.running_engines.join(", ")
                    : "None running"}
                </span>
              </div>
              {telemetrySummary && (
                <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2">
                  <span className="text-slate-400">Recorded Calls</span>
                  <span className="font-mono text-emerald-300">
                    {telemetrySummary.total_calls} ({Math.round(telemetrySummary.local_ratio * 100)}% local)
                  </span>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Active Tasks & Managed Agents */}
        <div className="jarvis-hud-panel rounded-2xl p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
              <ListChecks className="h-4 w-4" />
              Active Tasks & Agents
            </h3>
            <Link to="/tasks" className="text-[11px] text-cyan-400 hover:underline">
              Manage
            </Link>
          </div>

          <div className="space-y-2 text-xs">
            {tasks.length === 0 && agents.length === 0 ? (
              <p className="rounded-lg border border-slate-800/80 bg-slate-950/50 p-2.5 text-slate-400">
                No scheduled tasks or managed background agents running.
              </p>
            ) : (
              <>
                {tasks.slice(0, 3).map((t) => (
                  <div
                    key={t.id}
                    className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-slate-200">{t.name}</div>
                      <div className="font-mono text-[10px] text-slate-400">{t.schedule}</div>
                    </div>
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                  </div>
                ))}
                {agents.slice(0, 3).map((ag) => (
                  <div
                    key={ag.id}
                    className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-slate-200">{ag.name}</div>
                      <div className="font-mono text-[10px] text-slate-400">{ag.model}</div>
                    </div>
                    <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 text-[10px] text-cyan-300">
                      {ag.status}
                    </span>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>

        {/* Notifications & Pending Approvals */}
        <div className="jarvis-hud-panel rounded-2xl p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-cyan-300">
              <BellRing className="h-4 w-4" />
              Alerts & Approvals
            </h3>
            <Link to="/notifications" className="text-[11px] text-cyan-400 hover:underline">
              {unreadNotifications} unread
            </Link>
          </div>

          <div className="space-y-2 text-xs">
            {pendingApprovals.slice(0, 3).map((act) => (
              <div
                key={act.id}
                className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-2.5"
              >
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold text-amber-300">
                  <span className="flex items-center gap-1">
                    <ShieldAlert className="h-3.5 w-3.5" /> {act.action_type}
                  </span>
                  <span>{act.tier}</span>
                </div>
                <p className="mt-1 text-slate-200">{act.description}</p>
                <div className="mt-2 flex gap-1.5">
                  <button
                    type="button"
                    disabled={approvalBusy === act.id}
                    onClick={() => void resolvePending(act.id, true)}
                    className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-500"
                  >
                    <Check className="h-3 w-3" /> Approve
                  </button>
                  <button
                    type="button"
                    disabled={approvalBusy === act.id}
                    onClick={() => void resolvePending(act.id, false)}
                    className="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2 py-1 text-[11px] text-rose-300 hover:bg-rose-500/10"
                  >
                    <X className="h-3 w-3" /> Deny
                  </button>
                </div>
              </div>
            ))}

            {recentNotifications.slice(0, 3).map((n) => (
              <div
                key={n.id}
                className={`rounded-lg border px-3 py-2 ${
                  n.read ? "border-slate-800/80 bg-slate-950/40" : "border-cyan-500/35 bg-slate-950/80"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-slate-200">{n.title}</span>
                  <span className="font-mono text-[10px] text-slate-500">{n.severity}</span>
                </div>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  {n.confidential ? "[Protected Finding — inspect inside Jarvis Security]" : n.message}
                </p>
              </div>
            ))}

            {pendingApprovals.length === 0 && recentNotifications.length === 0 && (
              <p className="rounded-lg border border-slate-800/80 bg-slate-950/50 p-2.5 text-slate-400">
                All clear — no unread alerts or pending approvals.
              </p>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}
