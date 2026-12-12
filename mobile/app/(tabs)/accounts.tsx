import { useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import * as Clipboard from "expo-clipboard";
import { LinearGradient } from "expo-linear-gradient";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Plus, Wallet } from "lucide-react-native";
import { CURRENCY_META, compareAmounts, formatMoney, type CurrencyCode } from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge, Button, Card, EmptyState, SheetModal, Text } from "@/components/ui/primitives";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  SUPPORTED_CURRENCIES,
  accountStatusVariant,
  currencyGradientColors,
  maskAccountNumber,
} from "@/lib/format";

export default function AccountsScreen() {
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [openModal, setOpenModal] = useState(false);
  const [newCurrency, setNewCurrency] = useState<CurrencyCode>("THB");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const openAccountMutation = useMutation({
    mutationFn: async (currency: CurrencyCode) => {
      const { data, error } = await apiClient.POST("/api/v1/accounts", {
        body: { currency_code: currency },
      });
      if (error || !data) throw error ?? new Error("Failed to open account");
      return data;
    },
    onSuccess: () => {
      setOpenModal(false);
      setFeedback({ kind: "ok", text: ui.accounts.openedSuccess });
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (err) => {
      setOpenModal(false);
      setFeedback({ kind: "err", text: extractApiError(err, language).message });
    },
  });

  const accounts = useMemo(() => accountsQuery.data?.accounts ?? [], [accountsQuery.data]);
  const openCount = useMemo(
    () => accounts.filter((a) => a.status !== "CLOSED").length,
    [accounts],
  );

  async function copyAccountNumber(accountNumber: string, id: string) {
    await Clipboard.setStringAsync(accountNumber);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1600);
  }

  return (
    <ScrollView
      className="flex-1 bg-canvas"
      contentContainerClassName="gap-4 p-4 pb-8"
      refreshControl={
        <RefreshControl
          refreshing={accountsQuery.isRefetching}
          onRefresh={() => void accountsQuery.refetch()}
        />
      }
    >
      <Card className="flex-row items-center justify-between">
        <View>
          <Text className="text-base font-bold text-fg">{ui.accounts.title}</Text>
          <Text className="mt-0.5 text-xs text-muted">
            {ui.accounts.openSlots}: {openCount} / 5
          </Text>
        </View>
        <Button size="sm" disabled={openCount >= 5} onPress={() => setOpenModal(true)}>
          <Plus size={14} color="#ffffff" />
          <Text>{ui.accounts.openNew}</Text>
        </Button>
      </Card>

      {feedback ? (
        <View
          className={`rounded-xl border p-3 ${
            feedback.kind === "err"
              ? "border-rose-500/35 bg-rose-500/10"
              : "border-emerald-500/35 bg-emerald-500/10"
          }`}
        >
          <Text
            className={`text-xs font-medium ${
              feedback.kind === "err"
                ? "text-rose-600 dark:text-rose-300"
                : "text-emerald-700 dark:text-emerald-300"
            }`}
          >
            {feedback.text}
          </Text>
        </View>
      ) : null}

      {accounts.length === 0 && !accountsQuery.isLoading ? (
        <EmptyState
          icon={<Wallet size={22} color="#64748b" />}
          title={ui.accounts.emptyTitle}
          description={ui.accounts.emptyBody}
        />
      ) : (
        <View className="gap-3">
          {accounts.map((acc) => (
            <Pressable
              key={acc.id}
              onPress={() => router.push(`/accounts/${acc.id}`)}
              style={{ opacity: acc.status === "CLOSED" ? 0.6 : 1 }}
            >
              <LinearGradient
                colors={currencyGradientColors(acc.currency_code)}
                start={{ x: 0, y: 0 }}
                end={{ x: 1, y: 1 }}
                style={{ borderRadius: 18, padding: 16 }}
              >
                <View className="flex-row items-center justify-between">
                  <Text className="text-xs font-bold text-white">
                    {acc.currency_code} ·{" "}
                    {language === "th"
                      ? CURRENCY_META[acc.currency_code].labelTh
                      : CURRENCY_META[acc.currency_code].labelEn}
                  </Text>
                  <Badge variant={accountStatusVariant(acc.status)}>
                    {shared.accountStatus[acc.status]}
                  </Badge>
                </View>

                <Text className="mt-3 text-2xl font-extrabold text-white">
                  {maskValue(
                    formatMoney(acc.ledger_balance, acc.currency_code, {
                      showSymbol: true,
                      showCode: true,
                    }),
                  )}
                </Text>
                {compareAmounts(acc.held_balance, "0") > 0 ? (
                  <Text className="mt-1 text-xs font-medium text-white/85">
                    {ui.accounts.availableBalance}:{" "}
                    {maskValue(
                      formatMoney(acc.available_balance, acc.currency_code, {
                        showSymbol: true,
                      }),
                    )}
                  </Text>
                ) : null}

                <View className="mt-3 flex-row items-center justify-between">
                  <Text className="text-xs font-medium text-white/85">
                    {maskAccountNumber(acc.account_number)}
                  </Text>
                  <Pressable
                    onPress={(e) => {
                      e.stopPropagation();
                      void copyAccountNumber(acc.account_number, acc.id);
                    }}
                    className="flex-row items-center gap-1 rounded-lg bg-white/15 px-2.5 py-1"
                  >
                    {copiedId === acc.id ? (
                      <Check size={12} color="#ffffff" />
                    ) : (
                      <Copy size={12} color="#ffffff" />
                    )}
                    <Text className="text-[11px] font-semibold text-white">
                      {copiedId === acc.id ? ui.accounts.copied : acc.account_number}
                    </Text>
                  </Pressable>
                </View>
              </LinearGradient>
            </Pressable>
          ))}
        </View>
      )}

      <SheetModal visible={openModal} onClose={() => setOpenModal(false)} title={ui.accounts.openNew}>
        <View className="gap-4">
          <Text className="text-xs font-semibold text-muted">{ui.accounts.selectCurrency}</Text>
          <View className="flex-row gap-2">
            {SUPPORTED_CURRENCIES.map((ccy) => (
              <Pressable
                key={ccy}
                onPress={() => setNewCurrency(ccy)}
                className={`flex-1 items-center rounded-xl border py-3 ${
                  newCurrency === ccy ? "border-accent bg-accent" : "border-line bg-elevated"
                }`}
              >
                <Text
                  className={`text-sm font-bold ${
                    newCurrency === ccy ? "text-accent-fg" : "text-fg"
                  }`}
                >
                  {ccy}
                </Text>
              </Pressable>
            ))}
          </View>
          <Button
            loading={openAccountMutation.isPending}
            onPress={() => openAccountMutation.mutate(newCurrency)}
          >
            {openAccountMutation.isPending ? ui.accounts.opening : ui.accounts.openNew}
          </Button>
        </View>
      </SheetModal>
    </ScrollView>
  );
}
