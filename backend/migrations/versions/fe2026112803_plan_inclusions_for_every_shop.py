"""The inclusions every shop needs, under the keys that actually exist.

`fe2026112708` seeded the inclusion rows so the licence chain became real, and it
warned that the rows are per tenant because RLS scopes every read to one account.
Two things went wrong with it, and both leave a paying shop with a store that will
not open:

* it spelled the applications `retail.core`, `customer.engagement`,
  `ai.customer_support`, ... while the registry registers `apparel`,
  `apparel.customers`, `apparel.ai_support`, ... . `entitled()` compares against
  the registered key, so every seeded row was a key nothing asks for.
* it wrote rows for the tenants that existed at that moment. A tenant created
  afterwards gets a trial subscription and NO inclusions, so `entitled()` answers
  the empty set, `install_entitled` installs nothing, and every gated route
  refuses with `workspace_not_configured`. That is the state a real signup landed
  in during the live-api run.

This revision renames the old keys to the registered ones (a rename, not a second
row, so nothing doubles up) and then gives every tenant that has a live
subscription the two inclusions that are not optional for a clothing shop: the
shop itself and its customers. Registration seeds the same two rows from now on,
so the next signup does not depend on a migration having run.

What is included mirrors what the product's own flows use - the shop, its customers,
purchasing, the warehouse and advanced inventory - because a signup is walked through a
supplier delivery, a cash expense and an approved stocktake before it is asked for
money. The two intelligence add-ons (the customer agent and business intelligence) stay
out: those are what a plan sells on top.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112803"
down_revision = "fe2026112802"
branch_labels = None
depends_on = None

#: What `fe2026112708` wrote -> what the registry registers today.
RENAMED: tuple[tuple[str, str], ...] = (
    ("retail.core", "apparel"),
    ("retail.purchasing", "apparel.purchasing"),
    ("retail.warehouse", "apparel.warehouse"),
    ("retail.inventory_advanced", "apparel.inventory_advanced"),
    ("customer.engagement", "apparel.customers"),
    ("ai.customer_support", "apparel.ai_support"),
    ("ai.business_intelligence", "apparel.ai_intelligence"),
)

#: Included in every plan: what the product's own end-to-end flows use. A shop that
#: signs up is taken through registration, a supplier delivery, a cash expense and an
#: approved stocktake before it is asked for money, so those applications are part of
#: the product, not an upsell. The two intelligence add-ons (the customer agent and
#: business intelligence) are NOT here: those are what a plan sells on top.
CORE = (
    "apparel",
    "apparel.customers",
    "apparel.purchasing",
    "apparel.warehouse",
    "apparel.inventory_advanced",
)

_CORE_SQL = ", ".join(f"('{key}')" for key in CORE)


def upgrade() -> None:
    for old, new in RENAMED:
        # A row already renamed (or already correct) must not double up, so the old
        # key is deleted only where the new key is absent for the same tenant+plan.
        op.execute(
            "DELETE FROM plan_application_inclusions o "
            "WHERE o.application_key = '" + old + "' "
            "AND EXISTS (SELECT 1 FROM plan_application_inclusions n "
            "WHERE n.tenant_id = o.tenant_id AND n.plan_id = o.plan_id "
            "AND n.application_key = '" + new + "')"
        )
        op.execute(
            "UPDATE plan_application_inclusions SET application_key = '" + new + "' "
            "WHERE application_key = '" + old + "'"
        )
    op.execute(
        f"""
        INSERT INTO plan_application_inclusions
            (id, tenant_id, plan_id, application_key, created_at, updated_at)
        SELECT gen_random_uuid(), s.tenant_id, s.plan_id, k.application_key, now(), now()
        FROM subscriptions s
        CROSS JOIN (VALUES {_CORE_SQL}) AS k(application_key)
        WHERE s.status IN ('trialing', 'active', 'past_due')
          AND s.plan_id IS NOT NULL
        ON CONFLICT (tenant_id, plan_id, application_key) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM plan_application_inclusions WHERE application_key IN "
        f"({', '.join(repr(key) for key in CORE)})"
    )
    for old, new in RENAMED:
        op.execute(
            "UPDATE plan_application_inclusions SET application_key = '" + old + "' "
            "WHERE application_key = '" + new + "'"
        )
