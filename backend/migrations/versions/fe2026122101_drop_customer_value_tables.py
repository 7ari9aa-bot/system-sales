"""Drop the dormant customer-value tables.

Revision ID: fe2026122101
Revises: fe2026122002
Create Date: 2026-12-21

The customer-value feature (store credit, gift cards, loyalty, RFM,
consent centre) was removed from the code in the cleanup campaign;
its nine tables (fe2026122002) stayed dormant pending a balance
check. That check ran read-only against production on 2026-12-21:
every table held zero rows and zero balances/points, so nothing of
value is destroyed here. The upgrade still refuses to run if any
table has gained a row since — a balance that appeared after the
check must be settled by a human decision, never dropped silently.

The guarded offboarding function is restored to its pre-fe2026122002
shape (no customer-value ledger deletes) before the tables go, and
the append-only trigger function goes with them. Downgrade recreates
the fe2026122002 schema exactly (empty tables, triggers, guarded
function extended again).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.versions import fe2026122002_customer_value_ledgers as _prev
from migrations.versions.fe2026122002_customer_value_ledgers import (
    _APPEND_ONLY_FN,
    _TABLES,
    _apply_guarded_function,
)
from migrations.versions.fe2026122002_customer_value_ledgers import (
    upgrade as _create_customer_value_tables,
)

# The helpers above close over fe2026122002's own ``op``; each entry
# point below points it at this module's ``op`` so the migration test
# harness (which swaps in a recording op after import) captures their
# SQL too. Under real Alembic both are the same proxy.

revision: str = "fe2026122101"
down_revision: str | None = "fe2026122002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    _prev.op = op
    bind = op.get_bind()
    for table in _TABLES if bind is not None else ():
        rows = bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        if rows:
            raise RuntimeError(
                f"refusing to drop {table}: {rows} row(s) present. "
                "Customer-value balances must be settled by an explicit "
                "decision before these tables can go."
            )
    _apply_guarded_function(extended=False)
    for table in reversed(_TABLES):
        op.drop_table(table)
    op.execute(f"DROP FUNCTION IF EXISTS public.{_APPEND_ONLY_FN}()")


def downgrade() -> None:
    _prev.op = op
    _create_customer_value_tables()
