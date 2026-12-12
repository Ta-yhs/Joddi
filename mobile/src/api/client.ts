import * as Crypto from "expo-crypto";
import createClient from "openapi-fetch";
import type { paths } from "@joddi/shared/api";
import { SingleFlightRefreshManager } from "@/auth/refreshLock";
import { tokenStore, type TokenStorage } from "@/auth/tokenStore";
import { API_BASE_URL } from "@/config/env";

const NO_AUTH_HEADER_PATHS = [
  "/api/v1/auth/login",
  "/api/v1/auth/register",
  "/api/v1/auth/refresh",
];

const NO_REFRESH_PATHS = [...NO_AUTH_HEADER_PATHS, "/api/v1/auth/logout"];

function isAuthPath(url: string): boolean {
  return url.includes("/api/v1/auth/");
}

function shouldSkipAuthHeader(url: string): boolean {
  return NO_AUTH_HEADER_PATHS.some((path) => url.includes(path));
}

function shouldSkipRefresh(url: string): boolean {
  return NO_REFRESH_PATHS.some((path) => url.includes(path));
}

export function createRefreshFetcher(
  baseUrl: string,
  fetchImpl: typeof fetch = fetch,
) {
  return async (refreshToken: string) => {
    const res = await fetchImpl(`${baseUrl}/api/v1/auth/refresh`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Client-Type": "mobile",
      },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    return {
      ok: res.ok,
      status: res.status,
      json: () => res.json(),
    };
  };
}

export const refreshManager = new SingleFlightRefreshManager(
  tokenStore,
  createRefreshFetcher(API_BASE_URL),
);

/**
 * Custom fetch wrapper used by openapi-fetch:
 * - Adds X-Client-Type: mobile on auth endpoints
 * - Attaches Authorization: Bearer <accessToken> on protected endpoints
 * - Intercepts 401 once via SingleFlightRefreshManager and retries with rotated token
 */
export function createAuthFetch(
  storage: TokenStorage,
  manager: SingleFlightRefreshManager,
  fetchImpl: typeof fetch = fetch,
): typeof fetch {
  return async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;

    const buildHeaders = async (overrideToken?: string | null): Promise<Headers> => {
      const headers = new Headers(
        init?.headers ?? (input instanceof Request ? input.headers : undefined),
      );
      if (isAuthPath(url)) {
        headers.set("X-Client-Type", "mobile");
      }
      if (!shouldSkipAuthHeader(url)) {
        let token = overrideToken ?? storage.getCachedAccessToken();
        if (!token) {
          const loaded = await storage.loadTokens();
          token = loaded?.accessToken ?? null;
        }
        if (token) {
          headers.set("Authorization", `Bearer ${token}`);
        }
      }
      return headers;
    };

    const initialHeaders = await buildHeaders();
    const sentToken = initialHeaders.get("Authorization")?.replace(/^Bearer\s+/i, "") ?? null;

    const dispatch = (headers: Headers) => {
      if (input instanceof Request) {
        return fetchImpl(new Request(input.clone(), { ...init, headers }));
      }
      return fetchImpl(input, { ...init, headers });
    };

    const firstResponse = await dispatch(initialHeaders);
    if (firstResponse.status !== 401 || shouldSkipRefresh(url)) {
      return firstResponse;
    }

    const refreshedToken = await manager.refreshIfNeeded(sentToken);
    if (!refreshedToken) {
      return firstResponse;
    }

    const retryHeaders = await buildHeaders(refreshedToken);
    return dispatch(retryHeaders);
  };
}

export const authFetch = createAuthFetch(tokenStore, refreshManager);

export const apiClient = createClient<paths>({
  baseUrl: API_BASE_URL,
  fetch: authFetch,
});

export function createIdempotencyKey(): string {
  return Crypto.randomUUID();
}

export { extractApiError } from "@joddi/shared";
