import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  Coins,
  FileSearch,
  Lock,
  Play,
  RotateCcw,
  ShieldAlert,
  Unlock,
} from "lucide-react";
import { formatMoney, formatTimestamp, type CurrencyCode } from "@joddi/shared";
import type { components } from "@joddi/shared/api";
import { apiClient, createIdempotencyKey, extractApiError } from "@/api/client";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/Card";
import { FieldLabel, Input, Select } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { useAuth } from "@/contexts/AuthContext";
import { useI18n } from "@/contexts/I18nContext";
import { txnStatusVariant, type TransactionStatus } from "@/lib/format";

type AdminTab = "TXNS" | "ACCOUNTS" | "RECON" | "AUDIT" | "FX" | "HFI";
type AuditResult = components["schemas"]["AuditResult"];
type TxnItem = components["schemas"]["TransactionResponse"];
type ReconRun = components["schemas"]["ReconciliationRunResponse"];

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

function readCheckPassed(summary: Record<string, unknown>, key: string): boolean {
  const section = summary[key];
  if (typeof section === "object" && section !== null && "passed" in section) {
    return Boolean((section as { passed?: unknown }).passed);
  }
  return false;
}

function readCheckNumber(summary: Record<string, unknown>, key: string, field: string): number {
  const section = summary[key];
  if (typeof section === "object" && section !== null && field in section) {
    const val = (section as Record<string, unknown>)[field];
    if (typeof val === "number") return val;
  }
  return 0;
}

