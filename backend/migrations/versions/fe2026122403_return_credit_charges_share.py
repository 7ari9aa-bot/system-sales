"""Supplier return credit: receipt cost + document-charges share.

Revision ID: fe2026122403
Revises: fe2026122402
Create Date: 2026-12-24

A return against a purchase order now credits the GOOD units at their
receipt cost plus their share of the invoice charges (VAT/freight/
discount). The line's unit_cost is therefore a weighted goods cost
(4 places, like variant cost) and line_total is the credit, which no
longer equals quantity * unit_cost on an invoice with charges. The old
equality check made that honest credit unwritable.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026122403"
down_revision: str | None = "fe2026122402"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_sr_lines_total", "supplier_return_lines", type_="check")
    op.alter_column(
        "supplier_return_lines",
        "unit_cost",
        type_=sa.Numeric(14, 4),
        existing_type=sa.Numeric(14, 2),
        existing_nullable=False,
    )
    op.create_check_constraint("ck_sr_lines_total", "supplier_return_lines", "line_total >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_sr_lines_total", "supplier_return_lines", type_="check")
    op.alter_column(
        "supplier_return_lines",
        "unit_cost",
        type_=sa.Numeric(14, 2),
        existing_type=sa.Numeric(14, 4),
        existing_nullable=False,
    )
    op.create_check_constraint(
        "ck_sr_lines_total",
        "supplier_return_lines",
        "line_total = quantity * unit_cost",
    )
