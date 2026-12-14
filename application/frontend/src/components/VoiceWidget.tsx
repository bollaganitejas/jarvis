import { Mic, MicOff, VolumeX } from "lucide-react";
import { jarvisApi } from "../lib/api";
import { useAppStore } from "../store";

export function VoiceWidget() {
  const voiceStatus = useAppStore((s) => s.voiceStatus);
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);

  const state = voiceStatus?.state ?? "idle";
  const speaking = state === "speaking";
  const listening = state === "listening" || state === "follow_up";

  const handleClick = async () => {
    try {
      if (speaking) {
        await jarvisApi.voiceInterrupt();
      } else {
        await jarvisApi.voiceWake("hey jarvis");
      }
      await refreshVoiceStatus();
    } catch {
      // Ignore if offline or mock mode
    }
  };

  return (
    <button
      type="button"
      onClick={() => void handleClick()}
      title={speaking ? "Interrupt Jarvis speech (Barge-in)" : "Wake Jarvis Voice ('Hey Jarvis')"}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
        speaking
          ? "border-amber-500/60 bg-amber-500/15 text-amber-300"
          : listening
          ? "border-cyan-500/60 bg-cyan-500/15 text-cyan-300 animate-pulse"
          : "border-slate-700/70 bg-slate-900/80 text-slate-300 hover:border-cyan-500/50"
      }`}
    >
      {speaking ? (
        <VolumeX className="h-3.5 w-3.5" />
      ) : listening ? (
        <Mic className="h-3.5 w-3.5" />
      ) : (
        <MicOff className="h-3.5 w-3.5 text-slate-400" />
      )}
      <span className="hidden md:inline capitalize">Voice: {state.replace("_", " ")}</span>
    </button>
  );
}
