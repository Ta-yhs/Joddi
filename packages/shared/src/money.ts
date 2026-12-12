import Decimal from "decimal.js";

export type CurrencyCode = "LAK" | "USD" | "THB";

export interface CurrencyMeta {
  code: CurrencyCode;
  minorUnits: 0 | 2;
  symbol: string;
  labelEn: string;
  labelTh: string;
}

export const CURRENCY_META: Record<CurrencyCode, CurrencyMeta> = {
  LAK: {
    code: "LAK",
    minorUnits: 0,
    symbol: "₭",
    labelEn: "Lao Kip",
    labelTh: "กีบลาว",
  },
  USD: {
    code: "USD",
    minorUnits: 2,
    symbol: "$",
    labelEn: "US Dollar",
    labelTh: "ดอลลาร์สหรัฐ",
  },
  THB: {
    code: "THB",
    minorUnits: 2,
    symbol: "฿",
    labelEn: "Thai Baht",
    labelTh: "บาทไทย",
  },
};

function getCurrencyMinorUnits(currency: CurrencyCode): 0 | 2 {
  return CURRENCY_META[currency].minorUnits;
}

/**
 * Validate a decimal monetary string against CUR-1 / CUR-2 rules:
 * strictly positive (> 0), numeric decimal string (no floats), and matching currency minor units.
 */
export function validateAmountString(
  raw: string,
  currency: CurrencyCode,
): { valid: true; normalized: string } | { valid: false; reason: "EMPTY" | "INVALID_FORMAT" | "NON_POSITIVE" | "INVALID_PRECISION" } {
  const trimmed = raw.trim().replaceAll(",", "");
  if (!trimmed) {
    return { valid: false, reason: "EMPTY" };
  }
  if (!/^\d+(\.\d+)?$/.test(trimmed)) {
    return { valid: false, reason: "INVALID_FORMAT" };
  }

  const decimal = new Decimal(trimmed);
  if (decimal.lte(0)) {
    return { valid: false, reason: "NON_POSITIVE" };
  }

  const minorUnits = getCurrencyMinorUnits(currency);
  const dotIndex = trimmed.indexOf(".");
  const fractionDigits = dotIndex === -1 ? 0 : trimmed.length - dotIndex - 1;

  if (fractionDigits > minorUnits) {
    return { valid: false, reason: "INVALID_PRECISION" };
  }

  return { valid: true, normalized: decimal.toFixed(minorUnits) };
}

/**
 * Format a decimal string amount for display without floating-point conversion.
 * Examples:
 * - formatMoney("250000", "LAK") -> "250,000 LAK"
 * - formatMoney("125.50", "USD") -> "125.50 USD"
 */
export function formatMoney(
  amount: string,
  currency: CurrencyCode,
  options?: { showSymbol?: boolean; showCode?: boolean; signed?: boolean },
): string {
  const showSymbol = options?.showSymbol ?? false;
  const showCode = options?.showCode ?? !showSymbol;
  const signed = options?.signed ?? false;

  const decimal = new Decimal(amount);
  const isNegative = decimal.isNegative();
  const isPositive = decimal.gt(0);
  const minorUnits = getCurrencyMinorUnits(currency);
  const fixed = decimal.abs().toFixed(minorUnits);

  const [intPart = "0", fracPart] = fixed.split(".");
  const groupedInt = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const formattedNumber = fracPart !== undefined ? `${groupedInt}.${fracPart}` : groupedInt;

  const signPrefix = isNegative ? "-" : signed && isPositive ? "+" : "";
  const symbolPrefix = showSymbol ? CURRENCY_META[currency].symbol : "";
  const codeSuffix = showCode ? ` ${currency}` : "";

  return `${signPrefix}${symbolPrefix}${formattedNumber}${codeSuffix}`;
}

export function compareAmounts(left: string, right: string): -1 | 0 | 1 {
  const result = new Decimal(left).comparedTo(new Decimal(right));
  if (result < 0) return -1;
  if (result > 0) return 1;
  return 0;
}

export function sumAmounts(amounts: readonly string[], currency: CurrencyCode): string {
  const total = amounts.reduce((acc, item) => acc.plus(new Decimal(item)), new Decimal(0));
  return total.toFixed(getCurrencyMinorUnits(currency));
}

export function ratioOfAmounts(part: string, total: string): number {
  const denom = new Decimal(total);
  if (denom.lte(0)) return 0;
  return new Decimal(part).div(denom).toNumber();
}
