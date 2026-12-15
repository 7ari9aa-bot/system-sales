"""Repair zero averages that meant "unknown", not "free" (INV-17).

A typed opening cost of 0 (product intake / typed cost) used to be recorded
as a known average of 0.0000, so the variant was priced as free stock and
every later receipt averaged against the poisoned zero. The writer now
refuses zero; this repairs the rows it already wrote.

Only rows whose ENTIRE history is typed openings at zero
(received_quantity = 0, no purchase order) are reset to NULL (unknown).
A genuinely free delivery records its zero through a receipt
(received_quantity > 0 with a purchase order) and is untouched, as is any
average a real receipt later moved off zero. History rows stay: they are
the audit trail of what was typed.

Revision ID: fe2026121501
Revises: fe2026121402
Create Date: 2026-12-15
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121501"
down_revision: str | None = "fe2026121402"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE public.variant_costs c
        SET avg_cost = NULL
        WHERE c.avg_cost = 0
          AND EXISTS (
              SELECT 1 FROM public.variant_cost_history h
              WHERE h.tenant_id = c.tenant_id
                AND h.variant_id = c.variant_id
                AND h.received_quantity = 0
                AND h.purchase_order_id IS NULL
                AND h.unit_cost = 0
          )
          AND NOT EXISTS (
              SELECT 1 FROM public.variant_cost_history h
              WHERE h.tenant_id = c.tenant_id
                AND h.variant_id = c.variant_id
                AND (h.received_quantity > 0 OR h.purchase_order_id IS NOT NULL)
          )
        """
    )


def downgrade() -> None:
    # The typed zeros were never a price; there is nothing honest to restore.
    pass
