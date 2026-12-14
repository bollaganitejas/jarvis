import { Command, CornerDownLeft, Search, Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { jarvisApi } from "../lib/api";
import { useAppStore } from "../store";

const QUICK_ROUTES = [
  { label: "Command Centre", path: "/" },
  { label: "Conversations Archive", path: "/conversations" },
  { label: "Tasks & Scheduler", path: "/tasks" },
  { label: "Projects & Connectors", path: "/projects" },
  { label: "Memory & Knowledge Graph", path: "/memory" },
  { label: "Knowledge Base & Documents", path: "/knowledge" },
  { label: "Plugin Marketplace", path: "/plugins" },
  { label: "Skills Registry", path: "/skills" },
  { label: "System Monitor & Telemetry", path: "/monitor" },
  { label: "AI Models & Routing", path: "/models" },
  { label: "Voice Settings", path: "/voice" },
  { label: "General Settings", path: "/settings" },
  { label: "Deep Research Loop", path: "/research" },
  { label: "Audit & Security Logs", path: "/logs" },
];

export function SpotlightModal() {
  const open = useAppStore((s) => s.spotlightOpen);
  const setOpen = useAppStore((s) => s.setSpotlightOpen);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const modelOverride = useAppStore((s) => s.modelOverride);
  const modelManuallySelected = useAppStore((s) => s.modelManuallySelected);
  const responseStyle = useAppStore((s) => s.responseStyle);
  const navigate = useNavigate();

  const [query, setQuery] = useState("");
  const [answer, setAnswer] = useState("");
  const [asking, setAsking] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(!useAppStore.getState().spotlightOpen);
      } else if (e.key === "Escape" && useAppStore.getState().spotlightOpen) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setOpen]);

  if (!open) return null;

  const filteredRoutes = QUICK_ROUTES.filter((r) =>
    r.label.toLowerCase().includes(query.trim().toLowerCase())
  );

  const handleQuickAsk = async () => {
    const clean = query.trim();
    if (!clean || asking) return;
    setAsking(true);
    setAnswer("");
    try {
      await jarvisApi.streamChat(
        {
          ...(modelOverride || modelManuallySelected ? { model: selectedModel } : {}),
          response_style: responseStyle,
          messages: [{ role: "user", content: clean }],
        },
        {
          onToken: (tok) => setAnswer((prev) => prev + tok),
          onError: (msg) => setAnswer(`Error: ${msg}`),
        }
      );
    } catch (e) {
      setAnswer(e instanceof Error ? e.message : "Failed to run Spotlight query");
    } finally {
      setAsking(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/75 px-4 pt-20 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Spotlight Quick Chat & Command Palette"
    >
      <div className="w-full max-w-xl overflow-hidden rounded-2xl border border-cyan-500/30 bg-slate-900 shadow-2xl">
        <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
          <Search className="h-4 w-4 text-cyan-400" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleQuickAsk();
              }
            }}
            placeholder="Ask Jarvis anything or jump to a workspace view..."
            className="w-full bg-transparent text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto p-3 space-y-3">
          {query.trim() && (
            <button
              type="button"
              onClick={() => void handleQuickAsk()}
              disabled={asking}
              className="flex w-full items-center justify-between rounded-xl border border-cyan-500/30 bg-cyan-500/10 px-3 py-2 text-left text-xs text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-60"
            >
              <span className="flex items-center gap-2 font-medium">
                <Sparkles className="h-3.5 w-3.5 text-cyan-400" />
                {asking ? "Streaming answer..." : `Quick-Ask "${query.trim()}"`}
              </span>
              <span className="inline-flex items-center gap-1 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                Enter <CornerDownLeft className="h-2.5 w-2.5" />
              </span>
            </button>
          )}

          {answer && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 text-sm leading-relaxed text-slate-200 whitespace-pre-wrap">
              {answer}
            </div>
          )}

          <div className="space-y-1">
            <div className="px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Navigation
            </div>
            {filteredRoutes.map((route) => (
              <button
                key={route.path}
                type="button"
                onClick={() => {
                  navigate(route.path);
                  setOpen(false);
                }}
                className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-slate-300 transition hover:bg-slate-800/80 hover:text-white"
              >
                <span>{route.label}</span>
                <span className="font-mono text-[10px] text-slate-500">{route.path}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-slate-800 bg-slate-950/60 px-4 py-2 text-[11px] text-slate-500">
          <span className="flex items-center gap-1">
            <Command className="h-3 w-3" /> Toggle anywhere with Ctrl/Cmd + K
          </span>
          <span>Model: {selectedModel}</span>
        </div>
      </div>
    </div>
  );
}
