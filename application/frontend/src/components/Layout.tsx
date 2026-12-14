import {
  Activity,
  Bot,
  Brain,
  Database,
  FileSearch,
  Menu,
  MessageSquare,
  Search,
  Settings,
  ShieldCheck,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useAgentEvents } from "../lib/useAgentEvents";
import { useAppStore } from "../store";
import { ApprovalBell } from "./ApprovalBell";
import { SpotlightModal } from "./SpotlightModal";

const NAV_ITEMS = [
  { to: "/", label: "Chat", icon: MessageSquare },
  { to: "/research", label: "Deep Research", icon: FileSearch },
  { to: "/agents", label: "Managed Agents", icon: Bot },
  { to: "/sources", label: "Data Sources", icon: Database },
  { to: "/memory", label: "Memory & Graph", icon: Brain },
  { to: "/dashboard", label: "X-Ray & Digest", icon: Activity },
  { to: "/logs", label: "Logs & Audit", icon: ShieldCheck },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Layout({ children }: { children: ReactNode }) {
  const connected = useAppStore((s) => s.connected);
  const systemInfo = useAppStore((s) => s.systemInfo);
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);
  const setSpotlightOpen = useAppStore((s) => s.setSpotlightOpen);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useAgentEvents();

  useEffect(() => {
    void refreshInfo();
    void refreshApprovals();
  }, [refreshInfo, refreshApprovals]);

  const SidebarInner = (
    <div className="flex h-full flex-col justify-between p-4">
      <div>
        <div className="mb-6 flex items-center gap-3 px-2">
          <img src="/jarvis-mark.svg" alt="Jarvis logo" className="h-8 w-8 rounded-lg" />
          <div>
            <div className="text-sm font-bold tracking-wide text-white">JARVIS</div>
            <div className="text-[11px] text-slate-400">Local-First Runtime</div>
          </div>
        </div>

        <nav className="space-y-1">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              onClick={() => setMobileNavOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                  isActive
                    ? "bg-gradient-to-r from-cyan-500/20 to-emerald-500/10 text-cyan-300 ring-1 ring-cyan-500/30"
                    : "text-slate-400 hover:bg-slate-800/70 hover:text-slate-100"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
        <div className="flex items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-amber-400"}`}
          />
          <span className="font-medium text-slate-200">
            {connected ? "Runtime Connected" : "Offline / Configure API"}
          </span>
        </div>
        {systemInfo && (
          <div className="mt-1.5 space-y-0.5 text-[11px] text-slate-400">
            <div>Profile: {systemInfo.security_profile}</div>
            <div>Engine: {systemInfo.default_engine}</div>
            <div>
              HW: {systemInfo.hardware.cpu_cores} cores • {systemInfo.hardware.ram_gb.toFixed(0)} GB RAM
            </div>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-screen w-full overflow-hidden bg-slate-950 text-slate-100">
      <aside className="hidden w-64 shrink-0 border-r border-slate-800/80 bg-slate-900/60 lg:block">
        {SidebarInner}
      </aside>

      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-slate-950/80" onClick={() => setMobileNavOpen(false)} />
          <aside className="relative z-10 w-64 border-r border-slate-800 bg-slate-900">
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              className="absolute top-4 right-3 rounded p-1 text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
            {SidebarInner}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-900/40 px-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open menu"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => setSpotlightOpen(true)}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700/70 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-400 transition hover:border-cyan-500/40 hover:text-slate-200"
            >
              <Search className="h-3.5 w-3.5 text-cyan-400" />
              <span>Spotlight Quick-Chat...</span>
              <kbd className="hidden rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400 sm:inline">
                Ctrl+K
              </kbd>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <ApprovalBell />
          </div>
        </header>

        <main className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">{children}</main>
      </div>

      <SpotlightModal />
    </div>
  );
}
