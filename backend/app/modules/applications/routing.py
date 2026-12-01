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

#: key = first path segment after /api/v1 (the same keys route_map uses)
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


def application_for_group(group_key: str) -> str:
    """The application key owning ``group_key``; unknown is a programming error."""
    application = GROUP_APPLICATIONS.get(group_key)
    if application is None:
        raise KeyError(
            f"route group {group_key!r} belongs to no application — decide which "
            "product sells it before the group is reachable"
        )
    return application
