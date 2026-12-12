import { Platform } from "react-native";

const DEFAULT_HOST = Platform.OS === "android" ? "10.0.2.2" : "localhost";

export function resolveMobileEndpointUrl(
  rawValue: string | undefined,
  fallbackPath: string,
  isDev: boolean = typeof __DEV__ === "undefined" ? true : __DEV__,
): string {
  const normalized = (rawValue?.trim() || `http://${DEFAULT_HOST}${fallbackPath}`).replace(
    /\/+$/,
    "",
  );
  if (!isDev && !normalized.startsWith("https://")) {
    throw new Error("Release mobile builds require HTTPS endpoint URLs.");
  }
  return normalized;
}

export const API_BASE_URL = resolveMobileEndpointUrl(
  process.env.EXPO_PUBLIC_API_BASE_URL,
  ":8000",
);

export const WEB_CONSOLE_URL = resolveMobileEndpointUrl(
  process.env.EXPO_PUBLIC_WEB_CONSOLE_URL,
  ":5173/admin",
);
