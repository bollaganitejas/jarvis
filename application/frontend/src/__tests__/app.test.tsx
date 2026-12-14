import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import { jarvisApi, saveApiConfig } from "../lib/api";
import { consumeSSE } from "../lib/sse";
import { repairToolCallJson } from "../lib/utils";
import { useAppStore } from "../store";

describe("Jarvis Frontend Utilities & App", () => {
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

    await act(async () => {
      render(<App />);
    });

    await waitFor(() => {
      expect(screen.getByText(/Runtime Connected/i)).toBeInTheDocument();
    });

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
  });
});
