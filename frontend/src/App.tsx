import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { AppShell } from "@/components/layout/AppShell";
import { AdminRoute, AuthProvider, CustomerRoute } from "@/contexts/AuthContext";
import { I18nProvider } from "@/contexts/I18nContext";
import { PrivacyProvider } from "@/contexts/PrivacyContext";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { AccountsPage } from "@/pages/AccountsPage";
import { AdminPage } from "@/pages/AdminPage";
import { AssistantPage } from "@/pages/AssistantPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { ForgotPasswordPage } from "@/pages/ForgotPasswordPage";
import { LoginPage } from "@/pages/LoginPage";
import { ProfilePage } from "@/pages/ProfilePage";
import { RegisterPage } from "@/pages/RegisterPage";
import { ResetPasswordPage } from "@/pages/ResetPasswordPage";
import { TransactPage } from "@/pages/TransactPage";
import { TransactionsPage } from "@/pages/TransactionsPage";
import { VerifyEmailPage } from "@/pages/VerifyEmailPage";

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
                  <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                  <Route path="/reset-password" element={<ResetPasswordPage />} />
                  <Route path="/verify-email" element={<VerifyEmailPage />} />

                  <Route
                    path="/"
                    element={
                      <CustomerRoute allowAdmin>
                        <AppShell>
                          <DashboardPage />
                        </AppShell>
                      </CustomerRoute>
                    }
                  />
                  <Route
                    path="/accounts"
                    element={
                      <CustomerRoute>
                        <AppShell>
                          <AccountsPage />
                        </AppShell>
                      </CustomerRoute>
                    }
                  />
                  <Route
                    path="/transfer"
                    element={
                      <CustomerRoute>
                        <AppShell>
                          <TransactPage />
                        </AppShell>
                      </CustomerRoute>
                    }
                  />
                  <Route
                    path="/transactions"
                    element={
                      <CustomerRoute>
                        <AppShell>
                          <TransactionsPage />
                        </AppShell>
                      </CustomerRoute>
                    }
                  />
                  <Route
                    path="/assistant"
                    element={
                      <CustomerRoute>
                        <AppShell>
                          <AssistantPage />
                        </AppShell>
                      </CustomerRoute>
                    }
                  />
                  <Route
                    path="/profile"
                    element={
                      <CustomerRoute allowAdmin>
                        <AppShell>
                          <ProfilePage />
                        </AppShell>
                      </CustomerRoute>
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
