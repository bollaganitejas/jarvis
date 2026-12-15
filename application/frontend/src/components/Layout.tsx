import {
  Activity,
  BookOpen,
  Bot,
  CalendarClock,
  Cpu,
  Database,
  FolderKanban,
  Library,
  Menu,
  MessagesSquare,
  Mic,
  Moon,
  Network,
  Puzzle,
  Radar,
  Search,
  Settings,
  ShieldAlert,
  Sparkles,
  Sun,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useAgentEvents } from "../lib/useAgentEvents";
import { useAppStore } from "../store";
import { ActivityDrawer } from "./ActivityDrawer";
import { ApprovalBell } from "./ApprovalBell";
import { NotificationBell } from "./NotificationBell";
import { SpotlightModal } from "./SpotlightModal";
import { VoiceWidget } from "./VoiceWidget";

const NAV_ITEMS = [
  { to: "/", label: "Command Centre", icon: Radar },
  { to: "/conversations", label: "Conversations", icon: MessagesSquare },
  { to: "/tasks", label: "Tasks", icon: CalendarClock },
  { to: "/projects", label: "Projects", icon: FolderKanban },
  { to: "/memory", label: "Memory", icon: Database },
  { to: "/knowledge", label: "Knowledge Base", icon: Library },
  { to: "/plugins", label: "Plugins", icon: Puzzle },
  { to: "/skills", label: "Skills", icon: Sparkles },
  { to: "/monitor", label: "System Monitor", icon: Activity },
  { to: "/models", label: "AI Models", icon: Cpu },
  { to: "/voice", label: "Voice Settings", icon: Mic },
  { to: "/settings", label: "General Settings", icon: Settings },
];

