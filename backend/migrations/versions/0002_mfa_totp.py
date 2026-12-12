"""add TOTP MFA, backup codes, and step-up tokens

Revision ID: 0002_mfa_totp
Revises: 0001_initial_schema
Create Date: 2026-12-06 09:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_mfa_totp"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret_encrypted", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("totp_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("users", sa.Column("totp_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("totp_last_used_step", sa.BigInteger(), nullable=True))

    op.create_table(
        "user_mfa_backup_codes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_mfa_backup_codes_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_mfa_backup_codes")),
    )
    op.create_index(
        "ix_user_mfa_backup_codes_user_used",
        "user_mfa_backup_codes",
        ["user_id", "used_at"],
        unique=False,
    )

    op.create_table(
        "mfa_step_up_tokens",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('TRANSFER', 'WITHDRAWAL', 'SCHEDULED_TRANSFER')",
            name=op.f("ck_mfa_step_up_tokens_mfa_step_up_tokens_action_valid"),
        ),
        sa.CheckConstraint(
            "amount > 0",
            name=op.f("ck_mfa_step_up_tokens_mfa_step_up_tokens_amount_positive"),
        ),
        sa.CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_mfa_step_up_tokens_mfa_step_up_tokens_currency_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_mfa_step_up_tokens_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mfa_step_up_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_mfa_step_up_tokens_token_hash")),
    )
    op.create_index(
        "ix_mfa_step_up_tokens_user_expires",
        "mfa_step_up_tokens",
        ["user_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_mfa_step_up_tokens_user_expires", table_name="mfa_step_up_tokens")
    op.drop_table("mfa_step_up_tokens")
    op.drop_index("ix_user_mfa_backup_codes_user_used", table_name="user_mfa_backup_codes")
    op.drop_table("user_mfa_backup_codes")
    op.drop_column("users", "totp_last_used_step")
    op.drop_column("users", "totp_verified_at")
    op.drop_column("users", "totp_enabled")
    op.drop_column("users", "totp_secret_encrypted")
