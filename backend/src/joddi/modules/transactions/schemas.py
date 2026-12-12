"""Pydantic v2 request and response schemas for Transactions matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from joddi.core.enums import (
    CurrencyCode,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from joddi.core.money import format_monetary_amount, parse_monetary_amount
from joddi.core.pagination import PaginationMeta
from joddi.modules.transactions.models import Transaction


class _MoneyMovementRequest(BaseModel):
    amount: str
    currency_code: CurrencyCode
    category: TransactionCategory
    memo: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_amount_precision(self) -> _MoneyMovementRequest:
        parse_monetary_amount(self.amount, self.currency_code)
        return self

    @property
    def amount_decimal(self) -> Decimal:
        return parse_monetary_amount(self.amount, self.currency_code)


class DepositRequest(_MoneyMovementRequest):
    destination_account_id: UUID


class WithdrawalRequest(_MoneyMovementRequest):
    source_account_id: UUID


class TransferRequest(_MoneyMovementRequest):
    source_account_id: UUID
    destination_account_number: str = Field(min_length=6, max_length=32)
    expected_rate: str | None = Field(default=None, max_length=32)


class TransactionResponse(BaseModel):
    id: UUID
    type: TransactionType
    status: TransactionStatus
    source_account_id: UUID | None = None
    destination_account_id: UUID | None = None
    amount: str
    currency_code: CurrencyCode
    destination_amount: str | None = None
    destination_currency_code: CurrencyCode | None = None
    exchange_rate_applied: str | None = None
    category: TransactionCategory
    memo: str | None = None
    reversed_transaction_id: UUID | None = None
    failure_reason: str | None = None
    reversal_reason: str | None = None
    simulated: Literal[True] = True
    created_at: datetime
    completed_at: datetime | None = None

    @classmethod
    def from_orm_transaction(cls, txn: Transaction) -> TransactionResponse:
        ccy = CurrencyCode(txn.currency_code)
        dest_ccy = (
            CurrencyCode(txn.destination_currency_code)
            if txn.destination_currency_code is not None
            else None
        )
        dest_amt = (
            format_monetary_amount(txn.destination_amount, dest_ccy)
            if txn.destination_amount is not None and dest_ccy is not None
            else None
        )
        rate_str = (
            format(txn.exchange_rate_applied.normalize(), "f")
            if txn.exchange_rate_applied is not None
            else None
        )
        return cls(
            id=txn.id,
            type=TransactionType(txn.type),
            status=TransactionStatus(txn.status),
            source_account_id=txn.source_account_id,
            destination_account_id=txn.destination_account_id,
            amount=format_monetary_amount(txn.amount, ccy),
            currency_code=ccy,
            destination_amount=dest_amt,
            destination_currency_code=dest_ccy,
            exchange_rate_applied=rate_str,
            category=TransactionCategory(txn.category),
            memo=txn.memo,
            reversed_transaction_id=txn.reversed_transaction_id,
            failure_reason=txn.failure_reason,
            reversal_reason=txn.reversal_reason,
            simulated=True,
            created_at=txn.created_at,
            completed_at=txn.completed_at,
        )


class JournalSummaryResponse(BaseModel):
    id: UUID
    posted_at: datetime


class TransactionDetailResponse(TransactionResponse):
    source_account_number_masked: str | None = None
    destination_account_number_masked: str | None = None
    reversal_transaction_id: UUID | None = None
    journal_entry: JournalSummaryResponse | None = None


class PaginatedTransactions(BaseModel):
    items: list[TransactionResponse]
    pagination: PaginationMeta
