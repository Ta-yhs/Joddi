import * as SecureStore from "expo-secure-store";

export interface TokenPair {
  accessToken: string;
  refreshToken: string;
}

export interface TokenStorage {
  loadTokens(): Promise<TokenPair | null>;
  saveTokens(tokens: TokenPair): Promise<void>;
  clearTokens(): Promise<void>;
  getCachedAccessToken(): string | null;
}

const ACCESS_TOKEN_KEY = "joddi.access_token";
const REFRESH_TOKEN_KEY = "joddi.refresh_token";

export class SecureTokenStore implements TokenStorage {
  private cached: TokenPair | null = null;

  getCachedAccessToken(): string | null {
    return this.cached?.accessToken ?? null;
  }

  async loadTokens(): Promise<TokenPair | null> {
    if (this.cached) return this.cached;
    const [accessToken, refreshToken] = await Promise.all([
      SecureStore.getItemAsync(ACCESS_TOKEN_KEY),
      SecureStore.getItemAsync(REFRESH_TOKEN_KEY),
    ]);
    if (!accessToken || !refreshToken) {
      this.cached = null;
      return null;
    }
    this.cached = { accessToken, refreshToken };
    return this.cached;
  }

  async saveTokens(tokens: TokenPair): Promise<void> {
    this.cached = { ...tokens };
    await Promise.all([
      SecureStore.setItemAsync(ACCESS_TOKEN_KEY, tokens.accessToken),
      SecureStore.setItemAsync(REFRESH_TOKEN_KEY, tokens.refreshToken),
    ]);
  }

  async clearTokens(): Promise<void> {
    this.cached = null;
    await Promise.all([
      SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY),
      SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY),
    ]);
  }
}

export const tokenStore = new SecureTokenStore();
