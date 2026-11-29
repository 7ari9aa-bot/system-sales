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


def test_the_screen_decision_is_the_guard_decision():
    """A screen the API opens must not be hidden from the menu, and the reverse.

    Roles still carry platform-era codes (``products:read``, ``orders:write``), and the guard lets
    them through the compatibility bridge. A menu that compared strings would refuse the owner of
    the shop every screen while the API kept answering — the exact bug this test pins.
    """
    from app.applications.apparel.compat import satisfied_by_legacy
    from app.applications.apparel.guard import decide_apparel_access
    from app.core import sector_registry
    from app.platform.applications.shell import build_shell

    sector_registry.register(
        "apparel",
        permission_namespaces=("apparel.",),
        satisfies=lambda code, held: code in held or satisfied_by_legacy(code, held),
    )
    owner = frozenset(
        {
            "analytics:read",
            "products:read",
            "products:write",
            "inventory:read",
            "inventory:write",
            "orders:read",
            "orders:write",
            "pos:override",
        }
    )
    shell = build_shell(
        "apparel", allowed_applications=frozenset({"apparel"}), permission_codes=owner
    )
    routes = [route for module in shell["modules"] for route in module["routes"]]
    assert routes
    assert all(route["allowed"] is True for route in routes), [
        route["path"] for route in routes if not route["allowed"]
    ]

    # And the same codes really do pass the guard, so the two answers agree.
    for route in routes:
        if not route["permission"]:
            continue
        access = decide_apparel_access(
            tenant_id="t",
            workspace_id="w",
            user_id="u",
            permission_code=route["permission"],
            held_codes=owner,
            installation_state="active",
        )
        assert access.permission_code == route["permission"]
