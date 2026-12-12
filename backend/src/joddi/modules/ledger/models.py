"""SQLAlchemy ORM models for Core Ledger: gl_accounts, journal_entries, ledger_entries."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from joddi.core.database import Base


class GLAccount(Base):
    """Internal Chart of Accounts (1000 Cash Clearing, 2000 Customer Deposits) per currency."""

    __tablename__ = "gl_accounts"
    __table_args__ = (
        CheckConstraint(
            "account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')",
            name="gl_accounts_account_type_valid",
        ),
        CheckConstraint(
            "normal_balance IN ('DEBIT', 'CREDIT')", name="gl_accounts_normal_balance_valid"
        ),
        CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')", name="gl_accounts_currency_code_valid"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    account_type: Mapped[str] = mapped_column(String(20), nullable=False)
    normal_balance: Mapped[str] = mapped_column(String(10), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JournalEntry(Base):
    """Immutable double-entry journal header linked 1:1 with COMPLETED/REVERSAL transactions."""

    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint(
            "reversed_journal_id IS NULL OR reversed_journal_id <> id",
            name="journal_entries_no_self_reversal",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    transaction_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    reversed_journal_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="RESTRICT"),
        unique=True,
        nullable=True,
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    ledger_entries: Mapped[list[LedgerEntry]] = relationship(back_populates="journal_entry")


class LedgerEntry(Base):
    """Immutable DEBIT or CREDIT line against either one customer account or one GL account."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("side IN ('DEBIT', 'CREDIT')", name="ledger_entries_side_valid"),
        CheckConstraint("amount > 0", name="ledger_entries_amount_positive"),
        CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')", name="ledger_entries_currency_code_valid"
        ),
        CheckConstraint(
            "(account_id IS NOT NULL) <> (gl_account_id IS NOT NULL)",
            name="ledger_entries_account_xor_gl",
        ),
        Index("ix_ledger_entries_journal_entry_id", "journal_entry_id"),
        Index("ix_ledger_entries_account_created", "account_id", text("created_at DESC")),
        Index("ix_ledger_entries_gl_currency", "gl_account_id", "currency_code"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    journal_entry_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="RESTRICT"),
        nullable=False,
    )
    account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    gl_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("gl_accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    journal_entry: Mapped[JournalEntry] = relationship(back_populates="ledger_entries")
