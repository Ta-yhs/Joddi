const DEFAULT_TIMEZONE = "Asia/Vientiane";
const DATE_ONLY_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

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
  const secondOpt = options?.includeSeconds ? "2-digit" : undefined;

  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone,
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: secondOpt,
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
      second: secondOpt,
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
  const locale = toIntlLocale(options?.locale ?? "en");
  const dateOnlyMatch = DATE_ONLY_PATTERN.exec(isoDateOrTimestamp.trim());
  if (dateOnlyMatch) {
    const year = Number(dateOnlyMatch[1]);
    const month = Number(dateOnlyMatch[2]);
    const day = Number(dateOnlyMatch[3]);
    const utcNoon = new Date(Date.UTC(year, month - 1, day, 12, 0, 0));
    if (
      utcNoon.getUTCFullYear() !== year ||
      utcNoon.getUTCMonth() !== month - 1 ||
      utcNoon.getUTCDate() !== day
    ) {
      return isoDateOrTimestamp;
    }
    return new Intl.DateTimeFormat(locale, {
      timeZone: "UTC",
      year: "numeric",
      month: "short",
      day: "2-digit",
    }).format(utcNoon);
  }

  const date = new Date(isoDateOrTimestamp);
  if (Number.isNaN(date.getTime())) {
    return isoDateOrTimestamp;
  }

  const timeZone = options?.timezone || DEFAULT_TIMEZONE;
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
