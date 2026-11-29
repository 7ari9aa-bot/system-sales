"""Every screen the shell publishes must name a permission the server really enforces.

A menu row without a permission is a promise: the shop opens it, every request answers 403, and
nobody can tell why. So each route declares a code from the apparel permission registry, and the
shell hands it to the frontend that filters with it.
"""

from __future__ import annotations

from app.applications.apparel.permissions import PERMISSIONS
from app.applications.apparel.routes import ROUTES
from app.platform.applications.shell import build_shell

CODES = {permission.code for permission in PERMISSIONS}


def test_every_trading_screen_names_a_registered_permission():
    trading = [route for route in ROUTES if route.module != "__shell__"]
    assert trading, "no trading routes to check"
    missing = [route.path for route in trading if not route.permission]
    assert missing == [], f"screens with no permission: {missing}"
    unknown = [route.path for route in trading if route.permission not in CODES]
    assert unknown == [], f"screens naming a permission the registry does not declare: {unknown}"


def test_the_settings_centre_gates_itself_so_it_declares_none():
    settings = next(route for route in ROUTES if route.path == "/apparel/settings")
    assert settings.permission is None


def test_the_shell_hands_each_route_its_permission():
    shell = build_shell("apparel", allowed_applications=frozenset({"apparel"}))
    routes = [route for module in shell["modules"] for route in module["routes"]]
    assert routes, "the shell published no routes"
    for route in routes:
        assert "permission" in route
        declared = next((r.permission for r in ROUTES if r.path == route["path"]), None)
        assert route["permission"] == declared
