"""Orders fulfilment 14-17: shipment failure reason + reshipment chain.

Revision ID: fe2026122502
Revises: fe2026122501
Create Date: 2026-12-25

A failed delivery used to close the order as returned immediately.
Now the failure is recorded with its reason and the parcel can be
retried (a new shipment naming the failed attempt it replaces) or
returned to the shop with a refusal fee. The fee, picking, partial
returns and exchanges ride in ``orders.extra`` beside the warehouse id
the row already carries there; only the shipment chain needs columns,
because the problem-stage query reads the LATEST shipment.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122502"
down_revision: str | None = "fe2026122501"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shipments", sa.Column("failure_reason", sa.String(31), nullable=True))
    op.add_column(
        "shipments",
        sa.Column("parent_shipment_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_shipments_parent_shipment",
        "shipments",
        "shipments",
        ["parent_shipment_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_shipments_parent_shipment", "shipments", type_="foreignkey")
    op.drop_column("shipments", "parent_shipment_id")
    op.drop_column("shipments", "failure_reason")
