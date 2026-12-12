"""add account_holds, interest_accruals, GL 4000/5000 accounts, and FEE/INTEREST txn types

Revision ID: 0007_holds_fees_interest
Revises: 0006_scheduled_transfers
Create Date: 2026-12-06 10:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_holds_fees_interest"
down_revision: str | None = "0006_scheduled_transfers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE gl_accounts DROP CONSTRAINT IF EXISTS "
        "ck_gl_accounts_gl_accounts_account_type_valid"
    )
    op.create_check_constraint(
        "gl_accounts_account_type_valid",
        "gl_accounts",
        "account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')",
    )

    op.execute(
        "ALTER TABLE transactions DROP CONSTRAINT IF EXISTS ck_transactions_transactions_type_valid"
    )
    op.create_check_constraint(
        "transactions_type_valid",
        "transactions",
        "type IN ('DEPOSIT', 'WITHDRAWAL', 'TRANSFER', 'REVERSAL', 'FEE', 'INTEREST')",
    )

    op.execute(
        """
        INSERT INTO gl_accounts (code, name, account_type, normal_balance, currency_code)
        VALUES
            ('4000-LAK', 'Fee Income (Simulated) - LAK', 'REVENUE', 'CREDIT', 'LAK'),
            ('4000-USD', 'Fee Income (Simulated) - USD', 'REVENUE', 'CREDIT', 'USD'),
            ('4000-THB', 'Fee Income (Simulated) - THB', 'REVENUE', 'CREDIT', 'THB'),
            ('5000-LAK', 'Interest Expense (Simulated) - LAK', 'EXPENSE', 'DEBIT', 'LAK'),
            ('5000-USD', 'Interest Expense (Simulated) - USD', 'EXPENSE', 'DEBIT', 'USD'),
            ('5000-THB', 'Interest Expense (Simulated) - THB', 'EXPENSE', 'DEBIT', 'THB')
        ON CONFLICT (code) DO NOTHING;
        """
    )

    op.add_column(
        "accounts",
        sa.Column(
            "annual_interest_rate_bps",
            sa.Integer(),
            server_default=sa.text("150"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "accounts_annual_interest_rate_bps_non_negative",
        "accounts",
        "annual_interest_rate_bps >= 0",
    )

    op.create_table(
        "account_holds",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("captured_transaction_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint("amount > 0", name=op.f("ck_account_holds_amount_positive")),
        sa.CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_account_holds_currency_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'RELEASED', 'CAPTURED', 'EXPIRED')",
            name=op.f("ck_account_holds_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_account_holds_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_account_holds_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["captured_transaction_id"],
            ["transactions.id"],
            name=op.f("fk_account_holds_captured_transaction_id_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_holds")),
    )
    op.create_index(
        "ix_account_holds_active",
        "account_holds",
        ["account_id", "status", "expires_at"],
        unique=False,
    )

    op.create_table(
        "interest_accruals",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("principal_balance", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("annual_rate_bps", sa.Integer(), nullable=False),
        sa.Column("interest_amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "interest_amount >= 0",
            name=op.f("ck_interest_accruals_amount_non_negative"),
        ),
        sa.CheckConstraint(
            "period_end >= period_start",
            name=op.f("ck_interest_accruals_period_valid"),
        ),
        sa.CheckConstraint(
            "currency_code IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_interest_accruals_currency_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_interest_accruals_account_id_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_interest_accruals_transaction_id_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interest_accruals")),
        sa.UniqueConstraint(
            "account_id",
            "period_start",
            "period_end",
            name="uq_interest_accruals_account_period",
        ),
    )


def downgrade() -> None:
    op.drop_table("interest_accruals")
    op.drop_index("ix_account_holds_active", table_name="account_holds")
    op.drop_table("account_holds")
    op.execute(
        "ALTER TABLE accounts DROP CONSTRAINT IF EXISTS "
        "ck_accounts_accounts_annual_interest_rate_bps_non_negative"
    )
    op.drop_column("accounts", "annual_interest_rate_bps")
    op.execute(
        "ALTER TABLE transactions DROP CONSTRAINT IF EXISTS ck_transactions_transactions_type_valid"
    )
    op.create_check_constraint(
        "transactions_type_valid",
        "transactions",
        "type IN ('DEPOSIT', 'WITHDRAWAL', 'TRANSFER', 'REVERSAL')",
    )
    op.execute(
        "DELETE FROM gl_accounts WHERE code IN "
        "('4000-LAK', '4000-USD', '4000-THB', '5000-LAK', '5000-USD', '5000-THB')"
    )
    op.execute(
        "ALTER TABLE gl_accounts DROP CONSTRAINT IF EXISTS "
        "ck_gl_accounts_gl_accounts_account_type_valid"
    )
    op.create_check_constraint(
        "gl_accounts_account_type_valid",
        "gl_accounts",
        "account_type IN ('ASSET', 'LIABILITY')",
    )
