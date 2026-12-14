/**
 * Balance truncated/malformed streaming tool-call JSON payloads gracefully (`F008`).
 */
export function repairToolCallJson(raw: string): Record<string, unknown> {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  try {
    const direct = JSON.parse(trimmed);
    return typeof direct === "object" && direct !== null ? (direct as Record<string, unknown>) : {};
  } catch {
    // Attempt best-effort repair of trailing commas, unterminated strings & unclosed braces/brackets
  }

  let fixed = trimmed.replace(/,\s*([}\]])/g, "$1").replace(/,\s*$/, "");
  let inString = false;
  let escaped = false;
  const stack: string[] = [];

  for (let i = 0; i < fixed.length; i++) {
    const ch = fixed[i];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (ch === "\\" && inString) {
      escaped = true;
      continue;
    }
    if (ch === '"') {
      inString = !inString;
      continue;
    }
    if (!inString) {
      if (ch === "{") stack.push("}");
      else if (ch === "[") stack.push("]");
      else if ((ch === "}" || ch === "]") && stack[stack.length - 1] === ch) {
        stack.pop();
      }
    }
  }

  if (inString) {
    fixed += '"';
  }
  fixed = fixed.replace(/:\s*$/, ': ""');
  while (stack.length > 0) {
    fixed += stack.pop();
  }

  try {
    const parsed = JSON.parse(fixed);
    return typeof parsed === "object" && parsed !== null ? (parsed as Record<string, unknown>) : {};
  } catch {
    return { _raw: trimmed };
  }
}

export function getClientTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function formatCurrency(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "$0.00";
  if (value < 0.01) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(2)}`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let n = bytes;
  while (n >= 1024 && idx < units.length - 1) {
    n /= 1024;
    idx += 1;
  }
  return `${n.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export function formatTimestamp(unixSeconds?: number | string | null): string {
  if (!unixSeconds) return "—";
  const date =
    typeof unixSeconds === "number"
      ? new Date(unixSeconds > 1e12 ? unixSeconds : unixSeconds * 1000)
      : new Date(unixSeconds);
  if (Number.isNaN(date.getTime())) return String(unixSeconds);
  return date.toLocaleString();
}
