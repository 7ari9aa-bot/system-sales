"""Remove the purchase-order approval step.

Revision ID: fe2026122416
Revises: fe2026122415
Create Date: 2026-12-24

HAMED ordered the approval workflow gone: a purchase order now walks
draft -> sent -> partially_received -> received / closed_short /
cancelled, and a draft may be sent or received directly. Orders sitting
in the old ``approved`` state become drafts again (they were never sent;
``approved_at`` / ``approved_by_user_id`` stay as dormant history, and
the ``purchase_order.approved`` event type stays registered so historical
outbox rows still replay — nothing emits it any more).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122416"
down_revision: str | None = "fe2026122415"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE purchase_orders SET status = 'draft' WHERE status = 'approved'")
    op.drop_constraint("ck_purchase_orders_status", "purchase_orders", type_="check")
    op.create_check_constraint(
        "ck_purchase_orders_status",
        "purchase_orders",
        "status IN ('draft','sent','partially_received','received','closed_short','cancelled')",
    )


def downgrade() -> None:
    # The approved state comes back as a value, but which drafts were once
    # approved is not restored: they stay drafts for a person to approve.
    op.drop_constraint("ck_purchase_orders_status", "purchase_orders", type_="check")
    op.create_check_constraint(
        "ck_purchase_orders_status",
        "purchase_orders",
        "status IN ('draft','approved','sent','partially_received','received',"
        "'closed_short','cancelled')",
    )
