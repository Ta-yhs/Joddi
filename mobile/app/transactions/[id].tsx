import { ActivityIndicator, Pressable, ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react-native";
import { formatMoney, formatTimestamp } from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { Badge, Button, Card, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { txnStatusVariant } from "@/lib/format";

export default function TransactionDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();

  const detailQuery = useQuery({
    queryKey: ["transaction-detail", id],
    enabled: Boolean(id),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/transactions/{transaction_id}", {
        params: { path: { transaction_id: id! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load transaction");
      return data;
    },
  });

  const txn = detailQuery.data;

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
        <Card className="items-center gap-3 p-5">
          <Text className="text-center text-xs text-rose-500">
            {extractApiError(detailQuery.error, language).message}
          </Text>
          <Button variant="secondary" size="sm" onPress={() => void detailQuery.refetch()}>
            {shared.common.retry}
          </Button>
        </Card>
      ) : detailQuery.isLoading || !txn ? (
        <View className="items-center py-12">
          <ActivityIndicator size="large" color="#3b82f6" />
        </View>
      ) : (
        <Card className="gap-4">
          <View className="flex-row items-center justify-between">
            <Text className="text-base font-bold text-fg">{ui.history.detailTitle}</Text>
            <Badge variant={txnStatusVariant(txn.status)}>
              {shared.transactionStatus[txn.status]}
            </Badge>
          </View>

          <SimulatedBanner compact />

          <Text className="text-center text-3xl font-extrabold text-fg">
            {maskValue(
              formatMoney(txn.amount, txn.currency_code, { showSymbol: true, showCode: true }),
            )}
          </Text>

          {txn.destination_amount && txn.destination_currency_code ? (
            <View className="items-center gap-0.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2">
              <Text className="text-xs font-semibold text-emerald-500">
                {ui.transact.fxRecipientReceives}:{" "}
                {maskValue(
                  formatMoney(txn.destination_amount, txn.destination_currency_code, {
                    showSymbol: true,
                    showCode: true,
                  }),
                )}
              </Text>
              {txn.exchange_rate_applied ? (
                <Text className="text-[11px] text-muted">
                  {ui.transact.fxRateLabel}: 1 {txn.currency_code} = {txn.exchange_rate_applied}{" "}
                  {txn.destination_currency_code}
                </Text>
              ) : null}
            </View>
          ) : null}

          <View className="gap-2 rounded-xl border border-line bg-elevated p-3.5">
            <Text className="text-xs text-muted">
              {ui.transact.referenceId}: <Text className="font-semibold text-fg">{txn.id}</Text>
            </Text>
            <Text className="text-xs text-muted">
              {ui.nav.transact}:{" "}
              <Text className="font-semibold text-fg">{shared.transactionType[txn.type]}</Text>
            </Text>
            <Text className="text-xs text-muted">
              {ui.transact.category}:{" "}
              <Text className="font-semibold text-fg">{shared.category[txn.category]}</Text>
            </Text>
            <Text className="text-xs text-muted">
              {ui.history.createdAt}:{" "}
              <Text className="font-semibold text-fg">
                {formatTimestamp(txn.created_at, { locale: language, timezone: user?.timezone })}
              </Text>
            </Text>
            {txn.memo ? (
              <Text className="text-xs text-muted">
                {ui.transact.memo}: <Text className="font-semibold text-fg">{txn.memo}</Text>
              </Text>
            ) : null}
            {txn.failure_reason ? (
              <Text className="text-xs text-rose-500">
                {ui.history.failureReason}: {txn.failure_reason}
              </Text>
            ) : null}
            {txn.reversed_transaction_id ? (
              <Pressable onPress={() => router.push(`/transactions/${txn.reversed_transaction_id}`)}>
                <Text className="text-xs font-semibold text-link">
                  {ui.history.reversedTransaction}: {txn.reversed_transaction_id}
                </Text>
              </Pressable>
            ) : null}
            {txn.reversal_reason ? (
              <Text className="text-xs text-amber-500">{txn.reversal_reason}</Text>
            ) : null}
          </View>
        </Card>
      )}
    </ScrollView>
  );
}
