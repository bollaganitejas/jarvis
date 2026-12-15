import { create } from "zustand";
import { jarvisApi } from "./lib/api";
import type {
  ApprovalAction,
  BusEventItem,
  ChatMessage,
  ModelItem,
  NotificationItem,
  RuntimeStatus,
  SystemInfo,
  VoiceStatus,
} from "./lib/types";
import { repairToolCallJson } from "./lib/utils";

const THEME_STORAGE_KEY = "jarvis.theme";

function loadInitialTheme(): "dark" | "light" {
  try {
    const v = localStorage.getItem(THEME_STORAGE_KEY);
    return v === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function applyDocumentTheme(theme: "dark" | "light"): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.classList.remove("dark", "light");
  root.classList.add(theme);
  root.setAttribute("data-theme", theme);
}

interface AppState {
  theme: "dark" | "light";
  systemInfo: SystemInfo | null;
  connected: boolean;
  modelsList: ModelItem[];
  selectedModel: string;
  modelManuallySelected: boolean;
  selectedAgent: string;
  taskType: string;
  modelOverride: boolean;
  responseStyle: "brief" | "normal" | "detailed";
  runtimeStatus: RuntimeStatus | null;
  voiceStatus: VoiceStatus | null;
  unreadNotifications: number;
  recentNotifications: NotificationItem[];
  sessionId: string;
  messages: ChatMessage[];
  streaming: boolean;
  activeStreamToken: string | null;
  spotlightOpen: boolean;
  liveEvents: BusEventItem[];
  pendingApprovals: ApprovalAction[];
  lastError: string | null;
  micListening: boolean;
  speakingNow: boolean;
  activityOpen: boolean;

  setTheme: (theme: "dark" | "light") => void;
  toggleTheme: () => void;
  setSelectedModel: (model: string) => void;
  setSelectedAgent: (agent: string) => void;
  setTaskType: (taskType: string) => void;
  setModelOverride: (override: boolean) => void;
  setResponseStyle: (style: "brief" | "normal" | "detailed") => void;
  stopStreaming: () => void;
  setSpotlightOpen: (open: boolean) => void;
  setMicListening: (listening: boolean) => void;
  setSpeakingNow: (speaking: boolean) => void;
  setActivityOpen: (open: boolean) => void;
  clearError: () => void;
  clearMessages: () => void;
  loadSession: (sessionId: string) => Promise<void>;
  pushLiveEvent: (ev: BusEventItem) => void;
  refreshInfo: () => Promise<void>;
  refreshModels: () => Promise<void>;
  refreshRuntimeStatus: (refreshProbe?: boolean) => Promise<void>;
  toggleOfflineOnly: (offlineOnly: boolean) => Promise<void>;
  refreshVoiceStatus: () => Promise<void>;
  refreshNotifications: () => Promise<void>;
  refreshApprovals: () => Promise<void>;
  sendChatPrompt: (prompt: string, images?: string[]) => Promise<void>;
}

let abortCtrl: AbortController | null = null;
let modelsFetchPromise: Promise<void> | null = null;
const MAX_UI_MESSAGES = 80;
const initialTheme = loadInitialTheme();
applyDocumentTheme(initialTheme);

export const useAppStore = create<AppState>((set, get) => ({
  theme: initialTheme,
  systemInfo: null,
  connected: false,
  modelsList: [],
  selectedModel: "qwen2.5:3b",
  modelManuallySelected: false,
  selectedAgent: "simple",
  taskType: "",
  modelOverride: false,
  responseStyle: "normal",
  runtimeStatus: null,
  voiceStatus: null,
  unreadNotifications: 0,
  recentNotifications: [],
  sessionId: `web_${Math.random().toString(36).slice(2, 10)}`,
  messages: [],
  streaming: false,
  activeStreamToken: null,
  spotlightOpen: false,
  liveEvents: [],
  pendingApprovals: [],
  lastError: null,
  micListening: false,
  speakingNow: false,
  activityOpen: false,

  setTheme: (theme) => {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage failures cleanly
    }
    applyDocumentTheme(theme);
    set({ theme });
  },
  toggleTheme: () => {
    const next = get().theme === "dark" ? "light" : "dark";
    get().setTheme(next);
  },

  setSelectedModel: (selectedModel) => set({ selectedModel, modelManuallySelected: true }),
  setSelectedAgent: (selectedAgent) => set({ selectedAgent }),
  setTaskType: (taskType) => set({ taskType }),
  setModelOverride: (modelOverride) => set({ modelOverride }),
  setResponseStyle: (responseStyle) => {
    set({ responseStyle });
    void jarvisApi.updateRouter({ response_style: responseStyle }).catch(() => {});
  },
  stopStreaming: () => {
    abortCtrl?.abort();
    set({ streaming: false, activeStreamToken: null });
  },
  setSpotlightOpen: (spotlightOpen) => set({ spotlightOpen }),
  setMicListening: (micListening) => set({ micListening }),
  setSpeakingNow: (speakingNow) => set({ speakingNow }),
  setActivityOpen: (activityOpen) => set({ activityOpen }),
  clearError: () => set({ lastError: null }),
  clearMessages: () => {
    abortCtrl?.abort();
    set({
      messages: [],
      streaming: false,
      activeStreamToken: null,
      lastError: null,
      sessionId: `web_${Math.random().toString(36).slice(2, 10)}`,
    });
  },
  loadSession: async (sessionId) => {
    try {
      const detail = await jarvisApi.getSession(sessionId);
      set({
        sessionId: detail.session_id,
        messages: detail.messages.map((m) => ({
          id: m.id,
          role: m.role === "assistant" || m.role === "system" ? m.role : "user",
          content: m.content,
          timestamp: m.timestamp * 1000,
        })),
        lastError: null,
      });
    } catch (e) {
      set({ lastError: e instanceof Error ? e.message : "Failed to load conversation" });
    }
  },

  pushLiveEvent: (ev) =>
    set((st) => ({
      liveEvents: [ev, ...st.liveEvents].slice(0, 40),
    })),

  refreshModels: async () => {
    if (modelsFetchPromise) return modelsFetchPromise;
    modelsFetchPromise = jarvisApi
      .models()
      .then((res) => {
        set({ modelsList: res.data ?? [] });
      })
      .catch(() => {})
      .finally(() => {
        modelsFetchPromise = null;
      });
    return modelsFetchPromise;
  },

  refreshInfo: async () => {
    try {
      const info = await jarvisApi.info();
      const st = get();
      const resolvedModel =
        st.modelManuallySelected && st.selectedModel
          ? st.selectedModel
          : info.default_model || st.selectedModel;
      set({
        systemInfo: info,
        connected: true,
        selectedModel: resolvedModel,
        ...(info.runtime_status
          ? {
              runtimeStatus: info.runtime_status,
              ...(info.runtime_status.response_style
                ? { responseStyle: info.runtime_status.response_style }
                : {}),
            }
          : {}),
      });
    } catch {
      set({ connected: false });
    }
  },

  refreshRuntimeStatus: async (refreshProbe = false) => {
    try {
      const runtimeStatus = await jarvisApi.runtimeStatus(refreshProbe);
      set({ runtimeStatus });
    } catch {
      // Ignore if endpoint unavailable
    }
  },

  toggleOfflineOnly: async (offlineOnly) => {
    try {
      const runtimeStatus = await jarvisApi.setRuntimeMode({ offline_only: offlineOnly });
      set({ runtimeStatus });
    } catch {
      // Ignore transient error cleanly
    }
  },

  refreshVoiceStatus: async () => {
    try {
      const voiceStatus = await jarvisApi.voiceStatus();
      set({ voiceStatus });
    } catch {
      // Ignore when optional in mocks
    }
  },

  refreshNotifications: async () => {
    try {
      const res = await jarvisApi.notifications(false, 25);
      set({
        recentNotifications: res.notifications,
        unreadNotifications: res.unread_count,
      });
    } catch {
      // Ignore when optional in mocks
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

    const history = [...get().messages, userMsg].slice(-MAX_UI_MESSAGES);
    set({
      messages: [...history, asstMsg].slice(-MAX_UI_MESSAGES),
      streaming: true,
      activeStreamToken: streamToken,
      lastError: null,
    });

    try {
      const stNow = get();
      const useExplicitModel = stNow.modelOverride || stNow.modelManuallySelected;
      const sendHistory = history.slice(-16);
      await jarvisApi.streamChat(
        {
          ...(useExplicitModel ? { model: stNow.selectedModel } : {}),
          agent: stNow.selectedAgent,
          session_id: stNow.sessionId,
          ...(stNow.taskType ? { task_type: stNow.taskType } : {}),
          model_override: stNow.modelOverride,
          response_style: stNow.responseStyle,
          messages: sendHistory.map((m, idx) => ({
            role: m.role,
            content: m.content,
            ...(idx === sendHistory.length - 1 && m.images ? { images: m.images } : {}),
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
            const tc = rawTc as {
              id?: string;
              function?: { name?: string; arguments?: string };
              name?: string;
              arguments?: string;
            };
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
              lastError: msg,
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
      if (err instanceof DOMException && err.name === "AbortError") {
        set((st) => ({
          messages: st.messages.map((m) =>
            m.id === asstId && !m.content ? { ...m, content: "[Response cancelled.]" } : m
          ),
        }));
        return;
      }
      const errMsg = err instanceof Error ? err.message : "Request failed";
      set((st) => ({
        lastError: errMsg,
        messages: st.messages.map((m) =>
          m.id === asstId
            ? {
                ...m,
                content: m.content
                  ? `${m.content}\n\n[Interrupted: ${errMsg}]`
                  : `Error: ${errMsg}`,
              }
            : m
        ),
      }));
    } finally {
      if (get().activeStreamToken === streamToken) {
        set({ streaming: false, activeStreamToken: null });
      }
    }
  },
}));
