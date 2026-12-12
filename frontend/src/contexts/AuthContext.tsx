import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import type { components } from "@joddi/shared/api";
import { apiClient, readCookie, webRefreshManager } from "@/api/client";
import { useI18n } from "@/contexts/I18nContext";

export type UserProfile = components["schemas"]["UserResponse"];

interface AuthContextValue {
  user: UserProfile | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<{ user?: UserProfile; error?: unknown }>;
  register: (payload: components["schemas"]["RegisterRequest"]) => Promise<{
    user?: UserProfile;
    error?: unknown;
  }>;
  logout: () => Promise<void>;
  setUser: (user: UserProfile | null) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUserState] = useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const { setLanguage } = useI18n();
  const queryClient = useQueryClient();

  const applyUser = useCallback(
    (next: UserProfile | null) => {
      setUserState(next);
      if (next && (next.preferred_language === "en" || next.preferred_language === "th")) {
        setLanguage(next.preferred_language);
      }
    },
    [setLanguage],
  );

  useEffect(() => {
    webRefreshManager.setOnSessionExpired(() => {
      queryClient.clear();
      setUserState(null);
    });
    return () => webRefreshManager.setOnSessionExpired(undefined);
  }, [queryClient]);

  const fetchMeWithSingleRefresh = useCallback(async (): Promise<UserProfile | null> => {
    if (!readCookie("joddi_csrf")) {
      return null;
    }
    // webAuthFetch transparently handles a single-flight 401 refresh + retry once.
    const res = await apiClient.GET("/api/v1/users/me");
    return res.data ?? null;
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const loaded = await fetchMeWithSingleRefresh();
        if (active) applyUser(loaded);
      } catch {
        if (active) applyUser(null);
      } finally {
        if (active) setIsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [applyUser, fetchMeWithSingleRefresh]);

  const login = useCallback(
    async (email: string, password: string) => {
      const { data, error } = await apiClient.POST("/api/v1/auth/login", {
        body: { email: email.trim(), password },
      });
      if (error || !data) {
        return { error };
      }
      webRefreshManager.invalidateInFlightSession();
      queryClient.clear();
      applyUser(data.user);
      return { user: data.user };
    },
    [applyUser, queryClient],
  );

  const register = useCallback(
    async (payload: components["schemas"]["RegisterRequest"]) => {
      const { data, error } = await apiClient.POST("/api/v1/auth/register", {
        body: payload,
      });
      if (error || !data) {
        return { error };
      }
      // Auto-login immediately after registration so web cookies are issued.
      const loginResult = await login(payload.email, payload.password);
      if (loginResult.error) {
        return { user: data.user, error: loginResult.error };
      }
      return { user: loginResult.user ?? data.user };
    },
    [login],
  );

  const logout = useCallback(async () => {
    webRefreshManager.invalidateInFlightSession();
    try {
      await apiClient.POST("/api/v1/auth/logout", {});
    } catch {
      /* clear local state even if network fails */
    }
    webRefreshManager.invalidateInFlightSession();
    queryClient.clear();
    setUserState(null);
  }, [queryClient]);

  const setUser = useCallback((next: UserProfile | null) => {
    setUserState(next);
  }, []);

  const value = useMemo(
    () => ({ user, isLoading, login, register, logout, setUser }),
    [user, isLoading, login, register, logout, setUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

function SessionSpinner() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <div className="flex items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-sm text-muted">
        <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-accent" />
        <span>Loading session...</span>
      </div>
    </div>
  );
}

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { user, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) return <SessionSpinner />;
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}

export function CustomerRoute({
  children,
  allowAdmin = false,
}: {
  children: ReactNode;
  allowAdmin?: boolean;
}) {
  const { user, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) return <SessionSpinner />;
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (!allowAdmin && user.role === "ADMIN") {
    return <Navigate to="/admin" replace />;
  }
  return <>{children}</>;
}

export function AdminRoute({ children }: { children: ReactNode }) {
  const { user, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) return <SessionSpinner />;
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (user.role !== "ADMIN") {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