export function AdminPage() {
  const { user } = useAuth();
  const { language, shared, ui } = useI18n();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<AdminTab>("TXNS");

  // Tab 1: Transactions & Reversal
  const [txnIdFilter, setTxnIdFilter] = useState("");
  const [txnAccFilter, setTxnAccFilter] = useState("");
  const [txnStatusFilter, setTxnStatusFilter] = useState("");
  const [reverseTarget, setReverseTarget] = useState<TxnItem | null>(null);
  const [reverseReason, setReverseReason] = useState("");
  const [reverseKey, setReverseKey] = useState<string | null>(null);
  const [reverseModalError, setReverseModalError] = useState<string | null>(null);
  const [txnFeedback, setTxnFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

  // Tab 2: Account Controls
  const [controlAccountId, setControlAccountId] = useState("");
  const [controlReason, setControlReason] = useState("");
  const [controlFeedback, setControlFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  // Tab 3: Reconciliation
  const [latestRecon, setLatestRecon] = useState<ReconRun | null>(null);
  const [reconFeedback, setReconFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  // Tab 4: Audit Logs
  const [auditAction, setAuditAction] = useState("");
  const [auditResult, setAuditResult] = useState("");
  const [auditReqId, setAuditReqId] = useState("");

  const debouncedTxnId = useDebouncedValue(txnIdFilter.trim(), 300);
  const debouncedTxnAcc = useDebouncedValue(txnAccFilter.trim(), 300);
  const debouncedAuditAction = useDebouncedValue(auditAction.trim(), 300);
  const debouncedAuditReqId = useDebouncedValue(auditReqId.trim(), 300);

  const validTxnIdFilter = !debouncedTxnId || UUID_RE.test(debouncedTxnId);
  const validTxnAccFilter = !debouncedTxnAcc || UUID_RE.test(debouncedTxnAcc);
  const validAuditReqFilter = !debouncedAuditReqId || UUID_RE.test(debouncedAuditReqId);

  // Tab 6: Holds, Fees & Interest
  const [hfiAccountId, setHfiAccountId] = useState("");
  const [hfiHoldAmount, setHfiHoldAmount] = useState("");
  const [hfiHoldReason, setHfiHoldReason] = useState("");
  const [hfiFeeAmount, setHfiFeeAmount] = useState("");
  const [hfiFeeDesc, setHfiFeeDesc] = useState("");
  const [hfiPeriodStart, setHfiPeriodStart] = useState(() => {
    const now = new Date();
    return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}-01`;
  });
  const [hfiPeriodEnd, setHfiPeriodEnd] = useState(() => new Date().toISOString().slice(0, 10));
  const [hfiFeedback, setHfiFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  const adminAccountsQuery = useQuery({
    queryKey: ["admin-accounts"],
    enabled: user?.role === "ADMIN" && tab === "HFI",
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/admin/accounts", {
        params: { query: { limit: 100 } },
      });
      if (error || !data) throw error ?? new Error("Failed to load accounts");
      return data;
    },
  });

  const activeHfiAccountId = hfiAccountId || adminAccountsQuery.data?.accounts[0]?.id || "";

  const adminHoldsQuery = useQuery({
    queryKey: ["admin-account-holds", activeHfiAccountId],
    enabled: user?.role === "ADMIN" && tab === "HFI" && Boolean(activeHfiAccountId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/admin/accounts/{account_id}/holds", {
        params: { path: { account_id: activeHfiAccountId } },
      });
      if (error || !data) throw error ?? new Error("Failed to load holds");
      return data;
    },
  });

  const placeHoldMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/admin/accounts/{account_id}/holds", {
        params: { path: { account_id: activeHfiAccountId } },
        body: { amount: hfiHoldAmount.trim(), reason: hfiHoldReason.trim() },
      });
      if (error || !data) throw error ?? new Error("Failed to place hold");
      return data;
    },
    onSuccess: () => {
      setHfiHoldAmount("");
      setHfiHoldReason("");
      setHfiFeedback({ kind: "success", text: ui.admin.hfiActionDone });
      void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["admin-account-holds"] });
    },
    onError: (err) => setHfiFeedback({ kind: "error", text: extractApiError(err, language).message }),
  });

  const holdActionMutation = useMutation({
    mutationFn: async (vars: { holdId: string; mode: "release" | "capture" }) => {
      const endpoint =
        vars.mode === "release"
          ? "/api/v1/admin/holds/{hold_id}/release"
          : "/api/v1/admin/holds/{hold_id}/capture";
      const { data, error } = await apiClient.POST(endpoint, {
        params: { path: { hold_id: vars.holdId } },
        body: { reason: `Admin ${vars.mode} operation` },
      });
      if (error || !data) throw error ?? new Error("Failed hold action");
      return data;
    },
    onSuccess: () => {
      setHfiFeedback({ kind: "success", text: ui.admin.hfiActionDone });
      void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["admin-account-holds"] });
    },
    onError: (err) => setHfiFeedback({ kind: "error", text: extractApiError(err, language).message }),
  });

  const chargeFeeMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/admin/accounts/{account_id}/fees", {
        params: { path: { account_id: activeHfiAccountId } },
        body: { amount: hfiFeeAmount.trim(), description: hfiFeeDesc.trim() },
      });
      if (error || !data) throw error ?? new Error("Failed to charge fee");
      return data;
    },
    onSuccess: () => {
      setHfiFeeAmount("");
      setHfiFeeDesc("");
      setHfiFeedback({ kind: "success", text: ui.admin.hfiActionDone });
      void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
    },
    onError: (err) => setHfiFeedback({ kind: "error", text: extractApiError(err, language).message }),
  });

  const runInterestMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/admin/interest/run", {
        body: { period_start: hfiPeriodStart, period_end: hfiPeriodEnd },
      });
      if (error || !data) throw error ?? new Error("Failed to run interest accrual");
      return data;
    },
    onSuccess: (res) => {
      setHfiFeedback({
        kind: "success",
        text: `${ui.admin.hfiActionDone} (${res.processed_accounts})`,
      });
      void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
    },
    onError: (err) => setHfiFeedback({ kind: "error", text: extractApiError(err, language).message }),
  });

  // Tab 5: FX Rates
  const [fxBase, setFxBase] = useState<CurrencyCode>("USD");
  const [fxQuote, setFxQuote] = useState<CurrencyCode>("LAK");
  const [fxRateInput, setFxRateInput] = useState("21500.00");
  const [fxSpreadBps, setFxSpreadBps] = useState("0");
  const [fxFeedback, setFxFeedback] = useState<{ kind: "success" | "error"; text: string } | null>(
    null,
  );

  const fxRatesQuery = useQuery({
    queryKey: ["fx-rates"],
    enabled: user?.role === "ADMIN" && tab === "FX",
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/fx/rates");
      if (error || !data) throw error ?? new Error("Failed to load FX rates");
      return data;
    },
  });

  const updateFxMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.PUT("/api/v1/admin/exchange-rates", {
        body: {
          base_currency: fxBase,
          quote_currency: fxQuote,
          rate: fxRateInput.trim(),
          spread_bps: Number.parseInt(fxSpreadBps, 10) || 0,
        },
      });
      if (error || !data) throw error ?? new Error("Failed to update rate");
      return data;
    },
    onSuccess: () => {
      setFxFeedback({ kind: "success", text: ui.admin.fxUpdated });
      void queryClient.invalidateQueries({ queryKey: ["fx-rates"] });
    },
    onError: (err) => {
      setFxFeedback({ kind: "error", text: extractApiError(err, language).message });
    },
  });

  // Queries
  const adminTxnsQuery = useInfiniteQuery({
    queryKey: ["admin-txns", debouncedTxnId, debouncedTxnAcc, txnStatusFilter],
    enabled: tab === "TXNS" && validTxnIdFilter && validTxnAccFilter,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await apiClient.GET("/api/v1/admin/transactions", {
        params: {
          query: {
            transaction_id: debouncedTxnId || undefined,
            account_id: debouncedTxnAcc || undefined,
            status: (txnStatusFilter || undefined) as TransactionStatus | undefined,
            cursor: pageParam,
            limit: 15,
          },
        },
      });
      if (error || !data) throw error ?? new Error("Failed to load admin transactions");
      return data;
    },
    getNextPageParam: (last) =>
      last.pagination.has_more ? (last.pagination.next_cursor ?? undefined) : undefined,
  });

  const reconListQuery = useInfiniteQuery({
    queryKey: ["admin-reconciliations"],
    enabled: tab === "RECON",
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await apiClient.GET("/api/v1/admin/reconciliations", {
        params: { query: { cursor: pageParam, limit: 10 } },
      });
      if (error || !data) throw error ?? new Error("Failed to load reconciliations");
      return data;
    },
    getNextPageParam: (last) =>
      last.pagination.has_more ? (last.pagination.next_cursor ?? undefined) : undefined,
  });

  const auditLogsQuery = useInfiniteQuery({
    queryKey: ["admin-audit-logs", debouncedAuditAction, auditResult, debouncedAuditReqId],
    enabled: tab === "AUDIT" && validAuditReqFilter,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await apiClient.GET("/api/v1/admin/audit-logs", {
        params: {
          query: {
            action: debouncedAuditAction || undefined,
            result: (auditResult || undefined) as AuditResult | undefined,
            request_id: debouncedAuditReqId || undefined,
            cursor: pageParam,
            limit: 20,
          },
        },
      });
      if (error || !data) throw error ?? new Error("Failed to load audit logs");
      return data;
    },
    getNextPageParam: (last) =>
      last.pagination.has_more ? (last.pagination.next_cursor ?? undefined) : undefined,
  });

  // Mutations
  const reverseMutation = useMutation({
    mutationFn: async (args: { txnId: string; reason: string; key: string }) => {
      const { data, error } = await apiClient.POST(
        "/api/v1/admin/transactions/{transaction_id}/reverse",
        {
          params: {
            path: { transaction_id: args.txnId },
            header: { "Idempotency-Key": args.key },
          },
          body: { reason: args.reason },
        },
      );
      if (error || !data) throw error ?? new Error("Reversal failed");
      return data;
    },
    onSuccess: () => {
      setReverseTarget(null);
      setReverseReason("");
      setReverseKey(null);
      setReverseModalError(null);
      setTxnFeedback({ kind: "success", text: ui.admin.reversalSuccess });
      queryClient.invalidateQueries({ queryKey: ["admin-txns"] });
    },
    onError: (err) => {
      const parsed = extractApiError(err, language);
      if (parsed.code === "IDEMPOTENCY_PAYLOAD_MISMATCH") {
        setReverseKey(createIdempotencyKey());
      }
      setReverseModalError(parsed.message);
    },
  });

  const accountControlMutation = useMutation({
    mutationFn: async (args: { action: "freeze" | "unfreeze"; accountId: string; reason: string }) => {
      if (args.action === "freeze") {
        const { data, error } = await apiClient.POST("/api/v1/admin/accounts/{account_id}/freeze", {
          params: { path: { account_id: args.accountId } },
          body: { reason: args.reason },
        });
        if (error || !data) throw error ?? new Error("Freeze failed");
        return data;
      }
      const { data, error } = await apiClient.POST("/api/v1/admin/accounts/{account_id}/unfreeze", {
        params: { path: { account_id: args.accountId } },
        body: { reason: args.reason },
      });
      if (error || !data) throw error ?? new Error("Unfreeze failed");
      return data;
    },
    onSuccess: (acc) => {
      setControlFeedback({
        kind: "success",
        text: `${ui.admin.accountStatusUpdated} (${acc.account_number} → ${acc.status})`,
      });
    },
    onError: (err) => {
      setControlFeedback({ kind: "error", text: extractApiError(err, language).message });
    },
  });

  const triggerReconMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST("/api/v1/admin/reconciliations");
      if (error || !data) throw error ?? new Error("Reconciliation failed");
      return data;
    },
    onSuccess: (run) => {
      setLatestRecon(run);
      setReconFeedback({ kind: "success", text: `Reconciliation ${run.status} (${run.id})` });
      queryClient.invalidateQueries({ queryKey: ["admin-reconciliations"] });
    },
    onError: (err) => {
      setReconFeedback({ kind: "error", text: extractApiError(err, language).message });
    },
  });

  const adminTxns = useMemo(
    () => adminTxnsQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [adminTxnsQuery.data],
  );
  const reconRuns = useMemo(
    () => reconListQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [reconListQuery.data],
  );
  const auditLogs = useMemo(
    () => auditLogsQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [auditLogsQuery.data],
  );

  const displayRecon = latestRecon ?? reconRuns[0] ?? null;

  function openReverseModal(txn: TxnItem) {
    setReverseTarget(txn);
    setReverseReason("");
    setReverseKey(createIdempotencyKey());
    setReverseModalError(null);
    setTxnFeedback(null);
  }

  function handleReverseSubmit(e: FormEvent) {
    e.preventDefault();
    if (!reverseTarget || !reverseKey || reverseReason.trim().length < 5) return;
    setReverseModalError(null);
    reverseMutation.mutate({
      txnId: reverseTarget.id,
      reason: reverseReason.trim(),
      key: reverseKey,
    });
  }

  return (
    <div className="space-y-5">
      {/* Header & Tabs */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-bold text-fg">{ui.admin.title}</h2>
          <p className="text-xs text-muted">{ui.admin.subtitle}</p>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-1.5 rounded-2xl border border-line bg-surface p-1.5 sm:grid-cols-6">
        {(
          [
            { id: "TXNS", label: ui.admin.tabTransactions, icon: RotateCcw },
            { id: "ACCOUNTS", label: ui.admin.tabAccounts, icon: Lock },
            { id: "HFI", label: ui.admin.tabHoldsFees, icon: Coins },
            { id: "RECON", label: ui.admin.tabReconciliation, icon: Activity },
            { id: "AUDIT", label: ui.admin.tabAudit, icon: FileSearch },
            { id: "FX", label: ui.admin.tabFx, icon: ArrowLeftRight },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              data-testid={`admin-tab-${item.id}`}
              onClick={() => setTab(item.id)}
              className={`flex cursor-pointer items-center justify-center gap-1.5 rounded-xl px-2.5 py-2.5 text-xs font-semibold transition-colors ${
                active
                  ? "bg-accent text-accent-fg shadow-xs"
                  : "text-muted hover:bg-elevated hover:text-fg"
              }`}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{item.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: TRANSACTIONS & REVERSAL */}
      {tab === "TXNS" && (
        <div className="space-y-4">
          <Card>
            <CardContent className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-3">
              <div>
                <FieldLabel htmlFor="adm-txn-id">{ui.admin.searchTxnId}</FieldLabel>
                <Input
                  id="adm-txn-id"
                  value={txnIdFilter}
                  onChange={(e) => setTxnIdFilter(e.target.value)}
                  placeholder="UUID"
                  className="font-mono-code text-xs"
                />
              </div>
              <div>
                <FieldLabel htmlFor="adm-acc-id">{ui.admin.searchAccountId}</FieldLabel>
                <Input
                  id="adm-acc-id"
                  value={txnAccFilter}
                  onChange={(e) => setTxnAccFilter(e.target.value)}
                  placeholder="UUID"
                  className="font-mono-code text-xs"
                />
              </div>
              <div>
                <FieldLabel htmlFor="adm-status">{ui.accounts.status}</FieldLabel>
                <Select
                  id="adm-status"
                  value={txnStatusFilter}
                  onChange={(e) => setTxnStatusFilter(e.target.value)}
                >
                  <option value="">{ui.history.allStatuses}</option>
                  <option value="COMPLETED">{shared.transactionStatus.COMPLETED}</option>
                  <option value="REVERSED">{shared.transactionStatus.REVERSED}</option>
                  <option value="FAILED">{shared.transactionStatus.FAILED}</option>
                </Select>
              </div>
            </CardContent>
          </Card>

          {txnFeedback && (
            <div
              role={txnFeedback.kind === "error" ? "alert" : "status"}
              className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
                txnFeedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {txnFeedback.kind === "error" ? (
                <AlertCircle className="h-4 w-4 shrink-0" />
              ) : (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              )}
              <span>{txnFeedback.text}</span>
            </div>
          )}

          <Card>
            <CardContent className="divide-y divide-line p-0">
              {adminTxns.map((txn) => {
                const canReverse = txn.status === "COMPLETED" && txn.type !== "REVERSAL";
                return (
                  <div
                    key={txn.id}
                    data-testid="admin-txn-row"
                    className="flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:px-5"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-fg">
                          {shared.transactionType[txn.type]} ·{" "}
                          {formatMoney(txn.amount, txn.currency_code, { showCode: true })}
                        </span>
                        <Badge variant={txnStatusVariant(txn.status)}>
                          {shared.transactionStatus[txn.status]}
                        </Badge>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                        <span className="font-mono-code text-[11px]">{txn.id}</span>
                        <span>•</span>
                        <span>{txn.memo || shared.category[txn.category]}</span>
                        <span>•</span>
                        <span>
                          {formatTimestamp(txn.created_at, {
                            locale: language,
                            timezone: user?.timezone,
                          })}
                        </span>
                      </div>
                    </div>

                    {canReverse && (
                      <Button
                        variant="outline"
                        size="sm"
                        data-testid="admin-reverse-btn"
                        onClick={() => openReverseModal(txn)}
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        <span>{ui.admin.reverseBtn}</span>
                      </Button>
                    )}
                  </div>
                );
              })}

              {adminTxnsQuery.hasNextPage && (
                <div className="p-4 text-center">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={adminTxnsQuery.isFetchingNextPage}
                    onClick={() => adminTxnsQuery.fetchNextPage()}
                  >
                    {adminTxnsQuery.isFetchingNextPage
                      ? ui.history.loadingMore
                      : ui.history.loadMore}
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* TAB 2: ACCOUNT CONTROLS */}
      {tab === "ACCOUNTS" && (
        <Card className="mx-auto max-w-xl">
          <CardHeader>
            <div>
              <CardTitle>{ui.admin.freezeTitle}</CardTitle>
              <p className="mt-1 text-xs text-muted">{ui.admin.freezeSubtitle}</p>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {controlFeedback && (
              <div
                role={controlFeedback.kind === "error" ? "alert" : "status"}
                className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
                  controlFeedback.kind === "error"
                    ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                    : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                }`}
              >
                {controlFeedback.kind === "error" ? (
                  <AlertCircle className="h-4 w-4 shrink-0" />
                ) : (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                )}
                <span>{controlFeedback.text}</span>
              </div>
            )}

            <div>
              <FieldLabel htmlFor="ctrl-acc">{ui.admin.targetAccountId}</FieldLabel>
              <Input
                id="ctrl-acc"
                value={controlAccountId}
                onChange={(e) => setControlAccountId(e.target.value)}
                placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                className="font-mono-code"
              />
            </div>

            <div>
              <FieldLabel htmlFor="ctrl-reason">{ui.admin.reasonLabel}</FieldLabel>
              <Input
                id="ctrl-reason"
                value={controlReason}
                onChange={(e) => setControlReason(e.target.value)}
                placeholder={ui.admin.reasonPlaceholder}
              />
            </div>

            <div className="flex flex-col gap-2 sm:flex-row">
              <Button
                variant="danger"
                className="flex-1"
                disabled={
                  accountControlMutation.isPending ||
                  !controlAccountId.trim() ||
                  controlReason.trim().length < 5
                }
                onClick={() => {
                  setControlFeedback(null);
                  accountControlMutation.mutate({
                    action: "freeze",
                    accountId: controlAccountId.trim(),
                    reason: controlReason.trim(),
                  });
                }}
              >
                <Lock className="h-4 w-4" />
                <span>{ui.admin.freezeBtn}</span>
              </Button>
              <Button
                variant="secondary"
                className="flex-1"
                disabled={
                  accountControlMutation.isPending ||
                  !controlAccountId.trim() ||
                  controlReason.trim().length < 5
                }
                onClick={() => {
                  setControlFeedback(null);
                  accountControlMutation.mutate({
                    action: "unfreeze",
                    accountId: controlAccountId.trim(),
                    reason: controlReason.trim(),
                  });
                }}
              >
                <Unlock className="h-4 w-4" />
                <span>{ui.admin.unfreezeBtn}</span>
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* TAB 3: RECONCILIATION */}
      {tab === "RECON" && (
        <div className="space-y-4">
          <Card>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 p-5">
              <div>
                <h3 className="text-sm font-bold text-fg">{ui.admin.latestRun}</h3>
                <p className="mt-0.5 text-xs text-muted">
                  I-1 Double-Entry • I-2 Balances • I-3 Conservation • Orphan Lines
                </p>
              </div>
              <Button
                variant="primary"
                data-testid="run-reconciliation-btn"
                disabled={triggerReconMutation.isPending}
                onClick={() => {
                  setReconFeedback(null);
                  triggerReconMutation.mutate();
                }}
              >
                <Play className="h-4 w-4" />
                <span>
                  {triggerReconMutation.isPending
                    ? ui.admin.runningReconciliation
                    : ui.admin.runReconciliationBtn}
                </span>
              </Button>
            </CardContent>
          </Card>

          {reconFeedback && (
            <div
              role={reconFeedback.kind === "error" ? "alert" : "status"}
              className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
                reconFeedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{reconFeedback.text}</span>
            </div>
          )}

          {displayRecon && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4" data-testid="recon-summary-cards">
              {[
                {
                  title: ui.admin.checkI1,
                  ok: readCheckPassed(displayRecon.checks_summary, "I1_journal_balance"),
                  meta: `${ui.admin.checkedJournals}: ${readCheckNumber(displayRecon.checks_summary, "I1_journal_balance", "checked_journals")}`,
                },
                {
                  title: ui.admin.checkI2,
                  ok: readCheckPassed(displayRecon.checks_summary, "I2_account_balance_consistency"),
                  meta: `${ui.admin.checkedAccounts}: ${readCheckNumber(displayRecon.checks_summary, "I2_account_balance_consistency", "checked_accounts")}`,
                },
                {
                  title: ui.admin.checkI3,
                  ok: readCheckPassed(displayRecon.checks_summary, "I3_system_conservation"),
                  meta: "THB • USD • LAK",
                },
                {
                  title: ui.admin.checkOrphan,
                  ok: readCheckPassed(displayRecon.checks_summary, "non_completed_orphan_lines"),
                  meta: `${ui.admin.orphanCount}: ${readCheckNumber(displayRecon.checks_summary, "non_completed_orphan_lines", "orphan_count")}`,
                },
              ].map((card) => (
                <Card key={card.title}>
                  <CardContent className="p-4">
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant={card.ok ? "credit" : "debit"}>
                        {card.ok ? ui.admin.passed : ui.admin.failed}
                      </Badge>
                      {card.ok ? (
                        <CheckCircle2 className="h-4 w-4 text-credit" />
                      ) : (
                        <ShieldAlert className="h-4 w-4 text-debit" />
                      )}
                    </div>
                    <div className="mt-3 text-xs font-semibold text-fg">{card.title}</div>
                    <div className="mt-1 text-[11px] text-muted">{card.meta}</div>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}

          <Card>
            <CardHeader>
              <CardTitle>{ui.admin.pastRuns}</CardTitle>
            </CardHeader>
            <CardContent className="divide-y divide-line pt-0">
              {reconRuns.map((run) => (
                <div
                  key={run.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-3 text-xs"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge variant={run.status === "PASSED" ? "credit" : "debit"}>
                        {run.status}
                      </Badge>
                      <span className="font-semibold text-fg">{run.run_type}</span>
                    </div>
                    <div className="mt-1 font-mono-code text-[11px] text-muted">{run.id}</div>
                  </div>
                  <div className="text-muted">
                    {formatTimestamp(run.completed_at ?? run.started_at, {
                      locale: language,
                      timezone: user?.timezone,
                      includeSeconds: true,
                    })}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {/* TAB 4: AUDIT LOGS */}
      {tab === "AUDIT" && (
        <div className="space-y-4">
          <Card>
            <CardContent className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-3">
              <div>
                <FieldLabel htmlFor="aud-action">{ui.admin.auditAction}</FieldLabel>
                <Input
                  id="aud-action"
                  value={auditAction}
                  onChange={(e) => setAuditAction(e.target.value)}
                  placeholder="TRANSFER"
                />
              </div>
              <div>
                <FieldLabel htmlFor="aud-result">{ui.admin.auditResult}</FieldLabel>
                <Select
                  id="aud-result"
                  value={auditResult}
                  onChange={(e) => setAuditResult(e.target.value)}
                >
                  <option value="">{ui.admin.allResults}</option>
                  <option value="SUCCESS">SUCCESS</option>
                  <option value="FAILURE">FAILURE</option>
                  <option value="DENIED">DENIED</option>
                </Select>
              </div>
              <div>
                <FieldLabel htmlFor="aud-req">{ui.admin.auditRequestId}</FieldLabel>
                <Input
                  id="aud-req"
                  value={auditReqId}
                  onChange={(e) => setAuditReqId(e.target.value)}
                  placeholder="UUID"
                  className="font-mono-code text-xs"
                />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="divide-y divide-line p-0">
              {auditLogs.length === 0 && !auditLogsQuery.isLoading ? (
                <p className="p-6 text-center text-xs text-muted">{ui.admin.noAuditLogs}</p>
              ) : (
                auditLogs.map((log) => (
                  <div
                    key={log.id}
                    className="flex flex-col gap-1.5 px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between sm:px-5"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono-code font-semibold text-fg">{log.action}</span>
                        <Badge
                          variant={
                            log.result === "SUCCESS"
                              ? "credit"
                              : log.result === "DENIED"
                                ? "warn"
                                : "debit"
                          }
                        >
                          {log.result}
                        </Badge>
                        <span className="text-muted">
                          {log.actor_role} → {log.target_type}
                        </span>
                      </div>
                      <div className="mt-1 truncate font-mono-code text-[11px] text-muted">
                        req={log.request_id} · target={log.target_id}
                      </div>
                    </div>
                    <div className="shrink-0 text-muted">
                      {formatTimestamp(log.created_at, {
                        locale: language,
                        timezone: user?.timezone,
                        includeSeconds: true,
                      })}
                    </div>
                  </div>
                ))
              )}

              {auditLogsQuery.hasNextPage && (
                <div className="p-4 text-center">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={auditLogsQuery.isFetchingNextPage}
                    onClick={() => auditLogsQuery.fetchNextPage()}
                  >
                    {auditLogsQuery.isFetchingNextPage
                      ? ui.history.loadingMore
                      : ui.history.loadMore}
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Reversal Modal */}
      <Modal
        open={Boolean(reverseTarget)}
        onClose={() => {
          setReverseTarget(null);
          setReverseKey(null);
          setReverseModalError(null);
        }}
        title={ui.admin.reverseModalTitle}
      >
        {reverseTarget && (
          <form onSubmit={handleReverseSubmit} className="space-y-4">
            <p className="text-xs text-muted">{ui.admin.reverseModalBody}</p>
            <div className="rounded-xl border border-line bg-elevated p-3 text-xs">
              <div className="font-semibold text-fg">
                {shared.transactionType[reverseTarget.type]} ·{" "}
                {formatMoney(reverseTarget.amount, reverseTarget.currency_code, { showCode: true })}
              </div>
              <div className="mt-1 font-mono-code text-[11px] text-muted">{reverseTarget.id}</div>
            </div>

            {reverseModalError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{reverseModalError}</span>
              </div>
            )}

            <div>
              <FieldLabel htmlFor="rev-reason">{ui.admin.reasonLabel}</FieldLabel>
              <Input
                id="rev-reason"
                data-testid="reverse-reason-input"
                required
                minLength={5}
                value={reverseReason}
                onChange={(e) => {
                  setReverseReason(e.target.value);
                  setReverseKey(createIdempotencyKey());
                }}
                placeholder={ui.admin.reasonPlaceholder}
              />
            </div>

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setReverseTarget(null);
                  setReverseKey(null);
                  setReverseModalError(null);
                }}
              >
                {shared.common.cancel}
              </Button>
              <Button
                type="submit"
                variant="danger"
                data-testid="confirm-reverse-btn"
                disabled={reverseMutation.isPending || reverseReason.trim().length < 5}
              >
                {reverseMutation.isPending ? ui.admin.reversing : ui.admin.confirmReverse}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      {/* TAB 6: HOLDS, FEES & INTEREST */}
      {tab === "HFI" && (
        <div className="space-y-4">
          {hfiFeedback && (
            <div
              data-testid="hfi-feedback"
              role={hfiFeedback.kind === "error" ? "alert" : "status"}
              className={`rounded-xl border p-3 text-xs ${
                hfiFeedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {hfiFeedback.text}
            </div>
          )}

          <Card>
            <CardContent className="p-4">
              <FieldLabel htmlFor="hfi-account">{ui.admin.hfiSelectAccount}</FieldLabel>
              <Select
                id="hfi-account"
                value={activeHfiAccountId}
                onChange={(e) => setHfiAccountId(e.target.value)}
              >
                {(adminAccountsQuery.data?.accounts ?? []).map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.account_number} ({acc.currency_code}) — Avail {acc.available_balance} /
                    Ledger {acc.ledger_balance}
                  </option>
                ))}
              </Select>
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>{ui.admin.hfiHoldTitle}</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    setHfiFeedback(null);
                    placeHoldMutation.mutate();
                  }}
                  className="space-y-3"
                >
                  <div>
                    <FieldLabel htmlFor="hfi-hold-amt">{ui.admin.hfiAmount}</FieldLabel>
                    <Input
                      id="hfi-hold-amt"
                      value={hfiHoldAmount}
                      onChange={(e) => setHfiHoldAmount(e.target.value)}
                      placeholder="100.00"
                      required
                    />
                  </div>
                  <div>
                    <FieldLabel htmlFor="hfi-hold-reason">{ui.admin.hfiReason}</FieldLabel>
                    <Input
                      id="hfi-hold-reason"
                      value={hfiHoldReason}
                      onChange={(e) => setHfiHoldReason(e.target.value)}
                      placeholder="Merchant pre-auth"
                      minLength={3}
                      required
                    />
                  </div>
                  <Button
                    type="submit"
                    data-testid="hfi-place-hold-btn"
                    disabled={!activeHfiAccountId || placeHoldMutation.isPending}
                  >
                    {ui.admin.hfiPlaceHoldBtn}
                  </Button>
                </form>

                <div className="space-y-2 border-t border-line pt-3">
                  {(adminHoldsQuery.data?.items ?? []).map((h) => (
                    <div
                      key={h.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-elevated/40 p-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-semibold text-fg">
                          {formatMoney(h.amount, h.currency_code, { showCode: true })} · {h.status}
                        </div>
                        <div className="truncate text-[11px] text-muted">{h.reason}</div>
                      </div>
                      {h.status === "ACTIVE" && (
                        <div className="flex items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            data-testid="hfi-release-btn"
                            disabled={holdActionMutation.isPending}
                            onClick={() =>
                              holdActionMutation.mutate({ holdId: h.id, mode: "release" })
                            }
                          >
                            {ui.admin.hfiReleaseBtn}
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            data-testid="hfi-capture-btn"
                            disabled={holdActionMutation.isPending}
                            onClick={() =>
                              holdActionMutation.mutate({ holdId: h.id, mode: "capture" })
                            }
                          >
                            {ui.admin.hfiCaptureBtn}
                          </Button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>{ui.admin.hfiFeeTitle}</CardTitle>
                </CardHeader>
                <CardContent>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      setHfiFeedback(null);
                      chargeFeeMutation.mutate();
                    }}
                    className="space-y-3"
                  >
                    <div>
                      <FieldLabel htmlFor="hfi-fee-amt">{ui.admin.hfiAmount}</FieldLabel>
                      <Input
                        id="hfi-fee-amt"
                        value={hfiFeeAmount}
                        onChange={(e) => setHfiFeeAmount(e.target.value)}
                        placeholder="15.00"
                        required
                      />
                    </div>
                    <div>
                      <FieldLabel htmlFor="hfi-fee-desc">{ui.admin.hfiReason}</FieldLabel>
                      <Input
                        id="hfi-fee-desc"
                        value={hfiFeeDesc}
                        onChange={(e) => setHfiFeeDesc(e.target.value)}
                        placeholder="Monthly service fee"
                        minLength={3}
                        required
                      />
                    </div>
                    <Button
                      type="submit"
                      data-testid="hfi-charge-fee-btn"
                      disabled={!activeHfiAccountId || chargeFeeMutation.isPending}
                    >
                      {ui.admin.hfiChargeFeeBtn}
                    </Button>
                  </form>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>{ui.admin.hfiInterestTitle}</CardTitle>
                </CardHeader>
                <CardContent>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      setHfiFeedback(null);
                      runInterestMutation.mutate();
                    }}
                    className="space-y-3"
                  >
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <FieldLabel htmlFor="int-start">{ui.admin.hfiPeriodStart}</FieldLabel>
                        <Input
                          id="int-start"
                          type="date"
                          value={hfiPeriodStart}
                          onChange={(e) => setHfiPeriodStart(e.target.value)}
                          required
                        />
                      </div>
                      <div>
                        <FieldLabel htmlFor="int-end">{ui.admin.hfiPeriodEnd}</FieldLabel>
                        <Input
                          id="int-end"
                          type="date"
                          value={hfiPeriodEnd}
                          onChange={(e) => setHfiPeriodEnd(e.target.value)}
                          required
                        />
                      </div>
                    </div>
                    <Button
                      type="submit"
                      data-testid="hfi-run-interest-btn"
                      disabled={runInterestMutation.isPending}
                    >
                      {ui.admin.hfiRunInterestBtn}
                    </Button>
                  </form>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: FX RATES */}
      {tab === "FX" && (
        <div className="space-y-4">
          {fxFeedback && (
            <div
              data-testid="fx-feedback"
              role={fxFeedback.kind === "error" ? "alert" : "status"}
              className={`rounded-xl border p-3 text-xs ${
                fxFeedback.kind === "error"
                  ? "border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              {fxFeedback.text}
            </div>
          )}

          <Card>
            <CardHeader>
              <CardTitle>{ui.admin.fxUpdateTitle}</CardTitle>
            </CardHeader>
            <CardContent>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  setFxFeedback(null);
                  updateFxMutation.mutate();
                }}
                className="grid grid-cols-1 gap-3 sm:grid-cols-5 sm:items-end"
              >
                <div>
                  <FieldLabel htmlFor="fx-base">{ui.admin.fxBase}</FieldLabel>
                  <Select
                    id="fx-base"
                    value={fxBase}
                    onChange={(e) => setFxBase(e.target.value as CurrencyCode)}
                  >
                    <option value="USD">USD</option>
                    <option value="THB">THB</option>
                    <option value="LAK">LAK</option>
                  </Select>
                </div>
                <div>
                  <FieldLabel htmlFor="fx-quote">{ui.admin.fxQuote}</FieldLabel>
                  <Select
                    id="fx-quote"
                    value={fxQuote}
                    onChange={(e) => setFxQuote(e.target.value as CurrencyCode)}
                  >
                    <option value="LAK">LAK</option>
                    <option value="THB">THB</option>
                    <option value="USD">USD</option>
                  </Select>
                </div>
                <div>
                  <FieldLabel htmlFor="fx-rate">{ui.admin.fxRate}</FieldLabel>
                  <Input
                    id="fx-rate"
                    value={fxRateInput}
                    onChange={(e) => setFxRateInput(e.target.value)}
                    required
                  />
                </div>
                <div>
                  <FieldLabel htmlFor="fx-spread">{ui.admin.fxSpreadBps}</FieldLabel>
                  <Input
                    id="fx-spread"
                    type="number"
                    min={0}
                    max={2000}
                    value={fxSpreadBps}
                    onChange={(e) => setFxSpreadBps(e.target.value)}
                  />
                </div>
                <Button
                  type="submit"
                  data-testid="fx-save-rate-btn"
                  disabled={updateFxMutation.isPending || fxBase === fxQuote}
                >
                  {ui.admin.fxSaveBtn}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{ui.admin.fxTitle}</CardTitle>
            </CardHeader>
            <CardContent className="divide-y divide-line pt-0">
              {(fxRatesQuery.data?.rates ?? []).map((r) => (
                <div
                  key={r.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-3 text-xs"
                >
                  <div className="font-bold text-fg">
                    {r.base_currency} → {r.quote_currency}
                  </div>
                  <div className="font-mono-code text-fg">
                    {r.rate} ({r.spread_bps} bps)
                  </div>
                  <div className="text-muted">
                    {formatTimestamp(r.effective_at, {
                      locale: language,
                      timezone: user?.timezone,
                    })}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
