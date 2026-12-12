"""Shared domain StrEnums matching the 13-table schema and OpenAPI 3.1 contract."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    CUSTOMER = "CUSTOMER"
    ADMIN = "ADMIN"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class LanguageCode(StrEnum):
    EN = "en"
    TH = "th"


class CurrencyCode(StrEnum):
    LAK = "LAK"
    USD = "USD"
    THB = "THB"


CURRENCY_MINOR_UNITS: dict[CurrencyCode, int] = {
    CurrencyCode.LAK: 0,
    CurrencyCode.USD: 2,
    CurrencyCode.THB: 2,
}


class GLAccountType(StrEnum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"


class LedgerSide(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class AccountStatus(StrEnum):
    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    CLOSED = "CLOSED"


class TransactionType(StrEnum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    TRANSFER = "TRANSFER"
    REVERSAL = "REVERSAL"
    FEE = "FEE"
    INTEREST = "INTEREST"


class TransactionStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REVERSED = "REVERSED"


class TransactionCategory(StrEnum):
    FOOD = "FOOD"
    TRANSPORT = "TRANSPORT"
    SHOPPING = "SHOPPING"
    BILLS = "BILLS"
    SALARY = "SALARY"
    TRANSFER = "TRANSFER"
    OTHER = "OTHER"


class IdempotencyStatus(StrEnum):
    IN_FLIGHT = "IN_FLIGHT"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class AIMessageRole(StrEnum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"


class AIToolOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    DENIED = "DENIED"


class ReconciliationRunType(StrEnum):
    NIGHTLY = "NIGHTLY"
    ON_DEMAND = "ON_DEMAND"


class ReconciliationStatus(StrEnum):
    PASSED = "PASSED"
    DISCREPANCY = "DISCREPANCY"
    FAILED = "FAILED"


class AuditResult(StrEnum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    DENIED = "DENIED"
