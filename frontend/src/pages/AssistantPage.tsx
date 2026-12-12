import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  MessageSquare,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react";
import type { components } from "@joddi/shared/api";
import {
  AiStreamHttpError,
  AiStreamInterruptedError,
  apiClient,
  extractApiError,
  streamAiMessage,
} from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Input } from "@/components/ui/Input";
import { MarkdownMessage } from "@/components/ui/MarkdownMessage";
import { useI18n } from "@/contexts/I18nContext";

type AiMessage = components["schemas"]["AiMessageResponse"];

export function AssistantPage() {
  const { language, shared, ui } = useI18n();
  const queryClient = useQueryClient();

  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [activeTools, setActiveTools] = useState<string[]>([]);
  const [pendingUserText, setPendingUserText] = useState<string | null>(null);
  const [streamingReply, setStreamingReply] = useState("");
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [validationByMsgId, setValidationByMsgId] = useState<
    Record<string, "VERIFIED" | "FALLBACK" | "NOT_APPLICABLE">
  >({});
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  const listQuery = useQuery({
    queryKey: ["ai-conversations"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/ai/conversations", {
        params: { query: { limit: 30 } },
      });
      if (error || !data) throw error ?? new Error("Failed to load conversations");
      return data;
    },
  });

  const conversations = useMemo(() => listQuery.data?.items ?? [], [listQuery.data]);

  useEffect(() => {
    if (!activeConvId && conversations.length > 0) {
      setActiveConvId(conversations[0]!.id);
    }
  }, [activeConvId, conversations]);

  const detailQuery = useQuery({
    queryKey: ["ai-conversation", activeConvId],
    enabled: Boolean(activeConvId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/ai/conversations/{conversation_id}", {
        params: { path: { conversation_id: activeConvId! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load conversation");
      return data;
    },
  });

  const createConvMutation = useMutation({
    mutationFn: async (title?: string) => {
      const { data, error } = await apiClient.POST("/api/v1/ai/conversations", {
        body: { title, language },
      });
      if (error || !data) throw error ?? new Error("Failed to create conversation");
      return data;
    },
    onSuccess: (conv) => {
      setActiveConvId(conv.id);
      setErrorBanner(null);
      queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
    },
  });

  const deleteConvMutation = useMutation({
    mutationFn: async (convId: string) => {
      const { error } = await apiClient.DELETE("/api/v1/ai/conversations/{conversation_id}", {
        params: { path: { conversation_id: convId } },
      });
      if (error) throw error;
      return convId;
    },
    onSuccess: (deletedId) => {
      queryClient.setQueryData(
        ["ai-conversations"],
        (prev: { items?: Array<{ id: string }> } | undefined) =>
          prev ? { ...prev, items: (prev.items ?? []).filter((c) => c.id !== deletedId) } : prev,
      );
      if (activeConvId === deletedId) {
        const remaining = conversations.filter((c) => c.id !== deletedId);
        setActiveConvId(remaining[0]?.id ?? null);
      }
      queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
    },
  });

  const messages: AiMessage[] = useMemo(
    () => detailQuery.data?.messages ?? [],
    [detailQuery.data],
  );

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, streamingReply, pendingUserText]);

  async function sendPrompt(rawText: string) {
    const trimmed = rawText.trim();
    if (!trimmed || streaming) return;

    setErrorBanner(null);
    setInput("");
    setStreaming(true);
    setActiveTools([]);
    setPendingUserText(trimmed);
    setStreamingReply("");

    const abortController = new AbortController();
    streamAbortRef.current = abortController;

    let convId = activeConvId;
    try {
      if (!convId) {
        const created = await createConvMutation.mutateAsync(trimmed.slice(0, 60));
        if (abortController.signal.aborted) {
          return;
        }
        convId = created.id;
      }

      await streamAiMessage(
        convId,
        trimmed,
        {
          onStatus: (_phase, tools) => {
            setActiveTools(tools);
          },
          onToken: (delta) => {
            setStreamingReply((prev) => prev + delta);
          },
          onDone: (turn) => {
            const v = turn.assistant_message.validation_status;
            if (v) {
              setValidationByMsgId((prev) => ({
                ...prev,
                [turn.assistant_message.id]: v,
              }));
            }
          },
        },
        abortController.signal,
      );

      await queryClient.invalidateQueries({ queryKey: ["ai-conversation", convId] });
      await queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      if (err instanceof AiStreamInterruptedError) {
        if (convId) {
          void queryClient.invalidateQueries({ queryKey: ["ai-conversation", convId] });
        }
        void queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
        setErrorBanner(err.message);
        return;
      }
      if (err instanceof AiStreamHttpError) {
        if (err.status === 503) {
          setErrorBanner(ui.ai.errorUnavailable);
        } else if (err.status === 429) {
          setErrorBanner(ui.ai.errorRateLimit);
        } else {
          setErrorBanner(extractApiError(err.envelope ?? err, language).message);
        }
      } else {
        setErrorBanner(extractApiError(err, language).message);
      }
    } finally {
      streamAbortRef.current = null;
      setStreaming(false);
      setActiveTools([]);
      setPendingUserText(null);
      setStreamingReply("");
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    void sendPrompt(input);
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Conversation List */}
      <Card className="flex flex-col lg:col-span-4 lg:h-[calc(100dvh-11rem)]">
        <div className="flex items-center justify-between gap-2 border-b border-line p-4">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-ai text-ai-fg">
              <Sparkles className="h-4 w-4" />
            </span>
            <span className="text-sm font-bold text-fg">{ui.ai.conversations}</span>
          </div>
          <Button
            variant="ai"
            size="sm"
            data-testid="ai-new-chat-btn"
            disabled={streaming || createConvMutation.isPending}
            onClick={() => createConvMutation.mutate(undefined)}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>{ui.ai.newChat}</span>
          </Button>
        </div>

        <div className="max-h-48 flex-1 space-y-1 overflow-y-auto p-2 scrollbar-subtle lg:max-h-none">
          {conversations.length === 0 ? (
            <p className="px-3 py-6 text-center text-xs text-muted">{ui.ai.noConversations}</p>
          ) : (
            conversations.map((conv) => {
              const active = conv.id === activeConvId;
              return (
                <div
                  key={conv.id}
                  className={`group flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-xs transition-colors ${
                    active
                      ? "bg-elevated font-semibold text-fg"
                      : "text-muted hover:bg-elevated/60 hover:text-fg"
                  }`}
                >
                  <button
                    type="button"
                    disabled={streaming}
                    onClick={() => {
                      setActiveConvId(conv.id);
                      setErrorBanner(null);
                    }}
                    className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 text-left disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    <MessageSquare className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{conv.title}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={ui.ai.deleteChat}
                    disabled={streaming || deleteConvMutation.isPending}
                    onClick={() => deleteConvMutation.mutate(conv.id)}
                    className="shrink-0 cursor-pointer rounded-md p-1 text-muted opacity-70 hover:bg-rose-500/15 hover:text-debit hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })
          )}
        </div>
      </Card>

      {/* Right Chat Stream Pane */}
      <Card className="flex min-h-[520px] flex-col lg:col-span-8 lg:h-[calc(100dvh-11rem)]">
        {/* Chat Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3 sm:px-5">
          <div>
            <h2 className="text-sm font-bold text-fg">{ui.ai.title}</h2>
            <p className="text-[11px] text-muted">{ui.ai.subtitle}</p>
          </div>
          <Badge variant="ai">
            <ShieldCheck className="h-3 w-3" />
            <span>{shared.ai.readOnlyBadge}</span>
          </Badge>
        </div>

        {/* Messages Scroll Area */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4 scrollbar-subtle sm:p-5">
          {messages.length === 0 && !pendingUserText && (
            <div className="flex flex-col items-center justify-center py-8 text-center">
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-ai text-ai-fg shadow-sm">
                <Sparkles className="h-6 w-6 animate-sparkle" />
              </div>
              <h3 className="text-base font-bold text-fg">{ui.ai.emptyStateTitle}</h3>
              <p className="mt-1 max-w-md text-xs text-muted">{ui.ai.emptyStateBody}</p>
              <div className="mt-5 flex max-w-lg flex-wrap justify-center gap-2">
                {ui.ai.quickPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    data-testid="ai-quick-prompt"
                    disabled={streaming}
                    onClick={() => void sendPrompt(prompt)}
                    className="cursor-pointer rounded-full border border-line bg-elevated px-3.5 py-2 text-left text-xs font-medium text-fg transition-colors hover:border-ai hover:bg-ai/15"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => {
            const resolvedValidation =
              msg.validation_status ??
              validationByMsgId[msg.id] ??
              (msg.role === "ASSISTANT" && msg.tools_used && msg.tools_used.length > 0
                ? "VERIFIED"
                : null);
            return (
              <div
                key={msg.id}
                data-testid={`ai-msg-${msg.role.toLowerCase()}`}
                className={`flex flex-col ${msg.role === "USER" ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[92%] rounded-2xl px-4 py-3 text-sm sm:max-w-[85%] ${
                    msg.role === "USER"
                      ? "whitespace-pre-wrap bg-accent text-accent-fg"
                      : "border border-line bg-elevated/80 text-fg"
                  }`}
                >
                  {msg.role === "ASSISTANT" ? (
                    <MarkdownMessage content={msg.content} />
                  ) : (
                    msg.content
                  )}
                </div>

                {/* Verification Badges under every assistant answer */}
                {msg.role === "ASSISTANT" && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {resolvedValidation && (
                      <Badge
                        data-testid="ai-validation-badge"
                        variant={
                          resolvedValidation === "VERIFIED"
                            ? "credit"
                            : resolvedValidation === "FALLBACK"
                              ? "warn"
                              : "neutral"
                        }
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        <span>
                          {resolvedValidation === "VERIFIED"
                            ? ui.ai.verifiedBadge
                            : resolvedValidation === "FALLBACK"
                              ? ui.ai.fallbackBadge
                              : ui.ai.notApplicableBadge}
                        </span>
                      </Badge>
                    )}

                    {msg.tools_used && msg.tools_used.length > 0 && (
                      <Badge data-testid="ai-tools-badge" variant="info">
                        <Wrench className="h-3 w-3" />
                        <span>
                          {shared.ai.toolsUsed}: {msg.tools_used.join(", ")}
                        </span>
                      </Badge>
                    )}

                    {msg.data_period?.from_date && msg.data_period?.to_date && (
                      <Badge variant="neutral">
                        <Calendar className="h-3 w-3" />
                        <span>
                          {msg.data_period.from_date} → {msg.data_period.to_date}
                        </span>
                      </Badge>
                    )}
                  </div>
                )}

                {msg.role === "ASSISTANT" && resolvedValidation === "FALLBACK" && (
                  <p className="mt-1 text-[11px] text-muted">{shared.ai.fallbackNotice}</p>
                )}
              </div>
            );
          })}

          {/* Optimistic Streaming Turn */}
          {pendingUserText && (
            <div className="flex flex-col items-end">
              <div className="max-w-[85%] rounded-2xl bg-accent px-4 py-3 text-sm text-accent-fg">
                {pendingUserText}
              </div>
            </div>
          )}

          {streaming && (
            <div className="flex flex-col items-start space-y-2">
              {activeTools.length > 0 && (
                <div className="inline-flex items-center gap-2 rounded-full border border-ai/40 bg-ai/15 px-3 py-1 text-xs font-medium text-fg">
                  <Wrench className="h-3.5 w-3.5 animate-pulse text-ai-fg dark:text-ai" />
                  <span>
                    {ui.ai.callingTools}: {activeTools.join(", ")}
                  </span>
                </div>
              )}
              <div className="max-w-[92%] rounded-2xl border border-line bg-elevated/80 px-4 py-3 text-sm text-fg sm:max-w-[85%]">
                {streamingReply ? (
                  <MarkdownMessage content={streamingReply} />
                ) : (
                  <span className="inline-flex items-center gap-1.5 text-xs text-muted">
                    <span>{ui.ai.sending}</span>
                    <span className="h-1.5 w-1.5 rounded-full bg-ai animate-dot" />
                    <span
                      className="h-1.5 w-1.5 rounded-full bg-ai animate-dot"
                      style={{ animationDelay: "0.2s" }}
                    />
                    <span
                      className="h-1.5 w-1.5 rounded-full bg-ai animate-dot"
                      style={{ animationDelay: "0.4s" }}
                    />
                  </span>
                )}
              </div>
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Error Banner */}
        {errorBanner && (
          <div
            role="alert"
            className="mx-4 mb-2 flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorBanner}</span>
          </div>
        )}

        {/* Quick Prompts Strip when conversation has messages */}
        {messages.length > 0 && (
          <div className="flex gap-1.5 overflow-x-auto border-t border-line px-4 py-2 scrollbar-subtle">
            {ui.ai.quickPrompts.map((prompt) => (
              <button
                key={prompt}
                type="button"
                disabled={streaming}
                onClick={() => void sendPrompt(prompt)}
                className="shrink-0 cursor-pointer rounded-full border border-line bg-elevated px-3 py-1 text-[11px] font-medium text-muted transition-colors hover:border-ai hover:text-fg"
              >
                {prompt}
              </button>
            ))}
          </div>
        )}

        {/* Composer */}
        <form
          onSubmit={handleFormSubmit}
          className="flex items-center gap-2 border-t border-line p-3 sm:p-4"
        >
          <Input
            data-testid="ai-prompt-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={ui.ai.promptPlaceholder}
            disabled={streaming}
            className="flex-1"
          />
          <Button
            type="submit"
            variant="ai"
            size="md"
            disabled={streaming || !input.trim()}
            data-testid="ai-send-btn"
          >
            <Send className="h-4 w-4" />
            <span className="hidden sm:inline">{ui.ai.send}</span>
          </Button>
        </form>
      </Card>
    </div>
  );
}
