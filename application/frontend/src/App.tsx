import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { SecurityLayout } from "./components/SecurityLayout";
import { ChatPage } from "./pages/ChatPage";

const AgentsPage = lazy(() => import("./pages/AgentsPage").then((m) => ({ default: m.AgentsPage })));
const ConversationsPage = lazy(() =>
  import("./pages/ConversationsPage").then((m) => ({ default: m.ConversationsPage }))
);
const DashboardPage = lazy(() => import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const DataSourcesPage = lazy(() =>
  import("./pages/DataSourcesPage").then((m) => ({ default: m.DataSourcesPage }))
);
const DigitalTwinPage = lazy(() =>
  import("./pages/DigitalTwinPage").then((m) => ({ default: m.DigitalTwinPage }))
);
const LogsAuditPage = lazy(() =>
  import("./pages/LogsAuditPage").then((m) => ({ default: m.LogsAuditPage }))
);
const MemoryPage = lazy(() => import("./pages/MemoryPage").then((m) => ({ default: m.MemoryPage })));
const ModelsPage = lazy(() => import("./pages/ModelsPage").then((m) => ({ default: m.ModelsPage })));
const NotificationsPage = lazy(() =>
  import("./pages/NotificationsPage").then((m) => ({ default: m.NotificationsPage }))
);
const PluginsPage = lazy(() => import("./pages/PluginsPage").then((m) => ({ default: m.PluginsPage })));
const ProjectsPage = lazy(() => import("./pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage })));
const ProvidersPage = lazy(() => import("./pages/ProvidersPage").then((m) => ({ default: m.ProvidersPage })));
const ResearchPage = lazy(() => import("./pages/ResearchPage").then((m) => ({ default: m.ResearchPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const SkillsPage = lazy(() => import("./pages/SkillsPage").then((m) => ({ default: m.SkillsPage })));
const TasksPage = lazy(() => import("./pages/TasksPage").then((m) => ({ default: m.TasksPage })));
const VoicePage = lazy(() => import("./pages/VoicePage").then((m) => ({ default: m.VoicePage })));
const SecurityDashboard = lazy(() =>
  import("./pages/security/SecurityDashboard").then((m) => ({ default: m.SecurityDashboard }))
);

function RouteLoadingFallback() {
  return (
    <div className="flex min-h-[240px] items-center justify-center text-xs font-mono text-cyan-300/80">
      Loading JARVIS workspace...
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<RouteLoadingFallback />}>
        <Routes>
          {/* Dedicated Isolated Jarvis Security Research Console */}
          <Route
            path="/security"
            element={
              <SecurityLayout>
                <SecurityDashboard section="overview" />
              </SecurityLayout>
            }
          />
          <Route
            path="/security/programs"
            element={
              <SecurityLayout>
                <SecurityDashboard section="programs" />
              </SecurityLayout>
            }
          />
          <Route
            path="/security/engagements"
            element={
              <SecurityLayout>
                <SecurityDashboard section="engagements" />
              </SecurityLayout>
            }
          />
          <Route
            path="/security/findings"
            element={
              <SecurityLayout>
                <SecurityDashboard section="findings" />
              </SecurityLayout>
            }
          />
          <Route
            path="/security/reports"
            element={
              <SecurityLayout>
                <SecurityDashboard section="reports" />
              </SecurityLayout>
            }
          />

          {/* Main JARVIS Holographic Command Centre Workspace */}
          <Route
            path="*"
            element={
              <Layout>
                <Suspense fallback={<RouteLoadingFallback />}>
                  <Routes>
                    <Route path="/" element={<ChatPage />} />
                    <Route path="/conversations" element={<ConversationsPage />} />
                    <Route path="/tasks" element={<TasksPage />} />
                    <Route path="/projects" element={<ProjectsPage />} />
                    <Route path="/memory" element={<MemoryPage />} />
                    <Route path="/knowledge" element={<DataSourcesPage />} />
                    <Route path="/plugins" element={<PluginsPage />} />
                    <Route path="/skills" element={<SkillsPage />} />
                    <Route path="/monitor" element={<DashboardPage />} />
                    <Route path="/models" element={<ModelsPage />} />
                    <Route path="/voice" element={<VoicePage />} />
                    <Route path="/settings" element={<SettingsPage />} />

                    {/* Preserved Direct & Legacy Routes */}
                    <Route path="/providers" element={<ProvidersPage />} />
                    <Route path="/notifications" element={<NotificationsPage />} />
                    <Route path="/agents" element={<AgentsPage />} />
                    <Route path="/digital-twin" element={<DigitalTwinPage />} />
                    <Route path="/research" element={<ResearchPage />} />
                    <Route path="/data" element={<DataSourcesPage />} />
                    <Route path="/dashboard" element={<DashboardPage />} />
                    <Route path="/logs" element={<LogsAuditPage />} />
                    <Route path="*" element={<Navigate to="/" replace />} />
                  </Routes>
                </Suspense>
              </Layout>
            }
          />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
