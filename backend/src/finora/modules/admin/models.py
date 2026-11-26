"""SQLAlchemy ORM model for Reconciliation Runs (Integrity & Admin)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from finora.core.database import Base


class ReconciliationRun(Base):
    """Stored results of ON_DEMAND or NIGHTLY ledger reconciliation runs (I-1 to I-3)."""

    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        CheckConstraint(
            "run_type IN ('NIGHTLY', 'ON_DEMAND')", name="reconciliation_runs_run_type_valid"
        ),
        CheckConstraint(
            "status IN ('PASSED', 'DISCREPANCY', 'FAILED')",
            name="reconciliation_runs_status_valid",
        ),
        Index(
            "ix_reconciliation_runs_started_id",
            text("started_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    triggered_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    run_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    checks_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    discrepancies: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
