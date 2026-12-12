import { useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import * as Clipboard from "expo-clipboard";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Decimal from "decimal.js";
import { ArrowLeft, Check, Copy, Trash2 } from "lucide-react-native";
import { formatMoney } from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge, Button, Card, SheetModal, Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { accountStatusVariant } from "@/lib/format";

export default function AccountDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();

  const [copied, setCopied] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  const detailQuery = useQuery({
    queryKey: ["account-detail", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/{account_id}", {
        params: { path: { account_id: id! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load account");
      return data;
    },
  });

  const holdsQuery = useQuery({
    queryKey: ["account-holds", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/{account_id}/holds", {
        params: { path: { account_id: id! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load holds");
      return data;
    },
  });

  const closeMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/accounts/{account_id}/close", {
        params: { path: { account_id: id! } },
      });
      if (error || !data) throw error ?? new Error("Failed to close account");
      return data;
    },
    onSuccess: () => {
      setConfirmClose(false);
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["account-detail", id] });
    },
    onError: (err) => {
      setConfirmClose(false);
      setErrorText(extractApiError(err, language).message);
    },
  });

  const detail = detailQuery.data;

  const dailyPct = (() => {
    if (!detail) return 0;
    const used = new Decimal(detail.limits.daily_outgoing_used);
    const max = new Decimal(detail.limits.daily_outgoing_max);
    if (max.lte(0)) return 0;
    return Math.min(100, used.div(max).mul(100).toDecimalPlaces(0).toNumber());
  })();

  const isZeroBalance = detail
    ? new Decimal(detail.ledger_balance).eq(0) && new Decimal(detail.held_balance).eq(0)
    : false;

  return (
    <ScrollView className="flex-1 bg-canvas" contentContainerClassName="gap-4 p-4 pb-8">
      <Pressable
        onPress={() => router.back()}
        accessibilityRole="button"
        className="flex-row items-center gap-2 self-start rounded-xl border border-line bg-surface px-3 py-2"
      >
        <ArrowLeft size={16} color="#64748b" />
        <Text className="text-xs font-semibold text-fg">{shared.common.back}</Text>
      </Pressable>

      {detailQuery.isError ? (
        <Card className="gap-3">
          <Text className="text-sm text-rose-500">
            {extractApiError(detailQuery.error, language).message}
          </Text>
          <Button variant="secondary" onPress={() => void detailQuery.refetch()}>
            <Text>{shared.common.retry}</Text>
          </Button>
        </Card>
      ) : detailQuery.isLoading || !detail ? (
        <View className="items-center py-12">
          <ActivityIndicator size="large" color="#3b82f6" />
        </View>
      ) : (
        <>
          <Card className="gap-3">
            <View className="flex-row items-center justify-between">
              <Text className="text-xs font-bold text-muted">{ui.accounts.balance}</Text>
              <Badge variant={accountStatusVariant(detail.status)}>
                {shared.accountStatus[detail.status]}
              </Badge>
            </View>
            <Text className="text-3xl font-extrabold text-fg">
              {maskValue(
                formatMoney(detail.ledger_balance, detail.currency_code, {
                  showSymbol: true,
                  showCode: true,
                }),
              )}
            </Text>

            <View className="flex-row gap-2 rounded-xl border border-line bg-elevated/60 p-3">
              <View className="flex-1">
                <Text className="text-[11px] text-muted">{ui.accounts.availableBalance}</Text>
                <Text className="text-sm font-bold text-fg">
                  {maskValue(
                    formatMoney(detail.available_balance, detail.currency_code, {
                      showSymbol: true,
                    }),
                  )}
                </Text>
              </View>
              <View className="flex-1">
                <Text className="text-[11px] text-muted">{ui.accounts.heldBalance}</Text>
                <Text className="text-sm font-bold text-fg">
                  {maskValue(
                    formatMoney(detail.held_balance, detail.currency_code, { showSymbol: true }),
                  )}
                </Text>
              </View>
            </View>

            <Pressable
              onPress={async () => {
                await Clipboard.setStringAsync(detail.account_number);
                setCopied(true);
                setTimeout(() => setCopied(false), 1600);
              }}
              className="flex-row items-center justify-between rounded-xl border border-line bg-elevated px-3.5 py-2.5"
            >
              <Text className="text-xs font-semibold text-fg">{detail.account_number}</Text>
              <View className="flex-row items-center gap-1">
                {copied ? <Check size={14} color="#10b981" /> : <Copy size={14} color="#64748b" />}
                <Text className="text-xs text-muted">
                  {copied ? ui.accounts.copied : ui.accounts.copyNumber}
                </Text>
              </View>
            </Pressable>
          </Card>

          <Card className="gap-2.5">
            <Text className="text-sm font-bold text-fg">{ui.accounts.activeHoldsTitle}</Text>
            {(holdsQuery.data?.items ?? []).length === 0 ? (
              <Text className="text-xs text-muted">{ui.accounts.noHolds}</Text>
            ) : (
              <View className="gap-2">
                {(holdsQuery.data?.items ?? []).map((h) => (
                  <View
                    key={h.id}
                    className="flex-row items-center justify-between rounded-xl border border-line bg-elevated/40 p-2.5"
                  >
                    <View className="flex-1 pr-2">
                      <Text className="text-xs font-semibold text-fg" numberOfLines={1}>
                        {h.reason}
                      </Text>
                      <Text className="text-[11px] text-muted">{h.status}</Text>
                    </View>
                    <Text className="text-xs font-bold text-fg">
                      {maskValue(formatMoney(h.amount, h.currency_code, { showSymbol: true }))}
                    </Text>
                  </View>
                ))}
              </View>
            )}
          </Card>

          <Card className="gap-3">
            <Text className="text-sm font-bold text-fg">{ui.accounts.dailyLimit}</Text>
            <View className="h-2.5 overflow-hidden rounded-full bg-elevated">
              <View className="h-full rounded-full bg-accent" style={{ width: `${dailyPct}%` }} />
            </View>
            <Text className="text-xs text-muted">
              {formatMoney(detail.limits.daily_outgoing_used, detail.currency_code)} /{" "}
              {formatMoney(detail.limits.daily_outgoing_max, detail.currency_code)} ({dailyPct}%)
            </Text>
            <View className="gap-1 border-t border-line pt-3">
              <Text className="text-xs text-muted">
                {ui.accounts.perTxnLimit}:{" "}
                <Text className="font-semibold text-fg">
                  {formatMoney(detail.limits.per_transaction_max, detail.currency_code)}
                </Text>
              </Text>
              <Text className="text-xs text-muted">
                {ui.accounts.depositLimit}:{" "}
                <Text className="font-semibold text-fg">
                  {formatMoney(detail.limits.simulated_deposit_max, detail.currency_code)}
                </Text>
              </Text>
            </View>
          </Card>

          {errorText ? (
            <View className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3">
              <Text className="text-xs text-rose-600 dark:text-rose-300">{errorText}</Text>
            </View>
          ) : null}

          {detail.status !== "CLOSED" ? (
            <Card className="gap-2">
              <Button
                variant="danger"
                disabled={!isZeroBalance || closeMutation.isPending}
                onPress={() => setConfirmClose(true)}
              >
                <Trash2 size={15} color="#ffffff" />
                <Text>{ui.accounts.closeAccount}</Text>
              </Button>
              {!isZeroBalance ? (
                <Text className="text-center text-[11px] text-muted">
                  {ui.accounts.zeroBalanceRequired}
                </Text>
              ) : null}
            </Card>
          ) : null}
        </>
      )}

      <SheetModal
        visible={confirmClose}
        onClose={() => setConfirmClose(false)}
        title={ui.accounts.closeConfirmTitle}
      >
        <View className="gap-4">
          <Text className="text-xs text-muted">{ui.accounts.closeConfirmBody}</Text>
          <View className="flex-row gap-2">
            <Button variant="secondary" className="flex-1" onPress={() => setConfirmClose(false)}>
              {shared.common.cancel}
            </Button>
            <Button
              variant="danger"
              className="flex-1"
              loading={closeMutation.isPending}
              onPress={() => closeMutation.mutate()}
            >
              {shared.common.confirm}
            </Button>
          </View>
        </View>
      </SheetModal>
    </ScrollView>
  );
}
