"""The screens FIHRIST Apparel serves, and where they live today.

Each route belongs to an apparel module and is declared under the
application's own prefix. ``legacy_path`` is the path the running frontend uses
today: the target architecture moves the shop under ``/apparel`` without
breaking a bookmark or an emailed link, so both exist until the redirect is
retired (industry-applications §11).

``permission`` is the code the server already enforces on that screen's API. The
shell publishes it so the menu can show a cashier their till and not the accounts,
instead of offering a row whose every request would come back 403. A screen that
gates itself elsewhere (the settings centre) carries ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Routes that belong to the application shell, not to a trading module.
SHELL = "__shell__"

PREFIX = "/apparel"


@dataclass(frozen=True, slots=True)
class ApparelRoute:
    """One screen: where it lives, what owns it, and what it used to be."""

    path: str
    module: str
    title_ar: str
    legacy_path: str | None = None
    permission: str | None = None


ROUTES: tuple[ApparelRoute, ...] = (
    ApparelRoute(
        "/apparel/dashboard",
        SHELL,
        "لوحة التحكم",
        "/dashboard",
        permission="apparel.dashboard.view",
    ),
    ApparelRoute("/apparel/pos", "pos", "الكاشير", "/pos", permission="apparel.pos.access"),
    ApparelRoute(
        "/apparel/products",
        "catalog",
        "المنتجات",
        "/products",
        permission="apparel.products.view",
    ),
    ApparelRoute(
        "/apparel/products/new",
        "catalog",
        "منتج جديد",
        "/products/new",
        permission="apparel.products.create",
    ),
    ApparelRoute("/apparel/expenses", "expenses", "المصروفات", permission="apparel.expenses.view"),
    ApparelRoute(
        "/apparel/inventory",
        "inventory",
        "المخزون",
        "/inventory",
        permission="apparel.inventory.view",
    ),
    ApparelRoute(
        "/apparel/inventory/locations",
        "inventory",
        "المخازن والأرفف",
        permission="apparel.inventory.view",
    ),
    ApparelRoute(
        "/apparel/inventory/transfers",
        "inventory",
        "التحويلات بين المخازن",
        permission="apparel.inventory.view",
    ),
    ApparelRoute(
        "/apparel/purchases",
        "purchasing",
        "المشتريات",
        "/supply-chain",
        permission="apparel.purchases.view",
    ),
    ApparelRoute(
        "/apparel/suppliers",
        "purchasing",
        "الموردون",
        permission="apparel.purchases.view",
    ),
    ApparelRoute(
        "/apparel/purchases/receiving",
        "purchasing",
        "استلام البضاعة",
        permission="apparel.purchases.view",
    ),
    ApparelRoute(
        "/apparel/suppliers/payments",
        "purchasing",
        "دفعات الموردين",
        permission="apparel.purchases.view",
    ),
    ApparelRoute("/apparel/sales", "sales", "المبيعات", "/orders", permission="apparel.sales.view"),
    ApparelRoute("/apparel/returns", "returns", "المرتجعات", permission="apparel.returns.view"),
    ApparelRoute(
        "/apparel/customers",
        "customers",
        "العملاء",
        "/customers",
        permission="apparel.customers.view",
    ),
    ApparelRoute(
        "/apparel/inbox",
        "integrations",
        "صندوق الرسائل",
        "/inbox",
        permission="apparel.integrations.view",
    ),
    ApparelRoute(
        "/apparel/marketing",
        "integrations",
        "الحملات",
        "/marketing/*",
        permission="apparel.integrations.manage",
    ),
    ApparelRoute(
        "/apparel/assistant",
        "ai",
        "المساعد الذكي",
        "/assistant",
        permission="apparel.ai.manage",
    ),
    ApparelRoute("/apparel/reports", "reporting", "التقارير", permission="apparel.reports.view"),
    ApparelRoute("/apparel/settings", SHELL, "إعدادات المتجر"),
)


def route_paths() -> tuple[str, ...]:
    return tuple(route.path for route in ROUTES)


def routes_for_module(module: str) -> tuple[ApparelRoute, ...]:
    return tuple(route for route in ROUTES if route.module == module)


def legacy_paths() -> tuple[str, ...]:
    return tuple(route.legacy_path for route in ROUTES if route.legacy_path)
