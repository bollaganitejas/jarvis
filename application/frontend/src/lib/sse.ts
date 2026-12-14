export async function consumeSSE<T = Record<string, unknown>>(
  url: string,
  init: RequestInit,
  onData: (payload: T) => void,
  onDone?: () => void
): Promise<void> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    const txt = await resp.text().catch(() => resp.statusText);
    throw new Error(txt || `HTTP ${resp.status}`);
  }
  if (!resp.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split(/\r?\n\r?\n/);
    buffer = frames.pop() ?? "";

    for (const frame of frames) {
      const lines = frame.split(/\r?\n/);
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const raw = line.slice(5).trim();
        if (!raw) continue;
        if (raw === "[DONE]") {
          onDone?.();
          return;
        }
        try {
          onData(JSON.parse(raw) as T);
        } catch {
          // Skip malformed partial frame cleanly
        }
      }
    }
  }
  onDone?.();
}
