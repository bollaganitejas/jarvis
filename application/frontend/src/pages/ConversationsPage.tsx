import { ArrowRight, MessageSquarePlus, MessagesSquare, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import type { SessionDetail, SessionSummary } from "../lib/types";
import { useAppStore } from "../store";

export function ConversationsPage() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selected, setSelected] = useState<SessionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const navigate = useNavigate();

  const loadSession = useAppStore((s) => s.loadSession);
  const clearMessages = useAppStore((s) => s.clearMessages);

  const fetchSessions = async () => {
    setLoading(true);
    setErr("");
    try {
      const res = await jarvisApi.sessions(false, 50);
      setSessions(res.sessions);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load conversation history");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchSessions();
  }, []);

  const inspectSession = async (id: string) => {
    setErr("");
    try {
      const detail = await jarvisApi.getSession(id);
      setSelected(detail);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to inspect session messages");
    }
  };

  const resumeInCommandCentre = async (id: string) => {
    await loadSession(id);
    navigate("/");
  };

  const handleNewSession = async () => {
    clearMessages();
    try {
      await jarvisApi.createSession("local_user", "HUD Command Session");
    } catch {
      // Even without pre-creation, Command Centre mints fresh sessionId cleanly
    }
    navigate("/");
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-cyan-100">Conversations</h1>
          <p className="text-sm text-slate-400">
            Browse stored sessions across web, CLI, and channels or resume one in the Command Centre.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void fetchSessions()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/30 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
          <button
            type="button"
            onClick={() => void handleNewSession()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" /> New Session
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {err}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="jarvis-hud-panel rounded-2xl p-4 lg:col-span-5 space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-cyan-300">
            Recorded Sessions ({sessions.length})
          </h2>
          {loading ? (
            <p className="py-8 text-center text-xs text-slate-400">Loading sessions...</p>
          ) : sessions.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-400">
              No saved sessions found yet. Start a conversation in the Command Centre.
            </p>
          ) : (
            <div className="max-h-[30rem] space-y-2 overflow-y-auto pr-1">
              {sessions.map((s) => (
                <div
                  key={s.session_id}
                  className={`rounded-xl border p-3 text-xs transition ${
                    selected?.session_id === s.session_id
                      ? "border-cyan-400/60 bg-cyan-500/10"
                      : "border-slate-800 bg-slate-950/60 hover:border-cyan-500/30"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => void inspectSession(s.session_id)}
                      className="flex items-center gap-2 text-left font-medium text-slate-100 hover:text-cyan-300"
                    >
                      <MessagesSquare className="h-3.5 w-3.5 text-cyan-400" />
                      {s.display_name || s.session_id}
                    </button>
                    <span className="font-mono text-[10px] text-slate-400">
                      {s.message_count} msg
                    </span>
                  </div>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                    <span className="font-mono">{s.session_id.slice(0, 18)}</span>
                    <button
                      type="button"
                      onClick={() => void resumeInCommandCentre(s.session_id)}
                      className="inline-flex items-center gap-1 font-medium text-cyan-300 hover:underline"
                    >
                      Open <ArrowRight className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="jarvis-hud-panel rounded-2xl p-4 lg:col-span-7">
          {!selected ? (
            <div className="flex h-full min-h-60 items-center justify-center text-xs text-slate-400">
              Select a session on the left to inspect its message transcript.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between border-b border-cyan-500/20 pb-2.5">
                <div>
                  <div className="text-sm font-semibold text-cyan-100">{selected.session_id}</div>
                  <div className="text-[11px] text-slate-400">
                    Channels: {selected.channels.join(", ") || "web"}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void resumeInCommandCentre(selected.session_id)}
                  className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
                >
                  Resume in Command Centre <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="max-h-[26rem] space-y-2.5 overflow-y-auto">
                {selected.messages.length === 0 ? (
                  <p className="text-xs text-slate-400">Session contains no recorded messages yet.</p>
                ) : (
                  selected.messages.map((m) => (
                    <div
                      key={m.id}
                      className={`rounded-xl border p-3 text-xs ${
                        m.role === "user"
                          ? "border-cyan-500/30 bg-cyan-500/10"
                          : "border-slate-800 bg-slate-950/70"
                      }`}
                    >
                      <div className="mb-1 flex justify-between font-mono text-[10px] uppercase text-slate-400">
                        <span>{m.role}</span>
                        <span>{m.channel}</span>
                      </div>
                      <div className="whitespace-pre-wrap text-slate-200">{m.content}</div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
