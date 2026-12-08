"""Backfill the applications every plan promised, for accounts that already subscribed.

The commercial rows shipped empty: no plan included an application, so the gate answered
``not_entitled`` for every workspace — including the core of a shop that was already
selling, which is how this was found (the dashboard's sales card printed the reason).

A subscription writes its plan's inclusions from now on (``BillingService.start_trial``);
this migration is for the accounts that subscribed before that. It only adds what is
missing: an account that already has an inclusion keeps it, and an application somebody
added by hand is never removed.

The mapping is embedded rather than imported: a migration has to keep doing the same
thing after the code's ladder changes, and it must not import a module that reads the
tables it is writing.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fe2026112708"
down_revision = "fe2026112707"
branch_labels = None
depends_on = None

RETAIL_OPERATION = [
    "retail.core",
    "retail.purchasing",
    "retail.warehouse",
    "retail.inventory_advanced",
    "customer.engagement",
]

PLAN_APPLICATIONS = {
    "starter": RETAIL_OPERATION,
    "basic": RETAIL_OPERATION,
    "pro": RETAIL_OPERATION + ["ai.customer_support"],
    "business": RETAIL_OPERATION
    + ["ai.customer_support", "ai.business_intelligence", "growth.marketing"],
    "enterprise": RETAIL_OPERATION
    + ["ai.customer_support", "ai.business_intelligence", "growth.marketing"],
}

#: Statuses that still grant what was sold, copied from billing's vocabulary so the
#: backfill does not depend on a list the code may later widen.
LIVE = ("trialing", "active", "past_due", "grace")


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to backfill, same guard as 0316/0515.
        return
    for plan_code, application_keys in PLAN_APPLICATIONS.items():
        plan_id = bind.execute(
            sa.text("SELECT id FROM plans WHERE code = :code"), {"code": plan_code}
        ).scalar()
        if plan_id is None:
            continue
        # Only accounts whose live subscription is on this plan: an inclusion belongs to
        # the account that bought the plan, and the table is tenant-scoped for RLS.
        tenant_ids = [
            row[0]
            for row in bind.execute(
                sa.text(
                    """
                    SELECT DISTINCT tenant_id FROM subscriptions
                    WHERE plan_id = :plan_id AND status = ANY(:live)
                    """
                ),
                {"plan_id": plan_id, "live": list(LIVE)},
            ).all()
        ]
        for tenant_id in tenant_ids:
            for key in application_keys:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO plan_application_inclusions
                            (id, tenant_id, plan_id, application_key, created_at, updated_at)
                        VALUES (gen_random_uuid(), :tenant_id, :plan_id, :key, now(), now())
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"tenant_id": tenant_id, "plan_id": plan_id, "key": key},
                )


def downgrade() -> None:
    """Nothing to undo: removing rights an account is using would break a live shop."""
    pass
