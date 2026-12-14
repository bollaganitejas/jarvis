import { ImagePlus, Mic, Send, Square, Trash2, Volume2, Wrench } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { jarvisApi } from "../lib/api";
import type { ModelItem } from "../lib/types";
import { useAppStore } from "../store";

export function ChatPage() {
  const {
    messages,
    streaming,
    selectedModel,
    selectedAgent,
    systemInfo,
    setSelectedModel,
    setSelectedAgent,
    clearMessages,
    sendChatPrompt,
  } = useAppStore();

  const [input, setInput] = useState("");
  const [models, setModels] = useState<ModelItem[]>([]);
  const [images, setImages] = useState<string[]>([]);
  const [recording, setRecording] = useState(false);
  const [speechErr, setSpeechErr] = useState("");
  const mediaRecRef = useRef<MediaRecorder | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    jarvisApi
      .models()
      .then((res) => setModels(res.data))
      .catch(() => {
        /* keep default list */
      });
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const handleImagePick = (files: FileList | null) => {
    if (!files) return;
    Array.from(files).forEach((f) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result ?? "");
        const b64 = res.includes(",") ? res.split(",", 2)[1] : res;
        if (b64) setImages((prev) => [...prev, b64]);
      };
      reader.readAsDataURL(f);
    });
  };

  const toggleRecording = async () => {
    setSpeechErr("");
    if (recording && mediaRecRef.current) {
      mediaRecRef.current.stop();
      setRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      rec.ondataavailable = (ev) => chunks.push(ev.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        try {
          const blob = new Blob(chunks, { type: "audio/wav" });
          const res = await jarvisApi.transcribeAudio(blob);
          setInput((prev) => `${prev} ${res.text}`.trim());
        } catch (e) {
          setSpeechErr(e instanceof Error ? e.message : "STT transcription failed");
        }
      };
      mediaRecRef.current = rec;
      rec.start();
      setRecording(true);
    } catch {
      setSpeechErr("Microphone unavailable or permission denied.");
    }
  };

  const handlePlayTts = async (text: string) => {
    setSpeechErr("");
    try {
      const wav = await jarvisApi.synthesizeSpeech(text, "local");
      const url = URL.createObjectURL(wav);
      const audio = new Audio(url);
      await audio.play();
    } catch (e) {
      setSpeechErr(e instanceof Error ? e.message : "TTS playback failed");
    }
  };

  const handleSubmit = async () => {
    if (!input.trim() || streaming) return;
    const text = input;
    const picked = images;
    setInput("");
    setImages([]);
    await sendChatPrompt(text, picked);
  };

  return (
    <div className="mx-auto flex h-full max-w-4xl flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Model selector"
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            {(models.length ? models : [{ id: selectedModel }]).map((m) => (
              <option key={m.id} value={m.id}>
                {m.id}
              </option>
            ))}
          </select>

          <select
            aria-label="Agent selector"
            value={selectedAgent}
            onChange={(e) => setSelectedAgent(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            {(systemInfo?.agents?.length ? systemInfo.agents : ["simple", "native_react", "deep_research"]).map(
              (ag) => (
                <option key={ag} value={ag}>
                  agent: {ag}
                </option>
              )
            )}
          </select>
        </div>

        <button
          type="button"
          onClick={clearMessages}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
        >
          <Trash2 className="h-3.5 w-3.5" /> New Session
        </button>
      </div>

      {speechErr && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
          {speechErr}
        </div>
      )}

      <div className="flex-1 space-y-4 overflow-y-auto pr-1">
        {messages.length === 0 ? (
          <div className="flex h-64 flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center">
            <img src="/jarvis-mark.svg" alt="Jarvis" className="mb-3 h-10 w-10 opacity-80" />
            <h2 className="text-base font-semibold text-white">Local-First Assistant Ready</h2>
            <p className="mt-1 max-w-md text-xs text-slate-400">
              Prompts pass through unified Guardrails redaction, local or cloud routing, and live
              token/cost telemetry.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-2xl p-4 ${
                msg.role === "user"
                  ? "ml-auto max-w-2xl border border-cyan-500/30 bg-cyan-950/30"
                  : "max-w-3xl border border-slate-800 bg-slate-900/80"
              }`}
            >
              <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
                <span className="font-semibold uppercase tracking-wider text-slate-300">
                  {msg.role}
                </span>
                {msg.role === "assistant" && msg.content && (
                  <button
                    type="button"
                    onClick={() => void handlePlayTts(msg.content)}
                    className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-slate-400 hover:bg-slate-800 hover:text-cyan-300"
                  >
                    <Volume2 className="h-3 w-3" /> Speak
                  </button>
                )}
              </div>

              {msg.toolCalls && msg.toolCalls.length > 0 && (
                <div className="mb-2 space-y-1.5">
                  {msg.toolCalls.map((tc, idx) => (
                    <div
                      key={`${tc.id}_${idx}`}
                      className="rounded-lg border border-slate-700/70 bg-slate-950/80 px-3 py-2 text-xs"
                    >
                      <div className="flex items-center gap-1.5 font-mono text-cyan-300">
                        <Wrench className="h-3 w-3" /> {tc.name}
                      </div>
                      <pre className="mt-1 overflow-x-auto text-[11px] text-slate-400">
                        {JSON.stringify(tc.parsedArguments, null, 2)}
                      </pre>
                    </div>
                  ))}
                </div>
              )}

              <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-100">
                {msg.content || (streaming && msg.role === "assistant" ? "Thinking..." : "")}
              </div>

              {msg.telemetry && (
                <div className="mt-3 flex flex-wrap gap-3 border-t border-slate-800 pt-2 text-[11px] text-slate-400">
                  <span>Engine: {msg.telemetry.engine ?? "—"}</span>
                  <span>Tokens: {msg.telemetry.total_tokens ?? 0}</span>
                  <span>Latency: {(msg.telemetry.latency_seconds ?? 0).toFixed(2)}s</span>
                  <span>Throughput: {(msg.telemetry.throughput_tok_per_sec ?? 0).toFixed(1)} tok/s</span>
                  <span>Saved: ${(msg.telemetry.estimated_savings_usd ?? 0).toFixed(4)}</span>
                  <span>Energy method: {msg.telemetry.energy_method ?? "none"}</span>
                </div>
              )}
            </div>
          ))
        )}
        <div ref={endRef} />
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-3">
        {images.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-2">
            {images.map((b64, i) => (
              <div key={i} className="relative">
                <img
                  src={`data:image/png;base64,${b64}`}
                  alt="Attachment preview"
                  className="h-12 w-12 rounded-lg object-cover ring-1 ring-slate-700"
                />
                <button
                  type="button"
                  onClick={() => setImages((prev) => prev.filter((_, idx) => idx !== i))}
                  className="absolute -top-1 -right-1 rounded-full bg-slate-950 px-1 text-[10px] text-rose-300"
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        <div className="flex items-end gap-2">
          <label className="cursor-pointer rounded-xl border border-slate-700 p-2 text-slate-300 hover:bg-slate-800">
            <ImagePlus className="h-4 w-4" />
            <input
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => handleImagePick(e.target.files)}
            />
          </label>
          <button
            type="button"
            onClick={() => void toggleRecording()}
            aria-label="Voice input"
            className={`rounded-xl border p-2 transition ${
              recording
                ? "border-rose-500 bg-rose-500/20 text-rose-300"
                : "border-slate-700 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {recording ? <Square className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleSubmit();
              }
            }}
            placeholder="Message Jarvis (Enter to send, Shift+Enter for newline)..."
            className="min-h-[44px] flex-1 resize-none rounded-xl border border-slate-700/80 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={() => void handleSubmit()}
            disabled={streaming || !input.trim()}
            className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-emerald-500 px-4 text-xs font-semibold text-slate-950 transition hover:brightness-110 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            <span>Send</span>
          </button>
        </div>
      </div>
    </div>
  );
}
