import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";

import { AppShell } from "@/components/AppShell";
import { RequireAuth } from "@/components/RequireAuth";
import { AuthProvider } from "@/lib/auth-context";
import { HealthPanelPage } from "@/routes/HealthPanelPage";
import { LiveRunPage } from "@/routes/LiveRunPage";
import { LoginPage } from "@/routes/LoginPage";
import { RegisterPage } from "@/routes/RegisterPage";
import { RunHistoryPage } from "@/routes/RunHistoryPage";
import { UserManagementPage } from "@/routes/UserManagementPage";
import { WorkflowBuilderPage } from "@/routes/WorkflowBuilderPage";
import { WorkflowDetailPage } from "@/routes/WorkflowDetailPage";
import { WorkflowListPage } from "@/routes/WorkflowListPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Cross-tenant/auth failures shouldn't silently retry into a
      // multi-second spinner -- REST is the source of truth (architecture
      // note), so a failed fetch should surface promptly via ErrorState.
      retry: 1,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <RequireAuth>
                  <AppShell />
                </RequireAuth>
              }
            >
              <Route path="/" element={<WorkflowListPage />} />
              <Route path="/workflows/new" element={<WorkflowBuilderPage />} />
              <Route path="/workflows/:workflowId/edit" element={<WorkflowBuilderPage />} />
              <Route path="/workflows/:workflowId" element={<WorkflowDetailPage />} />
              <Route path="/runs/:runId" element={<LiveRunPage />} />
              <Route path="/history" element={<RunHistoryPage />} />
              <Route path="/health" element={<HealthPanelPage />} />
              <Route path="/users" element={<UserManagementPage />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
        <Toaster />
      </AuthProvider>
    </QueryClientProvider>
  );
}
