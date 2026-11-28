import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { AppShell } from "@/components/layout/AppShell";
import { AdminRoute, AuthProvider, ProtectedRoute } from "@/contexts/AuthContext";
import { I18nProvider } from "@/contexts/I18nContext";
import { PrivacyProvider } from "@/contexts/PrivacyContext";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { AccountsPage } from "@/pages/AccountsPage";
import { AdminPage } from "@/pages/AdminPage";
import { AssistantPage } from "@/pages/AssistantPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { LoginPage } from "@/pages/LoginPage";
import { ProfilePage } from "@/pages/ProfilePage";
import { RegisterPage } from "@/pages/RegisterPage";
import { TransactPage } from "@/pages/TransactPage";
import { TransactionsPage } from "@/pages/TransactionsPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <PrivacyProvider>
          <I18nProvider>
            <AuthProvider>
              <BrowserRouter>
                <SimulatedBanner />
                <Routes>
                  <Route path="/login" element={<LoginPage />} />
                  <Route path="/register" element={<RegisterPage />} />

                  <Route
                    path="/"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <DashboardPage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/accounts"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <AccountsPage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/transfer"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <TransactPage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/transactions"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <TransactionsPage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/assistant"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <AssistantPage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/profile"
                    element={
                      <ProtectedRoute>
                        <AppShell>
                          <ProfilePage />
                        </AppShell>
                      </ProtectedRoute>
                    }
                  />
                  <Route
                    path="/admin"
                    element={
                      <AdminRoute>
                        <AppShell>
                          <AdminPage />
                        </AppShell>
                      </AdminRoute>
                    }
                  />

                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </BrowserRouter>
            </AuthProvider>
          </I18nProvider>
        </PrivacyProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

export default App;
