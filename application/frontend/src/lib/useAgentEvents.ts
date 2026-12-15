import { useEffect } from "react";
import { useAppStore } from "../store";
import { getApiConfig } from "./api";
import { playBase64Wav } from "./audio";
import type { BusEventItem } from "./types";

function encodeBase64Url(input: string): string {
  const bytes = new TextEncoder().encode(input);
  let binary = "";
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function useAgentEvents(): void {
  const pushLiveEvent = useAppStore((s) => s.pushLiveEvent);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);
  const refreshRuntimeStatus = useAppStore((s) => s.refreshRuntimeStatus);
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);
  const refreshNotifications = useAppStore((s) => s.refreshNotifications);

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let timer: number | null = null;

    const connect = () => {
      if (closed) return;
      const { baseUrl, apiKey } = getApiConfig();
      const origin = baseUrl || window.location.origin;
      const wsUrl = origin.replace(/^http/i, "ws") + "/v1/agents/events";
      const subprotocols = apiKey
        ? ["openjarvis.auth.v1", `openjarvis.key.b64url.${encodeBase64Url(apiKey)}`]
        : undefined;

      try {
        ws = subprotocols ? new WebSocket(wsUrl, subprotocols) : new WebSocket(wsUrl);
        ws.onmessage = (ev) => {
          try {
            const parsed = JSON.parse(String(ev.data)) as BusEventItem & { type?: string };
            if (parsed.type === "connected" || !parsed.event_type) return;
            pushLiveEvent(parsed);
            if (parsed.event_type.startsWith("approval.")) {
              void refreshApprovals();
            } else if (parsed.event_type === "runtime.mode_changed" || parsed.event_type === "model.routed") {
              void refreshRuntimeStatus();
            } else if (parsed.event_type === "voice.event") {
              void refreshVoiceStatus();
              const audioB64 = parsed.payload?.audio_base64;
              if (
                parsed.payload?.event === "notification_spoken" &&
                typeof audioB64 === "string" &&
                audioB64
              ) {
                const st = useAppStore.getState();
                const voiceCfg = st.voiceStatus?.settings;
                if (voiceCfg?.voice_enabled !== false) {
                  playBase64Wav(
                    audioB64,
                    {
                      onStart: () => st.setSpeakingNow(true),
                      onEnd: () => st.setSpeakingNow(false),
                    },
                    {
                      volume: voiceCfg?.volume ?? 1.0,
                      outputDeviceId: voiceCfg?.output_device,
                    }
                  );
                }
              } else if (parsed.payload?.event === "barge_in_interrupted") {
                useAppStore.getState().setSpeakingNow(false);
              }
            } else if (parsed.event_type === "notification.created") {
              void refreshNotifications();
            }
          } catch {
            // Ignore malformed socket frames cleanly
          }
        };
        ws.onclose = () => {
          if (!closed) {
            const delay = typeof document !== "undefined" && document.hidden ? 20000 : 10000;
            timer = window.setTimeout(connect, delay);
          }
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        timer = window.setTimeout(connect, 12000);
      }
    };

    const onVisibility = () => {
      if (typeof document !== "undefined" && !document.hidden && ws?.readyState !== WebSocket.OPEN) {
        if (timer) {
          window.clearTimeout(timer);
          timer = null;
        }
        connect();
      }
    };

    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibility);
    }
    connect();
    return () => {
      closed = true;
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibility);
      }
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, [
    pushLiveEvent,
    refreshApprovals,
    refreshNotifications,
    refreshRuntimeStatus,
    refreshVoiceStatus,
  ]);
}
