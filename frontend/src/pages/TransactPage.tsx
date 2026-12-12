import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowUpRight,
  CalendarClock,
  CheckCircle2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  Star,
  Trash2,
  Wallet,
  X,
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
import { Modal } from "@/components/ui/Modal";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  ALL_CATEGORIES,
  maskAccountNumber,
  type TransactionCategory,
} from "@/lib/format";

type TransactTab = "TRANSFER" | "DEPOSIT" | "WITHDRAWAL";
type Step = "FORM" | "CONFIRM" | "RECEIPT";
type ScheduleMode = "IMMEDIATE" | "ONE_TIME" | "MONTHLY";
type LookupInfo = components["schemas"]["AccountLookupResponse"];
type TxnResp = components["schemas"]["TransactionResponse"];
type ScheduledResp = components["schemas"]["ScheduledTransferResponse"];

function defaultScheduledLocal(): string {
  const dt = new Date(Date.now() + 24 * 60 * 60 * 1000);
  dt.setMinutes(0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:00`;
}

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
  const { maskValue } = usePrivacy();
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
  const [lockedFxQuote, setLockedFxQuote] = useState<typeof fxQuoteQuery.data | null>(null);
  const [needsQuoteRefresh, setNeedsQuoteRefresh] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [enrollmentRequired, setEnrollmentRequired] = useState(false);
  const [stepUpModalOpen, setStepUpModalOpen] = useState(false);
  const [stepUpCode, setStepUpCode] = useState("");
  const [stepUpError, setStepUpError] = useState<string | null>(null);
  const [stepUpBusy, setStepUpBusy] = useState(false);
  const [favoriteNickname, setFavoriteNickname] = useState("");
  const [savingFavorite, setSavingFavorite] = useState(false);
  const [scheduleMode, setScheduleMode] = useState<ScheduleMode>("IMMEDIATE");
  const [scheduledAtInput, setScheduledAtInput] = useState<string>(() => defaultScheduledLocal());
  const [dayOfMonthInput, setDayOfMonthInput] = useState<string>("1");
  const [scheduledReceipt, setScheduledReceipt] = useState<ScheduledResp | null>(null);
  const [receipt, setReceipt] = useState<TxnResp | null>(null);

  const scheduledTransfersQuery = useQuery({
    queryKey: ["scheduled-transfers"],
    enabled: tab === "TRANSFER",
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/scheduled-transfers");
      if (error || !data) throw error ?? new Error("Failed to load scheduled transfers");
      return data;
    },
  });

  async function handleScheduledAction(id: string, action: "PAUSE" | "RESUME" | "CANCEL") {
    await apiClient.PATCH("/api/v1/scheduled-transfers/{schedule_id}", {
      params: { path: { schedule_id: id } },
      body: { action },
    });
    void queryClient.invalidateQueries({ queryKey: ["scheduled-transfers"] });
  }

  const beneficiariesQuery = useQuery({
    queryKey: ["beneficiaries"],
    enabled: tab === "TRANSFER",
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/beneficiaries");
      if (error || !data) throw error ?? new Error("Failed to load beneficiaries");
      return data;
    },
  });

  const savedBeneficiaries = beneficiariesQuery.data?.items ?? [];
  const isAlreadyFavorite = savedBeneficiaries.some(
    (b) => b.account_number === recipientNumber.trim(),
  );

  async function handleSaveFavorite() {
    if (
      lookupState.status !== "found" ||
      !lookupState.data.can_receive ||
      !favoriteNickname.trim() ||
      savingFavorite
    ) {
      return;
    }
    setSavingFavorite(true);
    try {
      const { error } = await apiClient.POST("/api/v1/beneficiaries", {
        body: {
          account_number: lookupState.data.account_number,
          nickname: favoriteNickname.trim(),
        },
      });
      if (!error) {
        setFavoriteNickname("");
        void queryClient.invalidateQueries({ queryKey: ["beneficiaries"] });
      }
    } finally {
      setSavingFavorite(false);
    }
  }

  async function handleDeleteFavorite(id: string) {
    await apiClient.DELETE("/api/v1/beneficiaries/{beneficiary_id}", {
      params: { path: { beneficiary_id: id } },
    });
    void queryClient.invalidateQueries({ queryKey: ["beneficiaries"] });
  }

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
    setScheduledReceipt(null);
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

  const isCrossCurrency =
    tab === "TRANSFER" &&
    lookupState.status === "found" &&
    lookupState.data.currency_code !== currency;

  const fxQuoteQuery = useQuery({
    queryKey: [
      "fx-quote",
      currency,
      lookupState.status === "found" ? lookupState.data.currency_code : null,
      amountValidation.valid ? amountValidation.normalized : null,
    ],
    enabled:
      isCrossCurrency &&
      lookupState.status === "found" &&
      amountValidation.valid,
    queryFn: async () => {
      if (lookupState.status !== "found" || !amountValidation.valid) return null;
      const { data, error } = await apiClient.GET("/api/v1/fx/quote", {
        params: {
          query: {
            from_currency: currency,
            to_currency: lookupState.data.currency_code,
            amount: amountValidation.normalized,
          },
        },
      });
      if (error || !data) throw error ?? new Error("Failed to fetch FX quote");
      return data;
    },
  });

  const parsedDayOfMonth = Number.parseInt(dayOfMonthInput, 10);
  const isScheduleValid =
    tab !== "TRANSFER" ||
    scheduleMode === "IMMEDIATE" ||
    (scheduleMode === "ONE_TIME"
      ? !Number.isNaN(new Date(scheduledAtInput).getTime()) &&
        new Date(scheduledAtInput).getTime() > Date.now()
      : Number.isInteger(parsedDayOfMonth) && parsedDayOfMonth >= 1 && parsedDayOfMonth <= 31);

  const canReview =
    selectedAccount !== null &&
    amountValidation.valid &&
    !isSameAccount &&
    isScheduleValid &&
    (!isCrossCurrency || scheduleMode !== "IMMEDIATE" || Boolean(fxQuoteQuery.data)) &&
    (tab !== "TRANSFER" ||
      (recipientNumber.trim().length >= 6 &&
        lookupState.status === "found" &&
        lookupState.data.can_receive));

  function handleReview(e: FormEvent) {
    e.preventDefault();
    if (!canReview) return;
    setSubmitError(null);
    setNeedsQuoteRefresh(false);
    setLockedFxQuote(isCrossCurrency ? (fxQuoteQuery.data ?? null) : null);
    // Lock a single Idempotency-Key UUID v4 for this confirmed action (FR-TXN-002)
    setIdempotencyKey(createIdempotencyKey());
    setStep("CONFIRM");
  }

  async function handleConfirmSubmit(overrideStepUpToken?: string) {
    if (!selectedAccount || !amountValidation.valid || !idempotencyKey || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    setEnrollmentRequired(false);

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
          const parsed = extractApiError(error, language);
          if (parsed.code === "IDEMPOTENCY_PAYLOAD_MISMATCH") {
            setIdempotencyKey(createIdempotencyKey());
          }
          setSubmitError(parsed.message);
          return;
        }
        setReceipt(data);
      } else if (tab === "WITHDRAWAL") {
        const { data, error } = await apiClient.POST("/api/v1/transactions/withdrawals", {
          params: {
            header: {
              "Idempotency-Key": idempotencyKey,
              ...(overrideStepUpToken ? { "X-Step-Up-Token": overrideStepUpToken } : {}),
            },
          },
          body: {
            source_account_id: selectedAccount.id,
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
        if (error || !data) {
          const parsed = extractApiError(error, language);
          if (parsed.code === "MFA_STEP_UP_REQUIRED") {
            setStepUpError(null);
            setStepUpModalOpen(true);
            return;
          }
          if (parsed.code === "MFA_ENROLLMENT_REQUIRED") {
            setEnrollmentRequired(true);
          }
          if (parsed.code === "IDEMPOTENCY_PAYLOAD_MISMATCH") {
            setIdempotencyKey(createIdempotencyKey());
          }
          setSubmitError(parsed.message);
          return;
        }
        setReceipt(data);
      } else if (scheduleMode !== "IMMEDIATE") {
        const scheduledIso =
          scheduleMode === "ONE_TIME" ? new Date(scheduledAtInput).toISOString() : null;
        const { data, error } = await apiClient.POST("/api/v1/scheduled-transfers", {
          params: {
            header: {
              "Idempotency-Key": idempotencyKey,
              ...(overrideStepUpToken ? { "X-Step-Up-Token": overrideStepUpToken } : {}),
            },
          },
          body: {
            source_account_id: selectedAccount.id,
            destination_account_number: recipientNumber.trim(),
            amount: normalizedAmount,
            currency_code: currency,
            category,
            schedule_type: scheduleMode,
            scheduled_at: scheduledIso,
            day_of_month: scheduleMode === "MONTHLY" ? parsedDayOfMonth : null,
            description: trimmedMemo,
          },
        });
        if (error || !data) {
          const parsed = extractApiError(error, language);
          if (parsed.code === "MFA_STEP_UP_REQUIRED") {
            setStepUpError(null);
            setStepUpModalOpen(true);
            return;
          }
          if (parsed.code === "MFA_ENROLLMENT_REQUIRED") {
            setEnrollmentRequired(true);
          }
          if (parsed.code === "IDEMPOTENCY_PAYLOAD_MISMATCH") {
            setIdempotencyKey(createIdempotencyKey());
          }
          setSubmitError(parsed.message);
          return;
        }
        setScheduledReceipt(data);
        setReceipt(null);
        setStep("FORM");
        setIdempotencyKey(null);
        setAmountInput("");
        setRecipientNumber("");
        setLookupState({ status: "idle" });
        setScheduleMode("IMMEDIATE");
        setMemo("");
        void queryClient.invalidateQueries({ queryKey: ["scheduled-transfers"] });
        return;
      } else {
        let activeKey = idempotencyKey;
        let activeQuote = lockedFxQuote;
        if (needsQuoteRefresh && isCrossCurrency) {
          const refreshed = await fxQuoteQuery.refetch();
          if (refreshed.data) {
            activeQuote = refreshed.data;
            setLockedFxQuote(refreshed.data);
          }
          activeKey = createIdempotencyKey();
          setIdempotencyKey(activeKey);
          setNeedsQuoteRefresh(false);
        }
        const { data, error } = await apiClient.POST("/api/v1/transactions/transfers", {
          params: {
            header: {
              "Idempotency-Key": activeKey,
              ...(overrideStepUpToken ? { "X-Step-Up-Token": overrideStepUpToken } : {}),
            },
          },
          body: {
            source_account_id: selectedAccount.id,
            destination_account_number: recipientNumber.trim(),
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
            ...(isCrossCurrency && activeQuote
              ? { expected_rate: activeQuote.effective_rate }
              : {}),
          },
        });
        if (error || !data) {
          const parsed = extractApiError(error, language);
          if (parsed.code === "MFA_STEP_UP_REQUIRED") {
            setStepUpError(null);
            setStepUpModalOpen(true);
            return;
          }
          if (parsed.code === "MFA_ENROLLMENT_REQUIRED") {
            setEnrollmentRequired(true);
          }
          if (parsed.code === "FX_RATE_SLIPPAGE") {
            setNeedsQuoteRefresh(true);
          }
          if (parsed.code === "IDEMPOTENCY_PAYLOAD_MISMATCH") {
            setIdempotencyKey(createIdempotencyKey());
            if (isCrossCurrency) {
              setNeedsQuoteRefresh(true);
            }
          }
          setSubmitError(parsed.message);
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

  async function handleStepUpVerify(e: FormEvent) {
    e.preventDefault();
    if (!amountValidation.valid || !stepUpCode.trim() || stepUpBusy || tab === "DEPOSIT") return;
    setStepUpBusy(true);
    setStepUpError(null);
    try {
      const { data, error } = await apiClient.POST("/api/v1/auth/mfa/step-up", {
        body: {
          code: stepUpCode.trim(),
          action:
            tab === "WITHDRAWAL"
              ? "WITHDRAWAL"
              : scheduleMode !== "IMMEDIATE"
                ? "SCHEDULED_TRANSFER"
                : "TRANSFER",
          amount: amountValidation.normalized,
          currency_code: currency,
        },
      });
      if (error || !data) {
        setStepUpError(extractApiError(error, language).message);
        return;
      }
      setStepUpModalOpen(false);
      setStepUpCode("");
      await handleConfirmSubmit(data.step_up_token);
    } finally {
      setStepUpBusy(false);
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
    setScheduledReceipt(null);
    setScheduleMode("IMMEDIATE");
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
                      {maskValue(formatMoney(acc.available_balance, acc.currency_code))})
                    </option>
                  ))}
                </Select>
              </div>

              {/* Recipient Lookup for Transfer */}
              {tab === "TRANSFER" && (
                <div>
                  {savedBeneficiaries.length > 0 && (
                    <div className="mb-3">
                      <FieldLabel>{ui.transact.favoritesLabel}</FieldLabel>
                      <div className="flex flex-wrap gap-1.5">
                        {savedBeneficiaries.map((ben) => {
                          const selected = recipientNumber.trim() === ben.account_number;
                          return (
                            <div
                              key={ben.id}
                              data-testid="saved-favorite-chip"
                              className={`inline-flex items-center gap-1 rounded-full border pl-2.5 pr-1 py-1 text-xs transition-colors ${
                                selected
                                  ? "border-accent bg-accent/15 text-fg font-semibold"
                                  : "border-line bg-elevated text-muted hover:text-fg"
                              }`}
                            >
                              <button
                                type="button"
                                onClick={() => setRecipientNumber(ben.account_number)}
                                className="flex cursor-pointer items-center gap-1"
                              >
                                <Star className="h-3 w-3 text-amber-400" />
                                <span>{ben.nickname}</span>
                                <span className="text-[10px] opacity-75">
                                  ({ben.currency_code} · {maskAccountNumber(ben.account_number)})
                                </span>
                              </button>
                              <button
                                type="button"
                                aria-label={`Remove ${ben.nickname}`}
                                onClick={() => void handleDeleteFavorite(ben.id)}
                                className="cursor-pointer rounded-full p-0.5 text-muted hover:text-debit"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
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
                          variant={lookupState.data.can_receive ? "credit" : "debit"}
                        >
                          {lookupState.data.currency_code}
                        </Badge>
                        <span className="font-semibold text-fg">
                          {lookupState.data.recipient_display_name}
                        </span>
                        {isCrossCurrency && (
                          <Badge variant="info">{ui.transact.fxConversionBadge}</Badge>
                        )}
                        {!lookupState.data.can_receive && (
                          <span className="text-debit">{ui.transact.recipientCannotReceive}</span>
                        )}
                      </div>
                    )}
                    {!isSameAccount &&
                      lookupState.status === "found" &&
                      lookupState.data.can_receive &&
                      !isAlreadyFavorite && (
                        <div className="mt-2 flex items-center gap-2">
                          <Input
                            data-testid="favorite-nickname-input"
                            value={favoriteNickname}
                            onChange={(e) => setFavoriteNickname(e.target.value)}
                            placeholder={ui.transact.favoriteNicknamePlaceholder}
                            maxLength={80}
                            className="h-8 text-xs"
                          />
                          <Button
                            type="button"
                            data-testid="save-favorite-btn"
                            variant="secondary"
                            size="sm"
                            disabled={!favoriteNickname.trim() || savingFavorite}
                            onClick={() => void handleSaveFavorite()}
                          >
                            <Star className="h-3.5 w-3.5 text-amber-400" />
                            <span>{ui.transact.saveFavoriteBtn}</span>
                          </Button>
                        </div>
                      )}
                    {isCrossCurrency && amountValidation.valid && (
                      <div
                        data-testid="fx-quote-banner"
                        className="mt-2 rounded-xl border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs"
                      >
                        {fxQuoteQuery.isLoading ? (
                          <span className="text-muted">{ui.transact.fxLoadingQuote}</span>
                        ) : fxQuoteQuery.data ? (
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-muted">
                              {ui.transact.fxRateLabel}: 1 {fxQuoteQuery.data.from_currency} ={" "}
                              {fxQuoteQuery.data.effective_rate} {fxQuoteQuery.data.to_currency}
                            </span>
                            <span className="font-bold text-fg">
                              {ui.transact.fxRecipientReceives}:{" "}
                              {formatMoney(
                                fxQuoteQuery.data.destination_amount,
                                fxQuoteQuery.data.to_currency,
                                { showSymbol: true, showCode: true },
                              )}
                            </span>
                          </div>
                        ) : null}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Schedule / Timing Selector (Transfers only) */}
              {tab === "TRANSFER" && (
                <div className="space-y-3 rounded-xl border border-line bg-elevated/40 p-3.5">
                  <FieldLabel>{ui.transact.scheduleModeLabel}</FieldLabel>
                  <div className="grid grid-cols-3 gap-1.5">
                    {(
                      [
                        { id: "IMMEDIATE", label: ui.transact.scheduleImmediate },
                        { id: "ONE_TIME", label: ui.transact.scheduleOneTime },
                        { id: "MONTHLY", label: ui.transact.scheduleMonthly },
                      ] as const
                    ).map((opt) => {
                      const active = scheduleMode === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          data-testid={`schedule-mode-${opt.id}`}
                          onClick={() => setScheduleMode(opt.id)}
                          className={`cursor-pointer rounded-lg border px-2 py-2 text-xs font-semibold transition-colors ${
                            active
                              ? TAB_THEME.TRANSFER.pillActive
                              : "border-line bg-surface text-muted hover:text-fg"
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                  {scheduleMode === "ONE_TIME" && (
                    <div>
                      <FieldLabel htmlFor="scheduled-at">{ui.transact.scheduledAtLabel}</FieldLabel>
                      <Input
                        id="scheduled-at"
                        type="datetime-local"
                        value={scheduledAtInput}
                        onChange={(e) => setScheduledAtInput(e.target.value)}
                      />
                    </div>
                  )}
                  {scheduleMode === "MONTHLY" && (
                    <div>
                      <FieldLabel htmlFor="day-of-month">{ui.transact.dayOfMonthLabel}</FieldLabel>
                      <Input
                        id="day-of-month"
                        type="number"
                        min={1}
                        max={31}
                        value={dayOfMonthInput}
                        onChange={(e) => setDayOfMonthInput(e.target.value)}
                      />
                    </div>
                  )}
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
              {tab === "TRANSFER" && isCrossCurrency && (lockedFxQuote ?? fxQuoteQuery.data) && (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-muted">{ui.transact.fxRateLabel}</dt>
                    <dd className="font-medium text-fg">
                      1 {(lockedFxQuote ?? fxQuoteQuery.data)!.from_currency} ={" "}
                      {(lockedFxQuote ?? fxQuoteQuery.data)!.effective_rate}{" "}
                      {(lockedFxQuote ?? fxQuoteQuery.data)!.to_currency}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-muted">{ui.transact.fxRecipientReceives}</dt>
                    <dd className="font-bold text-credit">
                      {formatMoney(
                        (lockedFxQuote ?? fxQuoteQuery.data)!.destination_amount,
                        (lockedFxQuote ?? fxQuoteQuery.data)!.to_currency,
                        { showSymbol: true, showCode: true },
                      )}
                    </dd>
                  </div>
                </>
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
                className="space-y-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
              >
                <div className="flex items-start gap-2">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{submitError}</span>
                </div>
                {enrollmentRequired && (
                  <Link to="/profile" className="inline-block font-semibold underline">
                    {ui.transact.goToProfileMfa}
                  </Link>
                )}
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
                  setEnrollmentRequired(false);
                  setNeedsQuoteRefresh(false);
                  setLockedFxQuote(null);
                  setIdempotencyKey(null);
                }}
                className="sm:w-1/3"
              >
                {ui.transact.editDetails}
              </Button>
              <Button
                size="lg"
                disabled={submitting}
                onClick={() => void handleConfirmSubmit()}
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
                        ? scheduleMode !== "IMMEDIATE"
                          ? ui.transact.confirmScheduleBtn
                          : ui.transact.confirmTransferBtn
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
              {receipt.destination_amount && receipt.destination_currency_code && (
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-muted">{ui.transact.fxRecipientReceives}</dt>
                  <dd className="font-bold text-credit">
                    {formatMoney(receipt.destination_amount, receipt.destination_currency_code, {
                      showSymbol: true,
                      showCode: true,
                    })}{" "}
                    {receipt.exchange_rate_applied ? `(@ ${receipt.exchange_rate_applied})` : ""}
                  </dd>
                </div>
              )}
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
      {tab === "TRANSFER" && step === "FORM" && (
        <Card>
          <CardContent className="space-y-3.5 p-5">
            <div className="flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-sky-500" />
              <h2 className="text-sm font-bold text-fg">{ui.transact.scheduledListTitle}</h2>
            </div>
            {scheduledReceipt && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>
                  {ui.transact.scheduledSuccessTitle}: {scheduledReceipt.amount}{" "}
                  {scheduledReceipt.currency_code} →{" "}
                  {maskAccountNumber(scheduledReceipt.destination_account_number)}
                </span>
              </div>
            )}
            {(scheduledTransfersQuery.data?.items ?? []).length === 0 ? (
              <p className="text-xs text-muted">—</p>
            ) : (
              <div className="space-y-2.5">
                {(scheduledTransfersQuery.data?.items ?? []).map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-elevated/40 p-3 text-xs"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold text-fg tabular-nums">
                          {formatMoney(item.amount, item.currency_code, {
                            showSymbol: true,
                            showCode: true,
                          })}
                        </span>
                        <span className="font-mono-code text-muted">
                          → {maskAccountNumber(item.destination_account_number)}
                        </span>
                        <Badge
                          variant={
                            item.status === "ACTIVE" || item.status === "COMPLETED"
                              ? "credit"
                              : item.status === "PAUSED"
                                ? "warn"
                                : "neutral"
                          }
                        >
                          {item.status}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-muted">
                        {item.schedule_type === "MONTHLY"
                          ? `${ui.transact.scheduleMonthlyDay} ${item.day_of_month}`
                          : ui.transact.scheduleOneTimeBadge}{" "}
                        · {ui.transact.scheduledNextRun}:{" "}
                        {formatTimestamp(item.next_run_at, {
                          locale: language,
                          timezone: user?.timezone,
                        })}
                      </div>
                      {item.last_error && (
                        <div className="text-[11px] text-rose-500">{item.last_error}</div>
                      )}
                    </div>
                    {(item.status === "ACTIVE" || item.status === "PAUSED") && (
                      <div className="flex items-center gap-1.5">
                        {item.status === "ACTIVE" ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => void handleScheduledAction(item.id, "PAUSE")}
                          >
                            <Pause className="h-3 w-3" />
                            <span>{ui.transact.schedulePause}</span>
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => void handleScheduledAction(item.id, "RESUME")}
                          >
                            <Play className="h-3 w-3" />
                            <span>{ui.transact.scheduleResume}</span>
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void handleScheduledAction(item.id, "CANCEL")}
                          aria-label={ui.transact.scheduleCancel}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}
      {/* Step-Up MFA Verification Modal */}
      <Modal
        open={stepUpModalOpen}
        onClose={() => {
          if (!stepUpBusy) setStepUpModalOpen(false);
        }}
        title={ui.transact.stepUpTitle}
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleStepUpVerify} className="space-y-4">
          <p className="text-xs text-muted">{ui.transact.stepUpSubtitle}</p>
          {stepUpError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
            >
              {stepUpError}
            </div>
          )}
          <div>
            <FieldLabel htmlFor="step-up-code">{ui.transact.stepUpCodeLabel}</FieldLabel>
            <Input
              id="step-up-code"
              value={stepUpCode}
              onChange={(e) => setStepUpCode(e.target.value)}
              placeholder="123456"
              maxLength={16}
              autoFocus
              required
            />
          </div>
          <Button type="submit" size="lg" disabled={stepUpBusy} className="w-full">
            {stepUpBusy ? ui.transact.stepUpVerifying : ui.transact.stepUpVerifyBtn}
          </Button>
        </form>
      </Modal>
    </div>
  );
}
