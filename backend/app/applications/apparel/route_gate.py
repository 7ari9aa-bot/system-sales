"""Which trading router is guarded by which apparel permission.

The gate has to run before a handler can touch the database, which in FastAPI
means a router-level dependency. Attaching it per route would be thirty chances
to forget one, so the mapping lives here and ``main`` attaches it to the whole
router in one call.

The codes are the module's *view* permission on purpose: it is the one the
compatibility bridge can satisfy from today's ``products:read`` /
``inventory:read`` / ``orders:read`` codes, so an employee who could open the
screen yesterday is not locked out by the gate today.
"""

from __future__ import annotations

from typing import Protocol

from app.applications.apparel.guard import require_apparel

#: router name -> the permission the whole router requires.
#:
#: Keyed by the router's own name, not by module: ``customers`` alone was two routers
#: (the shop's and the platform's) and one key cannot say which of them the gate was
#: meant for. A name that is not imported in ``main`` simply never matches.
#:
#: The permission is the module's *view* code on purpose: it is the one the
#: compatibility bridge can satisfy from today's ``products:read`` / ``inventory:read``
#: / ``orders:read`` codes, so an employee who could open the screen yesterday is not
#: locked out by the gate today. Where a router exposes a whole module, its view code
#: is the gate; the write codes still guard each write inside the handler.
ROUTER_PERMISSIONS: dict[str, str] = {
    "catalog_router": "apparel.products.view",
    "inventory_router": "apparel.inventory.view",
    "purchasing_router": "apparel.purchases.view",
    "pos_router": "apparel.pos.access",
    "orders_router": "apparel.sales.view",
    "customers_router": "apparel.customers.view",
    # Ungated until now — eight routers that reached the database with no licence and
    # no permission check at all (the report's §9 finding, one line per module).
    "customer_accounts_router": "apparel.customers.view",
    "segments_router": "apparel.customers.view",
    "expenses_router": "apparel.expenses.view",
    "pricing_router": "apparel.products.view",
    "analytics_module_router": "apparel.reports.view",
    "financial_router": "apparel.reports.view",
    "ai_router": "apparel.ai.manage",
    "conversations_router": "apparel.integrations.view",
    "conversations_templates_router": "apparel.integrations.view",
    "marketing_router": "apparel.integrations.view",
    "einvoice_router": "apparel.integrations.view",
    "einvoice_merchant_router": "apparel.integrations.view",
    "analytics_router": "apparel.reports.view",
    "taxation_router": "apparel.integrations.view",
}

#: Routers that must NOT carry the gate, and why. Each one serves a caller that has no
#: tenant context yet — a storefront visitor, a provider's webhook — so a licence check
#: there would not be wrong, it would be unanswerable. Listing them here is what makes
#: "ungated" a decision with a reason instead of an omission; the test below fails on any
#: apparel router that is in neither table.
UNGATED_BY_DESIGN: dict[str, str] = {
    "conversations_public_router": "the customer's own chat surface: no tenant context",
    "conversations_webhook_router": "inbound provider webhook: authenticated by signature",
    "website_orders_router": "public storefront checkout: the buyer is not a member",
    "website_platform_catalog_router": "public storefront catalogue: the buyer is not a member",
    # Imported from the apparel customers module because that is where the query lives,
    # but it is the platform console's customer screen: it answers to the platform, and a
    # shop's licence is the wrong question to ask of it.
    "platform_router": "the platform console's customer screen: not the shop's licence",
}


class _Router(Protocol):
    dependencies: list[object]


def gate_routers(*pairs: tuple[_Router, str]) -> int:
    """Attach the gate to each ``(router, module_key)`` pair; return how many.

    Idempotent: calling it twice does not stack two gates on one router, which
    would double the licence lookup on every request.
    """
    attached = 0
    for router, module_key in pairs:
        try:
            code = ROUTER_PERMISSIONS[module_key]
        except KeyError as exc:  # a typo must fail at import, not at a sale
            raise KeyError(f"no apparel permission declared for router {module_key!r}") from exc
        dependency = require_apparel(code)
        # A fresh closure each call, so identity cannot be the test: the code
        # stamped on it is what says "this router already carries this gate".
        already = any(
            getattr(existing, "apparel_permission_code", None) == code
            for existing in router.dependencies
        )
        if already:
            continue
        dependency.apparel_permission_code = code  # type: ignore[attr-defined]
        router.dependencies.append(dependency)
        attached += 1
    return attached
