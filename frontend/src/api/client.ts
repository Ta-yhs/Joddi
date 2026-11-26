import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "@finora/shared/api";

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function readCookie(name: string): string | null {
  const prefix = `${encodeURIComponent(name)}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

const securityMiddleware: Middleware = {
  onRequest({ request }) {
    if (MUTATING_METHODS.has(request.method.toUpperCase())) {
      const csrfToken = readCookie("finora_csrf");
      if (csrfToken && !request.headers.has("X-CSRF-Token")) {
        request.headers.set("X-CSRF-Token", csrfToken);
      }
    }
    return request;
  },
};

export const apiClient = createClient<paths>({
  baseUrl: "",
  credentials: "include",
});

apiClient.use(securityMiddleware);

export function createIdempotencyKey(): string {
  return crypto.randomUUID();
}
