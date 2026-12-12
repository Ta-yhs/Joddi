import { useMemo, useState } from "react";
import { FlatList, Pressable, RefreshControl, ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Filter, ReceiptText, RotateCcw } from "lucide-react-native";
import {
  classifyTransactionForUser,
  formatMoney,
  formatTimestamp,
  type CurrencyCode,
} from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  FieldLabel,
  Input,
  SheetModal,
  Text,
} from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  ALL_CATEGORIES,
  SUPPORTED_CURRENCIES,
  maskAccountNumber,
  txnStatusVariant,
  type TransactionCategory,
  type TransactionStatus,
  type TransactionType,
} from "@/lib/format";

const TXN_TYPES: TransactionType[] = [
  "DEPOSIT",
  "WITHDRAWAL",
  "TRANSFER",
  "FEE",
  "INTEREST",
  "REVERSAL",
];
const TXN_STATUSES: TransactionStatus[] = ["COMPLETED", "REVERSED", "FAILED", "PENDING", "PROCESSING"];
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export default function HistoryScreen() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();
  const router = useRouter();

  const [filterOpen, setFilterOpen] = useState(false);
  const [accountId, setAccountId] = useState("");
  const [txnType, setTxnType] = useState<TransactionType | "">("");
  const [txnStatus, setTxnStatus] = useState<TransactionStatus | "">("");
  const [category, setCategory] = useState<TransactionCategory | "">("");
  const [currencyCode, setCurrencyCode] = useState<CurrencyCode | "">("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  const validFromDate = fromDate === "" || ISO_DATE_RE.test(fromDate) ? fromDate : "";
  const validToDate = toDate === "" || ISO_DATE_RE.test(toDate) ? toDate : "";

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const accounts = useMemo(() => accountsQuery.data?.accounts ?? [], [accountsQuery.data]);
  const ownedIds = useMemo(() => new Set(accounts.map((a) => a.id)), [accounts]);

  const txnsQuery = useInfiniteQuery({
    queryKey: [
      "transactions",
      "history",
      accountId,
      txnType,
      txnStatus,
      category,
      currencyCode,
      validFromDate,
      validToDate,
    ],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await apiClient.GET("/api/v1/transactions", {
        params: {
          query: {
            account_id: accountId || undefined,
            type: txnType || undefined,
            status: txnStatus || undefined,
            category: category || undefined,
            currency_code: currencyCode || undefined,
            from_date: validFromDate || undefined,
            to_date: validToDate || undefined,
            cursor: pageParam,
            limit: 15,
          },
        },
      });
      if (error || !data) throw error ?? new Error("Failed to load transactions");
      return data;
    },
    getNextPageParam: (lastPage) =>
      lastPage.pagination.has_more ? (lastPage.pagination.next_cursor ?? undefined) : undefined,
  });

  const items = useMemo(
    () => txnsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [txnsQuery.data],
  );

  const activeFilterCount = [accountId, txnType, txnStatus, category, currencyCode, fromDate, toDate].filter(
    Boolean,
  ).length;

  function resetFilters() {
    setAccountId("");
    setTxnType("");
    setTxnStatus("");
    setCategory("");
    setCurrencyCode("");
    setFromDate("");
    setToDate("");
  }

  return (
    <View className="flex-1 bg-canvas">
      {/* Filter Header */}
      <View className="flex-row items-center justify-between border-b border-line bg-surface px-4 py-3">
        <Pressable
          onPress={() => setFilterOpen(true)}
          accessibilityRole="button"
          className="flex-row items-center gap-2 rounded-xl border border-line bg-elevated px-3.5 py-2"
        >
          <Filter size={14} color="#64748b" />
          <Text className="text-xs font-semibold text-fg">
            {ui.history.filters}
            {activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}
          </Text>
        </Pressable>

        {activeFilterCount > 0 ? (
          <Pressable
            onPress={resetFilters}
            accessibilityRole="button"
            className="flex-row items-center gap-1 px-2 py-1"
          >
            <RotateCcw size={13} color="#64748b" />
            <Text className="text-xs font-semibold text-muted">{ui.history.clearFilters}</Text>
          </Pressable>
        ) : null}
      </View>

      <FlatList
        data={items}
        keyExtractor={(item) => item.id}
        contentContainerStyle={{ padding: 16, gap: 10, paddingBottom: 32 }}
        refreshControl={
          <RefreshControl
            refreshing={txnsQuery.isRefetching}
            onRefresh={() => void txnsQuery.refetch()}
          />
        }
        ListEmptyComponent={
          txnsQuery.isError ? (
            <Card className="items-center gap-3 p-5">
              <Text className="text-center text-xs text-rose-500">
                {extractApiError(txnsQuery.error, language).message}
              </Text>
              <Button variant="secondary" size="sm" onPress={() => void txnsQuery.refetch()}>
                {shared.common.retry}
              </Button>
            </Card>
          ) : !txnsQuery.isLoading ? (
            <EmptyState
              icon={<ReceiptText size={22} color="#64748b" />}
              title={ui.history.emptyTitle}
              description={ui.history.emptyBody}
            />
          ) : null
        }
        renderItem={({ item: txn }) => {
          const { isCredit, isSelfTransfer, displayAmount, displayCurrency } =
            classifyTransactionForUser(txn, ownedIds);

          return (
            <Pressable
              onPress={() => router.push(`/transactions/${txn.id}`)}
              className="flex-row items-center justify-between rounded-2xl border border-line bg-surface p-3.5"
            >
              <View className="flex-1 pr-3">
                <View className="flex-row items-center gap-2">
                  <Text className="text-xs font-bold text-fg">
                    {shared.transactionType[txn.type]}
                  </Text>
                  <Badge variant={txnStatusVariant(txn.status)}>
                    {shared.transactionStatus[txn.status]}
                  </Badge>
                </View>
                <Text className="mt-1 text-[11px] text-muted" numberOfLines={1}>
                  {shared.category[txn.category]}
                  {txn.memo ? ` · ${txn.memo}` : ""}
                </Text>
                <Text className="mt-0.5 text-[11px] text-muted">
                  {formatTimestamp(txn.created_at, { locale: language, timezone: user?.timezone })}
                </Text>
              </View>
              <Text
                className={`text-sm font-extrabold ${isCredit ? "text-emerald-500" : "text-fg"}`}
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
        }}
        ListFooterComponent={
          txnsQuery.hasNextPage ? (
            <View className="pt-2">
              <Button
                variant="secondary"
                loading={txnsQuery.isFetchingNextPage}
                onPress={() => void txnsQuery.fetchNextPage()}
              >
                {txnsQuery.isFetchingNextPage ? ui.history.loadingMore : ui.history.loadMore}
              </Button>
            </View>
          ) : null
        }
      />

      <SheetModal visible={filterOpen} onClose={() => setFilterOpen(false)} title={ui.history.filters}>
        <ScrollView contentContainerClassName="gap-4 pb-6">
          <View>
            <FieldLabel>{ui.nav.accounts}</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              <Pressable
                onPress={() => setAccountId("")}
                className={`rounded-full border px-3 py-1.5 ${
                  !accountId ? "border-accent bg-accent" : "border-line bg-elevated"
                }`}
              >
                <Text className={`text-xs font-semibold ${!accountId ? "text-accent-fg" : "text-muted"}`}>
                  {ui.history.allAccounts}
                </Text>
              </Pressable>
              {accounts.map((acc) => (
                <Pressable
                  key={acc.id}
                  onPress={() => setAccountId(acc.id)}
                  className={`rounded-full border px-3 py-1.5 ${
                    accountId === acc.id ? "border-accent bg-accent" : "border-line bg-elevated"
                  }`}
                >
                  <Text
                    className={`text-xs font-semibold ${
                      accountId === acc.id ? "text-accent-fg" : "text-muted"
                    }`}
                  >
                    {acc.currency_code} · {maskAccountNumber(acc.account_number)}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View>
            <FieldLabel>{ui.nav.transact}</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              {TXN_TYPES.map((t) => (
                <Pressable
                  key={t}
                  onPress={() => setTxnType(txnType === t ? "" : t)}
                  className={`rounded-full border px-3 py-1.5 ${
                    txnType === t ? "border-accent bg-accent" : "border-line bg-elevated"
                  }`}
                >
                  <Text className={`text-xs font-semibold ${txnType === t ? "text-accent-fg" : "text-muted"}`}>
                    {shared.transactionType[t]}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View>
            <FieldLabel>{ui.accounts.selectCurrency}</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              {SUPPORTED_CURRENCIES.map((c) => (
                <Pressable
                  key={c}
                  onPress={() => setCurrencyCode(currencyCode === c ? "" : c)}
                  className={`rounded-full border px-3 py-1.5 ${
                    currencyCode === c ? "border-accent bg-accent" : "border-line bg-elevated"
                  }`}
                >
                  <Text
                    className={`text-xs font-semibold ${
                      currencyCode === c ? "text-accent-fg" : "text-muted"
                    }`}
                  >
                    {c}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View>
            <FieldLabel>{ui.transact.category}</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              {ALL_CATEGORIES.map((cat) => (
                <Pressable
                  key={cat}
                  onPress={() => setCategory(category === cat ? "" : cat)}
                  className={`rounded-full border px-3 py-1.5 ${
                    category === cat ? "border-accent bg-accent" : "border-line bg-elevated"
                  }`}
                >
                  <Text
                    className={`text-xs font-semibold ${
                      category === cat ? "text-accent-fg" : "text-muted"
                    }`}
                  >
                    {shared.category[cat]}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View>
            <FieldLabel>Status</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              {TXN_STATUSES.map((st) => (
                <Pressable
                  key={st}
                  onPress={() => setTxnStatus(txnStatus === st ? "" : st)}
                  className={`rounded-full border px-3 py-1.5 ${
                    txnStatus === st ? "border-accent bg-accent" : "border-line bg-elevated"
                  }`}
                >
                  <Text
                    className={`text-xs font-semibold ${
                      txnStatus === st ? "text-accent-fg" : "text-muted"
                    }`}
                  >
                    {shared.transactionStatus[st]}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>

          <View className="flex-row gap-2">
            <View className="flex-1">
              <FieldLabel>{ui.history.fromDate}</FieldLabel>
              <Input value={fromDate} onChangeText={setFromDate} placeholder="2026-01-01" />
            </View>
            <View className="flex-1">
              <FieldLabel>{ui.history.toDate}</FieldLabel>
              <Input value={toDate} onChangeText={setToDate} placeholder="2026-12-31" />
            </View>
          </View>

          <View className="flex-row gap-2">
            <Button variant="secondary" className="flex-1" onPress={resetFilters}>
              {ui.history.clearFilters}
            </Button>
            <Button className="flex-1" onPress={() => setFilterOpen(false)}>
              {shared.common.confirm}
            </Button>
          </View>
        </ScrollView>
      </SheetModal>
    </View>
  );
}
