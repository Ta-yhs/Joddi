"""SQLAlchemy ORM model for exchange_rates."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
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


class ExchangeRate(Base):
    """Directed FX conversion rate between two supported currencies (LAK, USD, THB)."""

    __tablename__ = "exchange_rates"
    __table_args__ = (
        CheckConstraint(
            "base_currency IN ('LAK', 'USD', 'THB')",
            name="exchange_rates_base_currency_valid",
        ),
        CheckConstraint(
            "quote_currency IN ('LAK', 'USD', 'THB')",
            name="exchange_rates_quote_currency_valid",
        ),
        CheckConstraint(
            "base_currency <> quote_currency",
            name="exchange_rates_distinct_currencies",
        ),
        CheckConstraint("rate > 0", name="exchange_rates_rate_positive"),
        CheckConstraint("spread_bps >= 0", name="exchange_rates_spread_non_negative"),
        Index(
            "uq_exchange_rates_active_pair",
            "base_currency",
            "quote_currency",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(19, 8), nullable=False)
    spread_bps: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
