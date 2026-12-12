"""Pydantic v2 request and response schemas for Account Holds, Fees, and Interest."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from joddi.core.enums import CurrencyCode
from joddi.core.money import VIENTIANE_TZ, format_monetary_amount
from joddi.modules.holds_fees.models import AccountHold, InterestAccrual

HoldStatus = Literal["ACTIVE", "RELEASED", "CAPTURED", "EXPIRED"]


class PlaceHoldRequest(BaseModel):
    amount: str
    reason: str = Field(min_length=3, max_length=255)
    expires_at: datetime | None = None


class AccountHoldResponse(BaseModel):
    id: UUID
    account_id: UUID
    amount: str
    currency_code: CurrencyCode
    reason: str
    status: HoldStatus
    expires_at: datetime | None = None
    released_at: datetime | None = None
    captured_transaction_id: UUID | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_hold(cls, row: AccountHold) -> AccountHoldResponse:
        ccy = CurrencyCode(row.currency_code)
        return cls(
            id=row.id,
            account_id=row.account_id,
            amount=format_monetary_amount(row.amount, ccy),
            currency_code=ccy,
            reason=row.reason,
            status=cast(HoldStatus, row.status),
            expires_at=row.expires_at,
            released_at=row.released_at,
            captured_transaction_id=row.captured_transaction_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class AccountHoldListResponse(BaseModel):
    items: list[AccountHoldResponse]
    held_balance: str
    currency_code: CurrencyCode


class ChargeFeeRequest(BaseModel):
    amount: str
    description: str = Field(min_length=3, max_length=255)


class InterestRunRequest(BaseModel):
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def validate_period(self) -> InterestRunRequest:
        if self.period_end < self.period_start:
            raise ValueError("period_end must be greater than or equal to period_start.")
        today_vientiane = datetime.now(VIENTIANE_TZ).date()
        if self.period_end > today_vientiane:
            raise ValueError("period_end cannot be in the future.")
        if (self.period_end - self.period_start).days > 366:
            raise ValueError("Interest accrual period cannot exceed 366 days.")
        return self


class InterestAccrualResponse(BaseModel):
    id: UUID
    account_id: UUID
    period_start: date
    period_end: date
    principal_balance: str
    annual_rate_bps: int
    interest_amount: str
    currency_code: CurrencyCode
    transaction_id: UUID | None = None
    created_at: datetime

    @classmethod
    def from_orm_accrual(cls, row: InterestAccrual) -> InterestAccrualResponse:
        ccy = CurrencyCode(row.currency_code)
        return cls(
            id=row.id,
            account_id=row.account_id,
            period_start=row.period_start,
            period_end=row.period_end,
            principal_balance=format_monetary_amount(row.principal_balance, ccy),
            annual_rate_bps=row.annual_rate_bps,
            interest_amount=format_monetary_amount(row.interest_amount, ccy),
            currency_code=ccy,
            transaction_id=row.transaction_id,
            created_at=row.created_at,
        )


class InterestRunResponse(BaseModel):
    period_start: date
    period_end: date
    processed_accounts: int
    total_credited_by_currency: dict[str, str]
    accruals: list[InterestAccrualResponse]
