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

  constructor(
    private readonly storage: TokenStorage,
    private readonly performRefresh: RefreshFetcher,
  ) {}

  setOnSessionRevoked(listener?: (errorCode?: string) => void): void {
    this.onSessionRevoked = listener;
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

    this.inFlight = this.executeSingleRefresh().finally(() => {
      this.inFlight = null;
    });

    return this.inFlight;
  }

  private async executeSingleRefresh(): Promise<string | null> {
    const stored = await this.storage.loadTokens();
    if (!stored?.refreshToken) {
      await this.revokeSession("AUTH_UNAUTHORIZED");
      return null;
    }

    try {
      const response = await this.performRefresh(stored.refreshToken);
      let body: unknown = null;
      try {
        body = await response.json();
      } catch {
        body = null;
      }

      if (!response.ok) {
        const code = isApiErrorEnvelope(body) ? body.error.code : "AUTH_UNAUTHORIZED";
        await this.revokeSession(code);
        return null;
      }

      const tokens = (body as RefreshApiBody | null)?.tokens;
      if (!tokens?.access_token || !tokens?.refresh_token) {
        await this.revokeSession("AUTH_UNAUTHORIZED");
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

  private async revokeSession(errorCode?: string): Promise<void> {
    await this.storage.clearTokens();
    this.onSessionRevoked?.(errorCode);
  }
}
