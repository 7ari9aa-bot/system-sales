"""A purchase order may name no supplier («وصلت بضاعة» with none).

Revision ID: fe2026121501
Revises: fe2026121402
Create Date: 2026-12-15

Goods often arrive before the shop has a supplier record for whoever
delivered them — or with no supplier at all (opening stock bought for cash,
a one-off market run). Forcing a supplier row first made the receiving
screen invent people. ``purchase_orders.supplier_id`` becomes nullable:
NULL means the receipt, stock movements and moving-average cost are
recorded exactly as before, but there is no payable, so no supplier
payment or supplier return can name the order. Existing rows are
untouched; no supplier is fabricated for them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121501"
down_revision: str | None = "fe2026121402"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "purchase_orders",
        "supplier_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade() -> None:
    # Orders received with no supplier cannot be given one by a migration:
    # inventing a supplier would fabricate a payable. Refuse loudly while
    # such rows exist instead of failing halfway on the NOT NULL.
    bind = op.get_bind()
    unnamed = bind.execute(
        sa.text("SELECT count(*) FROM purchase_orders WHERE supplier_id IS NULL")
    ).scalar_one()
    if unnamed:
        raise RuntimeError(
            f"cannot downgrade fe2026121501: {unnamed} purchase order(s) name no "
            "supplier; assign or remove them first — a migration must not "
            "invent a supplier (and a payable) for them"
        )
    op.alter_column(
        "purchase_orders",
        "supplier_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
