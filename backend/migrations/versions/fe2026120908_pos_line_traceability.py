"""POS line traceability: serial codes and lot on sale and return lines.

Revision ID: fe2026120908
Revises: fe2026120907
Create Date: 2026-12-09 20:00:00.000000

The till already sent ``serial_codes`` / ``lot_id`` on cart lines and the
orders API already accepted them, but no column held them: the values were
dropped before the order was written, so a return could never prove which
serial units came back or which batch they rejoined. These four nullable
columns freeze the traceability on the line that sold the goods
(``order_items``) and on the line that took them back (``pos_return_lines``).
NULL means "not captured" — every historical line, and untracked variants.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026120908"
down_revision: str | None = "fe2026120907"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("order_items", "pos_return_lines"):
        op.add_column(table, sa.Column("serial_codes", postgresql.JSONB(), nullable=True))
        op.add_column(
            table,
            sa.Column(
                "lot_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("inventory_lots.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    for table in ("pos_return_lines", "order_items"):
        op.drop_column(table, "lot_id")
        op.drop_column(table, "serial_codes")
