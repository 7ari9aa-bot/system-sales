"""subscriptions: link a row to the payment provider that sells it.

Revision ID: fe2026122202
Revises: fe2026122101
Create Date: 2026-12-22

Polar becomes the platform's subscription payment provider (shops paying
FIHRIST for their plan). A webhook has to find its local row again, and
"the tenant's live subscription" is not an identity: a shop can cancel,
resubscribe, or hold a trial row next to a paid one. So the row carries
the provider name and ids, unique per provider subscription, plus the
cancel-at-period-end flag the plans page renders honestly.

SAFETY. Additive only: five nullable/defaulted columns and one unique
constraint over columns that are NULL for every existing row (NULLs are
distinct in Postgres, so the constraint cannot fail on legacy data). No
tenant's plan, status or limits change.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026122202"
down_revision: str | None = "fe2026122201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("provider", sa.String(15), nullable=True))
    op.add_column(
        "subscriptions", sa.Column("provider_subscription_id", sa.String(63), nullable=True)
    )
    op.add_column(
        "subscriptions", sa.Column("provider_customer_id", sa.String(63), nullable=True)
    )
    op.add_column(
        "subscriptions",
        sa.Column(
            "cancel_at_period_end",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "subscriptions",
        sa.Column("provider_event_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_subscriptions_provider_subscription",
        "subscriptions",
        ["provider", "provider_subscription_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_subscriptions_provider_subscription", "subscriptions", type_="unique"
    )
    op.drop_column("subscriptions", "provider_event_at")
    op.drop_column("subscriptions", "cancel_at_period_end")
    op.drop_column("subscriptions", "provider_customer_id")
    op.drop_column("subscriptions", "provider_subscription_id")
    op.drop_column("subscriptions", "provider")
