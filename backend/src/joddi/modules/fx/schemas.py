"""Pydantic v2 schemas for FX rates, quotes, and admin rate updates."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from joddi.core.enums import CurrencyCode
from joddi.modules.fx.models import ExchangeRate


class ExchangeRateResponse(BaseModel):
    id: UUID
    base_currency: CurrencyCode
    quote_currency: CurrencyCode
    rate: str
    spread_bps: int
    effective_at: datetime

    @classmethod
    def from_orm_rate(cls, row: ExchangeRate) -> ExchangeRateResponse:
        return cls(
            id=row.id,
            base_currency=CurrencyCode(row.base_currency),
            quote_currency=CurrencyCode(row.quote_currency),
            rate=format(row.rate.normalize(), "f"),
            spread_bps=row.spread_bps,
            effective_at=row.effective_at,
        )


class ExchangeRateListResponse(BaseModel):
    rates: list[ExchangeRateResponse]


class FxQuoteResponse(BaseModel):
    from_currency: CurrencyCode
    to_currency: CurrencyCode
    source_amount: str
    destination_amount: str
    mid_rate: str
    effective_rate: str
    spread_bps: int
    rate_id: UUID | None = None


class UpdateExchangeRateRequest(BaseModel):
    base_currency: CurrencyCode
    quote_currency: CurrencyCode
    rate: str
    spread_bps: int = Field(default=0, ge=0, le=2000)

    @field_validator("rate", mode="after")
    @classmethod
    def validate_positive_rate(cls, value: str) -> str:
        try:
            dec = Decimal(value.strip())
            if not dec.is_finite() or dec <= 0:
                raise ValueError("Exchange rate must be strictly greater than zero.")
            if dec >= Decimal("1e11"):
                raise ValueError("Exchange rate exceeds maximum supported numeric range.")
            return format(dec.quantize(Decimal("0.00000001")), "f")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Exchange rate must be a valid positive decimal.") from exc

    @model_validator(mode="after")
    def validate_distinct_currencies(self) -> UpdateExchangeRateRequest:
        if self.base_currency == self.quote_currency:
            raise ValueError("base_currency and quote_currency must differ.")
        return self
