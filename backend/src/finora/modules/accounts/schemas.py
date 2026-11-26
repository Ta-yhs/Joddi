"""Pydantic v2 request and response schemas for customer accounts matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from finora.core.enums import AccountStatus, CurrencyCode
from finora.core.money import format_monetary_amount
from finora.modules.accounts.models import Account


class CreateAccountRequest(BaseModel):
    currency_code: CurrencyCode


class AccountResponse(BaseModel):
    id: UUID
    account_number: str
    currency_code: CurrencyCode
    status: AccountStatus
    ledger_balance: str
    simulated: Literal[True] = True
    created_at: datetime
    closed_at: datetime | None = None

    @classmethod
    def from_orm_account(cls, account: Account) -> AccountResponse:
        ccy = CurrencyCode(account.currency_code)
        return cls(
            id=account.id,
            account_number=account.account_number,
            currency_code=ccy,
            status=AccountStatus(account.status),
            ledger_balance=format_monetary_amount(account.ledger_balance, ccy),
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
