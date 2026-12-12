import { useEffect, useMemo, useRef, useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  Pause,
  Play,
  RefreshCw,
  Star,
  Trash2,
  X,
} from "lucide-react-native";
import {
  formatMoney,
  formatTimestamp,
  validateAmountString,
  type CurrencyCode,
} from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { apiClient, extractApiError } from "@/api/client";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { Badge, Button, Card, EmptyState, FieldLabel, Input, SheetModal, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import { useIdempotentTransaction } from "@/features/transact/idempotency";
import { ALL_CATEGORIES, maskAccountNumber, type TransactionCategory } from "@/lib/format";

type TransactTab = "TRANSFER" | "DEPOSIT" | "WITHDRAWAL";
type Step = "FORM" | "CONFIRM" | "RECEIPT";
type ScheduleMode = "IMMEDIATE" | "ONE_TIME" | "MONTHLY";
type LookupInfo = components["schemas"]["AccountLookupResponse"];
type TxnResp = components["schemas"]["TransactionResponse"];
type ScheduledResp = components["schemas"]["ScheduledTransferResponse"];
type FxQuoteResp = components["schemas"]["FxQuoteResponse"];

function defaultScheduledLocal(): string {
  const dt = new Date(Date.now() + 24 * 60 * 60 * 1000);
  dt.setMinutes(0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:00`;
}

function parseTab(raw?: string): TransactTab {
  if (raw === "DEPOSIT" || raw === "WITHDRAWAL" || raw === "TRANSFER") return raw;
  return "TRANSFER";
}

export default function TransactScreen() {
  const params = useLocalSearchParams<{ tab?: string; currency?: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();
  void user;

  const [tab, setTab] = useState<TransactTab>(() => parseTab(params.tab));
  const [step, setStep] = useState<Step>("FORM");
  const [selectedAccountId, setSelectedAccountId] = useState("");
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
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [lastErrorCode, setLastErrorCode] = useState<string | null>(null);
  const [lockedFxQuote, setLockedFxQuote] = useState<FxQuoteResp | null>(null);
  const appliedCurrencyParamRef = useRef<string | undefined>(undefined);
  const [enrollmentRequired, setEnrollmentRequired] = useState(false);
  const [stepUpVisible, setStepUpVisible] = useState(false);
  const [stepUpCode, setStepUpCode] = useState("");
  const [stepUpError, setStepUpError] = useState<string | null>(null);
  const [stepUpBusy, setStepUpBusy] = useState(false);
  const [favoriteNickname, setFavoriteNickname] = useState("");
  const [savingFavorite, setSavingFavorite] = useState(false);
  const [scheduleMode, setScheduleMode] = useState<ScheduleMode>("IMMEDIATE");
  const [scheduledAtInput, setScheduledAtInput] = useState(() => defaultScheduledLocal());
  const [dayOfMonthInput, setDayOfMonthInput] = useState("1");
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

  const idem = useIdempotentTransaction();

  useEffect(() => {
    if (params.tab) {
      const next = parseTab(params.tab);
      setTab(next);
      setStep("FORM");
      idem.invalidate();
      setSubmitError(null);
      setReceipt(null);
      setCategory(next === "TRANSFER" ? "TRANSFER" : next === "DEPOSIT" ? "SALARY" : "FOOD");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.tab]);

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
    return tab === "DEPOSIT"
      ? list.filter((a) => a.status !== "CLOSED")
      : list.filter((a) => a.status === "ACTIVE");
  }, [accountsQuery.data, tab]);

  useEffect(() => {
    if (eligibleAccounts.length === 0) return;
    const currencyChanged = Boolean(params.currency && params.currency !== appliedCurrencyParamRef.current);
    if (currencyChanged || !eligibleAccounts.some((a) => a.id === selectedAccountId)) {
      const preferred = params.currency
        ? eligibleAccounts.find((a) => a.currency_code === params.currency)
        : undefined;
      if (preferred || !eligibleAccounts.some((a) => a.id === selectedAccountId)) {
        setSelectedAccountId((preferred ?? eligibleAccounts[0])!.id);
      }
      appliedCurrencyParamRef.current = params.currency;
    }
  }, [eligibleAccounts, selectedAccountId, params.currency]);

  const selectedAccount = eligibleAccounts.find((a) => a.id === selectedAccountId) ?? null;
  const currency: CurrencyCode = selectedAccount?.currency_code ?? "THB";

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
    const timer = setTimeout(async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/lookup", {
        params: { query: { account_number: cleaned } },
      });
      if (cancelled) return;
      setLookupState(error || !data ? { status: "not_found" } : { status: "found", data });
    }, 300);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [recipientNumber, tab]);

  const amountValidation = useMemo(
    () => validateAmountString(amountInput, currency),
    [amountInput, currency],
  );

  const amountError = useMemo(() => {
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
    enabled: isCrossCurrency && lookupState.status === "found" && amountValidation.valid,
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

  function buildFingerprint(
    accountId: string,
    normalizedAmount: string,
    expectedRate: string | null,
  ): string {
    return JSON.stringify({
      tab,
      accountId,
      recipient: tab === "TRANSFER" ? recipientNumber.trim() : null,
      amount: normalizedAmount,
      currency,
      category,
      memo: memo.trim(),
      scheduleMode: tab === "TRANSFER" ? scheduleMode : "IMMEDIATE",
      scheduledAt: tab === "TRANSFER" && scheduleMode === "ONE_TIME" ? scheduledAtInput : null,
      dayOfMonth: tab === "TRANSFER" && scheduleMode === "MONTHLY" ? dayOfMonthInput : null,
      expectedRate,
    });
  }

  function switchTab(next: TransactTab) {
    setTab(next);
    setStep("FORM");
    idem.invalidate();
    setLockedFxQuote(null);
    setLastErrorCode(null);
    setSubmitError(null);
    setReceipt(null);
    setScheduledReceipt(null);
    setCategory(next === "TRANSFER" ? "TRANSFER" : next === "DEPOSIT" ? "SALARY" : "FOOD");
  }

  function handleReview() {
    if (!canReview || !selectedAccount || !amountValidation.valid) return;
    setSubmitError(null);
    setLastErrorCode(null);
    const quoteSnapshot =
      tab === "TRANSFER" && scheduleMode === "IMMEDIATE" && isCrossCurrency
        ? (fxQuoteQuery.data ?? null)
        : null;
    setLockedFxQuote(quoteSnapshot);
    idem.lockForConfirm(
      buildFingerprint(
        selectedAccount.id,
        amountValidation.normalized,
        quoteSnapshot?.effective_rate ?? null,
      ),
    );
    setStep("CONFIRM");
  }

  async function handleRefreshQuoteAndRetry() {
    if (!selectedAccount || !amountValidation.valid) return;
    const refreshed = await fxQuoteQuery.refetch();
    const freshQuote = refreshed.data ?? null;
    if (!freshQuote) return;
    setLockedFxQuote(freshQuote);
    setSubmitError(null);
    setLastErrorCode(null);
    idem.invalidate();
    idem.lockForConfirm(
      buildFingerprint(selectedAccount.id, amountValidation.normalized, freshQuote.effective_rate),
    );
  }

  async function handleConfirmSubmit(overrideStepUpToken?: string) {
    if (!selectedAccount || !amountValidation.valid) return;
    const key = idem.beginSubmit();
    if (!key) return;

    setSubmitError(null);
    setLastErrorCode(null);
    setEnrollmentRequired(false);
    try {
      const normalizedAmount = amountValidation.normalized;
      const trimmedMemo = memo.trim() || null;

      if (tab === "TRANSFER" && scheduleMode !== "IMMEDIATE") {
        const scheduledIso =
          scheduleMode === "ONE_TIME" ? new Date(scheduledAtInput).toISOString() : null;
        const schedResult = await apiClient.POST("/api/v1/scheduled-transfers", {
          params: {
            header: {
              "Idempotency-Key": key,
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
        if (schedResult.error || !schedResult.data) {
          const parsed = extractApiError(schedResult.error, language);
          const { keyRetained } = idem.completeFailure(parsed.code);
          if (parsed.code === "MFA_STEP_UP_REQUIRED") {
            setStepUpError(null);
            setStepUpVisible(true);
            return;
          }
          if (parsed.code === "MFA_ENROLLMENT_REQUIRED") {
            setEnrollmentRequired(true);
          }
          setLastErrorCode(parsed.code ?? null);
          setSubmitError(parsed.message);
          if (!keyRetained && parsed.code !== "IDEMPOTENCY_PAYLOAD_MISMATCH") {
            setStep("FORM");
          }
          return;
        }
        idem.completeSuccess();
        setScheduledReceipt(schedResult.data);
        setReceipt(null);
        setLockedFxQuote(null);
        setStep("FORM");
        setAmountInput("");
        setMemo("");
        void queryClient.invalidateQueries({ queryKey: ["scheduled-transfers"] });
        return;
      }

      let result: { data?: TxnResp; error?: unknown };
      if (tab === "DEPOSIT") {
        result = await apiClient.POST("/api/v1/transactions/deposits", {
          params: { header: { "Idempotency-Key": key } },
          body: {
            destination_account_id: selectedAccount.id,
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
      } else if (tab === "WITHDRAWAL") {
        result = await apiClient.POST("/api/v1/transactions/withdrawals", {
          params: {
            header: {
              "Idempotency-Key": key,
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
      } else {
        result = await apiClient.POST("/api/v1/transactions/transfers", {
          params: {
            header: {
              "Idempotency-Key": key,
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
            ...(lockedFxQuote ? { expected_rate: lockedFxQuote.effective_rate } : {}),
          },
        });
      }

      if (result.error || !result.data) {
        const parsed = extractApiError(result.error, language);
        const { keyRetained } = idem.completeFailure(parsed.code);
        if (parsed.code === "MFA_STEP_UP_REQUIRED") {
          setStepUpError(null);
          setStepUpVisible(true);
          return;
        }
        if (parsed.code === "MFA_ENROLLMENT_REQUIRED") {
          setEnrollmentRequired(true);
        }
        setLastErrorCode(parsed.code ?? null);
        setSubmitError(parsed.message);
        if (!keyRetained && parsed.code !== "FX_RATE_SLIPPAGE") {
          setStep("FORM");
        }
        return;
      }

      idem.completeSuccess();
      setLockedFxQuote(null);
      setReceipt(result.data);
      setStep("RECEIPT");
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["transactions"] });
      void queryClient.invalidateQueries({ queryKey: ["account-detail"] });
    } catch (err) {
      const parsed = extractApiError(err, language);
      idem.completeFailure(parsed.code);
      setSubmitError(parsed.message);
    }
  }

  async function handleStepUpVerify() {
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
      setStepUpVisible(false);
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
    setSubmitError(null);
    setReceipt(null);
    idem.invalidate();
  }

  return (
    <ScrollView className="flex-1 bg-canvas" contentContainerClassName="gap-4 p-4 pb-8">
      {/* Segmented Tab Switcher */}
      <View className="flex-row rounded-xl border border-line bg-surface p-1">
        {(["TRANSFER", "DEPOSIT", "WITHDRAWAL"] as const).map((t) => {
          const active = tab === t;
          return (
            <Pressable
              key={t}
              testID={`transact-tab-${t}`}
              onPress={() => switchTab(t)}
              className={`flex-1 items-center rounded-lg py-2 ${active ? "bg-accent" : "bg-transparent"}`}
            >
              <Text className={`text-xs font-bold ${active ? "text-accent-fg" : "text-muted"}`}>
                {shared.transactionType[t]}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {eligibleAccounts.length === 0 && !accountsQuery.isLoading ? (
        <EmptyState title={ui.transact.noEligibleAccounts} />
      ) : step === "FORM" ? (
        <Card className="gap-4">
          {/* Eligible Account Picker */}
          <View>
            <FieldLabel>
              {tab === "DEPOSIT" ? ui.transact.destinationAccount : ui.transact.sourceAccount}
            </FieldLabel>
            <View className="gap-2">
              {eligibleAccounts.map((acc) => {
                const selected = acc.id === selectedAccountId;
                return (
                  <Pressable
                    key={acc.id}
                    testID={`select-account-${acc.currency_code}`}
                    onPress={() => setSelectedAccountId(acc.id)}
                    className={`flex-row items-center justify-between rounded-xl border p-3 ${
                      selected ? "border-accent bg-accent/10" : "border-line bg-elevated"
                    }`}
                  >
                    <View>
                      <Text className="text-xs font-bold text-fg">
                        {acc.currency_code} · {maskAccountNumber(acc.account_number)}
                      </Text>
                      <Text className="mt-0.5 text-[11px] text-muted">
                        {shared.accountStatus[acc.status]}
                      </Text>
                    </View>
                    <Text className="text-xs font-bold text-fg">
                      {maskValue(
                        formatMoney(acc.available_balance ?? acc.ledger_balance, acc.currency_code),
                      )}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          {/* Recipient Account Number (Transfer only) */}
          {tab === "TRANSFER" ? (
            <View>
              {savedBeneficiaries.length > 0 ? (
                <View className="mb-3">
                  <FieldLabel>{ui.transact.favoritesLabel}</FieldLabel>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false}>
                    <View className="flex-row gap-2">
                      {savedBeneficiaries.map((ben) => {
                        const selected = recipientNumber.trim() === ben.account_number;
                        return (
                          <View
                            key={ben.id}
                            className={`flex-row items-center gap-1.5 rounded-full border pl-3 pr-1.5 py-1.5 ${
                              selected ? "border-accent bg-accent/15" : "border-line bg-elevated"
                            }`}
                          >
                            <Pressable
                              onPress={() => setRecipientNumber(ben.account_number)}
                              className="flex-row items-center gap-1"
                            >
                              <Star size={12} color="#f59e0b" />
                              <Text className="text-xs font-semibold text-fg">{ben.nickname}</Text>
                              <Text className="text-[10px] text-muted">
                                ({ben.currency_code} · {maskAccountNumber(ben.account_number)})
                              </Text>
                            </Pressable>
                            <Pressable
                              onPress={() => void handleDeleteFavorite(ben.id)}
                              accessibilityRole="button"
                              className="p-0.5"
                            >
                              <X size={12} color="#64748b" />
                            </Pressable>
                          </View>
                        );
                      })}
                    </View>
                  </ScrollView>
                </View>
              ) : null}
              <FieldLabel>{ui.transact.recipientAccountNumber}</FieldLabel>
              <Input
                testID="recipient-account-input"
                value={recipientNumber}
                onChangeText={setRecipientNumber}
                placeholder={ui.transact.recipientPlaceholder}
                autoCapitalize="none"
                hasError={isSameAccount || lookupState.status === "not_found"}
              />
              {isSameAccount ? (
                <Text className="mt-1 text-xs text-rose-500">{ui.transact.sameAccountError}</Text>
              ) : lookupState.status === "found" ? (
                <View className="mt-1.5 gap-1">
                  <Text
                    className={`text-xs ${lookupState.data.can_receive ? "text-emerald-500" : "text-rose-500"}`}
                  >
                    {lookupState.data.can_receive
                      ? `${ui.transact.recipientFound}: ${lookupState.data.recipient_display_name} (${lookupState.data.currency_code})`
                      : ui.transact.recipientCannotReceive}
                  </Text>
                  {isCrossCurrency && amountValidation.valid ? (
                    <View className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-2.5">
                      {fxQuoteQuery.isLoading ? (
                        <Text className="text-xs text-muted">{ui.transact.fxLoadingQuote}</Text>
                      ) : fxQuoteQuery.data ? (
                        <Text className="text-xs font-semibold text-fg">
                          {ui.transact.fxConversionBadge}: 1 {fxQuoteQuery.data.from_currency} ={" "}
                          {fxQuoteQuery.data.effective_rate} {fxQuoteQuery.data.to_currency} →{" "}
                          {formatMoney(
                            fxQuoteQuery.data.destination_amount,
                            fxQuoteQuery.data.to_currency,
                            { showSymbol: true, showCode: true },
                          )}
                        </Text>
                      ) : null}
                    </View>
                  ) : null}
                  {!isSameAccount && lookupState.data.can_receive && !isAlreadyFavorite ? (
                    <View className="mt-1 flex-row items-center gap-2">
                      <Input
                        value={favoriteNickname}
                        onChangeText={setFavoriteNickname}
                        placeholder={ui.transact.favoriteNicknamePlaceholder}
                        maxLength={80}
                        className="flex-1 py-2 text-xs"
                      />
                      <Button
                        variant="secondary"
                        size="sm"
                        loading={savingFavorite}
                        disabled={!favoriteNickname.trim() || savingFavorite}
                        onPress={() => void handleSaveFavorite()}
                      >
                        <Star size={12} color="#f59e0b" />
                        <Text>{ui.transact.saveFavoriteBtn}</Text>
                      </Button>
                    </View>
                  ) : null}
                </View>
              ) : lookupState.status === "not_found" ? (
                <Text className="mt-1 text-xs text-rose-500">{ui.transact.recipientNotFound}</Text>
              ) : null}
            </View>
          ) : null}

          {/* Amount */}
          <View>
            <FieldLabel>
              {ui.transact.amount} ({currency})
            </FieldLabel>
            <Input
              testID="transact-amount-input"
              value={amountInput}
              onChangeText={setAmountInput}
              keyboardType="decimal-pad"
              placeholder={currency === "LAK" ? "100000" : "250.00"}
              hasError={Boolean(amountError)}
            />
            {amountError ? (
              <Text testID="amount-error-text" className="mt-1 text-xs text-rose-500">
                {amountError}
              </Text>
            ) : null}
          </View>

          {/* Execution Timing (Transfers only) */}
          {tab === "TRANSFER" ? (
            <View className="gap-2 rounded-xl border border-line bg-elevated/40 p-3">
              <FieldLabel>{ui.transact.scheduleModeLabel}</FieldLabel>
              <View className="flex-row gap-1.5">
                {(
                  [
                    { id: "IMMEDIATE", label: ui.transact.scheduleImmediate },
                    { id: "ONE_TIME", label: ui.transact.scheduleOneTime },
                    { id: "MONTHLY", label: ui.transact.scheduleMonthly },
                  ] as const
                ).map((opt) => {
                  const active = scheduleMode === opt.id;
                  return (
                    <Pressable
                      key={opt.id}
                      onPress={() => setScheduleMode(opt.id)}
                      className={`flex-1 items-center rounded-lg border py-2 ${
                        active ? "border-accent bg-accent" : "border-line bg-surface"
                      }`}
                    >
                      <Text
                        className={`text-xs font-semibold ${active ? "text-accent-fg" : "text-muted"}`}
                      >
                        {opt.label}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
              {scheduleMode === "ONE_TIME" ? (
                <View>
                  <FieldLabel>{ui.transact.scheduledAtLabel}</FieldLabel>
                  <Input
                    value={scheduledAtInput}
                    onChangeText={setScheduledAtInput}
                    placeholder="2026-12-31T09:00"
                    autoCapitalize="none"
                  />
                </View>
              ) : null}
              {scheduleMode === "MONTHLY" ? (
                <View>
                  <FieldLabel>{ui.transact.dayOfMonthLabel}</FieldLabel>
                  <Input
                    value={dayOfMonthInput}
                    onChangeText={setDayOfMonthInput}
                    keyboardType="number-pad"
                    placeholder="1"
                    maxLength={2}
                  />
                </View>
              ) : null}
            </View>
          ) : null}

          {/* Category Chips */}
          <View>
            <FieldLabel>{ui.transact.category}</FieldLabel>
            <View className="flex-row flex-wrap gap-2">
              {ALL_CATEGORIES.map((cat) => {
                const active = category === cat;
                return (
                  <Pressable
                    key={cat}
                    onPress={() => setCategory(cat)}
                    className={`rounded-full border px-3 py-1.5 ${
                      active ? "border-accent bg-accent" : "border-line bg-elevated"
                    }`}
                  >
                    <Text
                      className={`text-xs font-semibold ${active ? "text-accent-fg" : "text-muted"}`}
                    >
                      {shared.category[cat]}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          {/* Memo */}
          <View>
            <FieldLabel>{ui.transact.memo}</FieldLabel>
            <Input
              value={memo}
              onChangeText={setMemo}
              maxLength={100}
              placeholder={ui.transact.memoPlaceholder}
            />
          </View>

          <Button testID="review-transact-btn" disabled={!canReview} onPress={handleReview}>
            {ui.transact.review}
          </Button>
        </Card>
      ) : step === "CONFIRM" && selectedAccount && amountValidation.valid ? (
        <Card className="gap-4">
          <View>
            <Text className="text-base font-bold text-fg">{ui.transact.confirmTitle}</Text>
            <Text className="mt-1 text-xs text-muted">{ui.transact.confirmSubtitle}</Text>
          </View>

          <View className="gap-2 rounded-xl border border-line bg-elevated p-3.5">
            <Text className="text-xs text-muted">
              {shared.transactionType[tab]} · {shared.category[category]}
            </Text>
            <Text className="text-2xl font-extrabold text-fg">
              {formatMoney(amountValidation.normalized, currency, {
                showSymbol: true,
                showCode: true,
              })}
            </Text>
            <Text className="text-xs text-muted">
              {tab === "DEPOSIT" ? ui.transact.destinationAccount : ui.transact.sourceAccount}:{" "}
              {maskAccountNumber(selectedAccount.account_number)}
            </Text>
            {tab === "TRANSFER" ? (
              <Text className="text-xs text-muted">
                {ui.transact.recipientAccountNumber}: {recipientNumber.trim()}
              </Text>
            ) : null}
            {tab === "TRANSFER" && lockedFxQuote ? (
              <Text className="text-xs font-semibold text-emerald-500">
                {ui.transact.fxRecipientReceives}:{" "}
                {formatMoney(
                  lockedFxQuote.destination_amount,
                  lockedFxQuote.to_currency,
                  { showSymbol: true, showCode: true },
                )}{" "}
                (1 {lockedFxQuote.from_currency} = {lockedFxQuote.effective_rate}{" "}
                {lockedFxQuote.to_currency})
              </Text>
            ) : null}
            <Text testID="locked-idempotency-key" className="mt-1 text-[11px] text-muted">
              {ui.transact.idempotencyKeyLabel}: {idem.idempotencyKey}
            </Text>
          </View>

          {submitError ? (
            <View
              accessibilityRole="alert"
              className="gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3"
            >
              <View className="flex-row items-start gap-2">
                <AlertCircle size={16} color="#f43f5e" />
                <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{submitError}</Text>
              </View>
              {enrollmentRequired ? (
                <Button variant="secondary" size="sm" onPress={() => router.push("/profile")}>
                  {ui.transact.goToProfileMfa}
                </Button>
              ) : null}
              {lastErrorCode === "FX_RATE_SLIPPAGE" ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onPress={() => void handleRefreshQuoteAndRetry()}
                >
                  {ui.transact.fxRefreshQuoteRetry}
                </Button>
              ) : null}
            </View>
          ) : null}

          <View className="flex-row gap-2">
            <Button
              variant="secondary"
              className="flex-1"
              disabled={idem.inFlight}
              onPress={() => {
                setStep("FORM");
                idem.invalidate();
                setLockedFxQuote(null);
                setLastErrorCode(null);
                setSubmitError(null);
              }}
            >
              {shared.common.back}
            </Button>
            <Button
              testID="confirm-submit-btn"
              className="flex-1"
              loading={idem.inFlight}
              disabled={idem.inFlight || !idem.idempotencyKey}
              onPress={() => void handleConfirmSubmit()}
            >
              {idem.inFlight ? (
                ui.transact.submitting
              ) : submitError ? (
                <>
                  <RefreshCw size={14} color="#ffffff" />
                  <Text>{ui.transact.retrySameKey}</Text>
                </>
              ) : scheduleMode !== "IMMEDIATE" && tab === "TRANSFER" ? (
                ui.transact.confirmScheduleBtn
              ) : (
                ui.transact.submitConfirm
              )}
            </Button>
          </View>
        </Card>
      ) : step === "RECEIPT" && receipt ? (
        <Card testID="transaction-receipt" className="gap-4">
          <View className="items-center gap-2">
            <CheckCircle2 size={36} color="#10b981" />
            <Text className="text-base font-extrabold text-fg">{ui.transact.receiptTitle}</Text>
            <Badge variant="credit">{shared.transactionStatus[receipt.status]}</Badge>
          </View>

          <SimulatedBanner compact />

          <View className="gap-2 rounded-xl border border-line bg-elevated p-3.5">
            <Text className="text-center text-2xl font-extrabold text-fg">
              {formatMoney(receipt.amount, receipt.currency_code, {
                showSymbol: true,
                showCode: true,
              })}
            </Text>
            {receipt.destination_amount && receipt.destination_currency_code ? (
              <Text className="text-center text-xs font-bold text-emerald-500">
                →{" "}
                {formatMoney(receipt.destination_amount, receipt.destination_currency_code, {
                  showSymbol: true,
                  showCode: true,
                })}
              </Text>
            ) : null}
            <Text className="text-xs text-muted">
              {ui.transact.referenceId}: <Text className="font-semibold text-fg">{receipt.id}</Text>
            </Text>
            <Text className="text-xs text-muted">
              {ui.history.createdAt}:{" "}
              {formatTimestamp(receipt.created_at, { locale: language, timezone: user?.timezone })}
            </Text>
          </View>

          <View className="flex-row gap-2">
            <Button variant="secondary" className="flex-1" onPress={resetForNew}>
              {ui.transact.newTransaction}
            </Button>
            <Button className="flex-1" onPress={() => router.push("/(tabs)/history")}>
              {ui.transact.viewHistory}
            </Button>
          </View>
        </Card>
      ) : null}

      {tab === "TRANSFER" && step === "FORM" ? (
        <Card className="gap-3">
          <View className="flex-row items-center gap-2">
            <CalendarClock size={16} color="#0ea5e9" />
            <Text className="text-sm font-bold text-fg">{ui.transact.scheduledListTitle}</Text>
          </View>
          {scheduledReceipt ? (
            <View className="flex-row items-center gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3">
              <CheckCircle2 size={16} color="#10b981" />
              <Text className="flex-1 text-xs font-semibold text-emerald-600 dark:text-emerald-300">
                {ui.transact.scheduledSuccessTitle}: {scheduledReceipt.amount}{" "}
                {scheduledReceipt.currency_code} →{" "}
                {maskAccountNumber(scheduledReceipt.destination_account_number)}
              </Text>
            </View>
          ) : null}
          {(scheduledTransfersQuery.data?.items ?? []).length === 0 ? (
            <Text className="text-xs text-muted">—</Text>
          ) : (
            <View className="gap-2.5">
              {(scheduledTransfersQuery.data?.items ?? []).map((item) => (
                <View
                  key={item.id}
                  className="gap-2 rounded-xl border border-line bg-elevated/40 p-3"
                >
                  <View className="flex-row items-center justify-between gap-2">
                    <Text className="text-xs font-bold text-fg">
                      {formatMoney(item.amount, item.currency_code, {
                        showSymbol: true,
                        showCode: true,
                      })}{" "}
                      → {maskAccountNumber(item.destination_account_number)}
                    </Text>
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
                  </View>
                  <Text className="text-[11px] text-muted">
                    {item.schedule_type === "MONTHLY"
                      ? `${ui.transact.scheduleMonthlyDay} ${item.day_of_month}`
                      : ui.transact.scheduleOneTimeBadge}{" "}
                    · {ui.transact.scheduledNextRun}:{" "}
                    {formatTimestamp(item.next_run_at, {
                      locale: language,
                      timezone: user?.timezone,
                    })}
                  </Text>
                  {item.last_error ? (
                    <Text className="text-[11px] text-rose-500">{item.last_error}</Text>
                  ) : null}
                  {item.status === "ACTIVE" || item.status === "PAUSED" ? (
                    <View className="flex-row gap-2">
                      {item.status === "ACTIVE" ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="flex-1"
                          onPress={() => void handleScheduledAction(item.id, "PAUSE")}
                        >
                          <Pause size={12} color="#64748b" />
                          <Text>{ui.transact.schedulePause}</Text>
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="flex-1"
                          onPress={() => void handleScheduledAction(item.id, "RESUME")}
                        >
                          <Play size={12} color="#10b981" />
                          <Text>{ui.transact.scheduleResume}</Text>
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        onPress={() => void handleScheduledAction(item.id, "CANCEL")}
                      >
                        <Trash2 size={14} color="#f43f5e" />
                      </Button>
                    </View>
                  ) : null}
                </View>
              ))}
            </View>
          )}
        </Card>
      ) : null}

      <SheetModal
        visible={stepUpVisible}
        onClose={() => {
          if (!stepUpBusy) setStepUpVisible(false);
        }}
        title={ui.transact.stepUpTitle}
      >
        <View className="gap-3 pb-4">
          <Text className="text-xs text-muted">{ui.transact.stepUpSubtitle}</Text>
          {stepUpError ? <Text className="text-xs text-rose-500">{stepUpError}</Text> : null}
          <View>
            <FieldLabel>{ui.transact.stepUpCodeLabel}</FieldLabel>
            <Input
              value={stepUpCode}
              onChangeText={setStepUpCode}
              placeholder="123456"
              maxLength={16}
            />
          </View>
          <Button
            loading={stepUpBusy}
            disabled={!stepUpCode.trim() || stepUpBusy}
            onPress={() => void handleStepUpVerify()}
          >
            {stepUpBusy ? ui.transact.stepUpVerifying : ui.transact.stepUpVerifyBtn}
          </Button>
        </View>
      </SheetModal>
    </ScrollView>
  );
}
