import { isApiErrorEnvelope } from "@joddi/shared";
import type { TokenPair, TokenStorage } from "@/auth/tokenStore";

export interface RefreshFetchResponse {
  ok: boolean;
  status: number;
  json(): Promise<unknown>;
}

export type RefreshFetcher = (refreshToken: string) => Promise<RefreshFetchResponse>;

interface RefreshApiBody {
  tokens?: {
    access_token?: string;
    refresh_token?: string;
  };
}

/**
 * Serializes concurrent 401 refresh attempts into a single in-flight POST /api/v1/auth/refresh.
 * Prevents rotated refresh token reuse (AUTH_TOKEN_REUSE_DETECTED) when parallel requests fail together.
 */
export class SingleFlightRefreshManager {
  private inFlight: Promise<string | null> | null = null;
  private onSessionRevoked?: (errorCode?: string) => void;
  private sessionGeneration = 0;

  constructor(
    private readonly storage: TokenStorage,
    private readonly performRefresh: RefreshFetcher,
  ) {}

  setOnSessionRevoked(listener?: (errorCode?: string) => void): void {
    this.onSessionRevoked = listener;
  }

  /**
   * Bumps the session generation and clears any in-flight refresh promise so stale
   * refresh responses from a previous session cannot overwrite or revoke a newer login/logout.
   */
  invalidateInFlightSession(): void {
    this.sessionGeneration += 1;
    this.inFlight = null;
  }

  async refreshIfNeeded(failedAccessToken?: string | null): Promise<string | null> {
    // Fast-path: another caller already rotated tokens after this request was dispatched.
    const currentAccess = this.storage.getCachedAccessToken();
    if (failedAccessToken && currentAccess && currentAccess !== failedAccessToken) {
      return currentAccess;
    }

    if (this.inFlight) {
      return this.inFlight;
    }

    const generation = this.sessionGeneration;
    const currentPromise: Promise<string | null> = this.executeSingleRefresh(generation).finally(() => {
      if (this.inFlight === currentPromise) {
        this.inFlight = null;
      }
    });
    this.inFlight = currentPromise;

    return currentPromise;
  }

  private async executeSingleRefresh(generation: number): Promise<string | null> {
    const stored = await this.storage.loadTokens();
    if (generation !== this.sessionGeneration) {
      return null;
    }
    if (!stored?.refreshToken) {
      await this.revokeSession("AUTH_UNAUTHORIZED", generation);
      return null;
    }

    try {
      const response = await this.performRefresh(stored.refreshToken);
      if (generation !== this.sessionGeneration) {
        return null;
      }
      let body: unknown = null;
      try {
        body = await response.json();
      } catch {
        body = null;
      }
      if (generation !== this.sessionGeneration) {
        return null;
      }

      if (!response.ok) {
        if (response.status === 401 || response.status === 403) {
          const code = isApiErrorEnvelope(body) ? body.error.code : "AUTH_UNAUTHORIZED";
          await this.revokeSession(code, generation);
        }
        return null;
      }

      const tokens = (body as RefreshApiBody | null)?.tokens;
      if (!tokens?.access_token || !tokens?.refresh_token) {
        await this.revokeSession("AUTH_UNAUTHORIZED", generation);
        return null;
      }

      const nextPair: TokenPair = {
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
      };
      await this.storage.saveTokens(nextPair);
      return nextPair.accessToken;
    } catch {
      return null;
    }
  }

  private async revokeSession(errorCode: string | undefined, generation: number): Promise<void> {
    if (generation !== this.sessionGeneration) {
      return;
    }
    await this.storage.clearTokens();
    this.onSessionRevoked?.(errorCode);
  }
}
