"""Which applications a plan includes, as data every layer can read.

The gate's last question is "does the subscription include this application?", and the
answer is the plan's inclusions plus anything bought as an add-on. Nothing ever wrote an
inclusion row, so every plan entitled nothing and every workspace was refused its own
core: the live dashboard answered ``not_entitled`` for a shop that had been selling the
day before. A plan that sells a shop must include the shop.

Kept in ``core`` on purpose: billing materialises these rows when it starts a
subscription, and billing must not import the applications module (that module reads
billing). The keys are plain strings here, and ``tests/test_plan_applications.py`` holds
them to the registry, so a typo fails a test instead of silently entitling nothing.

The ladder: the free trial and the smallest paid plan run a whole retail operation
(catalog, purchases, stock, customers) because that is what a shop cannot operate
without. The paid tiers add the assistant and the growth tools; the top plan is
everything the release has.
"""

from __future__ import annotations

#: What every plan that sells a working shop must include.
RETAIL_OPERATION = frozenset(
    {
        "retail.core",
        "retail.purchasing",
        "retail.warehouse",
        "retail.inventory_advanced",
        "customer.engagement",
    }
)

PLAN_APPLICATIONS: dict[str, frozenset[str]] = {
    "starter": RETAIL_OPERATION,
    "basic": RETAIL_OPERATION,
    "pro": RETAIL_OPERATION | {"ai.customer_support"},
    "business": RETAIL_OPERATION
    | {"ai.customer_support", "ai.business_intelligence", "growth.marketing"},
    # Enterprise is the whole release, and it is the plan the platform itself runs on.
    "enterprise": frozenset(
        {
            "retail.core",
            "retail.purchasing",
            "retail.warehouse",
            "retail.inventory_advanced",
            "customer.engagement",
            "ai.customer_support",
            "ai.business_intelligence",
            "growth.marketing",
        }
    ),
}


def inclusions_for(plan_code: str | None) -> frozenset[str]:
    """The applications a plan includes; an unknown plan includes nothing.

    Unknown denies, the same rule the gate follows: a plan code nobody defined must not
    read as "everything".
    """
    if not plan_code:
        return frozenset()
    return PLAN_APPLICATIONS.get(plan_code, frozenset())
