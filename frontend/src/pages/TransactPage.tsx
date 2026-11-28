import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowUpRight,
  CheckCircle2,
  Plus,
  RefreshCw,
  ShieldAlert,
  Wallet,
} from "lucide-react";
import {
  CURRENCY_META,
  formatMoney,
  formatTimestamp,
  validateAmountString,
  type CurrencyCode,
} from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { apiClient, createIdempotencyKey, extractApiError } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { FieldLabel, Input, Select } from "@/components/ui/Input";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import {
  ALL_CATEGORIES,
  maskAccountNumber,
  type TransactionCategory,
} from "@/lib/format";

type TransactTab = "TRANSFER" | "DEPOSIT" | "WITHDRAWAL";
type Step = "FORM" | "CONFIRM" | "RECEIPT";
type LookupInfo = components["schemas"]["AccountLookupResponse"];
type TxnResp = components["schemas"]["TransactionResponse"];

const TAB_THEME: Record<
  TransactTab,
  {
    activeTab: string;
    button: string;
    pillActive: string;
    amountBox: string;
  }
> = {
  TRANSFER: {
    activeTab: "bg-sky-500 text-white shadow-sm",
    button: "bg-sky-500 text-white hover:bg-sky-600 shadow-sm",
    pillActive: "border-sky-500 bg-sky-500 text-white",
    amountBox: "border-sky-500/30 bg-sky-500/5",
  },
  DEPOSIT: {
    activeTab: "bg-emerald-500 text-white shadow-sm",
    button: "bg-emerald-500 text-white hover:bg-emerald-600 shadow-sm",
    pillActive: "border-emerald-500 bg-emerald-500 text-white",
    amountBox: "border-emerald-500/30 bg-emerald-500/5",
  },
  WITHDRAWAL: {
    activeTab: "bg-rose-500 text-white shadow-sm",
    button: "bg-rose-500 text-white hover:bg-rose-600 shadow-sm",
    pillActive: "border-rose-500 bg-rose-500 text-white",
    amountBox: "border-rose-500/30 bg-rose-500/5",
  },
};

function parseTab(raw: string | null): TransactTab {
  if (raw === "DEPOSIT" || raw === "WITHDRAWAL" || raw === "TRANSFER") return raw;
  return "TRANSFER";
}

