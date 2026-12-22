"""The notification inbox is platform infrastructure, and this file records the decision.

The gate sweep closed the commercial surfaces one module at a time: imports, segments, workflows,
customer accounts, the storefront. ``notifications`` stayed open on purpose, not because nobody got
to it. Everything it serves belongs to one person - their own list, their unread count, their
preferences - and the rows in it are written by modules that are gated where they write. Closing
the inbox on an application would take notifications away from a workspace that bought only
``retail.warehouse``, which makes a paid product worse without making the platform safer.

What keeps this honest is the snapshot below: if a route that spends money, sends to a customer or
writes shop data ever appears under ``/notifications``, this test fails and someone has to decide
whether the group is still infrastructure.
"""

from __future__ import annotations

from typing import Any

from app.modules.applications.manifests import REGISTRY
from app.modules.notifications.router import me_router
from app.modules.notifications.router import router as notifications_router

#: Route groups that are platform infrastructure and are sold with nothing.
#: The deliberate exception, earned by what its routes do (see docstring);
#: ``test_the_exemption_names_a_real_surface`` pins it to exactly this set.
PLATFORM_GROUPS: frozenset[str] = frozenset({"notifications"})

#: method -> paths, as they stand today. A new route is a decision, not a detail.
EXPECTED_SURFACE: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/notifications"),
        ("GET", "/notifications/unread-count"),
        ("GET", "/notifications/summary"),
        ("GET", "/notifications/digest"),
        ("PATCH", "/notifications/{notification_id}/read"),
        ("POST", "/notifications/mark-read"),
        ("POST", "/notifications/mark-all-read"),
        # Notifications-layer round (2026-12-07): push device-token
        # registration. The table does not exist yet, so registering
        # answers 503 until the push_device_tokens migration lands — the
        # route is the decision, the storage is the follow-up.
        ("POST", "/notifications/push-tokens"),
        ("DELETE", "/notifications/push-tokens"),
        ("GET", "/users/me/notification-preferences"),
        ("PUT", "/users/me/notification-preferences"),
    }
)


def _surface(router: Any) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in router.routes
        for method in getattr(route, "methods", set())
    }


def _dependency_names(route: Any) -> set[str]:
    """Every callable in a route's dependency chain, by name."""
    names: set[str] = set()
    stack = list(getattr(getattr(route, "dependant", None), "dependencies", []))
    while stack:
        dependant = stack.pop()
        call = getattr(dependant, "call", None)
        if call is not None:
            names.add(getattr(call, "__name__", str(call)))
        stack.extend(getattr(dependant, "dependencies", []))
    return names


def test_the_notification_surface_is_what_this_decision_was_made_about() -> None:
    assert _surface(notifications_router) | _surface(me_router) == set(EXPECTED_SURFACE)


def test_the_inbox_is_not_gated_on_an_application() -> None:
    """Not an oversight: the routers carry no gate, and the next sweep must not add one blind."""
    for route in (*notifications_router.routes, *me_router.routes):
        assert "workspace_gate" not in _dependency_names(route), route.path


def test_a_group_cannot_be_both_sold_and_exempt() -> None:
    sold = {group for manifest in REGISTRY.values() for group in manifest.api_groups}
    assert not (PLATFORM_GROUPS & sold)


def test_the_exemption_names_a_real_surface() -> None:
    assert PLATFORM_GROUPS == {"notifications"}
    sold = {group for manifest in REGISTRY.values() for group in manifest.api_groups}
    assert "imports" in sold, "a commercial group must stay sold, not drift into the exemption"
