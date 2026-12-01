import { Platform } from "react-native";

const DEFAULT_HOST = Platform.OS === "android" ? "10.0.2.2" : "localhost";

export const API_BASE_URL = (
  process.env.EXPO_PUBLIC_API_BASE_URL?.trim() || `http://${DEFAULT_HOST}:8000`
).replace(/\/+$/, "");

export const WEB_CONSOLE_URL =
  process.env.EXPO_PUBLIC_WEB_CONSOLE_URL?.trim() || `http://${DEFAULT_HOST}:5173/admin`;
