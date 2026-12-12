import { useMemo, useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Calendar, Filter, ReceiptText, RotateCcw, ShieldAlert } from "lucide-react";
import {
  classifyTransactionForUser,
  formatMoney,
  formatTimestamp,
  type CurrencyCode,
} from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { FieldLabel, Input, Select } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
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
const TXN_STATUSES: TransactionStatus[] = [
  "COMPLETED",
  "REVERSED",
  "FAILED",
  "PENDING",
  "PROCESSING",
];

export function TransactionsPage() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();

  const [accountId, setAccountId] = useState("");
  const [txnType, setTxnType] = useState("");
  const [txnStatus, setTxnStatus] = useState("");
  const [category, setCategory] = useState("");
  const [currencyCode, setCurrencyCode] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [selectedTxnId, setSelectedTxnId] = useState<string | null>(null);
  const fromDateRef = useRef<HTMLInputElement | null>(null);
  const toDateRef = useRef<HTMLInputElement | null>(null);

  function openDatePicker(ref: React.RefObject<HTMLInputElement | null>) {
    const el = ref.current;
    if (!el) return;
    if (typeof el.showPicker === "function") {
      try {
        el.showPicker();
        return;
      } catch {
        /* fallback to focus */
      }
    }
    el.focus();
  }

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
      fromDate,
      toDate,
    ],
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await apiClient.GET("/api/v1/transactions", {
        params: {
          query: {
            account_id: accountId || undefined,
            type: (txnType || undefined) as TransactionType | undefined,
            status: (txnStatus || undefined) as TransactionStatus | undefined,
            category: (category || undefined) as TransactionCategory | undefined,
            currency_code: (currencyCode || undefined) as CurrencyCode | undefined,
            from_date: fromDate || undefined,
            to_date: toDate || undefined,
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

  const detailQuery = useQuery({
    queryKey: ["transaction-detail", selectedTxnId],
    enabled: Boolean(selectedTxnId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/transactions/{transaction_id}", {
        params: { path: { transaction_id: selectedTxnId! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load transaction detail");
      return data;
    },
  });

  const items = useMemo(
    () => txnsQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [txnsQuery.data],
  );

  function resetFilters() {
    setAccountId("");
    setTxnType("");
    setTxnStatus("");
    setCategory("");
    setCurrencyCode("");
    setFromDate("");
    setToDate("");
  }

  const detail = detailQuery.data;

  return (
    <div className="space-y-5">
      {/* Filter Card */}
      <Card>
        <CardContent className="p-4 sm:p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-fg">
              <Filter className="h-4 w-4 text-muted" />
              <span>{ui.history.filters}</span>
            </div>
            <Button variant="ghost" size="sm" onClick={resetFilters}>
              <RotateCcw className="h-3.5 w-3.5" />
              <span>{ui.history.clearFilters}</span>
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <FieldLabel htmlFor="f-account">{ui.nav.accounts}</FieldLabel>
              <Select
                id="f-account"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
              >
                <option value="">{ui.history.allAccounts}</option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.currency_code} · {maskAccountNumber(acc.account_number)}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <FieldLabel htmlFor="f-type">{ui.nav.transact}</FieldLabel>
              <Select id="f-type" value={txnType} onChange={(e) => setTxnType(e.target.value)}>
                <option value="">{ui.history.allTypes}</option>
                {TXN_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {shared.transactionType[t]}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <FieldLabel htmlFor="f-status">{ui.accounts.status}</FieldLabel>
              <Select
                id="f-status"
                value={txnStatus}
                onChange={(e) => setTxnStatus(e.target.value)}
              >
                <option value="">{ui.history.allStatuses}</option>
                {TXN_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {shared.transactionStatus[s]}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <FieldLabel htmlFor="f-cat">{ui.transact.category}</FieldLabel>
              <Select id="f-cat" value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">{ui.history.allCategories}</option>
                {ALL_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {shared.category[c]}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <FieldLabel htmlFor="f-ccy">{ui.accounts.selectCurrency}</FieldLabel>
              <Select
                id="f-ccy"
                value={currencyCode}
                onChange={(e) => setCurrencyCode(e.target.value)}
              >
                <option value="">{ui.history.allCurrencies}</option>
                {SUPPORTED_CURRENCIES.map((ccy) => (
                  <option key={ccy} value={ccy}>
                    {ccy}
                  </option>
                ))}
              </Select>
            </div>

            <div>
              <FieldLabel htmlFor="f-from">{ui.history.fromDate}</FieldLabel>
              <div className="relative">
                <Input
                  ref={fromDateRef}
                  id="f-from"
                  type="date"
                  value={fromDate}
                  onChange={(e) => setFromDate(e.target.value)}
                  className="pr-10 [&::-webkit-calendar-picker-indicator]:pointer-events-none [&::-webkit-calendar-picker-indicator]:opacity-0"
                />
                <button
                  type="button"
                  onClick={() => openDatePicker(fromDateRef)}
                  aria-label={ui.history.fromDate}
                  className="absolute top-1/2 right-2 flex h-7 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-lg text-muted transition-colors hover:bg-line/50 hover:text-fg"
                >
                  <Calendar className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div>
              <FieldLabel htmlFor="f-to">{ui.history.toDate}</FieldLabel>
              <div className="relative">
                <Input
                  ref={toDateRef}
                  id="f-to"
                  type="date"
                  value={toDate}
                  onChange={(e) => setToDate(e.target.value)}
                  className="pr-10 [&::-webkit-calendar-picker-indicator]:pointer-events-none [&::-webkit-calendar-picker-indicator]:opacity-0"
                />
                <button
                  type="button"
                  onClick={() => openDatePicker(toDateRef)}
                  aria-label={ui.history.toDate}
                  className="absolute top-1/2 right-2 flex h-7 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-lg text-muted transition-colors hover:bg-line/50 hover:text-fg"
                >
                  <Calendar className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Results List */}
      <Card>
        <CardContent className="p-0">
          {items.length === 0 && !txnsQuery.isLoading ? (
            <div className="p-5">
              <EmptyState
                icon={<ReceiptText className="h-5 w-5" />}
                title={ui.history.noResults}
                description={ui.history.noResultsBody}
              />
            </div>
          ) : (
            <div className="divide-y divide-line">
              {items.map((txn) => {
                const { isCredit, isSelfTransfer, displayAmount, displayCurrency } =
                  classifyTransactionForUser(txn, ownedIds);
                const sign = isCredit ? "+" : isSelfTransfer ? "" : "-";
                return (
                  <button
                    key={txn.id}
                    type="button"
                    data-testid="txn-history-row"
                    onClick={() => setSelectedTxnId(txn.id)}
                    className="flex w-full cursor-pointer items-center justify-between gap-3 px-4 py-3.5 text-left transition-colors hover:bg-elevated/60 sm:px-5"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-semibold text-fg">
                          {txn.memo || shared.transactionType[txn.type]}
                        </span>
                        <Badge variant={txnStatusVariant(txn.status)}>
                          {shared.transactionStatus[txn.status]}
                        </Badge>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                        <span>{shared.transactionType[txn.type]}</span>
                        <span>•</span>
                        <span>{shared.category[txn.category]}</span>
                        <span>•</span>
                        <span>
                          {formatTimestamp(txn.created_at, {
                            locale: language,
                            timezone: user?.timezone,
                          })}
                        </span>
                      </div>
                    </div>

                    <div
                      className={`shrink-0 text-right text-sm font-bold tabular-nums ${
                        isCredit ? "text-credit" : "text-fg"
                      }`}
                    >
                      {maskValue(
                        `${sign}${formatMoney(displayAmount, displayCurrency, { showSymbol: true })}`,
                      )}
                      <div className="text-[11px] font-normal text-muted">{displayCurrency}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {txnsQuery.hasNextPage && (
            <div className="border-t border-line p-4 text-center">
              <Button
                variant="secondary"
                size="md"
                disabled={txnsQuery.isFetchingNextPage}
                onClick={() => txnsQuery.fetchNextPage()}
                data-testid="load-more-txns-btn"
              >
                {txnsQuery.isFetchingNextPage ? ui.history.loadingMore : ui.history.loadMore}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Transaction Detail Receipt Modal */}
      <Modal
        open={Boolean(selectedTxnId)}
        onClose={() => setSelectedTxnId(null)}
        title={ui.history.detailTitle}
      >
        {detailQuery.isLoading ? (
          <p className="text-sm text-muted">{shared.common.loading}</p>
        ) : detailQuery.isError || !detail ? (
          <p role="alert" className="text-sm text-rose-500">
            {extractApiError(detailQuery.error, language).message}
          </p>
        ) : (
          <div className="space-y-4">
            <div className="flex items-center justify-center gap-2 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-800 dark:text-amber-300">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              <span>{shared.common.simulatedBanner}</span>
            </div>

            <div className="rounded-xl border border-line bg-elevated/60 p-4 text-center">
              <div className="text-xs text-muted">{shared.transactionType[detail.type]}</div>
              <div className="mt-1 text-2xl font-extrabold text-fg tabular-nums">
                {maskValue(
                  formatMoney(detail.amount, detail.currency_code, {
                    showSymbol: true,
                    showCode: true,
                  }),
                )}
              </div>
              <div className="mt-2">
                <Badge variant={txnStatusVariant(detail.status)}>
                  {shared.transactionStatus[detail.status]}
                </Badge>
              </div>
            </div>

            <dl className="space-y-2.5 text-xs">
              <div className="flex justify-between gap-3">
                <dt className="text-muted">{ui.transact.transactionId}</dt>
                <dd className="max-w-[60%] truncate font-mono-code text-fg">{detail.id}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted">{ui.transact.category}</dt>
                <dd className="font-medium text-fg">{shared.category[detail.category]}</dd>
              </div>
              {detail.source_account_number_masked && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.sourceMasked}</dt>
                  <dd className="font-mono-code text-fg">{detail.source_account_number_masked}</dd>
                </div>
              )}
              {detail.destination_account_number_masked && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.destMasked}</dt>
                  <dd className="font-mono-code text-fg">
                    {detail.destination_account_number_masked}
                  </dd>
                </div>
              )}
              {detail.destination_amount && detail.destination_currency_code && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.transact.fxRecipientReceives}</dt>
                  <dd className="font-semibold text-credit tabular-nums">
                    {maskValue(
                      formatMoney(detail.destination_amount, detail.destination_currency_code, {
                        showSymbol: true,
                        showCode: true,
                      }),
                    )}
                  </dd>
                </div>
              )}
              {detail.exchange_rate_applied && detail.destination_currency_code && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.transact.fxRateLabel}</dt>
                  <dd className="font-mono-code text-fg">
                    1 {detail.currency_code} = {detail.exchange_rate_applied}{" "}
                    {detail.destination_currency_code}
                  </dd>
                </div>
              )}
              {detail.memo && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.transact.memo}</dt>
                  <dd className="max-w-[60%] text-right text-fg">{detail.memo}</dd>
                </div>
              )}
              <div className="flex justify-between gap-3">
                <dt className="text-muted">{ui.history.createdAt}</dt>
                <dd className="text-fg">
                  {formatTimestamp(detail.created_at, {
                    locale: language,
                    timezone: user?.timezone,
                    includeSeconds: true,
                  })}
                </dd>
              </div>
              {detail.completed_at && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.completedAt}</dt>
                  <dd className="text-fg">
                    {formatTimestamp(detail.completed_at, {
                      locale: language,
                      timezone: user?.timezone,
                      includeSeconds: true,
                    })}
                  </dd>
                </div>
              )}
              {detail.journal_entry?.id && (
                <div className="flex justify-between gap-3 border-t border-line pt-2.5">
                  <dt className="text-muted">{ui.history.journalEntryId}</dt>
                  <dd className="max-w-[60%] truncate font-mono-code text-fg">
                    {detail.journal_entry.id}
                  </dd>
                </div>
              )}
              {detail.reversal_transaction_id && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.linkedReversal}</dt>
                  <dd className="max-w-[60%] truncate font-mono-code text-amber-500">
                    {detail.reversal_transaction_id}
                  </dd>
                </div>
              )}
              {detail.reversed_transaction_id && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.reversedOriginal}</dt>
                  <dd className="max-w-[60%] truncate font-mono-code text-amber-500">
                    {detail.reversed_transaction_id}
                  </dd>
                </div>
              )}
              {detail.reversal_reason && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.reversalReason}</dt>
                  <dd className="max-w-[60%] text-right text-amber-500">{detail.reversal_reason}</dd>
                </div>
              )}
              {detail.failure_reason && (
                <div className="flex justify-between gap-3">
                  <dt className="text-muted">{ui.history.failureReason}</dt>
                  <dd className="max-w-[60%] text-right text-debit">{detail.failure_reason}</dd>
                </div>
              )}
            </dl>
          </div>
        )}
      </Modal>
    </div>
  );
}
