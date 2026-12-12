import type { components } from "./api/schema.d.ts";
import type { CurrencyCode } from "./money.ts";

export type AccountStatus = components["schemas"]["AccountStatus"];
export type TransactionStatus = components["schemas"]["TransactionStatus"];
export type TransactionType = components["schemas"]["TransactionType"];
export type TransactionCategory = components["schemas"]["TransactionCategory"];
export type TransactionResponse = components["schemas"]["TransactionResponse"];

export const SUPPORTED_CURRENCIES: CurrencyCode[] = ["THB", "USD", "LAK"];

export const ALL_CATEGORIES: TransactionCategory[] = [
  "FOOD",
  "TRANSPORT",
  "SHOPPING",
  "BILLS",
  "SALARY",
  "TRANSFER",
  "OTHER",
];

export function maskAccountNumber(accountNumber: string): string {
  if (accountNumber.length <= 4) return "****";
  return `****${accountNumber.slice(-4)}`;
}

export function accountStatusVariant(status: AccountStatus): "credit" | "warn" | "neutral" {
  switch (status) {
    case "ACTIVE":
      return "credit";
    case "FROZEN":
      return "warn";
    case "CLOSED":
      return "neutral";
  }
}

export function txnStatusVariant(
  status: TransactionStatus,
): "credit" | "debit" | "warn" | "neutral" {
  switch (status) {
    case "COMPLETED":
      return "credit";
    case "FAILED":
      return "debit";
    case "REVERSED":
      return "warn";
    default:
      return "neutral";
  }
}

export interface ClassifiedTransaction {
  isCredit: boolean;
  isSelfTransfer: boolean;
  isOutgoingSpending: boolean;
  displayAmount: string;
  displayCurrency: CurrencyCode;
}

/**
 * Determine credit/debit direction, spending eligibility, and effective recipient FX currency/amount
 * for the currently authenticated customer's owned accounts.
 */
export function classifyTransactionForUser(
  txn: Pick<
    TransactionResponse,
    | "type"
    | "status"
    | "source_account_id"
    | "destination_account_id"
    | "amount"
    | "currency_code"
    | "destination_amount"
    | "destination_currency_code"
  >,
  ownedAccountIds: ReadonlySet<string>,
): ClassifiedTransaction {
  const srcOwned = Boolean(txn.source_account_id && ownedAccountIds.has(txn.source_account_id));
  const dstOwned = Boolean(
    txn.destination_account_id && ownedAccountIds.has(txn.destination_account_id),
  );
  const isSelfTransfer =
    (txn.type === "TRANSFER" || txn.type === "REVERSAL") && srcOwned && dstOwned;

  let isCredit = false;
  if (txn.type === "DEPOSIT" || txn.type === "INTEREST") {
    isCredit = true;
  } else if (txn.type === "TRANSFER" || txn.type === "REVERSAL") {
    isCredit = dstOwned && !srcOwned;
  }

  const isOutgoingSpending =
    txn.status === "COMPLETED" &&
    (txn.type === "WITHDRAWAL" ||
      txn.type === "FEE" ||
      (txn.type === "TRANSFER" && srcOwned && !dstOwned));

  const useDestinationFx =
    isCredit && Boolean(txn.destination_amount && txn.destination_currency_code);

  const displayAmount = useDestinationFx ? txn.destination_amount! : txn.amount;
  const displayCurrency = useDestinationFx
    ? txn.destination_currency_code!
    : txn.currency_code;

  return {
    isCredit,
    isSelfTransfer,
    isOutgoingSpending,
    displayAmount,
    displayCurrency,
  };
}
