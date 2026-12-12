"""add exchange_rates table, 1100 FX clearing GL accounts, and FX columns on transactions

Revision ID: 0004_fx_exchange_rates
Revises: 0003_email_verify_password_reset
Create Date: 2026-12-06 10:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_fx_exchange_rates"
down_revision: str | None = "0003_email_verify_password_reset"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("quote_currency", sa.String(length=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=19, scale=8), nullable=False),
        sa.Column("spread_bps", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "effective_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("updated_by_user_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "base_currency IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_exchange_rates_exchange_rates_base_currency_valid"),
        ),
        sa.CheckConstraint(
            "quote_currency IN ('LAK', 'USD', 'THB')",
            name=op.f("ck_exchange_rates_exchange_rates_quote_currency_valid"),
        ),
        sa.CheckConstraint(
            "base_currency <> quote_currency",
            name=op.f("ck_exchange_rates_exchange_rates_distinct_currencies"),
        ),
        sa.CheckConstraint("rate > 0", name=op.f("ck_exchange_rates_exchange_rates_rate_positive")),
        sa.CheckConstraint(
            "spread_bps >= 0", name=op.f("ck_exchange_rates_exchange_rates_spread_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_exchange_rates_updated_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exchange_rates")),
    )
    op.create_index(
        "uq_exchange_rates_active_pair",
        "exchange_rates",
        ["base_currency", "quote_currency"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )

    op.add_column(
        "transactions",
        sa.Column("destination_amount", sa.Numeric(precision=19, scale=4), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("destination_currency_code", sa.String(length=3), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("exchange_rate_applied", sa.Numeric(precision=19, scale=8), nullable=True),
    )
    op.add_column("transactions", sa.Column("exchange_rate_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_transactions_exchange_rate_id_exchange_rates"),
        "transactions",
        "exchange_rates",
        ["exchange_rate_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "transactions_destination_amount_positive",
        "transactions",
        "destination_amount IS NULL OR destination_amount > 0",
    )
    op.create_check_constraint(
        "transactions_destination_currency_valid",
        "transactions",
        "destination_currency_code IS NULL OR destination_currency_code IN ('LAK', 'USD', 'THB')",
    )

    op.execute(
        """
        INSERT INTO gl_accounts (code, name, account_type, normal_balance, currency_code)
        VALUES
            ('1100-LAK', 'FX Clearing (Simulated) - LAK', 'ASSET', 'DEBIT', 'LAK'),
            ('1100-USD', 'FX Clearing (Simulated) - USD', 'ASSET', 'DEBIT', 'USD'),
            ('1100-THB', 'FX Clearing (Simulated) - THB', 'ASSET', 'DEBIT', 'THB')
        ON CONFLICT (code) DO NOTHING;
        """
    )

    op.execute(
        """
        INSERT INTO exchange_rates (base_currency, quote_currency, rate, spread_bps, is_active)
        VALUES
            ('USD', 'LAK', 21500.00000000, 0, true),
            ('LAK', 'USD', 0.00004651, 0, true),
            ('USD', 'THB', 34.50000000, 0, true),
            ('THB', 'USD', 0.02898551, 0, true),
            ('THB', 'LAK', 623.18840580, 0, true),
            ('LAK', 'THB', 0.00160465, 0, true)
        ON CONFLICT (base_currency, quote_currency) WHERE is_active = true DO NOTHING;
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_transactions_transactions_destination_currency_valid"),
        "transactions",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transactions_transactions_destination_amount_positive"),
        "transactions",
        type_="check",
    )
    op.drop_constraint(
        op.f("fk_transactions_exchange_rate_id_exchange_rates"),
        "transactions",
        type_="foreignkey",
    )
    op.drop_column("transactions", "exchange_rate_id")
    op.drop_column("transactions", "exchange_rate_applied")
    op.drop_column("transactions", "destination_currency_code")
    op.drop_column("transactions", "destination_amount")
    op.drop_index(
        "uq_exchange_rates_active_pair",
        table_name="exchange_rates",
        postgresql_where=sa.text("is_active = true"),
    )
    op.drop_table("exchange_rates")
    op.execute("DELETE FROM gl_accounts WHERE code IN ('1100-LAK', '1100-USD', '1100-THB')")
