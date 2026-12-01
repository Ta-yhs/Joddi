import { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, RefreshCw } from "lucide-react-native";
import {
  formatMoney,
  formatTimestamp,
  validateAmountString,
  type CurrencyCode,
} from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { apiClient, extractApiError } from "@/api/client";
import { SimulatedBanner } from "@/components/SimulatedBanner";
import { Badge, Button, Card, EmptyState, FieldLabel, Input, Text } from "@/components/ui/primitives";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { useIdempotentTransaction } from "@/features/transact/idempotency";
import { ALL_CATEGORIES, maskAccountNumber, type TransactionCategory } from "@/lib/format";

type TransactTab = "TRANSFER" | "DEPOSIT" | "WITHDRAWAL";
type Step = "FORM" | "CONFIRM" | "RECEIPT";
type LookupInfo = components["schemas"]["AccountLookupResponse"];
type TxnResp = components["schemas"]["TransactionResponse"];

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
  const [receipt, setReceipt] = useState<TxnResp | null>(null);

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
    if (!eligibleAccounts.some((a) => a.id === selectedAccountId)) {
      const preferred = params.currency
        ? eligibleAccounts.find((a) => a.currency_code === params.currency)
        : undefined;
      setSelectedAccountId((preferred ?? eligibleAccounts[0])!.id);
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

  function switchTab(next: TransactTab) {
    setTab(next);
    setStep("FORM");
    idem.invalidate();
    setSubmitError(null);
    setReceipt(null);
    setCategory(next === "TRANSFER" ? "TRANSFER" : next === "DEPOSIT" ? "SALARY" : "FOOD");
  }

  function handleReview() {
    if (!canReview || !selectedAccount || !amountValidation.valid) return;
    setSubmitError(null);
    const fingerprint = JSON.stringify({
      tab,
      accountId: selectedAccount.id,
      recipient: tab === "TRANSFER" ? recipientNumber.trim() : null,
      amount: amountValidation.normalized,
      currency,
      category,
      memo: memo.trim(),
    });
    idem.lockForConfirm(fingerprint);
    setStep("CONFIRM");
  }

  async function handleConfirmSubmit() {
    if (!selectedAccount || !amountValidation.valid) return;
    const key = idem.beginSubmit();
    if (!key) return;

    setSubmitError(null);
    try {
      const normalizedAmount = amountValidation.normalized;
      const trimmedMemo = memo.trim() || null;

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
          params: { header: { "Idempotency-Key": key } },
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
          params: { header: { "Idempotency-Key": key } },
          body: {
            source_account_id: selectedAccount.id,
            destination_account_number: recipientNumber.trim(),
            amount: normalizedAmount,
            currency_code: currency,
            category,
            memo: trimmedMemo,
          },
        });
      }

      if (result.error || !result.data) {
        const parsed = extractApiError(result.error, language);
        const { keyRetained } = idem.completeFailure(parsed.code);
        setSubmitError(parsed.message);
        if (!keyRetained) {
          setStep("FORM");
        }
        return;
      }

      idem.completeSuccess();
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
                      {formatMoney(acc.ledger_balance, acc.currency_code)}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          {/* Recipient Account Number (Transfer only) */}
          {tab === "TRANSFER" ? (
            <View>
              <FieldLabel>{ui.transact.recipientAccountNumber}</FieldLabel>
              <Input
                testID="recipient-account-input"
                value={recipientNumber}
                onChangeText={setRecipientNumber}
                placeholder={ui.transact.recipientPlaceholder}
                autoCapitalize="none"
                hasError={isSameAccount || isCurrencyMismatch || lookupState.status === "not_found"}
              />
              {isSameAccount ? (
                <Text className="mt-1 text-xs text-rose-500">{ui.transact.sameAccountError}</Text>
              ) : isCurrencyMismatch ? (
                <Text className="mt-1 text-xs text-rose-500">
                  {ui.transact.currencyMismatchError}
                </Text>
              ) : lookupState.status === "found" ? (
                <Text
                  className={`mt-1 text-xs ${lookupState.data.can_receive ? "text-emerald-500" : "text-rose-500"}`}
                >
                  {lookupState.data.can_receive
                    ? `${ui.transact.recipientFound}: ${lookupState.data.recipient_display_name} (${lookupState.data.currency_code})`
                    : ui.transact.recipientCannotReceive}
                </Text>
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
            <Text testID="locked-idempotency-key" className="mt-1 text-[11px] text-muted">
              {ui.transact.idempotencyKeyLabel}: {idem.idempotencyKey}
            </Text>
          </View>

          {submitError ? (
            <View
              accessibilityRole="alert"
              className="flex-row items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3"
            >
              <AlertCircle size={16} color="#f43f5e" />
              <Text className="flex-1 text-xs text-rose-600 dark:text-rose-300">{submitError}</Text>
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
                setSubmitError(null);
              }}
            >
              {shared.common.back}
            </Button>
            <Button
              testID="confirm-submit-btn"
              className="flex-1"
              loading={idem.inFlight}
              disabled={idem.inFlight}
              onPress={() => void handleConfirmSubmit()}
            >
              {idem.inFlight ? (
                ui.transact.submitting
              ) : submitError ? (
                <>
                  <RefreshCw size={14} color="#ffffff" />
                  <Text>{ui.transact.retrySameKey}</Text>
                </>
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
    </ScrollView>
  );
}
