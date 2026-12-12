import { useEffect, useMemo, useRef, useState } from "react";
import {
  FlatList,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  View,
} from "react-native";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  MessageSquare,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react-native";
import type { components } from "@joddi/shared/api";
import { AiHttpError, AiStreamInterruptedError, sendAiMessageWithFallback } from "@/api/aiStream";
import { apiClient, extractApiError } from "@/api/client";
import { Badge, Button, Card, Input, SheetModal, Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";

type AiMessage = components["schemas"]["AiMessageResponse"];

export default function CopilotScreen() {
  const { language, shared, ui } = useI18n();
  const queryClient = useQueryClient();

  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [convSheetOpen, setConvSheetOpen] = useState(false);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [activeTools, setActiveTools] = useState<string[]>([]);
  const [pendingUserText, setPendingUserText] = useState<string | null>(null);
  const [streamingReply, setStreamingReply] = useState("");
  const [lastTransport, setLastTransport] = useState<"sse" | "json-fallback" | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [validationByMsgId, setValidationByMsgId] = useState<
    Record<string, "VERIFIED" | "FALLBACK" | "NOT_APPLICABLE">
  >({});
  const listRef = useRef<FlatList<AiMessage> | null>(null);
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
      setConvSheetOpen(false);
      setErrorBanner(null);
      void queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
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
      if (activeConvId === deletedId) {
        const remaining = conversations.filter((c) => c.id !== deletedId);
        setActiveConvId(remaining[0]?.id ?? null);
      }
      void queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
    },
  });

  const messages = useMemo(() => detailQuery.data?.messages ?? [], [detailQuery.data]);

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

      const result = await sendAiMessageWithFallback(
        convId,
        trimmed,
        {
          onStatus: (_phase, tools) => setActiveTools(tools),
          onToken: (delta) => setStreamingReply((prev) => prev + delta),
          onDone: (turn) => {
            const status = turn.assistant_message.validation_status;
            if (status) {
              setValidationByMsgId((prev) => ({
                ...prev,
                [turn.assistant_message.id]: status,
              }));
            }
          },
        },
        { signal: abortController.signal },
      );

      setLastTransport(result.transport);
      await queryClient.invalidateQueries({ queryKey: ["ai-conversation", convId] });
      await queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
    } catch (err) {
      if (abortController.signal.aborted) {
        return;
      }
      if (err instanceof AiStreamInterruptedError) {
        if (convId) {
          await queryClient.invalidateQueries({ queryKey: ["ai-conversation", convId] });
          await queryClient.invalidateQueries({ queryKey: ["ai-conversations"] });
        }
        setErrorBanner(ui.ai.streamInterrupted);
        return;
      }
      if (err instanceof AiHttpError) {
        if (err.status === 503) setErrorBanner(ui.ai.errorUnavailable);
        else if (err.status === 429) setErrorBanner(ui.ai.errorRateLimit);
        else setErrorBanner(extractApiError(err.envelope ?? err, language).message);
      } else {
        setErrorBanner(extractApiError(err, language).message);
      }
    } finally {
      if (streamAbortRef.current === abortController) {
        streamAbortRef.current = null;
      }
      setStreaming(false);
      setActiveTools([]);
      setPendingUserText(null);
      setStreamingReply("");
    }
  }

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      className="flex-1 bg-canvas"
    >
      {/* Top Bar */}
      <View className="flex-row items-center justify-between border-b border-line bg-surface px-4 py-2.5">
        <View className="flex-row items-center gap-2">
          <Badge variant="ai">{shared.ai.readOnlyBadge}</Badge>
          {lastTransport === "json-fallback" ? (
            <Badge variant="neutral">{ui.ai.transportFallback}</Badge>
          ) : null}
        </View>
        <View className="flex-row items-center gap-2">
          <Pressable
            onPress={() => setConvSheetOpen(true)}
            className="flex-row items-center gap-1 rounded-lg border border-line bg-elevated px-2.5 py-1.5"
          >
            <MessageSquare size={13} color="#64748b" />
            <Text className="text-xs font-semibold text-fg">{conversations.length}</Text>
          </Pressable>
          <Button
            variant="ai"
            size="sm"
            disabled={createConvMutation.isPending || streaming}
            onPress={() => createConvMutation.mutate(undefined)}
          >
            <Plus size={13} color="#090c12" />
            <Text>{ui.ai.newChat}</Text>
          </Button>
        </View>
      </View>

      {errorBanner ? (
        <View className="mx-4 mt-3 flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3">
          <AlertCircle size={15} color="#f43f5e" />
          <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{errorBanner}</Text>
        </View>
      ) : null}

      {/* Messages List */}
      <FlatList
        ref={listRef}
        data={messages}
        keyExtractor={(m) => m.id}
        contentContainerStyle={{ padding: 16, gap: 12, flexGrow: 1 }}
        onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
        ListEmptyComponent={
          !pendingUserText ? (
            <View className="flex-1 justify-center gap-3 py-8">
              <View className="items-center gap-2">
                <View className="h-12 w-12 items-center justify-center rounded-2xl bg-ai">
                  <Sparkles size={22} color="#090c12" />
                </View>
                <Text className="text-base font-bold text-fg">{shared.ai.title}</Text>
              </View>
              <View className="gap-2">
                {ui.ai.starters.map((prompt) => (
                  <Pressable
                    key={prompt}
                    onPress={() => void sendPrompt(prompt)}
                    className="rounded-xl border border-line bg-surface p-3"
                  >
                    <Text className="text-xs font-medium text-fg">{prompt}</Text>
                  </Pressable>
                ))}
              </View>
            </View>
          ) : null
        }
        renderItem={({ item: msg }) => {
          const isUser = msg.role === "USER";
          const validation = validationByMsgId[msg.id] ?? msg.validation_status;
          return (
            <View className={`max-w-[90%] ${isUser ? "self-end" : "self-start"}`}>
              <View
                className={`rounded-2xl px-3.5 py-2.5 ${
                  isUser ? "bg-accent" : "border border-line bg-surface"
                }`}
              >
                <Text className={`text-sm leading-5 ${isUser ? "text-accent-fg" : "text-fg"}`}>
                  {msg.content}
                </Text>
              </View>
              {!isUser && (msg.tools_used?.length || msg.data_period || validation === "FALLBACK") ? (
                <View className="mt-1.5 flex-row flex-wrap items-center gap-1.5 px-1">
                  {msg.tools_used?.map((tool) => (
                    <Badge key={tool} variant="info">
                      {shared.ai.toolsUsed}: {tool}
                    </Badge>
                  ))}
                  {msg.data_period && (msg.data_period.from_date || msg.data_period.to_date) ? (
                    <Badge variant="neutral">
                      {shared.ai.dataPeriod}:{" "}
                      {[msg.data_period.from_date, msg.data_period.to_date]
                        .filter(Boolean)
                        .join(" – ")}
                    </Badge>
                  ) : null}
                  {validation === "FALLBACK" ? (
                    <View className="flex-row items-center gap-1">
                      <ShieldCheck size={12} color="#f59e0b" />
                      <Text className="text-[11px] text-amber-500">
                        {shared.ai.fallbackNotice}
                      </Text>
                    </View>
                  ) : null}
                </View>
              ) : null}
            </View>
          );
        }}
        ListFooterComponent={
          pendingUserText ? (
            <View className="gap-3 pt-2">
              <View className="max-w-[90%] self-end rounded-2xl bg-accent px-3.5 py-2.5">
                <Text className="text-sm text-accent-fg">{pendingUserText}</Text>
              </View>
              <Card className="max-w-[90%] self-start gap-2">
                {activeTools.length > 0 ? (
                  <View className="flex-row flex-wrap items-center gap-1.5">
                    <Wrench size={12} color="#60a5fa" />
                    <Text className="text-[11px] text-muted">
                      {ui.ai.callingTools}: {activeTools.join(", ")}
                    </Text>
                  </View>
                ) : null}
                <Text className="text-sm leading-5 text-fg">
                  {streamingReply || shared.common.loading}
                </Text>
              </Card>
            </View>
          ) : null
        }
      />

      {/* Composer */}
      <View className="flex-row items-center gap-2 border-t border-line bg-surface p-3">
        <Input
          className="flex-1"
          value={input}
          onChangeText={setInput}
          placeholder={ui.ai.placeholder}
          editable={!streaming}
          onSubmitEditing={() => void sendPrompt(input)}
        />
        <Button
          variant="ai"
          size="md"
          disabled={!input.trim() || streaming}
          onPress={() => void sendPrompt(input)}
        >
          <Send size={16} color="#090c12" />
        </Button>
      </View>

      {/* Conversations Sheet */}
      <SheetModal
        visible={convSheetOpen}
        onClose={() => setConvSheetOpen(false)}
        title={ui.ai.conversations}
      >
        <View className="gap-2 pb-4">
          {conversations.length === 0 ? (
            <Text className="py-4 text-center text-xs text-muted">{ui.ai.noConversations}</Text>
          ) : (
            conversations.map((conv) => (
              <View
                key={conv.id}
                className={`flex-row items-center justify-between rounded-xl border p-3 ${
                  conv.id === activeConvId
                    ? "border-accent bg-accent/10"
                    : "border-line bg-elevated"
                }`}
              >
                <Pressable
                  className="flex-1 pr-2"
                  disabled={streaming}
                  onPress={() => {
                    if (streaming) return;
                    setActiveConvId(conv.id);
                    setConvSheetOpen(false);
                  }}
                >
                  <Text className="text-xs font-semibold text-fg" numberOfLines={1}>
                    {conv.title}
                  </Text>
                </Pressable>
                <Pressable
                  disabled={streaming || deleteConvMutation.isPending}
                  onPress={() => {
                    if (!streaming) deleteConvMutation.mutate(conv.id);
                  }}
                  className="rounded-lg p-1.5"
                >
                  <Trash2 size={14} color="#f43f5e" />
                </Pressable>
              </View>
            ))
          )}
        </View>
      </SheetModal>
    </KeyboardAvoidingView>
  );
}
