import { useEffect } from "react";
import { useAppStore } from "../store";
import { getApiConfig } from "./api";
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
            }
          } catch {
            // Ignore malformed socket frames cleanly
          }
        };
        ws.onclose = () => {
          if (!closed) {
            timer = window.setTimeout(connect, 5000);
          }
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        timer = window.setTimeout(connect, 8000);
      }
    };

    connect();
    return () => {
      closed = true;
      if (timer !== null) window.clearTimeout(timer);
      ws?.close();
    };
  }, [pushLiveEvent, refreshApprovals]);
}
