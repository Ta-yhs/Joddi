import { isApiErrorEnvelope } from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { authFetch, refreshManager } from "@/api/client";
import { tokenStore } from "@/auth/tokenStore";
import { API_BASE_URL } from "@/config/env";

export type AiTurnResponse = components["schemas"]["AiTurnResponse"];

export interface AiStreamCallbacks {
  onStatus?: (phase: string, tools: string[]) => void;
  onToken?: (delta: string) => void;
  onDone?: (turn: AiTurnResponse) => void;
}

export interface AiSendResult {
  turn: AiTurnResponse;
  transport: "sse" | "json-fallback";
}

export class AiHttpError extends Error {
  constructor(
    public readonly status: number,
    public readonly envelope: unknown,
    message: string,
  ) {
    super(message);
  }
}

export class AiStreamInterruptedError extends Error {
  constructor(message = "SSE stream ended before completion") {
    super(message);
    this.name = "AiStreamInterruptedError";
  }
}

const XHR_STREAM_TIMEOUT_MS = 90_000;

/**
 * Incremental SSE parser supporting status, token, and done frames split across arbitrary chunks.
 */
export function createSseFrameParser(callbacks: AiStreamCallbacks) {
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
    let parsed: unknown;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }

    if (typeof parsed !== "object" || parsed === null) return;

    if (eventName === "status") {
      const payload = parsed as { phase?: string; tools?: string[] };
      callbacks.onStatus?.(payload.phase ?? "calling_tools", Array.isArray(payload.tools) ? payload.tools : []);
    } else if (eventName === "token") {
      const payload = parsed as { delta?: string };
      if (typeof payload.delta === "string") {
        callbacks.onToken?.(payload.delta);
      }
    } else if (eventName === "done") {
      doneTurn = parsed as AiTurnResponse;
      callbacks.onDone?.(doneTurn);
    }
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      let sepIdx = buffer.indexOf("\n\n");
      let crlfIdx = buffer.indexOf("\r\n\r\n");

      while (sepIdx !== -1 || crlfIdx !== -1) {
        if (crlfIdx !== -1 && (sepIdx === -1 || crlfIdx < sepIdx)) {
          processBlock(buffer.slice(0, crlfIdx));
          buffer = buffer.slice(crlfIdx + 4);
        } else {
          processBlock(buffer.slice(0, sepIdx));
          buffer = buffer.slice(sepIdx + 2);
        }
        sepIdx = buffer.indexOf("\n\n");
        crlfIdx = buffer.indexOf("\r\n\r\n");
      }
    },
    finish(): AiTurnResponse | null {
      if (buffer.trim()) {
        processBlock(buffer);
        buffer = "";
      }
      return doneTurn;
    },
  };
}

function tryParseJson(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/**
 * Progressive SSE via XMLHttpRequest works reliably on Android Hermes where fetch() lacks ReadableStream.
 */
function streamViaXhr(
  url: string,
  accessToken: string | null,
  content: string,
  callbacks: AiStreamCallbacks,
  signal?: AbortSignal,
): Promise<{ status: number; turn: AiTurnResponse | null; contentType: string; rawBody: string }> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new Error("Aborted"));
      return;
    }
    if (typeof XMLHttpRequest === "undefined") {
      reject(new Error("XMLHttpRequest unavailable"));
      return;
    }

    const xhr = new XMLHttpRequest();
    const parser = createSseFrameParser(callbacks);
    let processedLength = 0;
    let settled = false;

    const cleanupSignal = () => {
      signal?.removeEventListener("abort", handleAbort);
    };

    const handleAbort = () => {
      if (settled) return;
      settled = true;
      cleanupSignal();
      xhr.abort();
      reject(new Error("Aborted"));
    };

    signal?.addEventListener("abort", handleAbort, { once: true });

    xhr.open("POST", url, true);
    xhr.timeout = XHR_STREAM_TIMEOUT_MS;
    xhr.setRequestHeader("Content-Type", "application/json");
    xhr.setRequestHeader("Accept", "text/event-stream");
    if (accessToken) {
      xhr.setRequestHeader("Authorization", `Bearer ${accessToken}`);
    }

    const consumeDelta = () => {
      const contentType = xhr.getResponseHeader("content-type") ?? "";
      if (!contentType.includes("text/event-stream")) return;
      const nextChunk = xhr.responseText.slice(processedLength);
      if (nextChunk) {
        processedLength = xhr.responseText.length;
        parser.push(nextChunk);
      }
    };

    xhr.onprogress = consumeDelta;
    xhr.onload = () => {
      if (settled) return;
      settled = true;
      cleanupSignal();
      const contentType = xhr.getResponseHeader("content-type") ?? "";
      if (contentType.includes("text/event-stream")) {
        consumeDelta();
        resolve({
          status: xhr.status,
          turn: parser.finish(),
          contentType,
          rawBody: xhr.responseText,
        });
        return;
      }
      resolve({
        status: xhr.status,
        turn: null,
        contentType,
        rawBody: xhr.responseText,
      });
    };
    xhr.onerror = () => {
      if (settled) return;
      settled = true;
      cleanupSignal();
      if (processedLength > 0) {
        reject(new AiStreamInterruptedError("SSE stream interrupted after partial response"));
        return;
      }
      reject(new Error("SSE transport error"));
    };
    xhr.ontimeout = () => {
      if (settled) return;
      settled = true;
      cleanupSignal();
      reject(
        new AiStreamInterruptedError(
          processedLength > 0
            ? "SSE stream timed out after partial response"
            : "SSE stream timed out before completion",
        ),
      );
    };
    xhr.send(JSON.stringify({ content }));
  });
}

