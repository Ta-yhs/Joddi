import { describe, expect, it, vi } from "vitest";
import {
  AiStreamHttpError,
  AiStreamInterruptedError,
  WebSessionRefreshManager,
  createWebAuthFetch,
  readCookie,
  streamAiMessage,
} from "@/api/client";

describe("web auth fetch and single-flight refresh", () => {
  it("deduplicates concurrent 401 refresh calls and retries protected requests", async () => {
    document.cookie = "joddi_csrf=csrf-token-1; path=/";
    let refreshCount = 0;
    let meCalls = 0;

    const mockFetch = vi.fn<typeof fetch>(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/auth/refresh")) {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        document.cookie = "joddi_csrf=csrf-token-2; path=/";
        return new Response(JSON.stringify({ access_token_expires_in: 900 }), { status: 200 });
      }
      meCalls += 1;
      if (meCalls <= 2) {
        return new Response(JSON.stringify({ error: { code: "AUTH_UNAUTHORIZED", message: "Expired" } }), {
          status: 401,
        });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const manager = new WebSessionRefreshManager(mockFetch);
    const authFetch = createWebAuthFetch(manager, mockFetch);

    const [r1, r2] = await Promise.all([
      authFetch("/api/v1/users/me"),
      authFetch("/api/v1/accounts"),
    ]);

    expect(r1.status).toBe(200);
    expect(r2.status).toBe(200);
    expect(refreshCount).toBe(1);
    expect(readCookie("joddi_csrf")).toBe("csrf-token-2");
  });

  it("never triggers refresh on logout 401 and calls onSessionExpired on refresh 401", async () => {
    document.cookie = "joddi_csrf=csrf-token-1; path=/";
    let refreshCalled = false;
    const expiredSpy = vi.fn();

    const mockFetch = vi.fn<typeof fetch>(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/auth/refresh")) {
        refreshCalled = true;
        return new Response(null, { status: 401 });
      }
      return new Response(null, { status: 401 });
    });

    const manager = new WebSessionRefreshManager(mockFetch);
    manager.setOnSessionExpired(expiredSpy);
    const authFetch = createWebAuthFetch(manager, mockFetch);

    const logoutRes = await authFetch("/api/v1/auth/logout", { method: "POST" });
    expect(logoutRes.status).toBe(401);
    expect(refreshCalled).toBe(false);

    const ok = await manager.refreshOnce();
    expect(ok).toBe(false);
    expect(expiredSpy).toHaveBeenCalledTimes(1);
  });
});

describe("streamAiMessage SSE framing and cleanup", () => {
  it("parses chunk-split SSE status, token, and done frames across LF and CRLF", async () => {
    const encoder = new TextEncoder();
    const chunks = [
      'event: status\r\ndata: {"phase":"calling_tools","tools":["get_account_balances"]}\r\n\r\nevent: token\n',
      'data: {"delta":"Hello "}\n\nevent: token\ndata: {"delta":"world"}\n\n',
      'event: done\ndata: {"user_message_id":"u1","assistant_message":{"id":"a1","role":"ASSISTANT","content":"Hello world","created_at":"2026-12-06T00:00:00Z"}}\n\n',
    ];
    let idx = 0;
    const stream = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (idx < chunks.length) {
          controller.enqueue(encoder.encode(chunks[idx++]));
        } else {
          controller.close();
        }
      },
    });

    const mockFetch = vi.fn<typeof fetch>(async () => {
      return new Response(stream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    });

    const statuses: string[][] = [];
    let text = "";
    const turn = await streamAiMessage(
      "conv-1",
      "Hi",
      {
        onStatus: (_phase, tools) => statuses.push(tools),
        onToken: (delta) => {
          text += delta;
        },
      },
      undefined,
      mockFetch,
    );

    expect(statuses).toEqual([["get_account_balances"]]);
    expect(text).toBe("Hello world");
    expect(turn?.assistant_message.id).toBe("a1");
    expect(stream.locked).toBe(false);
  });

  it("cancels and releases the stream reader when aborted mid-stream", async () => {
    const encoder = new TextEncoder();
    let cancelCalled = false;
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: token\ndata: {"delta":"Hel"}\n\n'));
      },
      cancel() {
        cancelCalled = true;
      },
    });

    const mockFetch = vi.fn<typeof fetch>(async () => {
      return new Response(stream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    });

    await expect(
      streamAiMessage(
        "conv-1",
        "Hi",
        {
          onToken: () => {
            throw new Error("consumer aborted");
          },
        },
        undefined,
        mockFetch,
      ),
    ).rejects.toThrow("consumer aborted");

    expect(cancelCalled).toBe(true);
    expect(stream.locked).toBe(false);
  });

  it("throws AiStreamHttpError on non-2xx JSON envelope", async () => {
    const mockFetch = vi.fn<typeof fetch>(async () => {
      return new Response(
        JSON.stringify({
          error: { code: "RATE_LIMIT_EXCEEDED", message: "Too many" },
          request_id: "r1",
          timestamp: "2026-12-06T00:00:00Z",
        }),
        { status: 429 },
      );
    });

    await expect(streamAiMessage("conv-1", "Hi", {}, undefined, mockFetch)).rejects.toBeInstanceOf(
      AiStreamHttpError,
    );
  });

  it("throws AiStreamInterruptedError if SSE closes before done and suppresses stale refresh expiration", async () => {
    const encoder = new TextEncoder();
    const partialStream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: token\ndata: {"delta":"Partial"}\n\n'));
        controller.close();
      },
    });
    const mockStreamFetch = vi.fn<typeof fetch>(async () => {
      return new Response(partialStream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    });

    await expect(
      streamAiMessage("conv-1", "Hi", {}, undefined, mockStreamFetch),
    ).rejects.toBeInstanceOf(AiStreamInterruptedError);
    expect(partialStream.locked).toBe(false);

    document.cookie = "joddi_csrf=csrf-token-1; path=/";
    const expiredSpy = vi.fn();
    let releaseRefresh!: () => void;
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve;
    });
    const mockAuthFetch = vi.fn<typeof fetch>(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/auth/refresh")) {
        await refreshGate;
        return new Response(null, { status: 401 });
      }
      return new Response(null, { status: 401 });
    });

    const manager = new WebSessionRefreshManager(mockAuthFetch);
    manager.setOnSessionExpired(expiredSpy);
    const authFetch = createWebAuthFetch(manager, mockAuthFetch);

    const pendingCall = authFetch("/api/v1/users/me");
    await new Promise((r) => setTimeout(r, 10));
    manager.invalidateInFlightSession();
    releaseRefresh();
    const res = await pendingCall;

    expect(res.status).toBe(401);
    expect(expiredSpy).not.toHaveBeenCalled();
  });
});