export function TransactPage() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const [tab, setTab] = useState<TransactTab>(() => parseTab(searchParams.get("tab")));
  const [step, setStep] = useState<Step>("FORM");
  const [selectedAccountId, setSelectedAccountId] = useState<string>(
    searchParams.get("source") ?? "",
  );
  const [recipientNumber, setRecipientNumber] = useState("");
  const [lookupState, setLookupState] = useState<
    | { status: "idle" }
    | { status: "loading" }
    | { status: "found"; data: LookupInfo }
    | { status: "not_found" }
  >({ status: "idle" });

  const [amountInput, setAmountInput] = useState("");
  const [category, setCategory] = useState<TransactionCategory>("TRANSFER");
  const [memo, setMemo] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<TxnResp | null>(null);

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const eligibleAccounts = useMemo(() => {
    const list = accountsQuery.data?.accounts ?? [];
    if (tab === "DEPOSIT") return list.filter((a) => a.status !== "CLOSED");
    return list.filter((a) => a.status === "ACTIVE");
  }, [accountsQuery.data, tab]);

  // Select default account matching currency query param or first eligible
  useEffect(() => {
    if (eligibleAccounts.length === 0) return;
    const stillValid = eligibleAccounts.some((a) => a.id === selectedAccountId);
    if (!stillValid) {
      const preferredCcy = searchParams.get("currency");
      const byCcy = preferredCcy
        ? eligibleAccounts.find((a) => a.currency_code === preferredCcy)
        : undefined;
      setSelectedAccountId((byCcy ?? eligibleAccounts[0])!.id);
    }
  }, [eligibleAccounts, selectedAccountId, searchParams]);

  // Set sensible default category when switching tabs
  function switchTab(next: TransactTab) {
    setTab(next);
    setStep("FORM");
    setIdempotencyKey(null);
    setSubmitError(null);
    setReceipt(null);
    setSearchParams({ tab: next });
    if (next === "TRANSFER") setCategory("TRANSFER");
    else if (next === "DEPOSIT") setCategory("SALARY");
    else setCategory("FOOD");
  }

  const selectedAccount = eligibleAccounts.find((a) => a.id === selectedAccountId) ?? null;
  const currency: CurrencyCode = selectedAccount?.currency_code ?? "THB";

  // Debounced recipient lookup for Transfer
  useEffect(() => {
    if (tab !== "TRANSFER") {
      setLookupState({ status: "idle" });
      return;
    }
    const cleaned = recipientNumber.trim();
    if (cleaned.length < 6) {
      setLookupState({ status: "idle" });
      return;
    }

    let cancelled = false;
    setLookupState({ status: "loading" });
    const timer = window.setTimeout(async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/lookup", {
        params: { query: { account_number: cleaned } },
      });
      if (cancelled) return;
      if (error || !data) {
        setLookupState({ status: "not_found" });
      } else {
        setLookupState({ status: "found", data });
      }
    }, 350);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [recipientNumber, tab]);

  const amountValidation = useMemo(
    () => validateAmountString(amountInput, currency),
    [amountInput, currency],
  );

  const amountErrorText = useMemo(() => {
    if (!amountInput.trim() || amountValidation.valid) return null;
    switch (amountValidation.reason) {
      case "EMPTY":
        return ui.transact.amountInvalidEmpty;
      case "INVALID_FORMAT":
        return ui.transact.amountInvalidFormat;
      case "NON_POSITIVE":
        return ui.transact.amountInvalidNonPositive;
      case "INVALID_PRECISION":
        return ui.transact.amountInvalidPrecision;
    }
  }, [amountInput, amountValidation, ui.transact]);

  const isSameAccount =
    tab === "TRANSFER" &&
    selectedAccount !== null &&
    recipientNumber.trim() === selectedAccount.account_number;

  const isCurrencyMismatch =
    tab === "TRANSFER" &&
    lookupState.status === "found" &&
    lookupState.data.currency_code !== currency;

  const canReview =
    selectedAccount !== null &&
    amountValidation.valid &&
    !isSameAccount &&
    !isCurrencyMismatch &&
    (tab !== "TRANSFER" ||
      (recipientNumber.trim().length >= 6 &&
        lookupState.status !== "loading" &&
        (lookupState.status !== "found" || lookupState.data.can_receive)));

  function handleReview(e: FormEvent) {
    e.preventDefault();
    if (!canReview) return;
    setSubmitError(null);
    // Lock a single Idempotency-Key UUID v4 for this confirmed action (FR-TXN-002)
    setIdempotencyKey(createIdempotencyKey());
    setStep("CONFIRM");
  }

  async function handleConfirmSubmit() {
    if (!selectedAccount || !amountValidation.valid || !idempotencyKey || submitting) return;
    setSubmitting(true);
    setSubmitError(null);

    try {
      const normalizedAmount = amountValidation.normalized;
      const trimmedMemo = memo.trim() || null;

      if (tab === "DEPOSIT") {
        const { data, error } = await apiClient.POST("/api/v1/transactions/deposits", {
          params: { header: { "Idempotency-Key": idempotencyKey } },
          body: {
            destination_account_id: selectedAccount.id,
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
        if (error || !data) {
          setSubmitError(extractApiError(error, language).message);
          return;
        }
        setReceipt(data);
      } else if (tab === "WITHDRAWAL") {
        const { data, error } = await apiClient.POST("/api/v1/transactions/withdrawals", {
          params: { header: { "Idempotency-Key": idempotencyKey } },
          body: {
            source_account_id: selectedAccount.id,
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
        if (error || !data) {
          setSubmitError(extractApiError(error, language).message);
          return;
        }
        setReceipt(data);
      } else {
        const { data, error } = await apiClient.POST("/api/v1/transactions/transfers", {
          params: { header: { "Idempotency-Key": idempotencyKey } },
          body: {
            source_account_id: selectedAccount.id,
            destination_account_number: recipientNumber.trim(),
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
        if (error || !data) {
          setSubmitError(extractApiError(error, language).message);
          return;
        }
        setReceipt(data);
      }

      setStep("RECEIPT");
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["transactions"] });
      queryClient.invalidateQueries({ queryKey: ["account-detail"] });
    } catch (err) {
      setSubmitError(extractApiError(err, language).message);
    } finally {
      setSubmitting(false);
    }
  }

  function resetForNew() {
    setStep("FORM");
    setAmountInput("");
    setMemo("");
    setRecipientNumber("");
    setLookupState({ status: "idle" });
    setIdempotencyKey(null);
    setSubmitError(null);
    setReceipt(null);
  }

  if (!accountsQuery.isLoading && eligibleAccounts.length === 0) {
    return (
      <EmptyState
        icon={<Wallet className="h-5 w-5" />}
        title={ui.transact.noActiveAccounts}
        action={
          <Link to="/accounts">
            <Button size="sm">{ui.transact.goToAccounts}</Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="mx-auto max-w-xl space-y-5">
      {/* Mode Tabs */}
      <div className="grid grid-cols-3 gap-1.5 rounded-2xl border border-line bg-surface p-1.5">
        {(
          [
            { id: "TRANSFER", label: ui.transact.tabTransfer, icon: ArrowUpRight },
            { id: "DEPOSIT", label: ui.transact.tabDeposit, icon: Plus },
            { id: "WITHDRAWAL", label: ui.transact.tabWithdraw, icon: ArrowDownLeft },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              data-testid={`transact-tab-${item.id}`}
              onClick={() => switchTab(item.id)}
              className={`flex cursor-pointer items-center justify-center gap-1.5 rounded-xl py-2.5 text-xs font-semibold transition-colors sm:text-sm ${
                active
                  ? TAB_THEME[item.id].activeTab
                  : "text-muted hover:bg-elevated hover:text-fg"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{item.label}</span>
            </button>
          );
        })}
      </div>

      {/* STEP 1: FORM */}
      {step === "FORM" && (
        <Card>
          <CardContent className="p-5 sm:p-6">
            <form onSubmit={handleReview} className="space-y-5">
              {/* Centered FINIX-style Amount Input */}
              <div
                className={`rounded-2xl border px-4 py-5 text-center transition-colors ${TAB_THEME[tab].amountBox}`}
              >
                <label htmlFor="txn-amount" className="text-xs font-medium text-muted">
                  {ui.transact.amount} ({currency})
                </label>
                <div className="mt-2 flex items-center justify-center gap-2">
                  <span className="text-2xl font-bold text-muted">
                    {CURRENCY_META[currency].symbol}
                  </span>
                  <input
                    id="txn-amount"
                    data-testid="txn-amount-input"
                    type="text"
                    inputMode={currency === "LAK" ? "numeric" : "decimal"}
                    autoComplete="off"
                    value={amountInput}
                    onChange={(e) => setAmountInput(e.target.value)}
                    placeholder={currency === "LAK" ? "500000" : "0.00"}
                    className="w-48 bg-transparent text-center text-3xl font-extrabold text-fg placeholder:text-muted/40 focus:outline-none tabular-nums sm:text-4xl"
                  />
                </div>
                {amountErrorText && (
                  <p className="mt-2 text-xs font-medium text-debit">{amountErrorText}</p>
                )}
              </div>

              {/* Account Selector */}
              <div>
                <FieldLabel htmlFor="txn-account">
                  {tab === "DEPOSIT" ? ui.transact.destinationAccount : ui.transact.sourceAccount}
                </FieldLabel>
                <Select
                  id="txn-account"
                  data-testid="txn-account-select"
                  value={selectedAccountId}
                  onChange={(e) => setSelectedAccountId(e.target.value)}
                >
                  {eligibleAccounts.map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.currency_code} · {maskAccountNumber(acc.account_number)} (
                      {formatMoney(acc.ledger_balance, acc.currency_code)})
                    </option>
                  ))}
                </Select>
              </div>

              {/* Recipient Lookup for Transfer */}
              {tab === "TRANSFER" && (
                <div>
                  <FieldLabel htmlFor="txn-recipient">
                    {ui.transact.recipientAccountNumber}
                  </FieldLabel>
                  <Input
                    id="txn-recipient"
                    data-testid="txn-recipient-input"
                    type="text"
                    value={recipientNumber}
                    onChange={(e) => setRecipientNumber(e.target.value)}
                    placeholder={ui.transact.recipientPlaceholder}
                    className="font-mono-code"
                  />
                  <div className="mt-2 min-h-[20px] text-xs">
                    {isSameAccount && (
                      <span className="text-debit">{ui.transact.sameAccountError}</span>
                    )}
                    {!isSameAccount && lookupState.status === "loading" && (
                      <span className="text-muted">{ui.transact.lookupChecking}</span>
                    )}
                    {!isSameAccount && lookupState.status === "not_found" && (
                      <span className="text-debit">{ui.transact.recipientNotFound}</span>
                    )}
                    {!isSameAccount && lookupState.status === "found" && (
                      <div
                        data-testid="recipient-lookup-result"
                        className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-elevated/70 px-3 py-2"
                      >
                        <Badge
                          variant={
                            lookupState.data.can_receive && !isCurrencyMismatch ? "credit" : "debit"
                          }
                        >
                          {lookupState.data.currency_code}
                        </Badge>
                        <span className="font-semibold text-fg">
                          {lookupState.data.recipient_display_name}
                        </span>
                        {isCurrencyMismatch && (
                          <span className="text-debit">{ui.transact.currencyMismatchHint}</span>
                        )}
                        {!lookupState.data.can_receive && (
                          <span className="text-debit">{ui.transact.recipientCannotReceive}</span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Category Pill Selector */}
              <div>
                <FieldLabel>{ui.transact.category}</FieldLabel>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_CATEGORIES.map((cat) => {
                    const active = category === cat;
                    return (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setCategory(cat)}
                        className={`cursor-pointer rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                          active
                            ? TAB_THEME[tab].pillActive
                            : "border-line bg-elevated text-muted hover:text-fg"
                        }`}
                      >
                        {shared.category[cat]}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Memo */}
              <div>
                <FieldLabel htmlFor="txn-memo">{ui.transact.memo}</FieldLabel>
                <Input
                  id="txn-memo"
                  data-testid="txn-memo-input"
                  type="text"
                  maxLength={255}
                  value={memo}
                  onChange={(e) => setMemo(e.target.value)}
                  placeholder={ui.transact.memoPlaceholder}
                />
              </div>

              <Button
                type="submit"
                size="lg"
                disabled={!canReview}
                data-testid="review-txn-btn"
                className={`w-full ${TAB_THEME[tab].button}`}
              >
                {tab === "TRANSFER"
                  ? ui.transact.reviewTransfer
                  : tab === "DEPOSIT"
                    ? ui.transact.reviewDeposit
                    : ui.transact.reviewWithdrawal}
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {/* STEP 2: CONFIRMATION (Locked Idempotency-Key) */}
      {step === "CONFIRM" && selectedAccount && amountValidation.valid && (
        <Card className="animate-fade-up">
          <CardContent className="space-y-5 p-5 sm:p-6">
            <div>
              <h2 className="text-lg font-bold text-fg">{ui.transact.confirmTitle}</h2>
              <p className="mt-1 text-xs text-muted">{ui.transact.confirmSubtitle}</p>
            </div>

            <div className="rounded-2xl border border-line bg-elevated/60 p-4 text-center">
              <div className="text-xs text-muted">{shared.transactionType[tab]}</div>
              <div className="mt-1 text-3xl font-extrabold text-fg tabular-nums">
                {formatMoney(amountValidation.normalized, currency, {
                  showSymbol: true,
                  showCode: true,
                })}
              </div>
            </div>

            <dl className="space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted">
                  {tab === "DEPOSIT" ? ui.transact.destinationAccount : ui.transact.sourceAccount}
                </dt>
                <dd className="font-mono-code font-medium text-fg">
                  {selectedAccount.account_number} ({currency})
                </dd>
              </div>
              {tab === "TRANSFER" && (
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-muted">{ui.transact.recipientAccountNumber}</dt>
                  <dd className="text-right font-medium text-fg">
                    <span className="font-mono-code">{recipientNumber.trim()}</span>
                    {lookupState.status === "found" && (
                      <span className="ml-1.5 text-muted">
                        ({lookupState.data.recipient_display_name})
                      </span>
                    )}
                  </dd>
                </div>
              )}
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted">{ui.transact.category}</dt>
                <dd className="font-medium text-fg">{shared.category[category]}</dd>
              </div>
              {memo.trim() && (
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-muted">{ui.transact.memo}</dt>
                  <dd className="max-w-[65%] truncate font-medium text-fg">{memo.trim()}</dd>
                </div>
              )}
              <div className="flex items-center justify-between gap-2 border-t border-line pt-2.5">
                <dt className="text-muted">{ui.transact.idempotencyKey}</dt>
                <dd
                  data-testid="confirm-idempotency-key"
                  className="max-w-[60%] truncate font-mono-code text-[11px] text-muted"
                >
                  {idempotencyKey}
                </dd>
              </div>
            </dl>

            {submitError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{submitError}</span>
              </div>
            )}

            <div className="flex flex-col gap-2 sm:flex-row">
              <Button
                variant="secondary"
                size="lg"
                disabled={submitting}
                onClick={() => {
                  setStep("FORM");
                  setSubmitError(null);
                  setIdempotencyKey(null);
                }}
                className="sm:w-1/3"
              >
                {ui.transact.editDetails}
              </Button>
              <Button
                size="lg"
                disabled={submitting}
                onClick={handleConfirmSubmit}
                data-testid="confirm-txn-btn"
                className={`flex-1 ${TAB_THEME[tab].button}`}
              >
                {submitError && !submitting && <RefreshCw className="h-4 w-4" />}
                <span>
                  {submitting
                    ? ui.transact.submitting
                    : submitError
                      ? ui.transact.retryWithSameKey
                      : tab === "TRANSFER"
                        ? ui.transact.confirmTransferBtn
                        : tab === "DEPOSIT"
                          ? ui.transact.confirmDepositBtn
                          : ui.transact.confirmWithdrawBtn}
                </span>
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* STEP 3: SIMULATED RECEIPT */}
      {step === "RECEIPT" && receipt && (
        <Card className="animate-fade-up overflow-hidden" data-testid="txn-receipt">
          <div className="flex items-center justify-center gap-2 border-b border-amber-500/25 bg-amber-500/10 px-4 py-2 text-xs font-medium text-amber-800 dark:text-amber-300">
            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
            <span>{shared.common.simulatedBanner}</span>
          </div>
          <CardContent className="space-y-5 p-6">
            <div className="flex flex-col items-center text-center">
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500/15 text-credit">
                <CheckCircle2 className="h-6 w-6" />
              </div>
              <h2 className="text-lg font-bold text-fg">{ui.transact.receiptTitle}</h2>
              <p className="mt-0.5 text-xs text-muted">{ui.transact.receiptCompleted}</p>
              <div className="mt-4 text-3xl font-extrabold text-fg tabular-nums">
                {formatMoney(receipt.amount, receipt.currency_code, {
                  showSymbol: true,
                  showCode: true,
                })}
              </div>
              <Badge variant="credit" className="mt-2">
                {shared.transactionStatus[receipt.status]}
              </Badge>
            </div>

            <dl className="space-y-2.5 rounded-xl border border-line bg-elevated/50 p-4 text-xs">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted">{ui.transact.transactionId}</dt>
                <dd
                  data-testid="receipt-txn-id"
                  className="max-w-[60%] truncate font-mono-code text-fg"
                >
                  {receipt.id}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted">{ui.transact.category}</dt>
                <dd className="font-medium text-fg">{shared.category[receipt.category]}</dd>
              </div>
              {receipt.memo && (
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-muted">{ui.transact.memo}</dt>
                  <dd className="max-w-[60%] truncate font-medium text-fg">{receipt.memo}</dd>
                </div>
              )}
              <div className="flex items-center justify-between gap-2">
                <dt className="text-muted">{ui.transact.timestamp}</dt>
                <dd className="font-medium text-fg">
                  {formatTimestamp(receipt.completed_at ?? receipt.created_at, {
                    locale: language,
                    timezone: user?.timezone,
                    includeSeconds: true,
                  })}
                </dd>
              </div>
            </dl>

            <div className="flex flex-col gap-2 sm:flex-row">
              <Button variant="primary" size="lg" onClick={resetForNew} className="flex-1">
                {ui.transact.newTransaction}
              </Button>
              <Link to="/transactions" className="flex-1">
                <Button variant="secondary" size="lg" className="w-full">
                  {ui.transact.viewHistory}
                </Button>
              </Link>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
