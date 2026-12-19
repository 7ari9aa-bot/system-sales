"""Which application a route group belongs to.

``route_map`` answers "which module owns this path". This answers the next
question, the one a customer pays for: "which product is this path part of".
Keeping them separate is what lets one shop buy purchasing without buying a
warehouse, while ``catalog`` and ``inventory`` modules keep serving both.

Nothing gates on this yet — the tables that record installations do not exist.
The mapping is here, and tested for coverage, so that when enforcement lands
there is no route whose owner was never decided.
"""

from __future__ import annotations

#: key = route group after /api/v1 (the same keys route_map uses)
GROUP_APPLICATIONS: dict[str, str] = {
    # --- retail.core: the base every shop starts with ---
    "pos": "retail.core",
    "activity": "retail.core",
    "reports": "retail.core",
    "shop-type": "retail.core",
    "activity-setup": "retail.core",
    "inventory": "retail.core",
    "catalog": "retail.core",
    "products": "retail.core",
    "variants": "retail.core",
    "categories": "retail.core",
    "brands": "retail.core",
    "identifiers": "retail.core",
    "apparel": "retail.core",
    "imports": "retail.core",
    "options": "retail.core",
    "website-platform": "retail.core",
    "expenses": "retail.core",
    "orders": "retail.core",
    # The draft-cart checkout link books an order for the base shop; its
    # handler already runs the retail.core storefront gate before any read.
    # Narrow prefix: /public/telemetry and /public/contact-leads are
    # platform ingress, sold with nothing, and stay out of this group.
    "public/draft-carts": "retail.core",
    "shipments": "retail.core",
    # A workflow is shop configuration: activating one lets it act on the tenant's own data
    # on business events. The product is the base shop, and the writes already need settings:write.
    "workflows": "retail.core",
    # Credit sales, instalments and deposits are taken at the counter, so they belong to the
    # base shop; the module already asks for customers:write / pos:override on top.
    "customer-accounts": "retail.core",
    # --- retail.warehouse ---
    "warehouses": "retail.warehouse",
    # --- retail.purchasing ---
    "suppliers": "retail.purchasing",
    "purchase-orders": "retail.purchasing",
    "goods-receipts": "retail.purchasing",
    "supplier-returns": "retail.purchasing",
    "supplier-payments": "retail.purchasing",
    "variant-costs": "retail.purchasing",
    # --- growth.marketing ---
    "marketing": "growth.marketing",
    "campaigns": "growth.marketing",
    "journeys": "growth.marketing",
    # Segments are what a campaign targets: the segment module registers the routes, and its
    # writes already demand marketing:write, so the product that sells it is the same one.
    "segments": "growth.marketing",
    # The /analytics surface reads the shop's own sales, and the analytics module already
    # gates it on retail.core; marketing's ROAS endpoints answer to the same product.
    "analytics": "retail.core",
    # --- customer.engagement ---
    "customers": "customer.engagement",
    "invitations": "customer.engagement",
    "integrations": "customer.engagement",
}


#: Route groups that are platform infrastructure and are sold with nothing.
#:
#: The rule above is that every commercial group names the product that sells it. These are the
#: deliberate exceptions, and each has to earn it by what its routes do. ``notifications`` is a
#: user's own inbox - list, unread count, mark read, digest, preferences - and every row in it is
#: written by a module that is itself gated. A workspace that bought only ``retail.warehouse``
#: still needs to be told its stock arrived, so closing the inbox on an application would make a
#: paid product worse without making the platform safer.
#:
#: Nothing here may carry a route that spends money, sends to a customer, or writes shop data.
#: ``tests/test_notifications_gate_decision.py`` holds the surface as a snapshot: a new route
#: fails that test until someone decides, in writing, whether it is still infrastructure.
PLATFORM_GROUPS: frozenset[str] = frozenset({"notifications"})


def is_platform_group(group_key: str) -> bool:
    """True when ``group_key`` is sold with nothing, by decision rather than by omission."""
    return group_key in PLATFORM_GROUPS


def application_for_group(group_key: str) -> str:
    """The application key owning ``group_key``; unknown is a programming error."""
    application = GROUP_APPLICATIONS.get(group_key)
    if application is None:
        raise KeyError(
            f"route group {group_key!r} belongs to no application — decide which "
            "product sells it before the group is reachable"
        )
    return application
