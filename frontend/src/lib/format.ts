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

export function currencyStripClass(currency: CurrencyCode): string {
  switch (currency) {
    case "THB":
      return "bg-thb";
    case "USD":
      return "bg-usd";
    case "LAK":
      return "bg-lak";
  }
}

export function currencyHeroGradientClass(currency: CurrencyCode): string {
  switch (currency) {
    case "THB":
      return "bg-gradient-to-br from-sky-500 via-blue-600 to-indigo-800 dark:from-sky-500/90 dark:via-blue-600 dark:to-slate-900";
    case "USD":
      return "bg-gradient-to-br from-emerald-500 via-teal-600 to-emerald-900 dark:from-emerald-500/90 dark:via-emerald-700 dark:to-slate-900";
    case "LAK":
      return "bg-gradient-to-br from-amber-500 via-orange-600 to-amber-900 dark:from-amber-500/90 dark:via-orange-700 dark:to-slate-900";
  }
}

export function currencyAccentText(currency: CurrencyCode): string {
  switch (currency) {
    case "THB":
      return "text-sky-500 dark:text-sky-400";
    case "USD":
      return "text-emerald-600 dark:text-emerald-400";
    case "LAK":
      return "text-amber-600 dark:text-amber-400";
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
