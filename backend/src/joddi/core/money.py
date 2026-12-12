"""Strict Decimal monetary parsing, formatting, currency limits, and UTC+7 day windows."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from joddi.core.config import Settings, get_settings
from joddi.core.enums import CURRENCY_MINOR_UNITS, CurrencyCode

_DECIMAL_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
VIENTIANE_TZ = ZoneInfo("Asia/Vientiane")


@dataclass(frozen=True)
class CurrencyLimits:
    """Environment-configured transaction limits for a single currency (SRS Section 5.6)."""

    per_transaction_max: Decimal
    daily_outgoing_max: Decimal
    simulated_deposit_max: Decimal


def parse_monetary_amount(raw: str, currency: CurrencyCode) -> Decimal:
    """Parse strictly positive decimal string enforcing exact currency minor-unit precision."""
    if not isinstance(raw, str) or not _DECIMAL_PATTERN.match(raw):
        raise ValueError("Amount must be a positive decimal string without spaces or exponent.")

    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal amount.") from exc

    if not value.is_finite() or value <= 0:
        raise ValueError("Amount must be strictly greater than zero.")
    if value >= Decimal("1e15"):
        raise ValueError("Amount exceeds maximum supported precision (15 integer digits).")

    minor_units = CURRENCY_MINOR_UNITS[currency]
    frac_digits = len(raw.split(".", 1)[1]) if "." in raw else 0
    if frac_digits > minor_units:
        if minor_units == 0:
            raise ValueError(f"{currency.value} does not allow fractional minor units.")
        raise ValueError(
            f"{currency.value} allows at most {minor_units} decimal places (got {frac_digits})."
        )

    quantizer = Decimal("1") if minor_units == 0 else Decimal(f"1e-{minor_units}")
    try:
        return value.quantize(quantizer)
    except InvalidOperation as exc:
        raise ValueError("Amount exceeds supported numeric precision.") from exc


def format_monetary_amount(value: Decimal, currency: CurrencyCode) -> str:
    """Serialize Decimal as string matching currency minor-unit precision (CUR-2)."""
    minor_units = CURRENCY_MINOR_UNITS[currency]
    if minor_units == 0:
        quantized = value.quantize(Decimal("1"))
        return format(quantized, "f")
    quantizer = Decimal(f"1e-{minor_units}")
    quantized = value.quantize(quantizer)
    return format(quantized, f".{minor_units}f")


def get_currency_limits(currency: CurrencyCode, settings: Settings | None = None) -> CurrencyLimits:
    """Return configured per-transaction, daily outgoing, and deposit limits for a currency."""
    cfg = settings or get_settings()
    if currency == CurrencyCode.LAK:
        return CurrencyLimits(
            per_transaction_max=cfg.limit_per_txn_max_lak,
            daily_outgoing_max=cfg.limit_daily_outgoing_max_lak,
            simulated_deposit_max=cfg.limit_simulated_deposit_max_lak,
        )
    if currency == CurrencyCode.USD:
        return CurrencyLimits(
            per_transaction_max=cfg.limit_per_txn_max_usd,
            daily_outgoing_max=cfg.limit_daily_outgoing_max_usd,
            simulated_deposit_max=cfg.limit_simulated_deposit_max_usd,
        )
    return CurrencyLimits(
        per_transaction_max=cfg.limit_per_txn_max_thb,
        daily_outgoing_max=cfg.limit_daily_outgoing_max_thb,
        simulated_deposit_max=cfg.limit_simulated_deposit_max_thb,
    )


def vientiane_day_bounds_utc(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Return [start_utc, end_utc) for the current calendar day in Asia/Vientiane (UTC+7)."""
    current = (now or datetime.now(UTC)).astimezone(VIENTIANE_TZ)
    start_local = datetime.combine(current.date(), time.min, tzinfo=VIENTIANE_TZ)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def vientiane_date_range_to_utc(
    from_date: date | None, to_date: date | None
) -> tuple[datetime | None, datetime | None]:
    """Convert inclusive Asia/Vientiane YYYY-MM-DD bounds to [start_utc, exclusive_end_utc)."""
    start_utc = (
        datetime.combine(from_date, time.min, tzinfo=VIENTIANE_TZ).astimezone(UTC)
        if from_date is not None
        else None
    )
    end_utc = (
        datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=VIENTIANE_TZ).astimezone(UTC)
        if to_date is not None
        else None
    )
    return start_utc, end_utc