export function Layout({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const connected = useAppStore((s) => s.connected);
  const modelsList = useAppStore((s) => s.modelsList);
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const runtimeStatus = useAppStore((s) => s.runtimeStatus);
  const toggleOfflineOnly = useAppStore((s) => s.toggleOfflineOnly);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const setSelectedModel = useAppStore((s) => s.setSelectedModel);
  const activityOpen = useAppStore((s) => s.activityOpen);
  const setActivityOpen = useAppStore((s) => s.setActivityOpen);
  const liveEvents = useAppStore((s) => s.liveEvents);
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const refreshModels = useAppStore((s) => s.refreshModels);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);
  const refreshNotifications = useAppStore((s) => s.refreshNotifications);
  const refreshVoiceStatus = useAppStore((s) => s.refreshVoiceStatus);
  const setSpotlightOpen = useAppStore((s) => s.setSpotlightOpen);

  useAgentEvents();

  useEffect(() => {
    void refreshInfo();
    void refreshModels();
    void refreshApprovals();
    void refreshNotifications();
    void refreshVoiceStatus();
  }, [refreshApprovals, refreshInfo, refreshModels, refreshNotifications, refreshVoiceStatus]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSpotlightOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setSpotlightOpen]);

  const effectiveMode =
    runtimeStatus?.status ?? (runtimeStatus?.offline_only ? "offline_only" : "online");
  const isOffline = effectiveMode !== "online";
  const selectedMeta = modelsList.find((m) => m.id === selectedModel);
  const activeProvider =
    selectedMeta?.owned_by ??
    (selectedModel.includes("/") ? selectedModel.split("/")[0] : "ollama");

  return (
    <div className="j-shell flex min-h-screen bg-[#020612] text-slate-100">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/70 backdrop-blur-sm lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className={`j-sidebar fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-cyan-500/20 bg-[#030918]/98 transition-transform duration-200 lg:static lg:translate-x-0 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-cyan-500/20 px-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-full border border-cyan-400/50 bg-cyan-500/10 shadow-[0_0_14px_rgba(34,211,238,0.28)]">
              <img src="/jarvis-mark.svg" alt="Jarvis" className="h-5 w-5 rounded-full" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-[0.18em] text-cyan-200">J.A.R.V.I.S.</div>
              <div className="text-[10px] font-medium uppercase tracking-widest text-cyan-400/80">
                Command HUD
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setSidebarOpen(false)}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav aria-label="Primary Sidebar" className="flex-1 space-y-0.5 overflow-y-auto px-3 py-3">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-xs font-medium tracking-wide transition ${
                  isActive
                    ? "border border-cyan-400/40 bg-cyan-500/15 text-cyan-200 shadow-[0_0_14px_rgba(34,211,238,0.14)]"
                    : "border border-transparent text-slate-400 hover:bg-cyan-500/5 hover:text-cyan-100"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0 text-cyan-400/80" />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-cyan-500/20 p-3 space-y-2">
          <div className="grid grid-cols-2 gap-1.5">
            <NavLink
              to="/providers"
              onClick={() => setSidebarOpen(false)}
              className="flex items-center justify-center gap-1 rounded-lg border border-cyan-500/20 bg-slate-900/60 px-2 py-1.5 text-[11px] text-slate-300 hover:border-cyan-400/40 hover:text-cyan-200"
            >
              Providers
            </NavLink>
            <NavLink
              to="/agents"
              onClick={() => setSidebarOpen(false)}
              className="flex items-center justify-center gap-1 rounded-lg border border-cyan-500/20 bg-slate-900/60 px-2 py-1.5 text-[11px] text-slate-300 hover:border-cyan-400/40 hover:text-cyan-200"
            >
              <Bot className="h-3 w-3 text-cyan-400" />
              Agents
            </NavLink>
            <NavLink
              to="/digital-twin"
              onClick={() => setSidebarOpen(false)}
              className="flex items-center justify-center gap-1 rounded-lg border border-cyan-500/20 bg-slate-900/60 px-2 py-1.5 text-[11px] text-slate-300 hover:border-cyan-400/40 hover:text-cyan-200"
            >
              <Network className="h-3 w-3 text-cyan-400" />
              Digital Twin
            </NavLink>
            <NavLink
              to="/research"
              onClick={() => setSidebarOpen(false)}
              className="flex items-center justify-center gap-1 rounded-lg border border-cyan-500/20 bg-slate-900/60 px-2 py-1.5 text-[11px] text-slate-300 hover:border-cyan-400/40 hover:text-cyan-200"
            >
              <BookOpen className="h-3 w-3 text-cyan-400" />
              Research
            </NavLink>
          </div>

          <NavLink
            to="/security"
            onClick={() => setSidebarOpen(false)}
            className={({ isActive }) =>
              `flex items-center justify-between rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                isActive
                  ? "border-amber-500/50 bg-amber-500/15 text-amber-300"
                  : "border-amber-500/30 bg-slate-900/80 text-amber-300 hover:border-amber-400/60"
              }`
            }
          >
            <span className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4" />
              Jarvis Security
            </span>
            <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] uppercase tracking-wider">
              Lab
            </span>
          </NavLink>

          <button
            type="button"
            onClick={() => setSpotlightOpen(true)}
            className="flex w-full items-center justify-between rounded-lg border border-cyan-500/20 bg-slate-900/70 px-3 py-2 text-xs text-slate-400 hover:border-cyan-400/40 hover:text-slate-200"
          >
            <span className="flex items-center gap-2">
              <Search className="h-3.5 w-3.5 text-cyan-400" />
              Quick Spotlight
            </span>
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
              Ctrl+K
            </kbd>
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="j-topbar sticky top-0 z-20 flex h-14 flex-wrap items-center justify-between gap-2 border-b border-cyan-500/20 bg-[#030918]/95 px-3 sm:px-5">
          <div className="flex items-center gap-2 sm:gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg border border-cyan-500/25 p-1.5 text-slate-300 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <div className="flex items-center gap-2 text-xs text-slate-400">
              <span
                className={`inline-block h-2 w-2 rounded-full ${
                  connected ? "bg-cyan-400 shadow-[0_0_8px_#22d3ee]" : "bg-rose-400"
                }`}
              />
              <span className="hidden sm:inline font-medium text-cyan-100/90">
                {connected ? "Runtime Connected" : "Runtime Offline"}
              </span>
            </div>

            <button
              type="button"
              onClick={() => void toggleOfflineOnly(!runtimeStatus?.offline_only)}
              title={
                runtimeStatus?.offline_only
                  ? "Toggle strict Offline-Only mode — OFFLINE MODE active: local models & plugins only, zero cloud requests or telemetry."
                  : "Toggle strict Offline-Only mode — ONLINE MODE active: local Ollama + permitted cloud APIs when online."
              }
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition ${
                runtimeStatus?.offline_only
                  ? "border-amber-500/50 bg-amber-500/15 text-amber-300"
                  : isOffline
                  ? "border-slate-700 bg-slate-900 text-slate-300"
                  : "border-cyan-500/40 bg-cyan-500/10 text-cyan-300"
              }`}
            >
              {isOffline ? <WifiOff className="h-3.5 w-3.5" /> : <Wifi className="h-3.5 w-3.5" />}
              <span className="uppercase">
                {runtimeStatus?.offline_only ? "Offline-Only" : isOffline ? "Offline" : "Online"}
              </span>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <label className="hidden md:flex items-center gap-1.5 rounded-lg border border-cyan-500/25 bg-slate-900/80 px-2.5 py-1 text-xs">
              <Cpu className="h-3.5 w-3.5 text-cyan-400" />
              <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] uppercase text-cyan-300">
                {activeProvider}
              </span>
              <select
                aria-label="Global active model"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                className="max-w-44 bg-transparent text-xs text-slate-200 outline-none"
              >
                <option value={selectedModel}>{selectedModel}</option>
                {modelsList
                  .filter((m) => m.id !== selectedModel)
                  .slice(0, 20)
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.id} ({m.offline_capable ? "local" : "cloud"})
                    </option>
                  ))}
              </select>
            </label>

            <VoiceWidget />

            <button
              type="button"
              onClick={() => setActivityOpen(!activityOpen)}
              aria-label="Toggle live activity panel"
              aria-expanded={activityOpen}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                activityOpen
                  ? "border-cyan-400/60 bg-cyan-500/20 text-cyan-200"
                  : "border-cyan-500/25 bg-slate-900/80 text-slate-300 hover:border-cyan-400/50"
              }`}
            >
              <Activity className="h-3.5 w-3.5 text-cyan-400" />
              <span className="hidden sm:inline">Activity</span>
              {liveEvents.length > 0 && (
                <span className="rounded bg-cyan-500/20 px-1 font-mono text-[10px] text-cyan-300">
                  {liveEvents.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="rounded-lg border border-cyan-500/25 bg-slate-900/80 p-2 text-slate-300 hover:border-cyan-400/50"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <NotificationBell />
            <ApprovalBell />
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-5">{children}</main>
      </div>

      <ActivityDrawer />
      <SpotlightModal />
    </div>
  );
}
