"""SQLAlchemy ORM model for customer accounts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from joddi.core.database import Base
from joddi.core.enums import AccountStatus


class Account(Base):
    """Credit-normal customer liability account under parent GL 2000."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("currency_code IN ('LAK', 'USD', 'THB')", name="accounts_currency_valid"),
        CheckConstraint("status IN ('ACTIVE', 'FROZEN', 'CLOSED')", name="accounts_status_valid"),
        CheckConstraint("ledger_balance >= 0", name="accounts_ledger_balance_non_negative"),
        CheckConstraint(
            "annual_interest_rate_bps >= 0",
            name="accounts_annual_interest_rate_bps_non_negative",
        ),
        Index("ix_accounts_user_status", "user_id", "status"),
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
    parent_gl_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("gl_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    account_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AccountStatus.ACTIVE.value, server_default="ACTIVE"
    )
    ledger_balance: Mapped[Decimal] = mapped_column(
        Numeric(19, 4), nullable=False, default=Decimal("0.0000"), server_default=text("0.0000")
    )
    annual_interest_rate_bps: Mapped[int] = mapped_column(
        Integer, nullable=False, default=150, server_default=text("150")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
