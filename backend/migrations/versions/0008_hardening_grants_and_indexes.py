"""harden joddi_app privileges, reconciliation_runs immutability, and daily limit index

Revision ID: 0008_hardening_grants_indexes
Revises: 0007_holds_fees_interest
Create Date: 2026-12-06 11:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_hardening_grants_indexes"
down_revision: str | None = "0007_holds_fees_interest"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TRIGGER trg_reconciliation_runs_prevent_update_delete
            BEFORE UPDATE OR DELETE ON reconciliation_runs
            FOR EACH ROW
            EXECUTE FUNCTION fn_prevent_immutable_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_reconciliation_runs_prevent_truncate
            BEFORE TRUNCATE ON reconciliation_runs
            FOR EACH STATEMENT
            EXECUTE FUNCTION fn_prevent_immutable_mutation();
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_app') THEN
                REVOKE INSERT, UPDATE, DELETE, TRUNCATE
                    ON TABLE gl_accounts, alembic_version
                    FROM joddi_app;
                REVOKE UPDATE, DELETE, TRUNCATE
                    ON TABLE reconciliation_runs
                    FROM joddi_app;
                REVOKE DELETE, TRUNCATE
                    ON TABLE
                        transactions,
                        accounts,
                        account_holds,
                        interest_accruals,
                        scheduled_transfers,
                        scheduled_transfer_runs,
                        exchange_rates,
                        users
                    FROM joddi_app;
            END IF;
        END
        $$;
        """
    )

    op.create_index(
        "ix_transactions_source_completed_daily",
        "transactions",
        ["source_account_id", sa.literal_column("completed_at DESC")],
        unique=False,
        postgresql_where=sa.text("status = 'COMPLETED' AND type IN ('WITHDRAWAL', 'TRANSFER')"),
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_source_completed_daily", table_name="transactions")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'joddi_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE
                    ON TABLE
                        gl_accounts,
                        alembic_version,
                        reconciliation_runs,
                        transactions,
                        accounts,
                        account_holds,
                        interest_accruals,
                        scheduled_transfers,
                        scheduled_transfer_runs,
                        exchange_rates,
                        users
                    TO joddi_app;
            END IF;
        END
        $$;
        """
    )

    op.execute(
        "DROP TRIGGER IF EXISTS trg_reconciliation_runs_prevent_truncate ON reconciliation_runs"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_reconciliation_runs_prevent_update_delete "
        "ON reconciliation_runs"
    )
