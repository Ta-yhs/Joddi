"""add beneficiaries table for saved favorite recipients

Revision ID: 0005_beneficiaries
Revises: 0004_fx_exchange_rates
Create Date: 2026-12-06 10:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_beneficiaries"
down_revision: str | None = "0004_fx_exchange_rates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "beneficiaries",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("account_number", sa.String(length=32), nullable=False),
        sa.Column("nickname", sa.String(length=80), nullable=False),
        sa.Column("recipient_display_name", sa.String(length=100), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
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
        sa.CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_beneficiaries_beneficiaries_currency_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_beneficiaries_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_beneficiaries")),
        sa.UniqueConstraint(
            "user_id", "account_number", name="uq_beneficiaries_user_account_number"
        ),
    )
    op.create_index(
        "ix_beneficiaries_user_created",
        "beneficiaries",
        ["user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_beneficiaries_user_created", table_name="beneficiaries")
    op.drop_table("beneficiaries")
