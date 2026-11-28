import createClient, { type Middleware } from "openapi-fetch";
import { getErrorMessage, isApiErrorEnvelope, type LanguageCode } from "@joddi/shared";
import type { components, paths } from "@joddi/shared/api";

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export function readCookie(name: string): string | null {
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
      const csrfToken = readCookie("joddi_csrf");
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

export function extractApiError(
  error: unknown,
  language: LanguageCode,
  fallback?: string,
): { code?: string; message: string; requestId?: string; details?: Record<string, unknown> | null } {
  if (isApiErrorEnvelope(error)) {
    return {
      code: error.error.code,
      message: getErrorMessage(error.error.code, language, error.error.message),
      requestId: error.request_id,
      details: error.error.details,
    };
  }
  if (error instanceof Error) {
    return { message: error.message || fallback || getErrorMessage(undefined, language) };
  }
  return { message: fallback || getErrorMessage(undefined, language) };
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

/**
 * Send an AI chat message via fetch POST with Accept: text/event-stream and Double-Submit CSRF.
 * Parses SSE frames (event: status | token | done) incrementally from response.body.getReader().
 */
export async function streamAiMessage(
  conversationId: string,
  content: string,
  callbacks: StreamAiCallbacks,
  signal?: AbortSignal,
): Promise<AiTurnResponse | null> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  const csrfToken = readCookie("joddi_csrf");
  if (csrfToken) {
    headers["X-CSRF-Token"] = csrfToken;
  }

  const response = await fetch(`/api/v1/ai/conversations/${conversationId}/messages`, {
    method: "POST",
    credentials: "include",
    headers,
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
    return null;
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

  return doneTurn;
}
