import "@testing-library/jest-dom";
import { vi } from "vitest";

// Stub WebSocket and scrollIntoView cleanly in JSDOM environment
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = vi.fn();
}

class MockWebSocket {
  close = vi.fn();
  send = vi.fn();
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
}

vi.stubGlobal("WebSocket", MockWebSocket);
