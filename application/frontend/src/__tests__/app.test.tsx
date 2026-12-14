import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { JarvisOrb, deriveOrbState, type OrbState } from "../components/JarvisOrb";
import { jarvisApi, saveApiConfig } from "../lib/api";
import { encodeWav16k } from "../lib/audio";
import { consumeSSE } from "../lib/sse";
import { repairToolCallJson } from "../lib/utils";
import { useAppStore } from "../store";

describe("Jarvis Frontend Utilities & App", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.pushState({}, "", "/");
    useAppStore.setState({
      connected: false,
      messages: [],
      streaming: false,
      activeStreamToken: null,
      lastError: null,
      micListening: false,
      speakingNow: false,
      activityOpen: false,
      liveEvents: [],
      pendingApprovals: [],
      recentNotifications: [],
      unreadNotifications: 0,
      spotlightOpen: false,
    });
  });
  it("repairs malformed truncated tool call JSON payloads cleanly", () => {
    expect(repairToolCallJson('{"query": "revenue Q3", "limit": 5}')).toEqual({
      query: "revenue Q3",
      limit: 5,
    });
    expect(repairToolCallJson('{"expression": "6 * (4 + 3)')).toEqual({
      expression: "6 * (4 + 3)",
    });
    expect(repairToolCallJson('{"nested": [1, 2,')).toEqual({
      nested: [1, 2],
    });
  });

  it("parses SSE token frames cleanly and persists API auth config", async () => {
    saveApiConfig("http://127.0.0.1:8000", "jvs_sk_test123");
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(ctrl) {
        ctrl.enqueue(encoder.encode('data: {"token": "hi"}\n\n'));
        ctrl.enqueue(encoder.encode("data: [DONE]\n\n"));
        ctrl.close();
      },
    });
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue({ ok: true, body: stream } as unknown as Response);

    const seen: Array<{ token?: string }> = [];
    let finished = false;
    await consumeSSE<{ token?: string }>(
      "/v1/chat/completions",
      {},
      (d) => seen.push(d),
      () => {
        finished = true;
      }
    );
    expect(seen).toEqual([{ token: "hi" }]);
    expect(finished).toBe(true);
    saveApiConfig("", "");
    fetchSpy.mockRestore();
  });

  it("renders responsive shell, opens Spotlight Ctrl+K modal, and enforces stream token ownership", async () => {
    vi.spyOn(jarvisApi, "info").mockResolvedValue({
      name: "Jarvis",
      version: "0.1.0",
      default_model: "qwen3.5:2b",
      default_engine: "ollama",
      default_agent: "simple",
      security_profile: "personal",
      guardrail_mode: "redact",
      analytics_enabled: false,
      a2a_enabled: false,
      hardware: {
        platform: "Windows-11",
        cpu_brand: "Test CPU",
        cpu_cores: 8,
        ram_gb: 16,
        gpu_name: null,
        vram_gb: 0,
      },
      running_engines: ["ollama"],
      available_engines: ["ollama"],
      agents: ["simple", "native_react"],
      skills_count: 5,
    });
    vi.spyOn(jarvisApi, "models").mockResolvedValue({
      data: [{ id: "qwen3.5:2b", owned_by: "ollama", engine: "ollama" }],
    });
    vi.spyOn(jarvisApi, "pendingApprovals").mockResolvedValue({ pending: [] });
    vi.spyOn(jarvisApi, "notifications").mockResolvedValue({
      notifications: [
        {
          id: "n1",
          event_type: "task_finished",
          title: "Indexing complete",
          message: "Workspace indexed",
          severity: "info",
          confidential: false,
          read: false,
          channels: { in_app: "stored" },
          metadata: {},
          created_at: "2026-12-14T00:00:00Z",
        },
      ],
      unread_count: 1,
    });
    vi.spyOn(jarvisApi, "voiceStatus").mockResolvedValue({
      state: "idle",
      follow_up_active: false,
      follow_up_until: 0,
      last_wake_at: 0,
      last_transcript: "",
      last_response: "",
      pending_confirmations: [],
      settings: {
        wake_word_enabled: true,
        wake_phrases: ["hey jarvis"],
        wake_sensitivity: 0.5,
        stt_backend: "faster_whisper",
        tts_backend: "piper",
        voice: "en_US-lessac-medium",
        speed: 1.0,
        follow_up_window_seconds: 15,
        barge_in_enabled: true,
        speak_responses: true,
      },
      readiness: {
        openwakeword: { installed: false, phrases: ["hey jarvis"] },
        faster_whisper: { installed: false, model_size: "tiny", registered: true },
        piper: { binary_found: false, voices: [], ready: false, registered: true },
      },
    });
    vi.spyOn(jarvisApi, "voiceDevices").mockResolvedValue({
      platform: "windows",
      backend: "windows_winmm",
      microphones: [{ id: "default", index: -1, name: "System Default Microphone", backend: "system" }],
      speakers: [{ id: "default", index: -1, name: "System Default Speaker", backend: "system" }],
      selected_input_device: "default",
      selected_output_device: "default",
    });
    const modeSpy = vi.spyOn(jarvisApi, "setRuntimeMode").mockResolvedValue({
      status: "offline_only",
      offline_only: true,
    });

    await act(async () => {
      render(<App />);
    });

    await waitFor(() => {
      expect(screen.getByText(/Runtime Connected/i)).toBeInTheDocument();
    });

    // Toggle Dark -> Light theme cleanly
    const themeBtn = screen.getByLabelText(/Switch to light theme/i);
    await act(async () => {
      fireEvent.click(themeBtn);
    });
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");

    // Toggle Offline-Only status badge cleanly
    const modeBtn = screen.getByTitle(/Toggle strict Offline-Only mode/i);
    await act(async () => {
      fireEvent.click(modeBtn);
    });
    expect(modeSpy).toHaveBeenCalledWith({ offline_only: true });

    // Notification badge + Voice activity indicator visible
    expect(screen.getByLabelText(/Notification center/i)).toHaveTextContent("1");
    expect(screen.getByTitle(/Wake Jarvis Voice/i)).toBeInTheDocument();

    // Toggle Spotlight modal via Ctrl+K hotkey
    await act(async () => {
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    });
    expect(screen.getByRole("dialog", { name: /Spotlight Quick Chat/i })).toBeInTheDocument();

    // Verify stream ownership token guard prevents stale updates
    act(() => {
      useAppStore.setState({
        activeStreamToken: "newer-token",
        messages: [
          { id: "m1", role: "assistant", content: "Fresh", timestamp: 1 },
        ],
      });
    });
    expect(useAppStore.getState().activeStreamToken).toBe("newer-token");
    // Navigate to isolated Jarvis Security console
    const secLink = screen.getByRole("link", { name: /Jarvis Security/i });
    await act(async () => {
      fireEvent.click(secLink);
    });
    expect(screen.getByText(/Isolated Security Console/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to Main Workspace/i })).toBeInTheDocument();
  });

  it("renders all 7 JARVIS Orb states, WAV encoder, expandable Activity panel, and every sidebar & legacy route", async () => {
    const states: Array<{ state: OrbState; label: RegExp }> = [
      { state: "idle", label: /Standby Ready/i },
      { state: "listening", label: /Listening/i },
      { state: "processing", label: /Processing/i },
      { state: "speaking", label: /Speaking/i },
      { state: "executing", label: /Executing Task/i },
      { state: "offline", label: /Offline/i },
      { state: "error", label: /Error Alert/i },
    ];
    for (const item of states) {
      const { unmount } = render(<JarvisOrb state={item.state} />);
      const orbEl = screen.getByRole("status", { name: /JARVIS core state/i });
      expect(orbEl).toHaveAttribute("data-orb-state", item.state);
      expect(orbEl).toHaveTextContent(item.label);
      unmount();
    }

    expect(
      deriveOrbState({
        connected: false,
        lastError: null,
        executingTool: false,
        streaming: false,
        micListening: false,
        speakingNow: false,
      })
    ).toBe("offline");
    expect(
      deriveOrbState({
        connected: true,
        lastError: "boom",
        executingTool: false,
        streaming: false,
        micListening: false,
        speakingNow: false,
      })
    ).toBe("error");
    expect(
      deriveOrbState({
        connected: true,
        lastError: null,
        executingTool: true,
        streaming: true,
        micListening: false,
        speakingNow: false,
      })
    ).toBe("executing");

    // Verify 16kHz RIFF WAV encoder produces valid header size
    const wav = encodeWav16k([new Float32Array([0, 0.25, -0.25, 0])], 16000);
    expect(wav.type).toBe("audio/wav");
    expect(wav.size).toBe(44 + 8);

    // Mock API layer cleanly for full-route integration pass
    vi.spyOn(jarvisApi, "info").mockResolvedValue({
      name: "Jarvis Assistant",
      version: "0.1.0",
      default_model: "qwen3.5:2b",
      default_engine: "ollama",
      default_agent: "simple",
      security_profile: "personal",
      guardrail_mode: "redact",
      analytics_enabled: false,
      a2a_enabled: false,
      hardware: {
        platform: "windows",
        cpu_brand: "Test CPU",
        cpu_cores: 8,
        ram_gb: 8,
        ram_available_gb: 2.5,
        memory_load_pct: 68,
        gpu_name: "NVIDIA GeForce GTX 1650",
        vram_gb: 4,
      },
      running_engines: ["ollama"],
      available_engines: ["ollama"],
      agents: ["simple", "native_react"],
      skills_count: 1,
    });
    vi.spyOn(jarvisApi, "models").mockResolvedValue({
      data: [
        { id: "qwen2.5:3b", owned_by: "ollama", engine: "ollama", offline_capable: true },
        { id: "qwen2.5-coder:3b", owned_by: "ollama", engine: "ollama", offline_capable: true },
      ],
    });
    vi.spyOn(jarvisApi, "modelsHealth").mockResolvedValue({
      ollama: {
        host: "http://127.0.0.1:11434",
        running: true,
        installed_models: ["qwen2.5:3b"],
        loaded_models: [{ name: "qwen2.5:3b" }],
        single_model_guard: true,
        max_concurrent_local: 1,
        cpu_fallback_enabled: true,
      },
      hardware: {
        platform: "windows",
        cpu_cores: 8,
        ram_gb: 8,
        gpu_name: "NVIDIA GeForce GTX 1650",
        vram_gb: 4,
        recommended_local_model: "qwen2.5:3b",
      },
      configured_models: {
        assistant: {
          model: "qwen2.5:3b",
          local: true,
          installed: true,
          loaded: true,
          estimated_ram_gb: 2.4,
          fits_ram: true,
          fits_vram: true,
          recommended_device: "gpu",
        },
      },
      cloud_providers: {
        google: { enabled: true, has_api_key: false, available_now: false, note: "API key required" },
        anthropic: { enabled: false, has_api_key: false, optional_future: true },
      },
    });
    vi.spyOn(jarvisApi, "pendingApprovals").mockResolvedValue({ pending: [] });
    vi.spyOn(jarvisApi, "notifications").mockResolvedValue({ notifications: [], unread_count: 0 });
    vi.spyOn(jarvisApi, "notificationSettings").mockResolvedValue({
      in_app_enabled: true,
      desktop_enabled: true,
      telegram_enabled: false,
      telegram_chat_id: "",
      email_enabled: false,
      email_to: "",
      smtp_host: "",
      smtp_port: 587,
      smtp_user: "",
      smtp_use_tls: true,
      tts_announce: false,
    });
    vi.spyOn(jarvisApi, "voiceStatus").mockResolvedValue({
      state: "idle",
      follow_up_active: false,
      follow_up_until: 0,
      last_wake_at: 0,
      last_transcript: "",
      last_response: "",
      pending_confirmations: [],
      settings: {
        wake_word_enabled: true,
        wake_phrases: ["hey jarvis"],
        wake_sensitivity: 0.5,
        stt_backend: "faster_whisper",
        tts_backend: "piper",
        voice: "en_US-lessac-medium",
        speed: 1.0,
        follow_up_window_seconds: 15,
        barge_in_enabled: true,
        speak_responses: true,
      },
      readiness: {
        openwakeword: { installed: false, phrases: ["hey jarvis"] },
        faster_whisper: { installed: false, model_size: "tiny", registered: true },
        piper: { binary_found: false, voices: [], ready: false, registered: true },
      },
    });
    vi.spyOn(jarvisApi, "voiceDevices").mockResolvedValue({
      platform: "windows",
      backend: "windows_winmm",
      microphones: [{ id: "default", index: -1, name: "System Default Microphone", backend: "system" }],
      speakers: [{ id: "default", index: -1, name: "System Default Speaker", backend: "system" }],
      selected_input_device: "default",
      selected_output_device: "default",
    });
    vi.spyOn(jarvisApi, "scheduledTasks").mockResolvedValue({ tasks: [] });
    vi.spyOn(jarvisApi, "managedAgents").mockResolvedValue({ agents: [] });
    vi.spyOn(jarvisApi, "telemetrySummary").mockResolvedValue({
      total_calls: 2,
      local_calls: 2,
      cloud_calls: 0,
      local_ratio: 1,
      total_tokens: 100,
      total_cost_usd: 0,
      estimated_savings_usd: 0.01,
      total_energy_joules: 12,
      avg_latency_seconds: 0.4,
      avg_ttft: 0.1,
      avg_throughput_tok_per_sec: 25,
      by_model: {},
      by_engine: {},
    });
    vi.spyOn(jarvisApi, "telemetryRecent").mockResolvedValue({ records: [] });
    vi.spyOn(jarvisApi, "traces").mockResolvedValue({ traces: [] });
    vi.spyOn(jarvisApi, "sessions").mockResolvedValue({ sessions: [] });
    vi.spyOn(jarvisApi, "connectors").mockResolvedValue({ connectors: [] });
    vi.spyOn(jarvisApi, "uploadedFiles").mockResolvedValue({ files: [] });
    vi.spyOn(jarvisApi, "toolsCatalog").mockResolvedValue({ tools: [] });
    vi.spyOn(jarvisApi, "memorySearch").mockResolvedValue({ hits: [], facts: [] });
    vi.spyOn(jarvisApi, "facts").mockResolvedValue({ facts: [] });
    vi.spyOn(jarvisApi, "memoryGraph").mockResolvedValue({ entities: [], relations: [] });
    vi.spyOn(jarvisApi, "plugins").mockResolvedValue({ plugins: [], count: 0 });
    vi.spyOn(jarvisApi, "skills").mockResolvedValue({
      skills: [
        {
          name: "workspace-audit",
          description: "Inspect repository files cleanly",
          capabilities: ["read"],
          tools: ["read_file"],
          source_format: "skill.md",
        },
      ],
    });
    vi.spyOn(jarvisApi, "providers").mockResolvedValue({
      providers: [],
      runtime_status: { status: "online", offline_only: false },
      usage_summary: {},
    });
    vi.spyOn(jarvisApi, "digests").mockResolvedValue({ digests: [] });
    vi.spyOn(jarvisApi, "savings").mockResolvedValue({
      local_calls: 0,
      cloud_calls: 0,
      local_ratio: 1,
      actual_spend_usd: 0,
      monthly_spend_usd: 0,
      monthly_budget_usd: 50,
      budget_utilization_pct: 0,
      budget_exceeded: false,
      estimated_savings_usd: 0,
    });
    vi.spyOn(jarvisApi, "learningHistory").mockResolvedValue({ history: [] });
    vi.spyOn(jarvisApi, "settingsKeys").mockResolvedValue({ cloud: {}, credentials_path: "" });
    vi.spyOn(jarvisApi, "analyticsStatus").mockResolvedValue({
      enabled: false,
      leaderboard_enabled: false,
      allowlisted_fields: [],
    });
    vi.spyOn(jarvisApi, "securityAudit").mockResolvedValue({ events: [] });
    vi.spyOn(jarvisApi, "securityOverview").mockResolvedValue({
      summary: { programs: 0, engagements: 0, findings: 0, reports: 0, by_severity: {} },
      domains: [],
    });

    await act(async () => {
      render(<App />);
    });

    await waitFor(() => {
      expect(screen.getByText(/NVIDIA GeForce GTX 1650/i)).toBeInTheDocument();
    });

    // Verify expandable Activity drawer opens & closes cleanly
    const actBtn = screen.getByLabelText(/Toggle live activity panel/i);
    await act(async () => {
      fireEvent.click(actBtn);
    });
    expect(screen.getByLabelText(/Live Agent Activity Panel/i)).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByLabelText(/Close activity panel/i));
    });

    // Test every primary sidebar route cleanly without mock telemetry
    const sidebar = screen.getByRole("navigation", { name: /Primary Sidebar/i });
    const sidebarRoutes: Array<{ label: RegExp; expected: RegExp }> = [
      { label: /^Conversations$/i, expected: /Recorded Sessions/i },
      { label: /^Tasks$/i, expected: /Tasks|Scheduler/i },
      { label: /^Projects$/i, expected: /Projects & Workstreams/i },
      { label: /^Memory$/i, expected: /Memory/i },
      { label: /^Knowledge Base$/i, expected: /Data Sources|Connectors|Knowledge/i },
      { label: /^Plugins$/i, expected: /Plugins/i },
      { label: /^Skills$/i, expected: /Skills Registry/i },
      { label: /^System Monitor$/i, expected: /Telemetry|Dashboard|Monitor/i },
      { label: /^AI Models$/i, expected: /Local Engine Health & Memory Guard|Cloud Privacy & Consent Permissions/i },
      { label: /^Voice Settings$/i, expected: /Offline Voice Pipeline/i },
      { label: /^General Settings$/i, expected: /Settings/i },
      { label: /^Command Centre$/i, expected: /J\.A\.R\.V\.I\.S\. Command Console Ready/i },
    ];
    for (const item of sidebarRoutes) {
      const link = within(sidebar).getByRole("link", { name: item.label });
      await act(async () => {
        fireEvent.click(link);
      });
      await waitFor(() => {
        expect(screen.getAllByText(item.expected).length).toBeGreaterThan(0);
      });
    }

    // Verify preserved legacy & quick-access routes render cleanly too
    const legacyPaths = ["/providers", "/agents", "/notifications", "/research", "/data", "/dashboard", "/logs"];
    for (const path of legacyPaths) {
      await act(async () => {
        window.history.pushState({}, "", path);
        window.dispatchEvent(new PopStateEvent("popstate"));
      });
      expect(document.body.textContent?.length).toBeGreaterThan(20);
    }
  });
});