async function sendViaJsonFallback(
  url: string,
  content: string,
  callbacks: AiStreamCallbacks,
  fetchImpl: typeof fetch,
  signal?: AbortSignal,
): Promise<AiSendResult> {
  const response = await fetchImpl(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ content }),
    signal,
  });

  if (!response.ok) {
    let envelope: unknown = null;
    try {
      envelope = await response.json();
    } catch {
      envelope = null;
    }
    throw new AiHttpError(
      response.status,
      envelope,
      isApiErrorEnvelope(envelope) ? envelope.error.message : `HTTP ${response.status}`,
    );
  }

  const turn = (await response.json()) as AiTurnResponse;
  callbacks.onDone?.(turn);
  return { turn, transport: "json-fallback" };
}

/**
 * Primary SSE streaming with automatic JSON fallback (SRS AC-11).
 * Never masks real backend HTTP errors (429 rate limit, 503 AI unavailable, 4xx validation).
 */
export async function sendAiMessageWithFallback(
  conversationId: string,
  content: string,
  callbacks: AiStreamCallbacks,
  deps?: {
    baseUrl?: string;
    fetchImpl?: typeof fetch;
    sseRunner?: typeof streamViaXhr;
    signal?: AbortSignal;
  },
): Promise<AiSendResult> {
  const baseUrl = deps?.baseUrl ?? API_BASE_URL;
  const fetchImpl = deps?.fetchImpl ?? authFetch;
  const sseRunner = deps?.sseRunner ?? streamViaXhr;
  const signal = deps?.signal;
  const url = `${baseUrl}/api/v1/ai/conversations/${conversationId}/messages`;

  const getToken = async () => {
    const cached = tokenStore.getCachedAccessToken();
    if (cached) return cached;
    return (await tokenStore.loadTokens())?.accessToken ?? null;
  };

  try {
    let token = await getToken();
    let result = await sseRunner(url, token, content, callbacks, signal);

    if (result.status === 401) {
      const refreshed = await refreshManager.refreshIfNeeded(token);
      if (refreshed) {
        token = refreshed;
        result = await sseRunner(url, token, content, callbacks, signal);
      }
    }

    if (result.status >= 400) {
      const envelope = tryParseJson(result.rawBody);
      throw new AiHttpError(
        result.status,
        envelope,
        isApiErrorEnvelope(envelope) ? envelope.error.message : `HTTP ${result.status}`,
      );
    }

    if (result.turn) {
      return { turn: result.turn, transport: "sse" };
    }

    if (result.contentType.includes("application/json")) {
      const parsed = tryParseJson(result.rawBody) as AiTurnResponse | null;
      if (parsed) {
        callbacks.onDone?.(parsed);
        return { turn: parsed, transport: "json-fallback" };
      }
    }

    if (result.status >= 200 && result.status < 300) {
      throw new AiStreamInterruptedError("SSE stream closed without done frame");
    }
  } catch (err) {
    if (err instanceof AiHttpError || err instanceof AiStreamInterruptedError || signal?.aborted) {
      throw err;
    }
    // Fall through to JSON fallback only when SSE transport failed before receiving an HTTP 2xx stream.
  }

  return sendViaJsonFallback(url, content, callbacks, fetchImpl, signal);
}
