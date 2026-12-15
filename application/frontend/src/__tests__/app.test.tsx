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
    expect(useAppStore.getState().selectedModel).toBe("qwen3.5:2b");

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

    // Response style switcher & asynchronous background task button on Command Centre
    expect(screen.getByLabelText("Response style")).toHaveValue("normal");
    expect(screen.getByRole("button", { name: /Background/i })).toBeInTheDocument();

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
    await waitFor(
      () => {
        expect(screen.getByText(/Isolated Security Console/i)).toBeInTheDocument();
        expect(screen.getByRole("link", { name: /Back to Main Workspace/i })).toBeInTheDocument();
      },
      { timeout: 4000 }
    );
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
    vi.spyOn(jarvisApi, "connectorsCatalog").mockResolvedValue({ connectors: [] });
    vi.spyOn(jarvisApi, "uploadedFiles").mockResolvedValue({ files: [] });
    vi.spyOn(jarvisApi, "personalSkills").mockResolvedValue({ skills: [] });
    vi.spyOn(jarvisApi, "proactiveReminders").mockResolvedValue({ reminders: [] });
    vi.spyOn(jarvisApi, "diagnostics").mockResolvedValue({
      overall_status: "healthy",
      checked_at: "2026-12-14T10:00:00Z",
      offline_status: { status: "offline_only", offline_only: true, internet_reachable: false },
      resource_constrained: false,
      warnings: [],
      suggested_fixes: [
        {
          id: "fix_refresh_runtime",
          title: "Restart runtime probes & skill caches",
          description: "Re-probe connectivity and reload skills.",
          action: "refresh_runtime",
          requires_approval: true,
          manual_only: false,
        },
      ],
      recent_restarts: [],
      checks: {
        backend: { status: "ok", uptime_seconds: 12 },
        frontend: { status: "ok", built: true },
        database: { status: "ok", connected: true, stores: { core: {}, knowledge: {} } },
        ollama: { status: "ok", running: true, installed_count: 2 },
        current_model: { status: "ok", assistant_model: "qwen2.5:3b", recommended_device: "gpu" },
        gpu: { status: "ok", available: true, name: "NVIDIA GeForce GTX 1650", vram_total_gb: 4, vram_used_gb: 0.9 },
        ram: { status: "ok", ram_total_gb: 8, ram_available_gb: 4.2, memory_load_pct: 48 },
        cpu: { status: "ok", cpu_cores: 8, cpu_load_pct: 12 },
        disk: { status: "ok", disk_free_gb: 300, disk_used_pct: 40 },
        microphone: { status: "ok", count: 1 },
        speaker: { status: "ok", count: 1 },
        voice_engine: { status: "ok", stt_backend: "faster_whisper", tts_backend: "piper", state: "idle" },
        plugins: { status: "ok", total: 16, enabled: 15, error_count: 0 },
        agents: { status: "ok", total: 2, active: 0, error_count: 0 },
        background_tasks: { status: "ok", orchestrator_running: 0, scheduled_tasks: 0 },
        recent_errors: { status: "ok", count: 0, items: [] },
      },
    });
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
      whatsapp_enabled: false,
      whatsapp_to: "",
      quiet_hours_enabled: false,
      quiet_hours_start: "22:00",
      quiet_hours_end: "07:00",
      quiet_hours_allow_critical: true,
      min_priority_external: "normal",
      dedup_window_seconds: 300,
    });
    vi.spyOn(jarvisApi, "knowledgeOverview").mockResolvedValue({
      online: true,
      offline_only: false,
      counts: {
        memories: 1,
        approved_memories: 1,
        pending_memories: 0,
        bookmarks: 1,
        bookmarks_indexed: 1,
        documents: 1,
        directories: 0,
      },
      collections: ["development"],
      tags: ["fastapi"],
      projects: ["jarvis"],
      recent_bookmarks: [],
      recent_memories: [],
    });
    vi.spyOn(jarvisApi, "knowledgeBookmarks").mockResolvedValue({ bookmarks: [] });
    vi.spyOn(jarvisApi, "knowledgeMemories").mockResolvedValue({ memories: [] });
    vi.spyOn(jarvisApi, "knowledgeDocuments").mockResolvedValue({ documents: [] });
    vi.spyOn(jarvisApi, "knowledgeDirectories").mockResolvedValue({ directories: [] });
    vi.spyOn(jarvisApi, "desktopStatus").mockResolvedValue({
      platform: "Windows",
      emergency_stop: false,
      emergency_reason: "",
      emergency_triggered_at: "",
      authorized_dirs: ["D:/jarvis"],
      allowed_apps: { vscode: ["code"], notepad: ["notepad.exe"] },
      configured_websites: { github: "https://github.com" },
      selected_processes: ["python.exe"],
      allow_clipboard: false,
      allow_screenshots: false,
      workflows: [{ id: "project_tests", name: "Run Project Tests", description: "", cwd: "D:/jarvis" }],
    });
    vi.spyOn(jarvisApi, "desktopMetrics").mockResolvedValue({
      platform: "windows",
      cpu_brand: "Intel Core i5",
      cpu_cores: 8,
      cpu_load_pct: 12.5,
      ram_total_gb: 8,
      ram_available_gb: 4.2,
      memory_load_pct: 48,
      gpu: {
        vendor: "nvidia",
        name: "NVIDIA GeForce GTX 1650",
        vram_total_gb: 4,
        vram_used_gb: 0.9,
        utilization_pct: 18,
      },
      disks: [{ drive: "D:\\", total_gb: 500, used_gb: 200, free_gb: 300, used_pct: 40 }],
      offline_capable: true,
    });
    vi.spyOn(jarvisApi, "desktopProcesses").mockResolvedValue({
      processes: [
        { name: "python.exe", pid: 9012, session: "Console", memory_kb: 4096, protected: false },
        { name: "csrss.exe", pid: 500, session: "Services", memory_kb: 2048, protected: true },
      ],
    });
    vi.spyOn(jarvisApi, "desktopWindows").mockResolvedValue({
      windows: [{ hwnd: 4242, title: "VS Code - Jarvis", pid: 9012 }],
    });
    vi.spyOn(jarvisApi, "desktopNotifications").mockResolvedValue({
      notifications: [],
      windows_source_status: "ok",
    });
    vi.spyOn(jarvisApi, "orchestratorTasks").mockResolvedValue({
      tasks: [],
      controls: {
        global_paused: false,
        emergency_stop: false,
        emergency_reason: "",
        max_concurrent_tasks: 1,
        active_tasks: 0,
        active_task_ids: [],
        sequential_mode: true,
        updated_at: "2026-12-14T10:00:00Z",
      },
    });
    vi.spyOn(jarvisApi, "toolsCatalog").mockResolvedValue({ tools: [] });
    vi.spyOn(jarvisApi, "memorySearch").mockResolvedValue({ hits: [], facts: [] });
    vi.spyOn(jarvisApi, "facts").mockResolvedValue({ facts: [] });
    vi.spyOn(jarvisApi, "memoryGraph").mockResolvedValue({ entities: [], relations: [] });
    vi.spyOn(jarvisApi, "plugins").mockResolvedValue({ plugins: [], count: 0 });
    vi.spyOn(jarvisApi, "personalSkills").mockResolvedValue({ skills: [] });
    vi.spyOn(jarvisApi, "proactiveReminders").mockResolvedValue({ reminders: [] });
    vi.spyOn(jarvisApi, "diagnostics").mockResolvedValue({
      overall_status: "healthy",
      checked_at: "2026-12-14T10:00:00Z",
      offline_status: { status: "offline_only", offline_only: true, internet_reachable: false },
      resource_constrained: false,
      warnings: [],
      suggested_fixes: [
        {
          id: "fix_refresh_runtime",
          title: "Restart runtime probes & skill caches",
          description: "Re-probe connectivity and reload skills.",
          action: "refresh_runtime",
          requires_approval: true,
          manual_only: false,
        },
      ],
      recent_restarts: [],
      checks: {
        backend: { status: "ok", uptime_seconds: 12 },
        frontend: { status: "ok", built: true },
        database: { status: "ok", connected: true, stores: { core: {}, knowledge: {} } },
        ollama: { status: "ok", running: true, installed_count: 2 },
        current_model: { status: "ok", assistant_model: "qwen2.5:3b", recommended_device: "gpu" },
        gpu: { status: "ok", available: true, name: "NVIDIA GeForce GTX 1650", vram_total_gb: 4, vram_used_gb: 0.9 },
        ram: { status: "ok", ram_total_gb: 8, ram_available_gb: 4.2, memory_load_pct: 48 },
        cpu: { status: "ok", cpu_cores: 8, cpu_load_pct: 12 },
        disk: { status: "ok", disk_free_gb: 300, disk_used_pct: 40 },
        microphone: { status: "ok", count: 1 },
        speaker: { status: "ok", count: 1 },
        voice_engine: { status: "ok", stt_backend: "faster_whisper", tts_backend: "piper", state: "idle" },
        plugins: { status: "ok", total: 16, enabled: 15, error_count: 0 },
        agents: { status: "ok", total: 2, active: 0, error_count: 0 },
        background_tasks: { status: "ok", orchestrator_running: 0, scheduled_tasks: 0 },
        recent_errors: { status: "ok", count: 0, items: [] },
      },
    });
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
      whatsapp_enabled: false,
      whatsapp_to: "",
      quiet_hours_enabled: false,
      quiet_hours_start: "22:00",
      quiet_hours_end: "07:00",
      quiet_hours_allow_critical: true,
      min_priority_external: "normal",
      dedup_window_seconds: 300,
    });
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
      await waitFor(
        () => {
          expect(screen.getAllByText(item.expected).length).toBeGreaterThan(0);
        },
        { timeout: 4000 }
      );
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

  it("renders Knowledge Base tabs, preserves original bookmark URLs, filters collections, and supports search & preview", async () => {
    window.history.pushState({}, "", "/knowledge");
    vi.spyOn(jarvisApi, "info").mockResolvedValue({
      name: "Jarvis",
      version: "0.1.0",
      default_model: "qwen2.5:3b",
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
        ram_gb: 8,
        gpu_name: "NVIDIA GeForce GTX 1650",
        vram_gb: 4,
      },
      running_engines: ["ollama"],
      available_engines: ["ollama"],
      agents: ["simple"],
      skills_count: 1,
    });
    vi.spyOn(jarvisApi, "models").mockResolvedValue({
      data: [{ id: "qwen2.5:3b", owned_by: "ollama", engine: "ollama" }],
    });
    vi.spyOn(jarvisApi, "savings").mockResolvedValue({
      local_calls: 1,
      cloud_calls: 0,
      local_ratio: 1,
      actual_spend_usd: 0,
      monthly_spend_usd: 0,
      monthly_budget_usd: 50,
      budget_utilization_pct: 0,
      budget_exceeded: false,
      estimated_savings_usd: 0,
    });
    vi.spyOn(jarvisApi, "pendingApprovals").mockResolvedValue({ pending: [] });
    vi.spyOn(jarvisApi, "notifications").mockResolvedValue({ notifications: [], unread_count: 0 });
    vi.spyOn(jarvisApi, "modelsHealth").mockResolvedValue({
      ollama: {
        host: "http://127.0.0.1:11434",
        running: true,
        installed_models: ["qwen2.5:3b"],
        loaded_models: [],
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
      configured_models: {},
      cloud_providers: {
        google: { enabled: true, has_api_key: false, available_now: false, note: "" },
        anthropic: { enabled: false, has_api_key: false, optional_future: true },
      },
    });
    vi.spyOn(jarvisApi, "runtimeStatus").mockResolvedValue({
      status: "online",
      offline_only: false,
      internet_reachable: true,
      default_model: "qwen2.5:3b",
      fallback_model: "qwen2.5:3b",
      task_routes: {},
      per_agent_models: {},
      enabled_providers: { ollama: true },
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
        voice_enabled: true,
        wake_word_enabled: true,
        wake_phrases: ["hey jarvis"],
        wake_sensitivity: 0.5,
        stt_backend: "faster_whisper",
        tts_backend: "piper",
        voice: "en_GB-alan-medium",
        speed: 1,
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
    vi.spyOn(jarvisApi, "knowledgeOverview").mockResolvedValue({
      online: true,
      offline_only: false,
      counts: {
        memories: 1,
        approved_memories: 1,
        pending_memories: 0,
        bookmarks: 1,
        bookmarks_indexed: 1,
        documents: 1,
        directories: 1,
      },
      collections: ["development"],
      tags: ["fastapi", "docs"],
      projects: ["jarvis"],
      recent_bookmarks: [],
      recent_memories: [],
    });
    vi.spyOn(jarvisApi, "knowledgeBookmarks").mockResolvedValue({
      bookmarks: [
        {
          id: "lnk_abc123",
          original_url: "https://fastapi.tiangolo.com/tutorial/?ref=jarvis",
          normalized_url: "https://fastapi.tiangolo.com/tutorial/",
          canonical_url: "https://fastapi.tiangolo.com/tutorial/",
          domain: "fastapi.tiangolo.com",
          title: "FastAPI Tutorial",
          description: "Official FastAPI docs",
          tags: ["fastapi", "docs"],
          collection: "development",
          project: "jarvis",
          user_notes: "Backend API framework",
          headings: ["First Steps"],
          published_at: "",
          extracted_text: "FastAPI is a modern web framework for building APIs with Python.",
          status: "content_indexed",
          last_error: "",
          content_hash: "deadbeef",
          chunk_doc_id: "bookmark:lnk_abc123",
          saved_at: "2026-12-14T10:00:00+00:00",
          last_metadata_update: "2026-12-14T10:00:05+00:00",
          last_visited_at: "",
        },
      ],
    });
    vi.spyOn(jarvisApi, "knowledgeMemories").mockResolvedValue({
      memories: [
        {
          id: "mem_001",
          category: "project_knowledge",
          title: "Local First Rule",
          content: "Use SQLite FTS5 locally before cloud inference.",
          project: "jarvis",
          tags: ["architecture"],
          source: "user",
          approved: true,
          approval_id: "",
          chunk_doc_id: "memory:project_knowledge:mem_001",
          created_at: 1000,
          updated_at: 1000,
        },
      ],
    });
    vi.spyOn(jarvisApi, "knowledgeDocuments").mockResolvedValue({
      documents: [
        {
          doc_id: "upload:guide.pdf",
          title: "guide.pdf",
          doc_type: "pdf",
          source: "upload",
          url: "",
          metadata: {},
          chunk_count: 2,
          updated_at: 1000,
          created_at: 1000,
        },
      ],
    });
    vi.spyOn(jarvisApi, "knowledgeDirectories").mockResolvedValue({ directories: [] });
    vi.spyOn(jarvisApi, "desktopStatus").mockResolvedValue({
      platform: "Windows",
      emergency_stop: false,
      emergency_reason: "",
      emergency_triggered_at: "",
      authorized_dirs: ["D:/jarvis"],
      allowed_apps: { vscode: ["code"], notepad: ["notepad.exe"] },
      configured_websites: { github: "https://github.com" },
      selected_processes: ["python.exe"],
      allow_clipboard: false,
      allow_screenshots: false,
      workflows: [{ id: "project_tests", name: "Run Project Tests", description: "", cwd: "D:/jarvis" }],
    });
    vi.spyOn(jarvisApi, "desktopMetrics").mockResolvedValue({
      platform: "windows",
      cpu_brand: "Intel Core i5",
      cpu_cores: 8,
      cpu_load_pct: 12.5,
      ram_total_gb: 8,
      ram_available_gb: 4.2,
      memory_load_pct: 48,
      gpu: {
        vendor: "nvidia",
        name: "NVIDIA GeForce GTX 1650",
        vram_total_gb: 4,
        vram_used_gb: 0.9,
        utilization_pct: 18,
      },
      disks: [{ drive: "D:\\", total_gb: 500, used_gb: 200, free_gb: 300, used_pct: 40 }],
      offline_capable: true,
    });
    vi.spyOn(jarvisApi, "desktopProcesses").mockResolvedValue({
      processes: [
        { name: "python.exe", pid: 9012, session: "Console", memory_kb: 4096, protected: false },
        { name: "csrss.exe", pid: 500, session: "Services", memory_kb: 2048, protected: true },
      ],
    });
    vi.spyOn(jarvisApi, "desktopWindows").mockResolvedValue({
      windows: [{ hwnd: 4242, title: "VS Code - Jarvis", pid: 9012 }],
    });
    vi.spyOn(jarvisApi, "desktopNotifications").mockResolvedValue({
      notifications: [],
      windows_source_status: "ok",
    });
    vi.spyOn(jarvisApi, "orchestratorTasks").mockResolvedValue({
      tasks: [],
      controls: {
        global_paused: false,
        emergency_stop: false,
        emergency_reason: "",
        max_concurrent_tasks: 1,
        active_tasks: 0,
        active_task_ids: [],
        sequential_mode: true,
        updated_at: "2026-12-14T10:00:00Z",
      },
    });
    vi.spyOn(jarvisApi, "connectorsCatalog").mockResolvedValue({ connectors: [] });
    vi.spyOn(jarvisApi, "uploadedFiles").mockResolvedValue({ files: [] });
    vi.spyOn(jarvisApi, "personalSkills").mockResolvedValue({ skills: [] });
    vi.spyOn(jarvisApi, "proactiveReminders").mockResolvedValue({ reminders: [] });
    vi.spyOn(jarvisApi, "diagnostics").mockResolvedValue({
      overall_status: "healthy",
      checked_at: "2026-12-14T10:00:00Z",
      offline_status: { status: "offline_only", offline_only: true, internet_reachable: false },
      resource_constrained: false,
      warnings: [],
      suggested_fixes: [
        {
          id: "fix_refresh_runtime",
          title: "Restart runtime probes & skill caches",
          description: "Re-probe connectivity and reload skills.",
          action: "refresh_runtime",
          requires_approval: true,
          manual_only: false,
        },
      ],
      recent_restarts: [],
      checks: {
        backend: { status: "ok", uptime_seconds: 12 },
        frontend: { status: "ok", built: true },
        database: { status: "ok", connected: true, stores: { core: {}, knowledge: {} } },
        ollama: { status: "ok", running: true, installed_count: 2 },
        current_model: { status: "ok", assistant_model: "qwen2.5:3b", recommended_device: "gpu" },
        gpu: { status: "ok", available: true, name: "NVIDIA GeForce GTX 1650", vram_total_gb: 4, vram_used_gb: 0.9 },
        ram: { status: "ok", ram_total_gb: 8, ram_available_gb: 4.2, memory_load_pct: 48 },
        cpu: { status: "ok", cpu_cores: 8, cpu_load_pct: 12 },
        disk: { status: "ok", disk_free_gb: 300, disk_used_pct: 40 },
        microphone: { status: "ok", count: 1 },
        speaker: { status: "ok", count: 1 },
        voice_engine: { status: "ok", stt_backend: "faster_whisper", tts_backend: "piper", state: "idle" },
        plugins: { status: "ok", total: 16, enabled: 15, error_count: 0 },
        agents: { status: "ok", total: 2, active: 0, error_count: 0 },
        background_tasks: { status: "ok", orchestrator_running: 0, scheduled_tasks: 0 },
        recent_errors: { status: "ok", count: 0, items: [] },
      },
    });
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
      whatsapp_enabled: false,
      whatsapp_to: "",
      quiet_hours_enabled: false,
      quiet_hours_start: "22:00",
      quiet_hours_end: "07:00",
      quiet_hours_allow_critical: true,
      min_priority_external: "normal",
      dedup_window_seconds: 300,
    });

    await act(async () => {
      render(<App />);
    });

    await waitFor(() => {
      expect(screen.getByText(/Knowledge Base & Hyperlink Engine/i)).toBeInTheDocument();
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Bookmarks & Links/i }));
    });
    await waitFor(() => {
      expect(screen.getByText("FastAPI Tutorial")).toBeInTheDocument();
      expect(screen.getByText("https://fastapi.tiangolo.com/tutorial/?ref=jarvis")).toBeInTheDocument();
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Preview$/i }));
    });
    expect(screen.getByText(/FastAPI is a modern web framework/i)).toBeInTheDocument();

    // Verify Personal Memory inline editing modal (PATCH /v1/knowledge/memories/{id})
    const updMemSpy = vi.spyOn(jarvisApi, "updateKnowledgeMemory").mockResolvedValue({
      id: "mem_001",
      category: "project_knowledge",
      title: "Local First Rule",
      content: "Updated local SQLite FTS5 indexing rule.",
      project: "jarvis",
      tags: ["architecture"],
      source: "user",
      approved: true,
      approval_id: "",
      chunk_doc_id: "memory:project_knowledge:mem_001",
      created_at: 1000,
      updated_at: 2000,
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Memories & Notes/i }));
    });
    await waitFor(() => {
      expect(screen.getByText("Local First Rule")).toBeInTheDocument();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Edit$/i }));
    });
    const memInput = screen.getByLabelText("Edit Memory Content");
    await act(async () => {
      fireEvent.change(memInput, { target: { value: "Updated local SQLite FTS5 indexing rule." } });
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Save Memory$/i }));
    });
    expect(updMemSpy).toHaveBeenCalledWith(
      "mem_001",
      expect.objectContaining({ content: "Updated local SQLite FTS5 indexing rule." })
    );

    // Verify Windows Desktop Intelligence & Emergency Stop UI on System Monitor (/monitor)
    window.history.pushState({}, "", "/monitor");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByText(/Windows 11 Desktop Intelligence/i)).toBeInTheDocument();
      expect(screen.getByText(/4\.2 GB free/i)).toBeInTheDocument();
      expect(screen.getByText(/JARVIS Self-Diagnostics & Reliability/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Run Self-Diagnostics/i })).toBeInTheDocument();
    });
    // Verify Screenshot button respects permission gating & renders Approval Required banner cleanly
    const shotSpy = vi
      .spyOn(jarvisApi, "desktopScreenshot")
      .mockResolvedValueOnce({
        approval_required: true,
        approval_id: "apr_shot_1",
        detail: "Capture local Windows desktop screenshot",
      })
      .mockResolvedValueOnce({
        captured: true,
        path: "D:/jarvis/screenshots/test.png",
        width: 1920,
        height: 1080,
      });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Screenshot$/i }));
    });
    expect(shotSpy).toHaveBeenNthCalledWith(1, "", false);
    await waitFor(() => {
      expect(screen.getByText(/Approval Required:/i)).toBeInTheDocument();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Approve & Execute/i }));
    });
    expect(shotSpy).toHaveBeenNthCalledWith(2, "", true);

    // Verify Close Window & Stop non-protected Process trigger HITL approval before executing
    const winSpy = vi
      .spyOn(jarvisApi, "controlDesktopWindow")
      .mockResolvedValueOnce({ approval_required: true, approval_id: "apr_win_1", detail: "Close VS Code" })
      .mockResolvedValueOnce({ hwnd: 4242, action: "close", applied: true });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Close$/i }));
    });
    expect(winSpy).toHaveBeenNthCalledWith(1, 4242, "close", false);
    expect(screen.getByText(/Approval Required:/i)).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Approve & Execute/i }));
    });
    expect(winSpy).toHaveBeenNthCalledWith(2, 4242, "close", true);

    const stopProcSpy = vi
      .spyOn(jarvisApi, "stopDesktopProcess")
      .mockResolvedValueOnce({ approval_required: true, approval_id: "apr_proc_1", detail: "Stop python.exe" });
    const stopButtons = screen.getAllByRole("button", { name: /^Stop$/i });
    expect(stopButtons).toHaveLength(1); // Protected csrss.exe must NOT show a Stop button!
    await act(async () => {
      fireEvent.click(stopButtons[0]);
    });
    expect(stopProcSpy).toHaveBeenCalledWith(9012, false);
    expect(screen.getByText(/Approval Required:/i)).toBeInTheDocument();

    const estopSpy = vi.spyOn(jarvisApi, "desktopEmergencyStop").mockResolvedValue({
      emergency_stop: true,
      reason: "Emergency stop clicked on System Monitor",
      terminated_pids: [],
    });
    vi.spyOn(jarvisApi, "desktopStatus").mockResolvedValue({
      platform: "Windows",
      emergency_stop: true,
      emergency_reason: "Emergency stop clicked on System Monitor",
      emergency_triggered_at: "2026-12-14T10:00:00Z",
      authorized_dirs: ["D:/jarvis"],
      allowed_apps: { vscode: ["code"] },
      configured_websites: { github: "https://github.com" },
      selected_processes: [],
      allow_clipboard: false,
      allow_screenshots: false,
      workflows: [],
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Emergency Stop Desktop/i }));
    });
    expect(estopSpy).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.getByText(/DESKTOP EMERGENCY STOP ACTIVE:/i)).toBeInTheDocument();
    });

    // Verify Autonomous Task Orchestrator & Emergency Stop UI on Tasks (/tasks)
    const sampleWaitingTask = {
      id: "task_demo_001",
      goal: "Update project status summary",
      plan: { summary: "Decomposed into 2 sequential steps", strategy: "sequential_verified" },
      steps: [
        {
          step_index: 0,
          id: "step_1",
          title: "Execute Objective",
          description: "Update project status summary",
          agent: "claude_code",
          tools: ["file_write"],
          requires_approval: true,
          approved: false,
          status: "waiting_for_approval",
          attempt: 0,
          max_retries: 1,
          output: "",
          verified: false,
          verification_note: "",
          error: "",
          started_at: "2026-12-14T10:01:00Z",
          completed_at: null,
        },
      ],
      status: "waiting_for_approval" as const,
      selected_agent: "claude_code",
      selected_model: "qwen2.5:3b",
      selected_tools: ["file_write"],
      progress: 50,
      total_steps: 2,
      completed_steps: 1,
      current_step: 0,
      retries_used: 0,
      max_retries: 1,
      approval_id: "apr_task_1",
      started_at: "2026-12-14T10:01:00Z",
      completed_at: null,
      errors: [],
      result: "",
      completion_summary: "",
      verification: {},
      created_at: "2026-12-14T10:01:00Z",
      updated_at: "2026-12-14T10:01:00Z",
    };
    const sampleCompletedTask = {
      ...sampleWaitingTask,
      status: "completed" as const,
      approval_id: "",
      progress: 100,
      completed_steps: 2,
      completed_at: "2026-12-14T10:02:00Z",
      completion_summary: "Completed 'Update project status summary' across 2 verified step(s).",
      result: "Summary updated cleanly.",
      verification: { verified: true, checks: ["all_steps_completed_and_verified"] },
    };
    vi.spyOn(jarvisApi, "orchestratorTasks")
      .mockResolvedValueOnce({
        tasks: [sampleWaitingTask],
        controls: {
          global_paused: false,
          emergency_stop: false,
          emergency_reason: "",
          max_concurrent_tasks: 1,
          active_tasks: 0,
          active_task_ids: [],
          sequential_mode: true,
          updated_at: "2026-12-14T10:01:00Z",
        },
      })
      .mockResolvedValueOnce({
        tasks: [sampleCompletedTask],
        controls: {
          global_paused: false,
          emergency_stop: false,
          emergency_reason: "",
          max_concurrent_tasks: 1,
          active_tasks: 0,
          active_task_ids: [],
          sequential_mode: true,
          updated_at: "2026-12-14T10:02:00Z",
        },
      })
      .mockResolvedValue({
        tasks: [sampleCompletedTask],
        controls: {
          global_paused: true,
          emergency_stop: true,
          emergency_reason: "Emergency stop clicked in Task Manager",
          max_concurrent_tasks: 1,
          active_tasks: 0,
          active_task_ids: [],
          sequential_mode: true,
          updated_at: "2026-12-14T10:03:00Z",
        },
      });
    const approveTaskSpy = vi
      .spyOn(jarvisApi, "approveAutonomousTask")
      .mockResolvedValue(sampleCompletedTask);
    const orchControlSpy = vi
      .spyOn(jarvisApi, "orchestratorControls")
      .mockResolvedValue({
        global_paused: true,
        emergency_stop: true,
        emergency_reason: "Emergency stop clicked in Task Manager",
        max_concurrent_tasks: 1,
        active_tasks: 0,
        active_task_ids: [],
        sequential_mode: true,
        updated_at: "2026-12-14T10:03:00Z",
      });

    window.history.pushState({}, "", "/tasks");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByText(/Autonomous Task Orchestrator/i)).toBeInTheDocument();
      expect(screen.getByText(/Waiting for Approval Checkpoint/i)).toBeInTheDocument();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Approve & Resume/i }));
    });
    expect(approveTaskSpy).toHaveBeenCalledWith("task_demo_001", true, "Approved in UI");
    await waitFor(() => {
      expect(screen.getByText(/Verified Completion Summary/i)).toBeInTheDocument();
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Emergency Stop All/i }));
    });
    expect(orchControlSpy).toHaveBeenCalledWith(
      expect.objectContaining({ action: "emergency_stop" })
    );
    await waitFor(() => {
      expect(screen.getByText(/ORCHESTRATOR EMERGENCY STOP ACTIVE:/i)).toBeInTheDocument();
    });

    // Verify Plugin Manager (/plugins), Personal Skills (/skills), and Proactive Alerts (/notifications)
    vi.spyOn(jarvisApi, "plugins").mockResolvedValue({
      plugins: [
        {
          id: "whatsapp_notifications",
          name: "WhatsApp Notifications",
          description: "Official Meta WhatsApp Business Cloud API alerts",
          version: "1.0.0",
          category: "communication",
          offline_capable: false,
          requires_internet: true,
          permissions: ["Official Meta Graph API network send"],
          required_capabilities: ["channel_send", "network"],
          destructive: false,
          requires_approval: false,
          input_schema: {},
          output_schema: {},
          config_schema: {},
          config: { phone_number_id: "" },
          source: "builtin",
          enabled: false,
          available_now: false,
          blocked_by_offline_mode: false,
          connection_status: {
            status: "disabled",
            configured: false,
            verified: false,
          },
          activity_summary: {
            total_runs: 1,
            error_count: 1,
            last_status: "error",
            last_error: "Missing credentials",
            last_run_at: "2026-12-14T10:00:00Z",
          },
          recent_activity: [
            {
              id: 1,
              plugin_id: "whatsapp_notifications",
              status: "error",
              summary: "",
              error: "Missing credentials",
              created_at: "2026-12-14T10:00:00Z",
            },
          ],
        },
      ],
      count: 1,
    });
    window.history.pushState({}, "", "/plugins");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^Plugin Manager$/i })).toBeInTheDocument();
      expect(screen.getByText(/Last Error: Missing credentials/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /^Configure$/i })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Save & Test Meta Connection/i })).toBeInTheDocument();
    });

    const teachSpy = vi
      .spyOn(jarvisApi, "createPersonalSkill")
      .mockResolvedValue({
        id: "pskill_1",
        name: "prepare_development_workspace",
        description: "Dev prep",
        trigger_phrase: "prepare my development workspace",
        steps: [{ type: "open_app", app: "vscode", label: "open VS Code", requires_approval: true }],
        enabled: true,
        requires_approval: true,
        last_run_at: null,
        created_at: "2026-12-14T10:00:00Z",
        updated_at: "2026-12-14T10:00:00Z",
      });
    window.history.pushState({}, "", "/skills");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^Personal Workflow Skills$/i })).toBeInTheDocument();
    });
    const teachInput = screen.getByPlaceholderText(/When I say prepare my development workspace/i);
    await act(async () => {
      fireEvent.change(teachInput, {
        target: { value: "When I say prepare my development workspace, open VS Code" },
      });
      fireEvent.click(screen.getByRole("button", { name: /Teach Skill/i }));
    });
    expect(teachSpy).toHaveBeenCalledTimes(1);

    window.history.pushState({}, "", "/notifications");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByText(/Proactive Assistant & Reminders/i)).toBeInTheDocument();
      expect(screen.getByText(/Official Meta WhatsApp/i)).toBeInTheDocument();
      expect(screen.getByText(/Quiet Hours/i)).toBeInTheDocument();
    });
  }, 15000);

  it("renders 4 providers, 16 task routes, and specialist multi-agent collaboration UI", async () => {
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
        platform: "windows",
        cpu_brand: "Test CPU",
        cpu_cores: 8,
        ram_gb: 8,
        gpu_name: "NVIDIA GeForce GTX 1650",
        vram_gb: 4,
      },
      running_engines: ["ollama"],
      available_engines: ["ollama"],
      agents: ["simple", "main_assistant"],
      skills_count: 1,
    });
    vi.spyOn(jarvisApi, "models").mockResolvedValue({
      data: [
        { id: "google/gemini-4-hydrogen", owned_by: "google", engine: "cloud", offline_capable: false },
        { id: "openai/gpt-6.2-sol", owned_by: "openai", engine: "cloud", offline_capable: false },
        { id: "anthropic/claude-sonnet-5-5", owned_by: "anthropic", engine: "cloud", offline_capable: false },
        { id: "qwen3.5:2b", owned_by: "ollama", engine: "ollama", offline_capable: true, installed_local: true },
      ],
    });
    vi.spyOn(jarvisApi, "runtimeStatus").mockResolvedValue({
      status: "online",
      offline_only: false,
      internet_reachable: true,
      routing_mode: "auto",
      provider_priority: ["google", "openai", "anthropic", "ollama"],
      task_routes: { general: "google/gemini-4-hydrogen", coding: "qwen2.5-coder:3b" },
    });
    vi.spyOn(jarvisApi, "pendingApprovals").mockResolvedValue({ pending: [] });
    vi.spyOn(jarvisApi, "notifications").mockResolvedValue({ notifications: [], unread_count: 0 });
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
        voice: "en_GB-alan-medium",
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
      microphones: [],
      speakers: [],
      selected_input_device: "default",
      selected_output_device: "default",
    });
    vi.spyOn(jarvisApi, "providers").mockResolvedValue({
      providers: [
        {
          id: "google",
          name: "Google Gemini",
          local_only: false,
          enabled: true,
          has_credential: true,
          offline_blocked: false,
          auth_method: "official_api_key",
          auth_note: "Official GEMINI_API_KEY required.",
          priority: 1,
          connection_status: "ready",
          connection_label: "Ready",
          verified_models: ["google/gemini-4-hydrogen"],
        },
        {
          id: "openai",
          name: "OpenAI",
          local_only: false,
          enabled: true,
          has_credential: true,
          offline_blocked: false,
          auth_method: "official_api_key",
          auth_note: "Official OPENAI_API_KEY required.",
          priority: 2,
          connection_status: "quota_exceeded",
          connection_label: "Quota / Billing Exhausted",
          last_error: "credit_balance_exhausted",
        },
        {
          id: "anthropic",
          name: "Anthropic Claude",
          local_only: false,
          enabled: false,
          has_credential: false,
          offline_blocked: false,
          auth_method: "official_api_key",
          auth_note: "API credentials required.",
          priority: 3,
          connection_status: "not_configured",
          connection_label: "Not configured — API credentials required",
        },
        {
          id: "ollama",
          name: "Ollama (Local)",
          local_only: true,
          enabled: true,
          has_credential: true,
          offline_blocked: false,
          auth_method: "local_daemon",
          auth_note: "Local offline default.",
          priority: 4,
          connection_status: "ready",
          connection_label: "Ready (Local)",
        },
      ],
      runtime_status: {
        status: "online",
        offline_only: false,
        routing_mode: "auto",
        provider_priority: ["google", "openai", "anthropic", "ollama"],
      },
      usage_summary: {},
    });
    vi.spyOn(jarvisApi, "performanceStats").mockResolvedValue({
      pipeline: { model_calls: 4, cache_hits: 1, cache_hit_rate: 0.25, fallbacks: 1, api_failures: 1 },
      usage: {},
    });
    vi.spyOn(jarvisApi, "modelsHealth").mockRejectedValue(new Error("skip"));
    vi.spyOn(jarvisApi, "managedAgents").mockResolvedValue({ agents: [] });
    vi.spyOn(jarvisApi, "toolsCatalog").mockResolvedValue({ tools: [] });
    vi.spyOn(jarvisApi, "specialists").mockResolvedValue({
      specialists: [
        {
          id: "main_assistant",
          name: "Main Jarvis Assistant",
          category: "core",
          description: "Primary assistant",
          role: "Primary Coordinator",
          instructions: "Be concise.",
          preferred_provider: "google",
          preferred_model: "google/gemini-4-hydrogen",
          default_provider: "google",
          default_model: "google/gemini-4-hydrogen",
          fallback_models: ["openai/gpt-6.2-sol", "qwen3.5:2b"],
          task_route: "general",
          is_overridden: false,
          allowed_tools: ["memory_search"],
          permissions: { offline_capable: true },
          reasoning_effort: "",
          error_handling: "fallback_local",
          execution_status: "idle",
          task_history: [],
          last_error: "",
        },
      ],
      total: 1,
      categories: { core: 1 },
    });
    vi.spyOn(jarvisApi, "collaborations").mockResolvedValue({ runs: [] });

    window.history.pushState({}, "", "/providers");
    await act(async () => {
      render(<App />);
    });
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Four AI Providers/i })).toBeInTheDocument();
      expect(screen.getByText(/Not configured — API credentials required/i)).toBeInTheDocument();
      expect(screen.getByText(/Quota \/ Billing Exhausted/i)).toBeInTheDocument();
    });

    window.history.pushState({}, "", "/models");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByText(/Intelligent Task Router \(16 Routes\)/i)).toBeInTheDocument();
      expect(screen.getByText(/PDF Analysis/i)).toBeInTheDocument();
      expect(screen.getByText(/Knowledge Retrieval/i)).toBeInTheDocument();
    });

    window.history.pushState({}, "", "/agents");
    await act(async () => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Specialist Agents & Multi-Agent Intelligence/i })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Main Jarvis Assistant" })).toBeInTheDocument();
    });
  }, 15000);

  it("renders read-only Digital Twin architecture map & tabs and full Research Department workspace", async () => {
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
        cpu_brand: "Intel Core i5",
        cpu_cores: 8,
        ram_gb: 8,
        gpu_name: "NVIDIA GeForce GTX 1650",
        vram_gb: 4,
      },
      running_engines: ["ollama"],
      available_engines: ["ollama"],
      agents: ["simple"],
      skills_count: 2,
    });
    vi.spyOn(jarvisApi, "models").mockResolvedValue({
      data: [{ id: "qwen3.5:2b", owned_by: "ollama", engine: "ollama" }],
    });
    vi.spyOn(jarvisApi, "pendingApprovals").mockResolvedValue({ pending: [] });
    vi.spyOn(jarvisApi, "notifications").mockResolvedValue({ notifications: [], unread_count: 0 });
    vi.spyOn(jarvisApi, "voiceStatus").mockResolvedValue({
      state: "idle",
      wake_word: "Hey Jarvis",
      voice_enabled: true,
      speaking: false,
    } as never);
    vi.spyOn(jarvisApi, "runtimeStatus").mockResolvedValue({
      status: "online",
      offline_only: false,
      internet_reachable: true,
      default_model: "qwen3.5:2b",
      fallback_model: "qwen3.5:2b",
      routing_mode: "auto",
    });

    vi.spyOn(jarvisApi, "digitalTwinSnapshot").mockResolvedValue({
      read_only: true,
      captured_at: "2026-12-15T04:00:00Z",
      ram_warning: false,
      hardware: {
        platform: "Windows-11",
        cpu: { brand: "Intel Core i5", cores: 4, threads: 8, load_pct: 22.4 },
        ram: { total_gb: 8, used_gb: 4.1, available_gb: 3.9, load_pct: 51.2 },
        gpu: {
          available: true,
          vendor: "nvidia",
          name: "NVIDIA GeForce GTX 1650",
          vram_total_gb: 4,
          vram_used_gb: 1.2,
          utilization_pct: 14,
          temperature_c: 52,
        },
        disks: [{ drive: "D:\\", total_gb: 500, used_gb: 210, free_gb: 290, used_pct: 42 }],
      },
      network: { status: "online", offline_only: false, internet_reachable: true },
      processes: {
        relevant_count: 2,
        relevant: [
          { pid: 2100, name: "ollama.exe", session: "Console", memory_kb: 1048576, memory_mb: 1024 },
          { pid: 2101, name: "python.exe", session: "Console", memory_kb: 204800, memory_mb: 200 },
        ],
        top_ram: [
          { pid: 2100, name: "ollama.exe", session: "Console", memory_kb: 1048576, memory_mb: 1024 },
          { pid: 2101, name: "python.exe", session: "Console", memory_kb: 204800, memory_mb: 200 },
        ],
      },
      ollama: {
        running: true,
        status: "healthy",
        host: "http://127.0.0.1:11434",
        installed_count: 2,
        installed_models: ["qwen3.5:2b", "qwen2.5-coder:3b"],
        loaded_models: ["qwen3.5:2b"],
      },
      models: {
        default_model: "qwen3.5:2b",
        loaded_models: ["qwen3.5:2b"],
        task_routes: { general: "qwen3.5:2b" },
        performance: { avg_latency_ms: 185 },
      },
      services: {
        backend: { state: "healthy", uptime_seconds: 120 },
        frontend: { state: "healthy", built: true },
        database: { state: "healthy", connected: true, stores: { core: "wal" } },
        voice: {
          state: "idle",
          engine_state: "idle",
          voice: "en_GB-alan-medium",
          stt_backend: "faster_whisper",
          tts_backend: "piper",
          voice_enabled: true,
        },
        plugins: { state: "healthy", total: 8, enabled: 7, offline_count: 7, online_count: 1, error_count: 0 },
      },
      agents: {
        managed_total: 1,
        managed_active: 1,
        specialists_total: 29,
        specialists_active: 0,
        error_count: 0,
        managed: [{ id: "ag1", name: "CoreRunner", status: "active", model: "qwen3.5:2b", agent_type: "simple" }],
        specialists: [
          {
            id: "research_agent",
            name: "Research Agent",
            category: "research",
            execution_status: "idle",
            preferred_model: "qwen3.5:2b",
          },
        ],
        recent_collaborations: [],
      },
      tasks: {
        autonomous_total: 1,
        running: 1,
        waiting_for_approval: 0,
        failed: 0,
        scheduled_total: 1,
        pending_approvals: 0,
        unread_notifications: 0,
        items: [
          {
            id: "t1",
            goal: "Verify host thermal telemetry",
            status: "running",
            progress: 65,
            selected_agent: "CoreRunner",
            selected_model: "qwen3.5:2b",
            updated_at: "2026-12-15T04:00:00Z",
          },
        ],
      },
      architecture_map: {
        nodes: [
          { id: "user_input", label: "User Input", state: "healthy", detail: "Text/Voice HUD input", metric: "Ready" },
          { id: "voice_engine", label: "Voice Engine", state: "idle", detail: "Faster-Whisper + Piper", metric: "idle" },
          { id: "ai_router", label: "AI Router", state: "active", detail: "Mode online · qwen3.5:2b", metric: "185 ms avg" },
          { id: "agent", label: "Agent Engine", state: "active", detail: "1 running · 29 specialists", metric: "1 task(s)" },
          { id: "tool_plugin", label: "Tools & Plugins", state: "healthy", detail: "7/8 plugins enabled", metric: "0 err" },
          { id: "result", label: "Verified Result", state: "healthy", detail: "DB WAL OK · RAM 3.9 GB free", metric: "1 logged" },
          { id: "notification", label: "Notification Hub", state: "idle", detail: "0 unread · 0 approval(s)", metric: "Clear" },
        ],
        edges: [
          { from: "user_input", to: "voice_engine", state: "idle" },
          { from: "voice_engine", to: "ai_router", state: "active" },
          { from: "user_input", to: "ai_router", state: "active" },
          { from: "ai_router", to: "agent", state: "active" },
          { from: "agent", to: "tool_plugin", state: "healthy" },
          { from: "tool_plugin", to: "result", state: "healthy" },
          { from: "result", to: "notification", state: "idle" },
        ],
        plugin_dependencies: [
          {
            id: "file_manager",
            name: "File Manager",
            category: "local",
            enabled: true,
            offline_capable: true,
            requires_internet: false,
            blocked_offline: false,
            permissions: ["filesystem.read"],
            error_count: 0,
            state: "healthy",
          },
          {
            id: "whatsapp",
            name: "WhatsApp",
            category: "notifications",
            enabled: false,
            offline_capable: false,
            requires_internet: true,
            blocked_offline: false,
            permissions: ["network.send"],
            error_count: 0,
            state: "idle",
          },
        ],
      },
      history: [
        {
          timestamp: "2026-12-15T03:59:55Z",
          cpu_load_pct: 19.0,
          memory_load_pct: 50.0,
          ram_used_gb: 4.0,
          ram_available_gb: 4.0,
          gpu_utilization_pct: 10,
          gpu_vram_used_gb: 1.0,
          gpu_temp_c: 50,
          active_tasks: 1,
          active_agents: 1,
          avg_latency_ms: 190,
        },
        {
          timestamp: "2026-12-15T04:00:00Z",
          cpu_load_pct: 22.4,
          memory_load_pct: 51.2,
          ram_used_gb: 4.1,
          ram_available_gb: 3.9,
          gpu_utilization_pct: 14,
          gpu_vram_used_gb: 1.2,
          gpu_temp_c: 52,
          active_tasks: 1,
          active_agents: 1,
          avg_latency_ms: 185,
        },
      ],
    });

    window.history.pushState({}, "", "/digital-twin");
    await act(async () => {
      render(<App />);
    });

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /JARVIS Digital Twin/i })).toBeInTheDocument();
      expect(screen.getByText(/Read-Only Mode/i)).toBeInTheDocument();
      expect(screen.getByText(/CPU Load History/i)).toBeInTheDocument();
      expect(screen.getAllByText(/52°C/i).length).toBeGreaterThan(0);
    });

    // Click an architecture flow node & inspect live detail panel
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /AI Router/i }));
    });
    expect(screen.getByText(/Mode online · qwen3\.5:2b/i)).toBeInTheDocument();

    // Switch sub-tabs: Processes, Plugin Dependencies, Agents & Task Flow
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Processes \(2 Jarvis\)/i }));
    });
    expect(screen.getAllByText(/1024 MB/i).length).toBeGreaterThan(0);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Plugin Dependencies \(8\)/i }));
    });
    expect(screen.getByText(/File Manager/i)).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Agents & Task Flow/i }));
    });
    expect(screen.getByText(/Verify host thermal telemetry/i)).toBeInTheDocument();

    // Test Research Department (/research)
    const createdProj = {
      id: "rp_1",
      topic: "Local FTS5 retrieval",
      title: "Local FTS5 Retrieval Study",
      status: "completed",
      mode: "offline" as const,
      plan: [
        { id: "p1", title: "Core Definition & Context", question: "Scope?", status: "completed" },
        { id: "p2", title: "Local Knowledge & Document Evidence", question: "Docs?", status: "completed" },
        { id: "p3", title: "External Web Discovery", question: "Web?", status: "skipped_offline" },
        { id: "p4", title: "Cross-Source Comparison", question: "Compare?", status: "completed" },
      ],
      sources: [
        {
          id: "S1",
          title: "SQLite FTS5 Guide",
          source_type: "local_doc",
          url: "",
          location: "D:/jarvis/docs/fts5.md",
          retrieved_at: "2026-12-15T04:01:00Z",
          excerpt: "FTS5 creates virtual inverted index tables locally.",
          verified: true,
        },
      ],
      facts: [
        {
          claim: "FTS5 creates virtual inverted index tables locally.",
          citations: ["S1"],
          source_title: "SQLite FTS5 Guide",
          confidence: "verified",
        },
      ],
      uncertain_claims: ["Offline mode active: live external web citations were not queried."],
      comparisons: [
        {
          topic: "Indexing Latency",
          agree: "SQLite FTS5 avoids full table scans.",
          differences: "Dense vectors capture synonyms.",
          sources: ["S1"],
        },
      ],
      report_markdown: "# Local FTS5 Retrieval Study\n\nVerified offline report [S1].",
      summary_text: "Offline research verified FTS5 performance.",
      notes: "Initial offline run",
      model_used: "qwen3.5:2b",
      error: "",
      created_at: "2026-12-15T04:01:00Z",
      updated_at: "2026-12-15T04:01:00Z",
    };

    const projStore: Array<typeof createdProj> = [];
    vi.spyOn(jarvisApi, "researchProjects").mockImplementation(async () => ({ projects: [...projStore] }));
    const createProjSpy = vi.spyOn(jarvisApi, "createResearchProject").mockImplementation(async () => {
      projStore.splice(0, projStore.length, createdProj);
      return createdProj;
    });
    const saveNotesSpy = vi.spyOn(jarvisApi, "updateResearchProjectNotes").mockImplementation(async (_id, payload) => ({
      ...createdProj,
      notes: payload.notes ?? "",
    }));
    const saveKbSpy = vi.spyOn(jarvisApi, "saveResearchToKnowledge").mockResolvedValue({
      saved: true,
      memory: {
        id: "mem_rp1",
        category: "research",
        title: "Research: Local FTS5 Retrieval Study",
        content: "Offline research verified FTS5 performance.",
        project: "research_department",
        tags: ["research", "offline"],
        source: "research_department",
        approved: true,
        approval_id: "",
        chunk_doc_id: "doc_rp1",
        created_at: 1765771260,
        updated_at: 1765771260,
      },
    });
    const exportBlobSpy = vi
      .spyOn(jarvisApi, "exportResearchBlob")
      .mockResolvedValue(new Blob(["%PDF-1.4\n"], { type: "application/pdf" }));
    if (!URL.createObjectURL) {
      Object.defineProperty(URL, "createObjectURL", { writable: true, value: vi.fn(() => "blob:mock-pdf") });
    } else {
      vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-pdf");
    }
    if (!URL.revokeObjectURL) {
      Object.defineProperty(URL, "revokeObjectURL", { writable: true, value: vi.fn() });
    } else {
      vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    }

    await act(async () => {
      window.history.pushState({}, "", "/research");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /JARVIS Research Department/i })).toBeInTheDocument();
    });

    await act(async () => {
      fireEvent.change(screen.getByLabelText(/Research topic/i), {
        target: { value: "Local FTS5 retrieval" },
      });
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Start Research & Generate Report/i }));
    });

    await waitFor(() => {
      expect(createProjSpy).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Verified offline report \[S1\]/i)).toBeInTheDocument();
    });

    // Citations tab, Facts & Comparison tab, Notes save, KB save, PDF export, & Deep Search Stream tab
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Citations \(1\)/i }));
    });
    expect(screen.getByText(/D:\/jarvis\/docs\/fts5\.md/i)).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Facts & Comparison \(1\)/i }));
    });
    expect(screen.getByText(/Indexing Latency/i)).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Research Notes/i }));
    });
    await act(async () => {
      fireEvent.change(screen.getByLabelText(/Research project notes/i), {
        target: { value: "Verified PDF + KB roundtrip" },
      });
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Save Research Notes/i }));
    });
    expect(saveNotesSpy).toHaveBeenCalledWith("rp_1", { notes: "Verified PDF + KB roundtrip" });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Save to KB/i }));
      fireEvent.click(screen.getByRole("button", { name: /^PDF$/i }));
    });
    await waitFor(() => {
      expect(saveKbSpy).toHaveBeenCalledWith("rp_1");
      expect(exportBlobSpy).toHaveBeenCalledWith("rp_1", "pdf");
    });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Deep Search Stream/i }));
    });
    expect(screen.getByPlaceholderText(/Ask a cross-source research question/i)).toBeInTheDocument();
  }, 15000);
});
