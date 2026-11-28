"""An addon a plan does not include must not be reachable through its API.

The manifest advertises addons (advanced warehouse operations, valuation and
replenishment, AI) and the routes behind them were open to any member holding
the module's basic write code: the addon was a label on a price list, not a
gate. These cases pin the codes to the routes, so a future route added under
an advanced path without its gate shows up here.
"""

from __future__ import annotations

import pytest

from app.applications.apparel.modules.inventory.router import router as inventory_router
from app.applications.apparel.permissions import PERMISSIONS
from tests.test_inventory_gates import _permission_codes

WAREHOUSE = "apparel.warehouse.manage"
ADVANCED = "apparel.inventory_advanced.view"

ADVANCED_PATHS: tuple[tuple[str, str, str], ...] = (
    ("GET", "/inventory/transfers", WAREHOUSE),
    ("POST", "/inventory/transfers", WAREHOUSE),
    ("POST", "/inventory/transfers/{transfer_id}/ship", WAREHOUSE),
    ("POST", "/inventory/transfers/{transfer_id}/receive", WAREHOUSE),
    ("POST", "/inventory/putaway", WAREHOUSE),
    ("POST", "/inventory/relocate", WAREHOUSE),
    ("POST", "/inventory/stocktakes", WAREHOUSE),
    ("GET", "/inventory/valuation", ADVANCED),
    ("GET", "/inventory/replenishment/policies", ADVANCED),
    ("GET", "/inventory/replenishment/suggestions", ADVANCED),
    ("POST", "/inventory/landed-costs", ADVANCED),
    ("GET", "/inventory/expiry-report", ADVANCED),
    ("GET", "/inventory/channel-allocations", ADVANCED),
    ("GET", "/inventory/variants/{variant_id}/lots", ADVANCED),
    ("GET", "/inventory/variants/{variant_id}/serials", ADVANCED),
)

CORE_PATHS: tuple[tuple[str, str], ...] = (
    ("GET", "/inventory/balances"),
    ("GET", "/inventory/movements"),
)


@pytest.mark.parametrize(("method", "path", "code"), ADVANCED_PATHS)
def test_an_advanced_route_requires_its_addon(method: str, path: str, code: str) -> None:
    assert code in _permission_codes(inventory_router.routes, path, method), (
        f"{method} {path} is not gated by {code}"
    )


@pytest.mark.parametrize(("method", "path"), CORE_PATHS)
def test_the_core_shop_is_not_hidden_behind_an_addon(method: str, path: str) -> None:
    codes = _permission_codes(inventory_router.routes, path, method)
    assert WAREHOUSE not in codes
    assert ADVANCED not in codes


def test_every_addon_code_is_declared_by_the_application() -> None:
    declared = {permission.code for permission in PERMISSIONS}
    assert WAREHOUSE in declared
    assert ADVANCED in declared
