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
import { apiClient, readCookie } from "@/api/client";
import { useI18n } from "@/contexts/I18nContext";

export type UserProfile = components["schemas"]["UserResponse"];

interface AuthContextValue {
  user: UserProfile | null;
  isLoading: boolean;
  refreshUser: () => Promise<UserProfile | null>;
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

  const fetchMeWithSingleRefresh = useCallback(async (): Promise<UserProfile | null> => {
    const first = await apiClient.GET("/api/v1/users/me");
    if (first.data) {
      return first.data;
    }

    if (first.response.status === 401 && readCookie("joddi_csrf")) {
      const refreshed = await apiClient.POST("/api/v1/auth/refresh", {});
      if (refreshed.response.ok) {
        const retry = await apiClient.GET("/api/v1/users/me");
        if (retry.data) {
          return retry.data;
        }
      }
    }
    return null;
  }, []);

  const refreshUser = useCallback(async (): Promise<UserProfile | null> => {
    try {
      const loaded = await fetchMeWithSingleRefresh();
      applyUser(loaded);
      return loaded;
    } catch {
      applyUser(null);
      return null;
    }
  }, [applyUser, fetchMeWithSingleRefresh]);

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
    try {
      await apiClient.POST("/api/v1/auth/logout", {});
    } catch {
      /* clear local state even if network fails */
    }
    queryClient.clear();
    setUserState(null);
  }, [queryClient]);

  const setUser = useCallback((next: UserProfile | null) => {
    setUserState(next);
  }, []);

  const value = useMemo(
    () => ({ user, isLoading, refreshUser, login, register, logout, setUser }),
    [user, isLoading, refreshUser, login, register, logout, setUser],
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
