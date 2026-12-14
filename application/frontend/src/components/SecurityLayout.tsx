import {
  ArrowLeft,
  Bug,
  Crosshair,
  FileText,
  Lock,
  Menu,
  Moon,
  ShieldAlert,
  ShieldCheck,
  Sun,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { useAgentEvents } from "../lib/useAgentEvents";
import { useAppStore } from "../store";
import { ApprovalBell } from "./ApprovalBell";
import { NotificationBell } from "./NotificationBell";

const SEC_NAV = [
  { to: "/security", label: "Security Overview", icon: ShieldAlert, end: true },
  { to: "/security/programs", label: "Programs & Scope", icon: Lock, end: false },
  { to: "/security/engagements", label: "Engagements & Domains", icon: Crosshair, end: false },
  { to: "/security/findings", label: "Findings Triage", icon: Bug, end: false },
  { to: "/security/reports", label: "Security Reports", icon: FileText, end: false },
];

export function SecurityLayout({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);
  const runtimeStatus = useAppStore((s) => s.runtimeStatus);
  const refreshInfo = useAppStore((s) => s.refreshInfo);
  const refreshApprovals = useAppStore((s) => s.refreshApprovals);

  useAgentEvents();

  useEffect(() => {
    void refreshInfo();
    void refreshApprovals();
  }, [refreshApprovals, refreshInfo]);

  const isOffline = (runtimeStatus?.status ?? "online") !== "online";

  return (
    <div className="j-shell flex min-h-screen bg-slate-950 text-slate-100">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/70 backdrop-blur-sm lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className={`j-sidebar fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-amber-500/20 bg-slate-950 transition-transform duration-200 lg:static lg:translate-x-0 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-amber-500/20 px-4">
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="h-6 w-6 text-amber-400" />
            <div>
              <div className="text-sm font-bold tracking-tight text-amber-300">Jarvis Security</div>
              <div className="text-[10px] uppercase tracking-wider text-slate-400">
                Authorized Research Only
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

        <nav className="flex-1 space-y-1 px-3 py-3">
          {SEC_NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
                  isActive
                    ? "border border-amber-500/40 bg-amber-500/15 text-amber-300"
                    : "border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-amber-500/20 p-3 space-y-2">
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-[11px] text-emerald-200 flex items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
            <span>Isolated security.db · Fail-Closed Scope</span>
          </div>
          <Link
            to="/"
            className="flex w-full items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Main Workspace
          </Link>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="j-topbar sticky top-0 z-20 flex h-14 items-center justify-between border-b border-amber-500/20 bg-slate-950/90 px-4 backdrop-blur">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open security menu"
              className="rounded-lg border border-slate-800 p-1.5 text-slate-300 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-0.5 text-xs font-semibold text-amber-300">
              Isolated Security Console
            </span>
            <span className="inline-flex items-center gap-1 text-xs text-slate-400">
              {isOffline ? <WifiOff className="h-3.5 w-3.5" /> : <Wifi className="h-3.5 w-3.5 text-emerald-400" />}
              {runtimeStatus?.offline_only ? "OFFLINE-ONLY" : isOffline ? "OFFLINE" : "ONLINE"}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="rounded-lg border border-slate-700/70 bg-slate-900/80 p-2 text-slate-300 hover:border-amber-500/50"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <NotificationBell />
            <ApprovalBell />
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
