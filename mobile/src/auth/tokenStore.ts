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

const TOKEN_PAIR_KEY = "joddi.token_pair";
const ACCESS_TOKEN_KEY = "joddi.access_token";
const REFRESH_TOKEN_KEY = "joddi.refresh_token";

function getSecureStoreOptions(): SecureStore.SecureStoreOptions | undefined {
  return SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY !== undefined
    ? { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY }
    : undefined;
}

export class SecureTokenStore implements TokenStorage {
  private cached: TokenPair | null = null;

  getCachedAccessToken(): string | null {
    return this.cached?.accessToken ?? null;
  }

  async loadTokens(): Promise<TokenPair | null> {
    if (this.cached) return this.cached;
    const rawPair = await SecureStore.getItemAsync(TOKEN_PAIR_KEY);
    if (rawPair) {
      try {
        const parsed = JSON.parse(rawPair) as Partial<TokenPair>;
        if (parsed.accessToken && parsed.refreshToken) {
          this.cached = {
            accessToken: parsed.accessToken,
            refreshToken: parsed.refreshToken,
          };
          return this.cached;
        }
      } catch {
        /* ignore malformed entry and check legacy keys */
      }
    }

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
    const options = getSecureStoreOptions();
    if (options) {
      await SecureStore.setItemAsync(TOKEN_PAIR_KEY, JSON.stringify(this.cached), options);
    } else {
      await SecureStore.setItemAsync(TOKEN_PAIR_KEY, JSON.stringify(this.cached));
    }
    await Promise.all([
      SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY).catch(() => {}),
      SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY).catch(() => {}),
    ]);
  }

  async clearTokens(): Promise<void> {
    this.cached = null;
    await Promise.all([
      SecureStore.deleteItemAsync(TOKEN_PAIR_KEY),
      SecureStore.deleteItemAsync(ACCESS_TOKEN_KEY),
      SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY),
    ]);
  }
}

export const tokenStore = new SecureTokenStore();
