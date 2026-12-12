import { lazy, Suspense } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { AppShell } from "@/components/layout/AppShell";
import { AdminRoute, AuthProvider, CustomerRoute } from "@/contexts/AuthContext";
import { I18nProvider } from "@/contexts/I18nContext";
import { PrivacyProvider } from "@/contexts/PrivacyContext";
import { ThemeProvider } from "@/contexts/ThemeContext";

const AccountsPage = lazy(() =>
  import("@/pages/AccountsPage").then((m) => ({ default: m.AccountsPage })),
);
const AdminPage = lazy(() => import("@/pages/AdminPage").then((m) => ({ default: m.AdminPage })));
const AssistantPage = lazy(() =>
  import("@/pages/AssistantPage").then((m) => ({ default: m.AssistantPage })),
);
const DashboardPage = lazy(() =>
  import("@/pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const ForgotPasswordPage = lazy(() =>
  import("@/pages/ForgotPasswordPage").then((m) => ({ default: m.ForgotPasswordPage })),
);
const LoginPage = lazy(() => import("@/pages/LoginPage").then((m) => ({ default: m.LoginPage })));
const ProfilePage = lazy(() =>
  import("@/pages/ProfilePage").then((m) => ({ default: m.ProfilePage })),
);
const RegisterPage = lazy(() =>
  import("@/pages/RegisterPage").then((m) => ({ default: m.RegisterPage })),
);
const ResetPasswordPage = lazy(() =>
  import("@/pages/ResetPasswordPage").then((m) => ({ default: m.ResetPasswordPage })),
);
const TransactPage = lazy(() =>
  import("@/pages/TransactPage").then((m) => ({ default: m.TransactPage })),
);
const TransactionsPage = lazy(() =>
  import("@/pages/TransactionsPage").then((m) => ({ default: m.TransactionsPage })),
);
const VerifyEmailPage = lazy(() =>
  import("@/pages/VerifyEmailPage").then((m) => ({ default: m.VerifyEmailPage })),
);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      gcTime: 5 * 60_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function RouteFallback() {
  return (
    <div className="flex min-h-[45vh] items-center justify-center">
      <div className="flex items-center gap-2.5 rounded-xl border border-line bg-surface px-4 py-2.5 text-xs text-muted">
        <span className="h-2 w-2 animate-pulse rounded-full bg-accent" />
        <span>Loading...</span>
      </div>
    </div>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <PrivacyProvider>
          <I18nProvider>
            <AuthProvider>
              <BrowserRouter>
                <SimulatedBanner />
                <Suspense fallback={<RouteFallback />}>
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
                </Suspense>
              </BrowserRouter>
            </AuthProvider>
          </I18nProvider>
        </PrivacyProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

export default App;
