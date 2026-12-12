"""add scheduled_transfers and scheduled_transfer_runs tables

Revision ID: 0006_scheduled_transfers
Revises: 0005_beneficiaries
Create Date: 2026-12-06 10:25:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_scheduled_transfers"
down_revision: str | None = "0005_beneficiaries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scheduled_transfers",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("source_account_id", sa.UUID(), nullable=False),
        sa.Column("destination_account_number", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("category", sa.String(length=32), server_default="TRANSFER", nullable=False),
        sa.Column("schedule_type", sa.String(length=16), nullable=False),
        sa.Column("day_of_month", sa.SmallInteger(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_scheduled_transfers_amount_positive")),
        sa.CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_scheduled_transfers_currency_valid"),
        ),
        sa.CheckConstraint(
            "schedule_type IN ('ONE_TIME', 'MONTHLY')",
            name=op.f("ck_scheduled_transfers_schedule_type_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'PAUSED', 'COMPLETED', 'CANCELLED')",
            name=op.f("ck_scheduled_transfers_status_valid"),
        ),
        sa.CheckConstraint(
            "day_of_month IS NULL OR (day_of_month >= 1 AND day_of_month <= 31)",
            name=op.f("ck_scheduled_transfers_day_of_month_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_scheduled_transfers_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            ["accounts.id"],
            name=op.f("fk_scheduled_transfers_source_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_transfers")),
    )
    op.create_index(
        "ix_scheduled_transfers_due",
        "scheduled_transfers",
        ["status", "next_run_at"],
        unique=False,
    )
    op.create_index(
        "ix_scheduled_transfers_user_created",
        "scheduled_transfers",
        ["user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )

    op.create_table(
        "scheduled_transfer_runs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("scheduled_transfer_id", sa.UUID(), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=255), nullable=True),
        sa.Column(
            "executed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PROCESSING', 'SUCCEEDED', 'FAILED')",
            name=op.f("ck_scheduled_transfer_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_transfer_id"],
            ["scheduled_transfers.id"],
            name=op.f("fk_scheduled_transfer_runs_scheduled_transfer_id_scheduled_transfers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_scheduled_transfer_runs_transaction_id_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_transfer_runs")),
        sa.UniqueConstraint(
            "scheduled_transfer_id",
            "scheduled_for",
            name="uq_scheduled_transfer_runs_occurrence",
        ),
    )
    op.create_index(
        "ix_scheduled_transfer_runs_schedule_exec",
        "scheduled_transfer_runs",
        ["scheduled_transfer_id", sa.literal_column("executed_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_scheduled_transfer_runs_schedule_exec", table_name="scheduled_transfer_runs")
    op.drop_table("scheduled_transfer_runs")
    op.drop_index("ix_scheduled_transfers_user_created", table_name="scheduled_transfers")
    op.drop_index("ix_scheduled_transfers_due", table_name="scheduled_transfers")
    op.drop_table("scheduled_transfers")
