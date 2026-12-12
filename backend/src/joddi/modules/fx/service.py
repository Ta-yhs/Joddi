"""FX conversion calculation, quoting, and admin rate management service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID

from fastapi import status
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from joddi.core.enums import CURRENCY_MINOR_UNITS, AuditResult, CurrencyCode
from joddi.core.errors import AppError, ErrorCode
from joddi.core.money import format_monetary_amount, parse_monetary_amount
from joddi.modules.audit.service import AuditService
from joddi.modules.fx.models import ExchangeRate
from joddi.modules.identity.models import User


@dataclass(frozen=True)
class FxConversionQuote:
    """Deterministic banker's-rounded FX conversion quote."""

    from_currency: CurrencyCode
    to_currency: CurrencyCode
    source_amount: Decimal
    destination_amount: Decimal
    mid_rate: Decimal
    effective_rate: Decimal
    spread_bps: int
    rate_id: UUID | None


def _quantize_for_currency(amount: Decimal, currency: CurrencyCode) -> Decimal:
    minor_units = CURRENCY_MINOR_UNITS[currency]
    quantizer = Decimal("1") if minor_units == 0 else Decimal(f"1e-{minor_units}")
    return amount.quantize(quantizer, rounding=ROUND_HALF_EVEN)


class FxService:
    """Service for querying active FX rates, quoting conversions, and updating rates."""

    @staticmethod
    async def list_active_rates(session: AsyncSession) -> list[ExchangeRate]:
        stmt = (
            select(ExchangeRate)
            .where(ExchangeRate.is_active.is_(True))
            .order_by(ExchangeRate.base_currency.asc(), ExchangeRate.quote_currency.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_active_rate(
        session: AsyncSession,
        *,
        base_currency: CurrencyCode,
        quote_currency: CurrencyCode,
    ) -> ExchangeRate:
        rate_row = (
            await session.execute(
                select(ExchangeRate).where(
                    ExchangeRate.base_currency == base_currency.value,
                    ExchangeRate.quote_currency == quote_currency.value,
                    ExchangeRate.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if rate_row is None:
            raise AppError(
                code=ErrorCode.FX_RATE_UNAVAILABLE,
                message=(
                    f"No active exchange rate configured for "
                    f"{base_currency.value}->{quote_currency.value}."
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        return rate_row

    @classmethod
    async def compute_conversion(
        cls,
        session: AsyncSession,
        *,
        from_currency: CurrencyCode,
        to_currency: CurrencyCode,
        amount: Decimal,
    ) -> FxConversionQuote:
        if from_currency == to_currency:
            quantized = _quantize_for_currency(amount, to_currency)
            return FxConversionQuote(
                from_currency=from_currency,
                to_currency=to_currency,
                source_amount=amount,
                destination_amount=quantized,
                mid_rate=Decimal("1"),
                effective_rate=Decimal("1"),
                spread_bps=0,
                rate_id=None,
            )

        rate_row = await cls.get_active_rate(
            session,
            base_currency=from_currency,
            quote_currency=to_currency,
        )
        spread_factor = Decimal(10_000 - rate_row.spread_bps) / Decimal(10_000)
        effective_rate = (rate_row.rate * spread_factor).quantize(
            Decimal("0.00000001"), rounding=ROUND_HALF_EVEN
        )
        dest_amount = _quantize_for_currency(amount * effective_rate, to_currency)
        if dest_amount <= 0:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                message=(
                    f"Converted {to_currency.value} amount rounds to zero; "
                    "increase the transfer amount."
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        return FxConversionQuote(
            from_currency=from_currency,
            to_currency=to_currency,
            source_amount=amount,
            destination_amount=dest_amount,
            mid_rate=rate_row.rate,
            effective_rate=effective_rate,
            spread_bps=rate_row.spread_bps,
            rate_id=rate_row.id,
        )

    @classmethod
    async def quote_from_raw(
        cls,
        session: AsyncSession,
        *,
        from_currency: CurrencyCode,
        to_currency: CurrencyCode,
        raw_amount: str,
    ) -> FxConversionQuote:
        try:
            amount = parse_monetary_amount(raw_amount.strip(), from_currency)
        except ValueError as exc:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                message=str(exc),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            ) from exc
        return await cls.compute_conversion(
            session,
            from_currency=from_currency,
            to_currency=to_currency,
            amount=amount,
        )

    @staticmethod
    async def update_rate(
        session: AsyncSession,
        *,
        admin: User,
        base_currency: CurrencyCode,
        quote_currency: CurrencyCode,
        rate: Decimal,
        spread_bps: int,
        request_id: UUID,
        source_ip: str | None,
    ) -> ExchangeRate:
        now = datetime.now(UTC)
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:pair))"),
            {"pair": f"{base_currency.value}:{quote_currency.value}"},
        )
        await session.execute(
            update(ExchangeRate)
            .where(
                ExchangeRate.base_currency == base_currency.value,
                ExchangeRate.quote_currency == quote_currency.value,
                ExchangeRate.is_active.is_(True),
            )
            .values(is_active=False)
        )
        new_rate = ExchangeRate(
            base_currency=base_currency.value,
            quote_currency=quote_currency.value,
            rate=rate,
            spread_bps=spread_bps,
            effective_at=now,
            is_active=True,
            updated_by_user_id=admin.id,
        )
        session.add(new_rate)
        await session.flush()

        await AuditService.log_event(
            session,
            actor_id=admin.id,
            actor_role=admin.role,
            action="FX_RATE_UPDATE",
            target_type="exchange_rate",
            target_id=str(new_rate.id),
            result=AuditResult.SUCCESS,
            request_id=request_id,
            source_ip=source_ip,
            details={
                "pair": f"{base_currency.value}/{quote_currency.value}",
                "rate": format(rate.normalize(), "f"),
                "spread_bps": spread_bps,
            },
        )
        await session.commit()
        await session.refresh(new_rate)
        return new_rate


def format_fx_quote(quote: FxConversionQuote) -> dict[str, object]:
    return {
        "from_currency": quote.from_currency,
        "to_currency": quote.to_currency,
        "source_amount": format_monetary_amount(quote.source_amount, quote.from_currency),
        "destination_amount": format_monetary_amount(quote.destination_amount, quote.to_currency),
        "mid_rate": format(quote.mid_rate.normalize(), "f"),
        "effective_rate": format(quote.effective_rate.normalize(), "f"),
        "spread_bps": quote.spread_bps,
        "rate_id": quote.rate_id,
    }
