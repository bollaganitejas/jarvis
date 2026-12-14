import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { SecurityLayout } from "./components/SecurityLayout";
import { AgentsPage } from "./pages/AgentsPage";
import { ChatPage } from "./pages/ChatPage";
import { ConversationsPage } from "./pages/ConversationsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DataSourcesPage } from "./pages/DataSourcesPage";
import { LogsAuditPage } from "./pages/LogsAuditPage";
import { MemoryPage } from "./pages/MemoryPage";
import { ModelsPage } from "./pages/ModelsPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { PluginsPage } from "./pages/PluginsPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { ProvidersPage } from "./pages/ProvidersPage";
import { ResearchPage } from "./pages/ResearchPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SkillsPage } from "./pages/SkillsPage";
import { TasksPage } from "./pages/TasksPage";
import { VoicePage } from "./pages/VoicePage";
import { SecurityDashboard } from "./pages/security/SecurityDashboard";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Dedicated Isolated Jarvis Security Research Console (unchanged in this phase) */}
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
                <Route path="/research" element={<ResearchPage />} />
                <Route path="/data" element={<DataSourcesPage />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/logs" element={<LogsAuditPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Layout>
          }
        />
      </Routes>
    </BrowserRouter>
  );
}
