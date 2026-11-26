export const DEFAULT_TIMEZONE = "Asia/Vientiane";

export type SupportedLocale = "en" | "th";

function toIntlLocale(locale: SupportedLocale): string {
  return locale === "th" ? "th-TH" : "en-US";
}

/**
 * Format an ISO 8601 UTC timestamp string in the user's timezone (default Asia/Vientiane).
 */
export function formatTimestamp(
  isoUtc: string,
  options?: {
    timezone?: string;
    locale?: SupportedLocale;
    includeSeconds?: boolean;
  },
): string {
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) {
    return isoUtc;
  }

  const timeZone = options?.timezone || DEFAULT_TIMEZONE;
  const locale = toIntlLocale(options?.locale ?? "en");

  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone,
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: options?.includeSeconds ? "2-digit" : undefined,
      hour12: false,
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(locale, {
      timeZone: DEFAULT_TIMEZONE,
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(date);
  }
}

export function formatDateOnly(
  isoDateOrTimestamp: string,
  options?: {
    timezone?: string;
    locale?: SupportedLocale;
  },
): string {
  const date = new Date(isoDateOrTimestamp);
  if (Number.isNaN(date.getTime())) {
    return isoDateOrTimestamp;
  }

  const timeZone = options?.timezone || DEFAULT_TIMEZONE;
  const locale = toIntlLocale(options?.locale ?? "en");

  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone,
      year: "numeric",
      month: "short",
      day: "2-digit",
    }).format(date);
  } catch {
    return isoDateOrTimestamp;
  }
}
