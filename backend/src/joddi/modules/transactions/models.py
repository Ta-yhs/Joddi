"""SQLAlchemy ORM models for Transactions and PostgreSQL-backed Idempotency Keys."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from joddi.core.database import Base


class Transaction(Base):
    """Business transaction record tracking the state machine and linked reversals."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "type IN ('DEPOSIT', 'WITHDRAWAL', 'TRANSFER', 'REVERSAL', 'FEE', 'INTEREST')",
            name="transactions_type_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'REVERSED')",
            name="transactions_status_valid",
        ),
        CheckConstraint("amount > 0", name="transactions_amount_positive"),
        CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')", name="transactions_currency_valid"
        ),
        CheckConstraint(
            "category IN ('FOOD', 'TRANSPORT', 'SHOPPING', 'BILLS', 'SALARY', 'TRANSFER', 'OTHER')",
            name="transactions_category_valid",
        ),
        CheckConstraint(
            "source_account_id IS DISTINCT FROM destination_account_id",
            name="transactions_distinct_accounts",
        ),
        CheckConstraint(
            "reversed_transaction_id IS NULL OR reversed_transaction_id <> id",
            name="transactions_no_self_reversal",
        ),
        CheckConstraint(
            "destination_amount IS NULL OR destination_amount > 0",
            name="transactions_destination_amount_positive",
        ),
        CheckConstraint(
            "destination_currency_code IS NULL OR "
            "destination_currency_code IN ('LAK', 'USD', 'THB')",
            name="transactions_destination_currency_valid",
        ),
        Index(
            "ix_transactions_source_created",
            "source_account_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_transactions_destination_created",
            "destination_account_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_transactions_created_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index("ix_transactions_initiated_by", "initiated_by_user_id"),
        Index(
            "ix_transactions_source_completed_daily",
            "source_account_id",
            text("completed_at DESC"),
            postgresql_where=text("status = 'COMPLETED' AND type IN ('WITHDRAWAL', 'TRANSFER')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    source_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    destination_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    destination_amount: Mapped[Decimal | None] = mapped_column(Numeric(19, 4), nullable=True)
    destination_currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    exchange_rate_applied: Mapped[Decimal | None] = mapped_column(Numeric(19, 8), nullable=True)
    exchange_rate_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("exchange_rates.id", ondelete="RESTRICT"),
        nullable=True,
    )
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    reversed_transaction_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    initiated_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    memo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdempotencyKey(Base):
    """PostgreSQL request deduplication store keyed by (user_id, idempotency_key)."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_idempotency_keys_user_key"),
        CheckConstraint(
            "status IN ('IN_FLIGHT', 'COMPLETED', 'FAILED')",
            name="idempotency_keys_status_valid",
        ),
        Index("ix_idempotency_keys_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    idempotency_key: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    transaction_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
