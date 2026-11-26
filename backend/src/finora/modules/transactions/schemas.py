"""Pydantic v2 request and response schemas for Transactions matching OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from finora.core.enums import (
    CurrencyCode,
    TransactionCategory,
    TransactionStatus,
    TransactionType,
)
from finora.core.money import format_monetary_amount, parse_monetary_amount
from finora.core.pagination import PaginationMeta
from finora.modules.transactions.models import Transaction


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


class TransactionResponse(BaseModel):
    id: UUID
    type: TransactionType
    status: TransactionStatus
    source_account_id: UUID | None = None
    destination_account_id: UUID | None = None
    amount: str
    currency_code: CurrencyCode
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
        return cls(
            id=txn.id,
            type=TransactionType(txn.type),
            status=TransactionStatus(txn.status),
            source_account_id=txn.source_account_id,
            destination_account_id=txn.destination_account_id,
            amount=format_monetary_amount(txn.amount, ccy),
            currency_code=ccy,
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
