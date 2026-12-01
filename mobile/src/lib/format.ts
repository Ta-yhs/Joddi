import type { CurrencyCode } from "@joddi/shared";
import type { components } from "@joddi/shared/api";

export type AccountStatus = components["schemas"]["AccountStatus"];
export type TransactionStatus = components["schemas"]["TransactionStatus"];
export type TransactionType = components["schemas"]["TransactionType"];
export type TransactionCategory = components["schemas"]["TransactionCategory"];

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

export function currencyGradientColors(currency: CurrencyCode): [string, string, string] {
  switch (currency) {
    case "THB":
      return ["#0ea5e9", "#2563eb", "#1e3a8a"];
    case "USD":
      return ["#10b981", "#0d9488", "#064e3b"];
    case "LAK":
      return ["#f59e0b", "#ea580c", "#78350f"];
  }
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
