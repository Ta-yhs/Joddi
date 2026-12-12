import createClient from "openapi-fetch";
import { extractApiError, isApiErrorEnvelope } from "@joddi/shared";
import type { components, paths } from "@joddi/shared/api";

export { extractApiError };

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const NO_REFRESH_PATHS = [
  "/api/v1/auth/login",
  "/api/v1/auth/register",
  "/api/v1/auth/refresh",
  "/api/v1/auth/logout",
];

function shouldSkipRefresh(url: string): boolean {
  return NO_REFRESH_PATHS.some((path) => url.includes(path));
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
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

export class WebSessionRefreshManager {
  private inFlight: Promise<boolean> | null = null;
  private onSessionExpired?: () => void;
  private sessionGeneration = 0;

  constructor(private readonly fetchImpl: typeof fetch = (...args) => globalThis.fetch(...args)) {}

  setOnSessionExpired(listener?: () => void): void {
    this.onSessionExpired = listener;
  }

  getGeneration(): number {
    return this.sessionGeneration;
  }

  invalidateInFlightSession(): void {
    this.sessionGeneration += 1;
    this.inFlight = null;
  }

  async refreshOnce(): Promise<boolean> {
    if (!readCookie("joddi_csrf")) {
      return false;
    }
    if (this.inFlight) {
      return this.inFlight;
    }
    const gen = this.sessionGeneration;
    this.inFlight = this.performRefresh(gen).finally(() => {
      if (gen === this.sessionGeneration) {
        this.inFlight = null;
      }
    });
    return this.inFlight;
  }

  private async performRefresh(gen: number): Promise<boolean> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    const csrf = readCookie("joddi_csrf");
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
    try {
      const res = await this.fetchImpl("/api/v1/auth/refresh", {
        method: "POST",
        credentials: "include",
        headers,
        body: "{}",
      });
      if (gen !== this.sessionGeneration) {
        return false;
      }
      if (res.ok) {
        return true;
      }
      if (res.status === 401 || res.status === 403) {
        this.onSessionExpired?.();
      }
      return false;
    } catch {
      return false;
    }
  }
}

export const webRefreshManager = new WebSessionRefreshManager();

export function createWebAuthFetch(
  manager: WebSessionRefreshManager = webRefreshManager,
  fetchImpl: typeof fetch = (...args) => globalThis.fetch(...args),
): typeof fetch {
  return async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url =
      typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const method = (
      init?.method ?? (input instanceof Request ? input.method : "GET")
    ).toUpperCase();

    const buildInit = (): { headers: Headers; requestInit?: RequestInit } => {
      const headers = new Headers(
        init?.headers ?? (input instanceof Request ? input.headers : undefined),
      );
      if (MUTATING_METHODS.has(method)) {
        const csrfToken = readCookie("joddi_csrf");
        if (csrfToken && !headers.has("X-CSRF-Token")) {
          headers.set("X-CSRF-Token", csrfToken);
        }
      }
      return { headers };
    };

    const dispatch = (headers: Headers): Promise<Response> => {
      if (input instanceof Request) {
        return fetchImpl(new Request(input.clone(), { ...init, credentials: "include", headers }));
      }
      return fetchImpl(input, { ...init, credentials: "include", headers });
    };

    const reqGen = manager.getGeneration();
    const first = await dispatch(buildInit().headers);
    if (first.status !== 401 || shouldSkipRefresh(url)) {
      return first;
    }

    const refreshed = await manager.refreshOnce();
    if (!refreshed || manager.getGeneration() !== reqGen) {
      return first;
    }

    return dispatch(buildInit().headers);
  };
}

export const webAuthFetch = createWebAuthFetch();

export const apiClient = createClient<paths>({
  baseUrl: "",
  credentials: "include",
  fetch: webAuthFetch,
});

export function createIdempotencyKey(): string {
  return crypto.randomUUID();
}

export type AiTurnResponse = components["schemas"]["AiTurnResponse"];

export interface StreamAiCallbacks {
  onStatus?: (phase: string, tools: string[]) => void;
  onToken?: (delta: string) => void;
  onDone?: (turn: AiTurnResponse) => void;
}

export class AiStreamHttpError extends Error {
  status: number;
  envelope: unknown;

  constructor(status: number, envelope: unknown, message: string) {
    super(message);
    this.status = status;
    this.envelope = envelope;
  }
}

export class AiStreamInterruptedError extends Error {
  constructor(message = "SSE stream closed before completion.") {
    super(message);
    this.name = "AiStreamInterruptedError";
  }
}

/**
 * Send an AI chat message via fetch POST with Accept: text/event-stream, Double-Submit CSRF,
 * single-flight 401 refresh retry, and guaranteed stream reader cleanup.
 */
export async function streamAiMessage(
  conversationId: string,
  content: string,
  callbacks: StreamAiCallbacks,
  signal?: AbortSignal,
  fetchImpl: typeof fetch = webAuthFetch,
): Promise<AiTurnResponse> {
  const response = await fetchImpl(`/api/v1/ai/conversations/${conversationId}/messages`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ content }),
    signal,
  });

  if (!response.ok) {
    let envelope: unknown = null;
    try {
      envelope = await response.json();
    } catch {
      /* ignore non-JSON body */
    }
    throw new AiStreamHttpError(
      response.status,
      envelope,
      isApiErrorEnvelope(envelope) ? envelope.error.message : `HTTP ${response.status}`,
    );
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    const turn = (await response.json()) as AiTurnResponse;
    callbacks.onDone?.(turn);
    return turn;
  }

  if (!response.body) {
    throw new AiStreamInterruptedError("SSE stream closed before completion.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let doneTurn: AiTurnResponse | null = null;

  const processBlock = (rawBlock: string) => {
    const lines = rawBlock.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");
    let parsed: unknown;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    if (eventName === "status" && typeof parsed === "object" && parsed !== null) {
      const p = parsed as { phase?: string; tools?: string[] };
      callbacks.onStatus?.(p.phase ?? "calling_tools", Array.isArray(p.tools) ? p.tools : []);
    } else if (eventName === "token" && typeof parsed === "object" && parsed !== null) {
      const p = parsed as { delta?: string };
      if (typeof p.delta === "string") {
        callbacks.onToken?.(p.delta);
      }
    } else if (eventName === "done" && typeof parsed === "object" && parsed !== null) {
      doneTurn = parsed as AiTurnResponse;
      callbacks.onDone?.(doneTurn);
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sepIdx = buffer.indexOf("\n\n");
      let crlfSepIdx = buffer.indexOf("\r\n\r\n");
      while (sepIdx !== -1 || crlfSepIdx !== -1) {
        if (crlfSepIdx !== -1 && (sepIdx === -1 || crlfSepIdx < sepIdx)) {
          const block = buffer.slice(0, crlfSepIdx);
          buffer = buffer.slice(crlfSepIdx + 4);
          processBlock(block);
        } else {
          const block = buffer.slice(0, sepIdx);
          buffer = buffer.slice(sepIdx + 2);
          processBlock(block);
        }
        sepIdx = buffer.indexOf("\n\n");
        crlfSepIdx = buffer.indexOf("\r\n\r\n");
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      processBlock(buffer);
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }

  if (!doneTurn) {
    throw new AiStreamInterruptedError("SSE stream closed before completion.");
  }

  return doneTurn;
}
