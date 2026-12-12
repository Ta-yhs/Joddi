"""Pydantic v2 request and response schemas for customer accounts matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from joddi.core.enums import AccountStatus, CurrencyCode
from joddi.core.money import format_monetary_amount
from joddi.modules.accounts.models import Account


class CreateAccountRequest(BaseModel):
    currency_code: CurrencyCode


class AccountResponse(BaseModel):
    id: UUID
    account_number: str
    currency_code: CurrencyCode
    status: AccountStatus
    ledger_balance: str
    held_balance: str
    available_balance: str
    annual_interest_rate_bps: int = 150
    simulated: Literal[True] = True
    created_at: datetime
    closed_at: datetime | None = None

    @classmethod
    def from_orm_account(
        cls,
        account: Account,
        *,
        held_balance: Decimal = Decimal("0"),
    ) -> AccountResponse:
        ccy = CurrencyCode(account.currency_code)
        available = max(Decimal("0"), account.ledger_balance - held_balance)
        return cls(
            id=account.id,
            account_number=account.account_number,
            currency_code=ccy,
            status=AccountStatus(account.status),
            ledger_balance=format_monetary_amount(account.ledger_balance, ccy),
            held_balance=format_monetary_amount(held_balance, ccy),
            available_balance=format_monetary_amount(available, ccy),
            annual_interest_rate_bps=account.annual_interest_rate_bps,
            simulated=True,
            created_at=account.created_at,
            closed_at=account.closed_at,
        )


class AccountListResponse(BaseModel):
    accounts: list[AccountResponse]
    totals_by_currency: dict[str, str]
    simulated: Literal[True] = True


class AccountLimitsResponse(BaseModel):
    per_transaction_max: str
    daily_outgoing_max: str
    daily_outgoing_used: str
    daily_outgoing_remaining: str
    simulated_deposit_max: str


class AccountDetailResponse(AccountResponse):
    limits: AccountLimitsResponse


class AccountLookupResponse(BaseModel):
    account_number: str
    currency_code: CurrencyCode
    recipient_display_name: str
    can_receive: bool
