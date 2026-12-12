import { useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { LinearGradient } from "expo-linear-gradient";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Plus,
  Sparkles,
} from "lucide-react-native";
import {
  CURRENCY_META,
  classifyTransactionForUser,
  compareAmounts,
  formatMoney,
  formatTimestamp,
  ratioOfAmounts,
  sumAmounts,
  type CurrencyCode,
} from "@joddi/shared";
import { apiClient } from "@/api/client";
import { Badge, Button, Card, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  SUPPORTED_CURRENCIES,
  currencyGradientColors,
  txnStatusVariant,
} from "@/lib/format";

export default function DashboardScreen() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();
  const router = useRouter();
  const [selectedCurrency, setSelectedCurrency] = useState<CurrencyCode>("THB");

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const txnsQuery = useQuery({
    queryKey: ["transactions", "dashboard", selectedCurrency],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/transactions", {
        params: { query: { currency_code: selectedCurrency, limit: 100 } },
      });
      if (error || !data) throw error ?? new Error("Failed to load transactions");
      return data;
    },
  });

  const accounts = useMemo(() => accountsQuery.data?.accounts ?? [], [accountsQuery.data]);
  const ownedAccountIds = useMemo(() => new Set(accounts.map((a) => a.id)), [accounts]);
  const totalsByCurrency = accountsQuery.data?.totals_by_currency ?? {};

  // Decimal-only category spending aggregation (CUR-2: zero floating-point arithmetic)
  const spendingBreakdown = useMemo(() => {
    const items = txnsQuery.data?.items ?? [];
    const grouped = new Map<string, string[]>();
    const allSpendingAmounts: string[] = [];

    for (const txn of items) {
      if (txn.currency_code !== selectedCurrency) continue;
      const classified = classifyTransactionForUser(txn, ownedAccountIds);
      if (!classified.isOutgoingSpending || compareAmounts(txn.amount, "0") <= 0) continue;

      const list = grouped.get(txn.category) ?? [];
      list.push(txn.amount);
      grouped.set(txn.category, list);
      allSpendingAmounts.push(txn.amount);
    }

    const grandTotal = sumAmounts(allSpendingAmounts, selectedCurrency);

    return Array.from(grouped.entries())
      .map(([category, amounts]) => {
        const amountStr = sumAmounts(amounts, selectedCurrency);
        return {
          category,
          label: shared.category[category as keyof typeof shared.category] ?? category,
          amountStr,
          pct: Math.round(ratioOfAmounts(amountStr, grandTotal) * 100),
        };
      })
      .sort((a, b) => compareAmounts(b.amountStr, a.amountStr));
  }, [txnsQuery.data, ownedAccountIds, selectedCurrency, shared]);

  const rawTotal =
    totalsByCurrency[selectedCurrency] ?? (selectedCurrency === "LAK" ? "0" : "0.00");
  const formattedTotal = formatMoney(rawTotal, selectedCurrency, {
    showSymbol: true,
    showCode: true,
  });
  const recentFive = (txnsQuery.data?.items ?? []).slice(0, 5);
  const refreshing = accountsQuery.isRefetching || txnsQuery.isRefetching;

  return (
    <ScrollView
      className="flex-1 bg-canvas"
      contentContainerClassName="gap-4 p-4 pb-8"
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={() => {
            void accountsQuery.refetch();
            void txnsQuery.refetch();
          }}
        />
      }
    >
      {/* Currency Switcher + Copilot Quick Pill */}
      <View className="flex-row items-center justify-between gap-2">
        <View className="flex-row rounded-xl border border-line bg-surface p-1">
          {SUPPORTED_CURRENCIES.map((ccy) => {
            const active = selectedCurrency === ccy;
            return (
              <Pressable
                key={ccy}
                onPress={() => setSelectedCurrency(ccy)}
                accessibilityRole="tab"
                accessibilityState={{ selected: active }}
                className={`rounded-lg px-3.5 py-1.5 ${active ? "bg-accent" : "bg-transparent"}`}
              >
                <Text className={`text-xs font-bold ${active ? "text-accent-fg" : "text-muted"}`}>
                  {ccy}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <Button variant="ai" size="sm" onPress={() => router.push("/(tabs)/copilot")}>
          <Sparkles size={14} color="#090c12" />
          <Text>{ui.nav.copilot}</Text>
        </Button>
      </View>

      {/* Hero Balance Card */}
      <LinearGradient
        colors={currencyGradientColors(selectedCurrency)}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={{ borderRadius: 20, padding: 20 }}
      >
        <Text className="text-xs font-medium text-white/85">
          {ui.dashboard.totalBalance} ·{" "}
          {language === "th"
            ? CURRENCY_META[selectedCurrency].labelTh
            : CURRENCY_META[selectedCurrency].labelEn}
        </Text>

        <Text testID="dashboard-hero-balance" className="mt-2 text-3xl font-extrabold text-white">
          {accountsQuery.isLoading ? "..." : maskValue(formattedTotal)}
        </Text>
        <Text className="mt-1 text-xs text-white/80">
          {ui.dashboard.acrossAccounts} {selectedCurrency}
        </Text>

        <View className="mt-5 flex-row gap-2">
          <Pressable
            onPress={() =>
              router.push({
                pathname: "/(tabs)/transact",
                params: { tab: "DEPOSIT", currency: selectedCurrency },
              })
            }
            className="flex-1 flex-row items-center justify-center gap-1 rounded-xl bg-white py-2.5"
          >
            <Plus size={14} color="#0f172a" />
            <Text className="text-xs font-bold text-slate-900">{ui.dashboard.quickDeposit}</Text>
          </Pressable>

          <Pressable
            onPress={() =>
              router.push({
                pathname: "/(tabs)/transact",
                params: { tab: "TRANSFER", currency: selectedCurrency },
              })
            }
            className="flex-1 flex-row items-center justify-center gap-1 rounded-xl border border-white/25 bg-white/15 py-2.5"
          >
            <ArrowUpRight size={14} color="#ffffff" />
            <Text className="text-xs font-bold text-white">{ui.dashboard.quickTransfer}</Text>
          </Pressable>

          <Pressable
            onPress={() =>
              router.push({
                pathname: "/(tabs)/transact",
                params: { tab: "WITHDRAWAL", currency: selectedCurrency },
              })
            }
            className="flex-1 flex-row items-center justify-center gap-1 rounded-xl border border-white/25 bg-white/15 py-2.5"
          >
            <ArrowDownLeft size={14} color="#ffffff" />
            <Text className="text-xs font-bold text-white">{ui.dashboard.quickWithdraw}</Text>
          </Pressable>
        </View>
      </LinearGradient>

      {/* Spending Breakdown */}
      <Card className="gap-3">
        <View className="flex-row items-center justify-between">
          <Text className="text-sm font-bold text-fg">{ui.dashboard.spendingOverview}</Text>
          <Badge variant="neutral">{selectedCurrency}</Badge>
        </View>
        {spendingBreakdown.length === 0 ? (
          <Text className="text-xs text-muted">{ui.dashboard.spendingEmpty}</Text>
        ) : (
          <View className="gap-2.5">
            {spendingBreakdown.slice(0, 5).map((item) => (
              <View key={item.category} className="gap-1">
                <View className="flex-row items-center justify-between">
                  <Text className="text-xs font-semibold text-fg">{item.label}</Text>
                  <Text className="text-xs font-semibold text-muted">
                    {maskValue(formatMoney(item.amountStr, selectedCurrency))} ({item.pct}%)
                  </Text>
                </View>
                <View className="h-2 overflow-hidden rounded-full bg-elevated">
                  <View
                    className="h-full rounded-full bg-accent"
                    style={{ width: `${Math.max(item.pct, 4)}%` }}
                  />
                </View>
              </View>
            ))}
          </View>
        )}
      </Card>

      {/* Recent Transactions */}
      <Card className="gap-3">
        <View className="flex-row items-center justify-between">
          <Text className="text-sm font-bold text-fg">{ui.dashboard.recentActivity}</Text>
          <Pressable onPress={() => router.push("/(tabs)/history")}>
            <Text className="text-xs font-semibold text-link">{ui.dashboard.viewAll}</Text>
          </Pressable>
        </View>

        {recentFive.length === 0 ? (
          <Text className="text-xs text-muted">{ui.dashboard.noTransactions}</Text>
        ) : (
          <View className="gap-2">
            {recentFive.map((txn) => {
              const { isCredit, isSelfTransfer, displayAmount, displayCurrency } =
                classifyTransactionForUser(txn, ownedAccountIds);

              return (
                <Pressable
                  key={txn.id}
                  onPress={() => router.push(`/transactions/${txn.id}`)}
                  className="flex-row items-center justify-between rounded-xl border border-line bg-elevated/60 p-3"
                >
                  <View className="flex-1 pr-2">
                    <View className="flex-row items-center gap-2">
                      <Text className="text-xs font-bold text-fg">
                        {shared.transactionType[txn.type]}
                      </Text>
                      <Badge variant={txnStatusVariant(txn.status)}>
                        {shared.transactionStatus[txn.status]}
                      </Badge>
                    </View>
                    <Text className="mt-1 text-[11px] text-muted" numberOfLines={1}>
                      {shared.category[txn.category]} ·{" "}
                      {formatTimestamp(txn.created_at, {
                        locale: language,
                        timezone: user?.timezone,
                      })}
                    </Text>
                  </View>
                  <Text
                    className={`text-xs font-bold ${isCredit ? "text-emerald-500" : "text-fg"}`}
                  >
                    {maskValue(
                      formatMoney(
                        isCredit || isSelfTransfer ? displayAmount : `-${displayAmount}`,
                        displayCurrency,
                        {
                          signed: !isSelfTransfer,
                        },
                      ),
                    )}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        )}
      </Card>
    </ScrollView>
  );
}
