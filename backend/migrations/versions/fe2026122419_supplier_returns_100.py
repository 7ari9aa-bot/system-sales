"""Supplier returns 100%: partial acceptance, cancel, replacement tracking.

Revision ID: fe2026122419
Revises: fe2026122418
Create Date: 2026-12-24

- status gains 'partial' (supplier accepted part of the lines/quantities;
  the rest came back to the shelf) and 'cancelled' (the shop took the goods
  back before any supplier decision — not a supplier rejection).
- supplier_return_lines.accepted_quantity: the per-line decision
  (NULL until decided, then 0..quantity).
- supplier_returns.replacement_purchase_order_id: settlement=replace only,
  the purchase order the replacement arrived on; NULL = still awaited.

No data rewrite: existing rows keep their status and NULL new columns,
which every reader treats as "decided in full / no replacement yet".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122419"
down_revision: str | None = "fe2026122418"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_supplier_returns_status", "supplier_returns", type_="check")
    op.create_check_constraint(
        "ck_supplier_returns_status",
        "supplier_returns",
        "status IN ('review','accepted','partial','rejected','cancelled')",
    )
    op.add_column(
        "supplier_returns",
        sa.Column(
            "replacement_purchase_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "supplier_return_lines",
        sa.Column("accepted_quantity", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_sr_lines_accepted_quantity",
        "supplier_return_lines",
        "accepted_quantity IS NULL OR (accepted_quantity >= 0 AND accepted_quantity <= quantity)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_sr_lines_accepted_quantity", "supplier_return_lines", type_="check")
    op.drop_column("supplier_return_lines", "accepted_quantity")
    op.drop_column("supplier_returns", "replacement_purchase_order_id")
    op.drop_constraint("ck_supplier_returns_status", "supplier_returns", type_="check")
    op.create_check_constraint(
        "ck_supplier_returns_status",
        "supplier_returns",
        "status IN ('review','accepted','rejected')",
    )
