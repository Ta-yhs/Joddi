import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Check, Copy, Plus, Trash2, Wallet } from "lucide-react";
import {
  CURRENCY_META,
  compareAmounts,
  formatMoney,
  formatTimestamp,
  ratioOfAmounts,
  type CurrencyCode,
} from "@joddi/shared";
import { apiClient, extractApiError } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { FieldLabel, Select } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  SUPPORTED_CURRENCIES,
  accountStatusVariant,
  currencyHeroGradientClass,
  maskAccountNumber,
} from "@/lib/format";

export function AccountsPage() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { maskValue } = usePrivacy();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const [newCurrency, setNewCurrency] = useState<CurrencyCode>("THB");
  const [selectedId, setSelectedId] = useState<string | null>(searchParams.get("selected"));
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [closeModalOpen, setCloseModalOpen] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const accounts = useMemo(() => accountsQuery.data?.accounts ?? [], [accountsQuery.data]);
  const openCount = useMemo(
    () => accounts.filter((a) => a.status !== "CLOSED").length,
    [accounts],
  );

  useEffect(() => {
    if (!selectedId && accounts.length > 0) {
      const first = accounts[0];
      if (first) setSelectedId(first.id);
    }
  }, [accounts, selectedId]);

  const detailQuery = useQuery({
    queryKey: ["account-detail", selectedId],
    enabled: Boolean(selectedId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/{account_id}", {
        params: { path: { account_id: selectedId! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load account detail");
      return data;
    },
  });

  const holdsQuery = useQuery({
    queryKey: ["account-holds", selectedId],
    enabled: Boolean(selectedId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts/{account_id}/holds", {
        params: { path: { account_id: selectedId! } },
      });
      if (error || !data) throw error ?? new Error("Failed to load holds");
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
    onSuccess: (created) => {
      setFeedback({ kind: "success", text: ui.accounts.accountOpened });
      setSelectedId(created.id);
      setSearchParams({ selected: created.id });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (err) => {
      setFeedback({ kind: "error", text: extractApiError(err, language).message });
    },
  });

  const closeAccountMutation = useMutation({
    mutationFn: async (accountId: string) => {
      const { data, error } = await apiClient.POST("/api/v1/accounts/{account_id}/close", {
        params: { path: { account_id: accountId } },
      });
      if (error || !data) throw error ?? new Error("Failed to close account");
      return data;
    },
    onSuccess: () => {
      setCloseModalOpen(false);
      setFeedback({ kind: "success", text: ui.accounts.accountClosed });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-detail", selectedId] });
    },
    onError: (err) => {
      setCloseModalOpen(false);
      setFeedback({ kind: "error", text: extractApiError(err, language).message });
    },
  });

  function handleOpenSubmit(e: FormEvent) {
    e.preventDefault();
    setFeedback(null);
    openAccountMutation.mutate(newCurrency);
  }

  async function copyAccountNumber(accountNumber: string, id: string) {
    try {
      await navigator.clipboard.writeText(accountNumber);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      /* ignore clipboard denial */
    }
  }

  const detail = detailQuery.data;
  const dailyPct = useMemo(() => {
    if (!detail) return 0;
    const ratio = ratioOfAmounts(detail.limits.daily_outgoing_used, detail.limits.daily_outgoing_max);
    return Math.min(100, Math.round(ratio * 100));
  }, [detail]);

  const isZeroBalance = detail
    ? compareAmounts(detail.ledger_balance, "0") === 0 &&
      compareAmounts(detail.held_balance, "0") === 0
    : false;

  return (
    <div className="space-y-6">
      {/* Header + Open Account Form */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardContent className="flex flex-col justify-between gap-4 p-5 sm:flex-row sm:items-center">
            <div>
              <h2 className="text-base font-bold text-fg">{ui.accounts.title}</h2>
              <p className="mt-1 text-xs text-muted">{ui.accounts.subtitle}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2 rounded-xl border border-line bg-elevated px-3.5 py-2">
              <span className="text-xs text-muted">{ui.accounts.openSlots}</span>
              <span
                data-testid="open-slots-count"
                className="font-mono-code text-sm font-bold text-fg"
              >
                {openCount} / 5
              </span>
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-5">
          <CardContent className="p-5">
            <form onSubmit={handleOpenSubmit} className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="flex-1">
                <FieldLabel htmlFor="open-ccy">{ui.accounts.openNewAccount}</FieldLabel>
                <Select
                  id="open-ccy"
                  value={newCurrency}
                  onChange={(e) => setNewCurrency(e.target.value as CurrencyCode)}
                >
                  {SUPPORTED_CURRENCIES.map((ccy) => (
                    <option key={ccy} value={ccy}>
                      {ccy} — {language === "th" ? CURRENCY_META[ccy].labelTh : CURRENCY_META[ccy].labelEn}
                    </option>
                  ))}
                </Select>
              </div>
              <Button
                type="submit"
                disabled={openAccountMutation.isPending || openCount >= 5}
                data-testid="open-account-btn"
              >
                <Plus className="h-4 w-4" />
                <span>{openAccountMutation.isPending ? ui.accounts.opening : ui.accounts.openButton}</span>
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {feedback && (
        <div
          role={feedback.kind === "error" ? "alert" : "status"}
          className={`flex items-center gap-2 rounded-xl border p-3.5 text-xs ${
            feedback.kind === "error"
              ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
              : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
          }`}
        >
          {feedback.kind === "error" ? (
            <AlertCircle className="h-4 w-4 shrink-0" />
          ) : (
            <Check className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Accounts List + Selected Detail Panel */}
      {accounts.length === 0 && !accountsQuery.isLoading ? (
        <EmptyState
          icon={<Wallet className="h-5 w-5" />}
          title={ui.accounts.emptyTitle}
          description={ui.accounts.emptyBody}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-5">
            {accounts.map((acc) => {
              const active = acc.id === selectedId;
              const isClosed = acc.status === "CLOSED";
              return (
                <button
                  key={acc.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(acc.id);
                    setSearchParams({ selected: acc.id });
                  }}
                  data-testid={`account-card-${acc.currency_code}`}
                  className={`relative block w-full cursor-pointer overflow-hidden rounded-2xl border text-left text-white transition-all ${currencyHeroGradientClass(acc.currency_code)} ${
                    isClosed ? "opacity-55 saturate-40" : ""
                  } ${
                    active
                      ? "border-white/60 shadow-lg ring-2 ring-white/75"
                      : "border-white/15 hover:brightness-105"
                  }`}
                >
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute -top-12 -right-12 h-32 w-32 rounded-full bg-white/15 blur-2xl"
                  />
                  <div className="relative p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold tracking-wide text-white">
                        {acc.currency_code}
                      </span>
                      <span className="inline-flex items-center rounded-full border border-white/25 bg-white/15 px-2.5 py-0.5 text-xs font-medium text-white backdrop-blur-xs">
                        {shared.accountStatus[acc.status]}
                      </span>
                    </div>
                    <div className="mt-1.5 font-mono-code text-xs text-white/80">
                      {maskAccountNumber(acc.account_number)}
                    </div>
                    <div className="mt-2 text-xl font-extrabold text-white tabular-nums">
                      {maskValue(
                        formatMoney(acc.ledger_balance, acc.currency_code, { showSymbol: true }),
                      )}
                    </div>
                    {compareAmounts(acc.held_balance, "0") > 0 && (
                      <div className="mt-1 text-[11px] font-medium text-white/80 tabular-nums">
                        {ui.accounts.availableBalance}:{" "}
                        {maskValue(
                          formatMoney(acc.available_balance, acc.currency_code, {
                            showSymbol: true,
                          }),
                        )}
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          <Card className="lg:col-span-7">
            <CardHeader>
              <CardTitle>{ui.accounts.accountDetails}</CardTitle>
              {detail && (
                <Badge variant={accountStatusVariant(detail.status)}>
                  {shared.accountStatus[detail.status]}
                </Badge>
              )}
            </CardHeader>
            <CardContent>
              {!detail ? (
                <p className="text-sm text-muted">
                  {detailQuery.isLoading ? shared.common.loading : ui.accounts.selectAccountPrompt}
                </p>
              ) : (
                <div className="space-y-5">
                  <div
                    className={`relative overflow-hidden rounded-2xl border border-white/15 p-5 text-white shadow-md ${currencyHeroGradientClass(detail.currency_code)} ${
                      detail.status === "CLOSED" ? "opacity-75 saturate-50" : ""
                    }`}
                  >
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute -top-16 -right-16 h-44 w-44 rounded-full bg-white/15 blur-3xl"
                    />
                    <div className="relative">
                      <div className="text-xs font-medium text-white/85">
                        {ui.dashboard.totalBalance}
                      </div>
                      <div className="mt-1.5 text-3xl font-extrabold tracking-tight text-white tabular-nums sm:text-4xl">
                        {maskValue(
                          formatMoney(detail.ledger_balance, detail.currency_code, {
                            showSymbol: true,
                            showCode: true,
                          }),
                        )}
                      </div>

                      <div className="mt-3 grid grid-cols-2 gap-2 rounded-xl border border-white/20 bg-white/10 p-2.5 text-xs">
                        <div>
                          <div className="text-[11px] text-white/75">
                            {ui.accounts.availableBalance}
                          </div>
                          <div className="font-bold text-white tabular-nums">
                            {maskValue(
                              formatMoney(detail.available_balance, detail.currency_code, {
                                showSymbol: true,
                              }),
                            )}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-white/75">
                            {ui.accounts.heldBalance}
                          </div>
                          <div className="font-bold text-white tabular-nums">
                            {maskValue(
                              formatMoney(detail.held_balance, detail.currency_code, {
                                showSymbol: true,
                              }),
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/20 pt-3.5">
                        <div>
                          <div className="text-[11px] font-medium text-white/75">
                            {ui.accounts.accountNumber}
                          </div>
                          <div
                            data-testid="detail-account-number"
                            className="mt-0.5 font-mono-code text-base font-bold tracking-wide text-white"
                          >
                            {detail.account_number}
                          </div>
                        </div>
                        <Button
                          size="sm"
                          onClick={() => copyAccountNumber(detail.account_number, detail.id)}
                          className="border border-white/25 bg-white/15 text-white backdrop-blur-xs hover:bg-white/25"
                        >
                          {copiedId === detail.id ? (
                            <Check className="h-3.5 w-3.5 text-white" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                          <span>
                            {copiedId === detail.id ? ui.accounts.copied : ui.accounts.copy}
                          </span>
                        </Button>
                      </div>
                    </div>
                  </div>

                  {/* Daily Outgoing Limit Progress Bar */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-fg">{ui.accounts.dailyOutgoingLimit}</span>
                      <span className="font-mono-code text-muted tabular-nums">
                        {formatMoney(detail.limits.daily_outgoing_used, detail.currency_code)} /{" "}
                        {formatMoney(detail.limits.daily_outgoing_max, detail.currency_code)}
                      </span>
                    </div>
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-elevated">
                      <div
                        className="h-full rounded-full bg-accent transition-all duration-300"
                        style={{ width: `${dailyPct}%` }}
                      />
                    </div>
                    <div className="grid grid-cols-1 gap-2 pt-2 sm:grid-cols-3">
                      <div className="rounded-xl border border-line bg-elevated/40 p-3">
                        <div className="text-[11px] text-muted">{ui.accounts.remainingToday}</div>
                        <div className="mt-0.5 text-xs font-semibold text-fg tabular-nums">
                          {formatMoney(detail.limits.daily_outgoing_remaining, detail.currency_code)}
                        </div>
                      </div>
                      <div className="rounded-xl border border-line bg-elevated/40 p-3">
                        <div className="text-[11px] text-muted">{ui.accounts.perTransactionMax}</div>
                        <div className="mt-0.5 text-xs font-semibold text-fg tabular-nums">
                          {formatMoney(detail.limits.per_transaction_max, detail.currency_code)}
                        </div>
                      </div>
                      <div className="rounded-xl border border-line bg-elevated/40 p-3">
                        <div className="text-[11px] text-muted">{ui.accounts.simulatedDepositMax}</div>
                        <div className="mt-0.5 text-xs font-semibold text-fg tabular-nums">
                          {formatMoney(detail.limits.simulated_deposit_max, detail.currency_code)}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Temporary Holds */}
                  <div className="space-y-2 border-t border-line pt-4">
                    <div className="text-xs font-semibold text-fg">{ui.accounts.activeHoldsTitle}</div>
                    {(holdsQuery.data?.items ?? []).length === 0 ? (
                      <p className="text-xs text-muted">{ui.accounts.noHolds}</p>
                    ) : (
                      <div className="space-y-2">
                        {(holdsQuery.data?.items ?? []).map((h) => (
                          <div
                            key={h.id}
                            className="flex items-center justify-between gap-2 rounded-xl border border-line bg-elevated/40 p-2.5 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="truncate font-semibold text-fg">{h.reason}</div>
                              <div className="text-[11px] text-muted">
                                {h.expires_at
                                  ? `${ui.accounts.holdExpires}: ${formatTimestamp(h.expires_at, {
                                      locale: language,
                                      timezone: user?.timezone,
                                    })}`
                                  : formatTimestamp(h.created_at, {
                                      locale: language,
                                      timezone: user?.timezone,
                                    })}
                              </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-2">
                              <span className="font-mono-code font-bold text-fg tabular-nums">
                                {maskValue(
                                  formatMoney(h.amount, h.currency_code, { showSymbol: true }),
                                )}
                              </span>
                              <Badge
                                variant={
                                  h.status === "ACTIVE"
                                    ? "warn"
                                    : h.status === "CAPTURED"
                                      ? "debit"
                                      : "neutral"
                                }
                              >
                                {h.status}
                              </Badge>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Metadata + Close Account Action */}
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                    <div className="text-xs text-muted">
                      <div>
                        {ui.accounts.openedAt}:{" "}
                        <span className="text-fg">
                          {formatTimestamp(detail.created_at, {
                            locale: language,
                            timezone: user?.timezone,
                          })}
                        </span>
                      </div>
                      {detail.closed_at && (
                        <div>
                          {ui.accounts.closedAt}:{" "}
                          <span className="text-fg">
                            {formatTimestamp(detail.closed_at, {
                              locale: language,
                              timezone: user?.timezone,
                            })}
                          </span>
                        </div>
                      )}
                    </div>

                    {detail.status !== "CLOSED" && (
                      <div className="flex flex-col items-end gap-1">
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={!isZeroBalance}
                          onClick={() => setCloseModalOpen(true)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          <span>{ui.accounts.closeAccount}</span>
                        </Button>
                        {!isZeroBalance && (
                          <span className="text-[11px] text-muted">
                            {ui.accounts.closeNonZeroHint}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <Modal
        open={closeModalOpen}
        onClose={() => setCloseModalOpen(false)}
        title={ui.accounts.closeAccountTitle}
      >
        <p className="text-sm text-muted">{ui.accounts.closeAccountBody}</p>
        {detail && (
          <div className="mt-4 rounded-xl border border-line bg-elevated p-3 text-xs">
            <div className="font-mono-code font-semibold text-fg">{detail.account_number}</div>
            <div className="mt-1 text-muted">
              {formatMoney(detail.ledger_balance, detail.currency_code, { showCode: true })}
            </div>
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setCloseModalOpen(false)}>
            {shared.common.cancel}
          </Button>
          <Button
            variant="danger"
            disabled={closeAccountMutation.isPending || !detail}
            onClick={() => detail && closeAccountMutation.mutate(detail.id)}
          >
            {closeAccountMutation.isPending ? ui.accounts.closing : ui.accounts.confirmClose}
          </Button>
        </div>
      </Modal>
    </div>
  );
}
