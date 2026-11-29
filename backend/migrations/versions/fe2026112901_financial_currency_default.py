"""the ledger's currency default is the tenant's, not the Gulf riyal

``chart_of_accounts.currency`` and ``financial_transactions.currency`` were created with a
server default of ``SAR`` while the platform's own default currency is ``EGP`` (§47). Nothing in
the module read that default any more — every posting resolves ``Tenant.currency`` — but a row
written by hand or by an older job still opened a shop's books in a currency it does not trade in.

This changes the default, and rewrites the rows that were still sitting on the old one to the
currency their own tenant trades in. The downgrade restores the column default; it does not put
the rewritten rows back, because there is no record of which of them ever held ``SAR`` on purpose
and inventing one would be worse than leaving the corrected value in place.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fe2026112901"
down_revision = "fe2026112801"
branch_labels = None
depends_on = None

_TABLES = ("chart_of_accounts", "financial_transactions")


def upgrade() -> None:
    for table in _TABLES:
        op.alter_column(
            table,
            "currency",
            server_default=sa.text("'EGP'"),
            existing_type=sa.String(3),
            existing_nullable=False,
        )
        # The rows that never had a currency of their own follow their tenant's.
        op.execute(
            sa.text(
                f"UPDATE {table} AS row_ SET currency = tenant.currency "
                "FROM tenants AS tenant "
                "WHERE row_.tenant_id = tenant.id AND row_.currency = 'SAR'"
            )
        )


def downgrade() -> None:
    for table in _TABLES:
        op.alter_column(
            table,
            "currency",
            server_default=sa.text("'SAR'"),
            existing_type=sa.String(3),
            existing_nullable=False,
        )
