import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { getErrorMessage } from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { apiClient, refreshManager } from "@/api/client";
import { tokenStore } from "@/auth/tokenStore";
import { useI18n } from "@/contexts/I18nContext";

export type UserProfile = components["schemas"]["UserResponse"];

interface AuthContextValue {
  user: UserProfile | null;
  isLoading: boolean;
  sessionNotice: string | null;
  clearSessionNotice: () => void;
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
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const { language, setLanguage } = useI18n();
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
    refreshManager.setOnSessionRevoked((code) => {
      queryClient.clear();
      setUserState(null);
      setSessionNotice(getErrorMessage(code, language));
    });
    return () => refreshManager.setOnSessionRevoked(undefined);
  }, [language, queryClient]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const stored = await tokenStore.loadTokens();
        if (!stored) {
          if (active) applyUser(null);
          return;
        }
        const { data } = await apiClient.GET("/api/v1/users/me");
        if (active) applyUser(data ?? null);
      } catch {
        if (active) applyUser(null);
      } finally {
        if (active) setIsLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [applyUser]);

  const login = useCallback(
    async (email: string, password: string) => {
      refreshManager.invalidateInFlightSession();
      setSessionNotice(null);
      const { data, error } = await apiClient.POST("/api/v1/auth/login", {
        body: { email: email.trim(), password },
      });
      if (error || !data) {
        return { error };
      }
      if (!data.tokens?.access_token || !data.tokens?.refresh_token) {
        return { error: new Error("Mobile token pair missing from login response") };
      }
      await tokenStore.saveTokens({
        accessToken: data.tokens.access_token,
        refreshToken: data.tokens.refresh_token,
      });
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
      const loginResult = await login(payload.email, payload.password);
      if (loginResult.error) {
        return { user: data.user, error: loginResult.error };
      }
      return { user: loginResult.user ?? data.user };
    },
    [login],
  );

  const logout = useCallback(async () => {
    refreshManager.invalidateInFlightSession();
    setSessionNotice(null);
    try {
      const stored = await tokenStore.loadTokens();
      await apiClient.POST("/api/v1/auth/logout", {
        body: { refresh_token: stored?.refreshToken },
      });
    } catch {
      /* always wipe local SecureStore even when offline */
    }
    await tokenStore.clearTokens();
    queryClient.clear();
    setUserState(null);
  }, [queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      sessionNotice,
      clearSessionNotice: () => setSessionNotice(null),
      login,
      register,
      logout,
      setUser: setUserState,
    }),
    [user, isLoading, sessionNotice, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
