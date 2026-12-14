import { create } from "zustand";
import { jarvisApi } from "./lib/api";
import type { ApprovalAction, BusEventItem, ChatMessage, SystemInfo } from "./lib/types";
import { repairToolCallJson } from "./lib/utils";

interface AppState {
  systemInfo: SystemInfo | null;
  connected: boolean;
  selectedModel: string;
  selectedAgent: string;
  sessionId: string;
  messages: ChatMessage[];
  streaming: boolean;
  activeStreamToken: string | null;
  spotlightOpen: boolean;
  liveEvents: BusEventItem[];
  pendingApprovals: ApprovalAction[];

  setSelectedModel: (model: string) => void;
  setSelectedAgent: (agent: string) => void;
  setSpotlightOpen: (open: boolean) => void;
  clearMessages: () => void;
  pushLiveEvent: (ev: BusEventItem) => void;
  refreshInfo: () => Promise<void>;
  refreshApprovals: () => Promise<void>;
  sendChatPrompt: (prompt: string, images?: string[]) => Promise<void>;
}

let abortCtrl: AbortController | null = null;

export const useAppStore = create<AppState>((set, get) => ({
  systemInfo: null,
  connected: false,
  selectedModel: "qwen3.5:2b",
  selectedAgent: "simple",
  sessionId: `web_${Math.random().toString(36).slice(2, 10)}`,
  messages: [],
  streaming: false,
  activeStreamToken: null,
  spotlightOpen: false,
  liveEvents: [],
  pendingApprovals: [],

  setSelectedModel: (selectedModel) => set({ selectedModel }),
  setSelectedAgent: (selectedAgent) => set({ selectedAgent }),
  setSpotlightOpen: (spotlightOpen) => set({ spotlightOpen }),
  clearMessages: () => {
    abortCtrl?.abort();
    set({
      messages: [],
      streaming: false,
      activeStreamToken: null,
      sessionId: `web_${Math.random().toString(36).slice(2, 10)}`,
    });
  },

  pushLiveEvent: (ev) =>
    set((st) => ({
      liveEvents: [ev, ...st.liveEvents].slice(0, 60),
    })),

  refreshInfo: async () => {
    try {
      const info = await jarvisApi.info();
      set({
        systemInfo: info,
        connected: true,
        selectedModel: get().selectedModel || info.default_model,
      });
    } catch {
      set({ connected: false });
    }
  },

  refreshApprovals: async () => {
    try {
      const res = await jarvisApi.pendingApprovals();
      set({ pendingApprovals: res.pending });
    } catch {
      // Ignore if auth not configured yet
    }
  },

  sendChatPrompt: async (prompt, images = []) => {
    const clean = prompt.trim();
    if (!clean) return;

    abortCtrl?.abort();
    abortCtrl = new AbortController();
    const streamToken = `st_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

    const userMsg: ChatMessage = {
      id: `u_${Date.now()}`,
      role: "user",
      content: clean,
      images: images.length ? images : undefined,
      timestamp: Date.now(),
    };
    const asstId = `a_${Date.now() + 1}`;
    const asstMsg: ChatMessage = {
      id: asstId,
      role: "assistant",
      content: "",
      toolCalls: [],
      timestamp: Date.now(),
    };

    const history = [...get().messages, userMsg];
    set({
      messages: [...history, asstMsg],
      streaming: true,
      activeStreamToken: streamToken,
    });

    try {
      await jarvisApi.streamChat(
        {
          model: get().selectedModel,
          agent: get().selectedAgent,
          session_id: get().sessionId,
          messages: history.map((m) => ({
            role: m.role,
            content: m.content,
            ...(m.images ? { images: m.images } : {}),
          })),
        },
        {
          onToken: (delta) => {
            if (get().activeStreamToken !== streamToken) return;
            set((st) => ({
              messages: st.messages.map((m) =>
                m.id === asstId ? { ...m, content: m.content + delta } : m
              ),
            }));
          },
          onToolCall: (rawTc) => {
            if (get().activeStreamToken !== streamToken) return;
            const tc = rawTc as { id?: string; function?: { name?: string; arguments?: string }; name?: string; arguments?: string };
            const fnName = tc.function?.name ?? tc.name ?? "tool";
            const rawArgs = tc.function?.arguments ?? tc.arguments ?? "{}";
            const parsedArgs =
              typeof rawArgs === "string"
                ? repairToolCallJson(rawArgs)
                : (rawArgs as Record<string, unknown>);
            set((st) => ({
              messages: st.messages.map((m) =>
                m.id === asstId
                  ? {
                      ...m,
                      toolCalls: [
                        ...(m.toolCalls ?? []),
                        {
                          id: tc.id ?? fnName,
                          name: fnName,
                          rawArguments: typeof rawArgs === "string" ? rawArgs : JSON.stringify(rawArgs),
                          parsedArguments: parsedArgs,
                        },
                      ],
                    }
                  : m
              ),
            }));
          },
          onTelemetry: (telemetry) => {
            if (get().activeStreamToken !== streamToken) return;
            set((st) => ({
              messages: st.messages.map((m) => (m.id === asstId ? { ...m, telemetry } : m)),
            }));
          },
          onError: (msg) => {
            if (get().activeStreamToken !== streamToken) return;
            set((st) => ({
              messages: st.messages.map((m) =>
                m.id === asstId ? { ...m, content: `Error: ${msg}` } : m
              ),
            }));
          },
        },
        abortCtrl.signal
      );
    } catch (err) {
      if (get().activeStreamToken !== streamToken) return;
      const errMsg = err instanceof Error ? err.message : "Request failed";
      set((st) => ({
        messages: st.messages.map((m) =>
          m.id === asstId && !m.content ? { ...m, content: `Error: ${errMsg}` } : m
        ),
      }));
    } finally {
      if (get().activeStreamToken === streamToken) {
        set({ streaming: false, activeStreamToken: null });
      }
    }
  },
}));
