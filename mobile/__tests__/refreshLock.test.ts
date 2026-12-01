import * as SecureStore from "expo-secure-store";
import { createAuthFetch } from "@/api/client";
import { SingleFlightRefreshManager } from "@/auth/refreshLock";
import { SecureTokenStore } from "@/auth/tokenStore";

const resetSecureStore = () => {
  (SecureStore as unknown as { __resetMockStore: () => void }).__resetMockStore();
  jest.clearAllMocks();
};

describe("SingleFlightRefreshManager & authFetch", () => {
  beforeEach(() => {
    resetSecureStore();
  });

  it("coalesces 5 concurrent 401 refreshes into exactly 1 refresh call and persists rotated tokens", async () => {
    const store = new SecureTokenStore();
    await store.saveTokens({ accessToken: "access-v1", refreshToken: "refresh-v1" });

    let refreshCalls = 0;
    const manager = new SingleFlightRefreshManager(store, async (rt) => {
      refreshCalls += 1;
      expect(rt).toBe("refresh-v1");
      await new Promise((r) => setTimeout(r, 25));
      return {
        ok: true,
        status: 200,
        json: async () => ({
          access_token_expires_in: 900,
          tokens: {
            access_token: "access-v2",
            refresh_token: "refresh-v2",
            token_type: "bearer",
            expires_in: 900,
          },
        }),
      };
    });

    const results = await Promise.all([
      manager.refreshIfNeeded("access-v1"),
      manager.refreshIfNeeded("access-v1"),
      manager.refreshIfNeeded("access-v1"),
      manager.refreshIfNeeded("access-v1"),
      manager.refreshIfNeeded("access-v1"),
    ]);

    expect(refreshCalls).toBe(1);
    expect(results).toEqual(["access-v2", "access-v2", "access-v2", "access-v2", "access-v2"]);
    expect(await store.loadTokens()).toEqual({
      accessToken: "access-v2",
      refreshToken: "refresh-v2",
    });
    expect(SecureStore.setItemAsync).toHaveBeenCalledWith("joddi.access_token", "access-v2");
    expect(SecureStore.setItemAsync).toHaveBeenCalledWith("joddi.refresh_token", "refresh-v2");
  });

  it("adopts already-rotated token without firing a second refresh when a late 401 arrives", async () => {
    const store = new SecureTokenStore();
    await store.saveTokens({ accessToken: "access-v2", refreshToken: "refresh-v2" });

    const refreshSpy = jest.fn();
    const manager = new SingleFlightRefreshManager(store, refreshSpy);

    const token = await manager.refreshIfNeeded("access-v1");
    expect(token).toBe("access-v2");
    expect(refreshSpy).not.toHaveBeenCalled();
  });

  it("clears expo-secure-store and notifies listener on AUTH_TOKEN_REUSE_DETECTED", async () => {
    const store = new SecureTokenStore();
    await store.saveTokens({ accessToken: "access-v1", refreshToken: "stale-refresh" });

    const onRevoked = jest.fn();
    const manager = new SingleFlightRefreshManager(store, async () => ({
      ok: false,
      status: 401,
      json: async () => ({
        error: { code: "AUTH_TOKEN_REUSE_DETECTED", message: "Token family revoked" },
        request_id: "req-1",
        timestamp: "2026-12-01T00:00:00Z",
      }),
    }));
    manager.setOnSessionRevoked(onRevoked);

    const token = await manager.refreshIfNeeded("access-v1");
    expect(token).toBeNull();
    expect(onRevoked).toHaveBeenCalledTimes(1);
    expect(onRevoked).toHaveBeenCalledWith("AUTH_TOKEN_REUSE_DETECTED");
    expect(await store.loadTokens()).toBeNull();
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith("joddi.access_token");
    expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith("joddi.refresh_token");
  });

  it("authFetch attaches Bearer token, sets X-Client-Type: mobile on auth routes, and retries 401 once", async () => {
    const store = new SecureTokenStore();
    await store.saveTokens({ accessToken: "expired-token", refreshToken: "rt-1" });

    let apiAttempts = 0;
    const manager = new SingleFlightRefreshManager(store, async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        tokens: { access_token: "fresh-token", refresh_token: "rt-2" },
      }),
    }));

    const mockFetch: typeof fetch = jest.fn(async (_input, init) => {
      const headers = new Headers(init?.headers);
      apiAttempts += 1;
      if (headers.get("Authorization") === "Bearer expired-token") {
        return new Response(JSON.stringify({ error: { code: "AUTH_UNAUTHORIZED", message: "Expired" } }), {
          status: 401,
        });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const authFetch = createAuthFetch(store, manager, mockFetch);
    const res = await authFetch("http://localhost:8000/api/v1/accounts", { method: "GET" });

    expect(res.status).toBe(200);
    expect(apiAttempts).toBe(2);

    // Verify X-Client-Type: mobile is attached on /auth/login
    await authFetch("http://localhost:8000/api/v1/auth/login", { method: "POST" });
    const loginCallInit = (mockFetch as jest.Mock).mock.calls[2][1] as RequestInit;
    expect(new Headers(loginCallInit.headers).get("X-Client-Type")).toBe("mobile");
  });
});
