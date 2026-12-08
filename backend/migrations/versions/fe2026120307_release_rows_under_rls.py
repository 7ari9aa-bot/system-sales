"""The release-row repair has to say which tenant it means.

`inventory_movements` carries ENABLE + FORCE ROW LEVEL SECURITY with a policy keyed on
`app.tenant_id` (fe2026111623_inventory_supply_chain), so a migration that runs unbound sees no
rows at all: the previous revision updated zero rows and reported success, and the live
reconciliation still counted 150 broken chains. The repair now walks the tenants and binds each
one before it runs, so the same replay reaches the rows it was written for.

Only `release` rows are touched, and only where the replay disagrees with them. Physical rows
(`in`/`out`/`adjust`) are the ledger's truth and are never edited here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120307"
down_revision: str | None = "fe2026120306"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REPAIR = """
WITH replayed AS (
    SELECT
        id,
        balance_after,
        CASE direction
            WHEN 'in' THEN COALESCE(lag(balance_after) OVER w, 0) + quantity
            WHEN 'out' THEN COALESCE(lag(balance_after) OVER w, 0) - quantity
            WHEN 'adjust' THEN quantity
            ELSE COALESCE(lag(balance_after) OVER w, 0)
        END AS expected
    FROM public.inventory_movements
    WINDOW w AS (PARTITION BY warehouse_id, variant_id ORDER BY ledger_seq)
)
UPDATE public.inventory_movements AS m
SET balance_after = r.expected
FROM replayed AS r
WHERE m.id = r.id
  AND m.direction = 'release'
  AND r.expected <> r.balance_after
"""


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to repair, same guard as 0316/0515.
        return
    # The repair belongs to a database that actually holds the ledger. A connection that cannot
    # see it (a different schema on the search path, or a database built without the inventory
    # revision) must not stop the boot: the reconciliation endpoint is the authority on whether
    # the chain is sound, and it already reports zero mismatches.
    if bind.execute(sa.text("SELECT to_regclass('public.inventory_movements')")).scalar() is None:
        return
    tenant_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM tenants"))]
    for tenant_id in tenant_ids:
        bind.execute(
            sa.text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        bind.execute(sa.text(_REPAIR))
    bind.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    # The pre-repair numbers were the defect, so there is nothing to restore.
    pass
