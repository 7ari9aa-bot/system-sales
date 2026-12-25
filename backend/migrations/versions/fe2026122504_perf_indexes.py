"""Performance majors: indexes for homepage/customers/orders/inbox reads.

Revision ID: fe2026122504
Revises: fe2026122503
Create Date: 2026-12-25

Each index names the query it serves:
- customers live LTV/newest: the customers page's two sorts over the
  live book (deleted/merged excluded) — was a seq scan + sort per page.
- customer_ledger (tenant, customer) INCLUDE amount: balance sums in
  page_extras/summary become index-only.
- orders (tenant, customer, created_at DESC): customer history +
  page_extras grouped pass.
- order_items (tenant, variant, order): homepage sizes sold-by-variant.
- conversations (tenant, channel, last_message_at DESC, id DESC): the
  inbox channel list ordering.
- messages (tenant, conversation, created_at, id): delta/before keyset
  tie-break (existing index stops at created_at).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122504"
down_revision: str | None = "fe2026122503"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = [
    (
        "ix_customers_live_ltv",
        "CREATE INDEX IF NOT EXISTS ix_customers_live_ltv ON customers "
        "(tenant_id, lifetime_value DESC, id DESC) "
        "WHERE deleted_at IS NULL AND merged_into_customer_id IS NULL",
    ),
    (
        "ix_customers_live_newest",
        "CREATE INDEX IF NOT EXISTS ix_customers_live_newest ON customers "
        "(tenant_id, created_at DESC, id DESC) "
        "WHERE deleted_at IS NULL AND merged_into_customer_id IS NULL",
    ),
    (
        "ix_customer_ledger_tenant_customer_amount",
        "CREATE INDEX IF NOT EXISTS ix_customer_ledger_tenant_customer_amount "
        "ON customer_ledger (tenant_id, customer_id) INCLUDE (amount)",
    ),
    (
        "ix_orders_tenant_customer_created",
        "CREATE INDEX IF NOT EXISTS ix_orders_tenant_customer_created "
        "ON orders (tenant_id, customer_id, created_at DESC)",
    ),
    (
        "ix_order_items_tenant_variant_order",
        "CREATE INDEX IF NOT EXISTS ix_order_items_tenant_variant_order "
        "ON order_items (tenant_id, variant_id, order_id)",
    ),
    (
        "ix_conversations_tenant_channel_last",
        "CREATE INDEX IF NOT EXISTS ix_conversations_tenant_channel_last "
        "ON conversations (tenant_id, channel, last_message_at DESC NULLS LAST, id DESC)",
    ),
    (
        "ix_messages_tenant_conversation_created_id",
        "CREATE INDEX IF NOT EXISTS ix_messages_tenant_conversation_created_id "
        "ON messages (tenant_id, conversation_id, created_at, id)",
    ),
]


def upgrade() -> None:
    for _name, ddl in _INDEXES:
        op.execute(ddl)


def downgrade() -> None:
    for name, _ddl in reversed(_INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
