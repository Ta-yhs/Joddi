import {
  AiHttpError,
  AiStreamInterruptedError,
  createSseFrameParser,
  sendAiMessageWithFallback,
  type AiTurnResponse,
} from "@/api/aiStream";

const MOCK_TURN: AiTurnResponse = {
  user_message_id: "m-user",
  assistant_message: {
    id: "m-ai",
    role: "ASSISTANT",
    content: "Your THB balance is 12,500.00 THB.",
    tools_used: ["get_account_balances"],
    data_period: { from_date: "2026-11-01", to_date: "2026-12-01" },
    validation_status: "VERIFIED",
    created_at: "2026-12-01T00:00:01Z",
  },
};

describe("AI Copilot SSE parser & JSON fallback", () => {
  it("parses chunked status, token, and done SSE frames accurately", () => {
    const statuses: string[][] = [];
    const tokens: string[] = [];
    let donePayload: AiTurnResponse | null = null;

    const parser = createSseFrameParser({
      onStatus: (_phase, tools) => statuses.push(tools),
      onToken: (delta) => tokens.push(delta),
      onDone: (turn) => {
        donePayload = turn;
      },
    });

    parser.push('event: status\ndata: {"phase":"calling_tools","tools":["get_account_balances"]}\n\n');
    parser.push('event: token\ndata: {"delta":"Your THB "}\n\nevent: tok');
    parser.push('en\ndata: {"delta":"balance is 12,500.00 THB."}\n\n');
    parser.push(`event: done\ndata: ${JSON.stringify(MOCK_TURN)}\n\n`);

    const finalTurn = parser.finish();
    expect(statuses).toEqual([["get_account_balances"]]);
    expect(tokens.join("")).toBe("Your THB balance is 12,500.00 THB.");
    expect(donePayload).toEqual(MOCK_TURN);
    expect(finalTurn).toEqual(MOCK_TURN);
  });

  it("falls back automatically to JSON POST when SSE transport fails", async () => {
    const onDone = jest.fn();
    const mockFetch: typeof fetch = jest.fn(async () => {
      return new Response(JSON.stringify(MOCK_TURN), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const result = await sendAiMessageWithFallback(
      "conv-1",
      "Check balance",
      { onDone },
      {
        baseUrl: "http://localhost:8000",
        sseRunner: async () => {
          throw new Error("SSE transport error");
        },
        fetchImpl: mockFetch,
      },
    );

    expect(result.transport).toBe("json-fallback");
    expect(result.turn).toEqual(MOCK_TURN);
    expect(onDone).toHaveBeenCalledWith(MOCK_TURN);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("propagates backend 503 AI_PROVIDER_UNAVAILABLE without falling back", async () => {
    const mockFetch = jest.fn();
    await expect(
      sendAiMessageWithFallback(
        "conv-1",
        "Check balance",
        {},
        {
          baseUrl: "http://localhost:8000",
          sseRunner: async () => ({
            status: 503,
            turn: null,
            contentType: "application/json",
            rawBody: JSON.stringify({
              error: { code: "AI_PROVIDER_UNAVAILABLE", message: "Provider down" },
              request_id: "req-503",
              timestamp: "2026-12-01T00:00:00Z",
            }),
          }),
          fetchImpl: mockFetch as unknown as typeof fetch,
        },
      ),
    ).rejects.toThrow(AiHttpError);

    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("does not double-POST via JSON fallback when HTTP 200 SSE stream ends without a done frame", async () => {
    const mockFetch = jest.fn();
    await expect(
      sendAiMessageWithFallback(
        "conv-1",
        "Check balance",
        {},
        {
          baseUrl: "http://localhost:8000",
          sseRunner: async () => ({
            status: 200,
            turn: null,
            contentType: "text/event-stream",
            rawBody: 'event: token\ndata: {"delta":"Partial"}\n\n',
          }),
          fetchImpl: mockFetch as unknown as typeof fetch,
        },
      ),
    ).rejects.toThrow(AiStreamInterruptedError);

    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("aborts cleanly without falling back when AbortSignal is already aborted", async () => {
    const controller = new AbortController();
    controller.abort();
    const mockFetch = jest.fn();

    await expect(
      sendAiMessageWithFallback(
        "conv-1",
        "Check balance",
        {},
        {
          baseUrl: "http://localhost:8000",
          fetchImpl: mockFetch as unknown as typeof fetch,
          signal: controller.signal,
        },
      ),
    ).rejects.toThrow("Aborted");

    expect(mockFetch).not.toHaveBeenCalled();
  });
});
