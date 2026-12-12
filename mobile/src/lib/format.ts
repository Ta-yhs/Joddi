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
