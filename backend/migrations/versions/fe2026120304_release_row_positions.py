"""A reservation release states the shelf it left, not the shelf after the sale.

Capture decremented `on_hand` and only then wrote the release row with the post-sale count, so
one sale read as 40 held -> 39 released out of nothing -> 39 sold. The writer is fixed; this
repairs the rows it already wrote. Holds and releases never move stock, so the position a
release states is the position of the row before it — which is exactly what the replay computes.

Only `release` rows are touched, and only where the replay disagrees with them. Physical rows
(`in`/`out`/`adjust`) are the ledger's truth and are never edited here, so a forged row still
reads as forged afterwards.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120304"
down_revision: str | None = "fe2026120303"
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
    FROM inventory_movements
    WINDOW w AS (PARTITION BY warehouse_id, variant_id ORDER BY ledger_seq)
)
UPDATE inventory_movements AS m
SET balance_after = r.expected
FROM replayed AS r
WHERE m.id = r.id
  AND m.direction = 'release'
  AND r.expected <> r.balance_after
"""


def upgrade() -> None:
    op.execute(_REPAIR)


def downgrade() -> None:
    # The pre-repair numbers were the defect, so there is nothing to restore.
    pass
