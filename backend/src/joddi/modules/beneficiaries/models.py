"""SQLAlchemy ORM model for saved recipient beneficiaries."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from joddi.core.database import Base


class Beneficiary(Base):
    """Customer-owned favorite recipient account shortcut."""

    __tablename__ = "beneficiaries"
    __table_args__ = (
        CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name="beneficiaries_currency_valid",
        ),
        UniqueConstraint(
            "user_id",
            "account_number",
            name="uq_beneficiaries_user_account_number",
        ),
        Index("ix_beneficiaries_user_created", "user_id", text("created_at DESC")),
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
    account_number: Mapped[str] = mapped_column(String(32), nullable=False)
    nickname: Mapped[str] = mapped_column(String(80), nullable=False)
    recipient_display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
