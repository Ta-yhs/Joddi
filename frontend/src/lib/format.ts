import type { CurrencyCode } from "@joddi/shared";

export {
  ALL_CATEGORIES,
  SUPPORTED_CURRENCIES,
  accountStatusVariant,
  maskAccountNumber,
  txnStatusVariant,
  type AccountStatus,
  type TransactionCategory,
  type TransactionStatus,
  type TransactionType,
} from "@joddi/shared";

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
