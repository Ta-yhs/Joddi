import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Eye,
  EyeOff,
  Plus,
  ShieldCheck,
  Sparkles,
  Wallet,
} from "lucide-react";
import {
  CURRENCY_META,
  formatMoney,
  formatTimestamp,
  type CurrencyCode,
} from "@joddi/shared";
import { apiClient } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { SpendingDonutChart, type SpendingSlice } from "@/components/ui/SpendingDonutChart";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { usePrivacy } from "@/contexts/PrivacyContext";
import {
  SUPPORTED_CURRENCIES,
  accountStatusVariant,
  currencyHeroGradientClass,
  currencyStripClass,
  maskAccountNumber,
  txnStatusVariant,
} from "@/lib/format";

export function DashboardPage() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const { hidden, toggleHidden, maskValue } = usePrivacy();
  const [selectedCurrency, setSelectedCurrency] = useState<CurrencyCode>("THB");

  const isAdmin = user?.role === "ADMIN";

  const accountsQuery = useQuery({
    queryKey: ["accounts"],
    enabled: !isAdmin,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/accounts");
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const txnsQuery = useQuery({
    queryKey: ["transactions", "dashboard", selectedCurrency],
    enabled: !isAdmin,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/transactions", {
        params: { query: { currency_code: selectedCurrency, limit: 100 } },
      });
      if (error || !data) throw error ?? new Error("Failed to load transactions");
      return data;
    },
  });

  const accounts = useMemo(() => accountsQuery.data?.accounts ?? [], [accountsQuery.data]);
  const totalsByCurrency = useMemo(
    () => accountsQuery.data?.totals_by_currency ?? {},
    [accountsQuery.data],
  );
  const ownedAccountIds = useMemo(() => new Set(accounts.map((a) => a.id)), [accounts]);

  const spendingSlices = useMemo<SpendingSlice[]>(() => {
    const items = txnsQuery.data?.items ?? [];
    const totals = new Map<string, number>();

    for (const txn of items) {
      if (txn.status !== "COMPLETED") continue;
      const isOutgoing =
        txn.type === "WITHDRAWAL" ||
        (txn.type === "TRANSFER" &&
          Boolean(txn.source_account_id && ownedAccountIds.has(txn.source_account_id)));
      if (!isOutgoing) continue;
      const val = Number.parseFloat(txn.amount);
      if (!Number.isFinite(val) || val <= 0) continue;
      totals.set(txn.category, (totals.get(txn.category) ?? 0) + val);
    }

    const decimals = CURRENCY_META[selectedCurrency].minorUnits;
    return Array.from(totals.entries())
      .map(([category, amount]) => ({
        category,
        label:
          shared.category[category as keyof typeof shared.category] ?? category,
        amount,
        amountStr: amount.toFixed(decimals),
      }))
      .sort((a, b) => b.amount - a.amount);
  }, [txnsQuery.data, ownedAccountIds, selectedCurrency, shared]);

  if (isAdmin) {
    return (
      <Card className="mx-auto max-w-xl">
        <CardContent className="flex flex-col items-center p-8 text-center">
          <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-accent/15 text-link">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <h2 className="text-lg font-bold text-fg">{ui.dashboard.adminPromptTitle}</h2>
          <p className="mt-2 text-sm text-muted">{ui.dashboard.adminPromptBody}</p>
          <Link to="/admin" className="mt-5">
            <Button>{ui.dashboard.goToAdmin}</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const rawTotal = totalsByCurrency[selectedCurrency] ?? (selectedCurrency === "LAK" ? "0" : "0.00");
  const formattedTotal = formatMoney(rawTotal, selectedCurrency, {
    showSymbol: true,
    showCode: true,
  });
  const recentFive = (txnsQuery.data?.items ?? []).slice(0, 5);

  return (
    <div className="space-y-6">
      {/* Currency Pill Switcher + AI Quick Pill */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Currency filter"
          className="inline-flex rounded-xl border border-line bg-surface p-1"
        >
          {SUPPORTED_CURRENCIES.map((ccy) => {
            const active = selectedCurrency === ccy;
            return (
              <button
                key={ccy}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`currency-pill-${ccy}`}
                onClick={() => setSelectedCurrency(ccy)}
                className={`cursor-pointer rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                  active
                    ? "bg-accent text-accent-fg shadow-xs"
                    : "text-muted hover:text-fg"
                }`}
              >
                {ccy}
              </button>
            );
          })}
        </div>

        <Link to="/assistant">
          <Button variant="ai" size="sm" className="rounded-xl">
            <Sparkles className="h-3.5 w-3.5" />
            <span>{ui.nav.aiCopilot}</span>
          </Button>
        </Link>
      </div>

      {/* Top Grid: Hero Balance Card + Spending Donut */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div
          className={`relative overflow-hidden rounded-2xl border border-white/15 text-white shadow-lg lg:col-span-6 ${currencyHeroGradientClass(selectedCurrency)}`}
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-20 -right-20 h-56 w-56 rounded-full bg-white/15 blur-3xl"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-24 -left-16 h-56 w-56 rounded-full bg-black/20 blur-3xl"
          />
          <div className="relative flex h-full flex-col justify-between p-5 sm:p-6">
            <div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-white/85">
                  {ui.dashboard.totalBalance} ·{" "}
                  {language === "th"
                    ? CURRENCY_META[selectedCurrency].labelTh
                    : CURRENCY_META[selectedCurrency].labelEn}
                </span>
                <button
                  type="button"
                  onClick={toggleHidden}
                  aria-label={hidden ? ui.controls.showBalances : ui.controls.hideBalances}
                  className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-white/20 bg-white/15 text-white backdrop-blur-xs transition-colors hover:bg-white/25"
                >
                  {hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>

              <div
                data-testid="hero-balance"
                className="mt-3 text-3xl font-extrabold tracking-tight text-white tabular-nums sm:text-4xl"
              >
                {accountsQuery.isLoading ? "..." : maskValue(formattedTotal)}
              </div>
              <p className="mt-1 text-xs text-white/80">
                {ui.dashboard.acrossAccounts} {selectedCurrency}
              </p>
            </div>

            <div className="mt-6 grid grid-cols-3 gap-2">
              <Link to={`/transfer?tab=DEPOSIT&currency=${selectedCurrency}`}>
                <Button
                  size="md"
                  className="w-full bg-white px-2 text-xs font-semibold text-slate-900 shadow-sm hover:bg-white/90 sm:text-sm"
                >
                  <Plus className="h-4 w-4 shrink-0" />
                  <span className="truncate">{ui.dashboard.quickDeposit}</span>
                </Button>
              </Link>
              <Link to={`/transfer?tab=TRANSFER&currency=${selectedCurrency}`}>
                <Button
                  size="md"
                  className="w-full border border-white/25 bg-white/15 px-2 text-xs font-semibold text-white backdrop-blur-xs hover:bg-white/25 sm:text-sm"
                >
                  <ArrowUpRight className="h-4 w-4 shrink-0" />
                  <span className="truncate">{ui.dashboard.quickTransfer}</span>
                </Button>
              </Link>
              <Link to={`/transfer?tab=WITHDRAWAL&currency=${selectedCurrency}`}>
                <Button
                  size="md"
                  className="w-full border border-white/25 bg-white/15 px-2 text-xs font-semibold text-white backdrop-blur-xs hover:bg-white/25 sm:text-sm"
                >
                  <ArrowDownLeft className="h-4 w-4 shrink-0" />
                  <span className="truncate">{ui.dashboard.quickWithdraw}</span>
                </Button>
              </Link>
            </div>
          </div>
        </div>

        <Card className="lg:col-span-6">
          <CardHeader className="pb-2">
            <div>
              <CardTitle>{ui.dashboard.spendingOverview}</CardTitle>
              <p className="mt-0.5 text-xs text-muted">{ui.dashboard.spendingSubtitle}</p>
            </div>
            <Badge variant="neutral">{selectedCurrency}</Badge>
          </CardHeader>
          <CardContent>
            <SpendingDonutChart
              slices={spendingSlices}
              currency={selectedCurrency}
              totalLabel={ui.dashboard.totalSpent}
              emptyLabel={ui.dashboard.noSpending}
            />
          </CardContent>
        </Card>
      </div>

      {/* FlowFin Currency-Coded Account Cards */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-fg">{ui.dashboard.yourAccounts}</h2>
          <Link to="/accounts" className="text-xs font-semibold text-link hover:underline">
            {ui.dashboard.viewAll}
          </Link>
        </div>

        {accounts.length === 0 && !accountsQuery.isLoading ? (
          <EmptyState
            icon={<Wallet className="h-5 w-5" />}
            title={ui.dashboard.openFirstAccount}
            description={ui.dashboard.openFirstAccountBody}
            action={
              <Link to="/accounts">
                <Button size="sm">{ui.accounts.openNewAccount}</Button>
              </Link>
            }
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {accounts.map((acc) => {
              const ccy = acc.currency_code;
              return (
                <Card key={acc.id} className="overflow-hidden transition-colors hover:border-link/40">
                  <div className={`h-1.5 w-full ${currencyStripClass(ccy)}`} />
                  <CardContent className="p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold tracking-wide text-fg">{ccy}</span>
                      <Badge variant={accountStatusVariant(acc.status)}>
                        {shared.accountStatus[acc.status]}
                      </Badge>
                    </div>
                    <div className="mt-2 font-mono-code text-xs text-muted">
                      {maskAccountNumber(acc.account_number)}
                    </div>
                    <div className="mt-2 text-xl font-bold text-fg tabular-nums">
                      {maskValue(formatMoney(acc.ledger_balance, ccy, { showSymbol: true }))}
                    </div>
                    <div className="mt-4 flex items-center gap-2">
                      <Link
                        to={`/transfer?tab=TRANSFER&source=${acc.id}`}
                        className="flex-1"
                      >
                        <Button variant="secondary" size="sm" className="w-full">
                          {ui.dashboard.transferFromCard}
                        </Button>
                      </Link>
                      <Link to={`/accounts?selected=${acc.id}`} className="flex-1">
                        <Button variant="ghost" size="sm" className="w-full">
                          {ui.dashboard.details}
                        </Button>
                      </Link>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </section>

      {/* Recent 5 Transactions */}
      <Card>
        <CardHeader>
          <CardTitle>{ui.dashboard.recentTransactions}</CardTitle>
          <Link to="/transactions" className="text-xs font-semibold text-link hover:underline">
            {ui.dashboard.viewAll}
          </Link>
        </CardHeader>
        <CardContent>
          {recentFive.length === 0 && !txnsQuery.isLoading ? (
            <EmptyState
              title={ui.dashboard.noTransactions}
              description={ui.dashboard.noTransactionsBody}
            />
          ) : (
            <div className="divide-y divide-line">
              {recentFive.map((txn) => {
                const isCredit =
                  txn.type === "DEPOSIT" ||
                  (txn.type === "REVERSAL" &&
                    Boolean(txn.destination_account_id && ownedAccountIds.has(txn.destination_account_id))) ||
                  (txn.type === "TRANSFER" &&
                    Boolean(txn.destination_account_id && ownedAccountIds.has(txn.destination_account_id)) &&
                    !(txn.source_account_id && ownedAccountIds.has(txn.source_account_id)));
                const sign = isCredit ? "+" : "-";
                return (
                  <div
                    key={txn.id}
                    className="flex items-center justify-between gap-3 py-3 text-sm"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-medium text-fg">
                          {txn.memo || shared.transactionType[txn.type]}
                        </span>
                        <Badge variant={txnStatusVariant(txn.status)} className="hidden sm:inline-flex">
                          {shared.transactionStatus[txn.status]}
                        </Badge>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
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
                      className={`shrink-0 text-right font-semibold tabular-nums ${
                        isCredit ? "text-credit" : "text-fg"
                      }`}
                    >
                      {maskValue(
                        `${sign}${formatMoney(txn.amount, txn.currency_code, { showSymbol: true })}`,
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
