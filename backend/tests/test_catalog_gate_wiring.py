"""The catalogue router answers to the product that sells it.

Products, variants, categories and brands are what ``retail.core`` sells, and the
group was reachable without asking for it. A workspace whose subscription does not
include the core product must be refused by the API, not by a missing sidebar item.

The gate sits on the aggregate router, so the test also holds the shape that makes
it impossible to add a sub-router that escapes it.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.catalog import routers as catalog_routes


def _gate():
    for dependency in catalog_routes.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_catalog_gate":
            return dependency.dependency
    raise AssertionError("the catalog router is mounted without an application gate")


async def test_the_catalog_router_declares_its_gate() -> None:
    assert _gate() is catalog_routes._catalog_gate


async def test_every_sub_router_is_mounted_behind_the_aggregate_gate() -> None:
    # Sub-routers hang off the aggregate, which carries the gate. A sub-router that
    # declared its own dependencies, or was mounted straight on the app, would
    # silently escape it - so the shape is asserted, not assumed.
    included = catalog_routes.router.routes
    assert included, "the catalog aggregate has no routes"
    prefixes = (
        "/products",
        "/variants",
        "/categories",
        "/brands",
        "/apparel",
        "/identifiers",
        "/options",
        "/imports",
        # taxonomy.py also serves the read-only warehouse list the product screens
        # need to place stock; it is core UI, not the warehouse product.
        "/warehouses",
    )
    for entry in included:
        sub_router = getattr(entry, "original_router", entry)
        assert not sub_router.dependencies, (
            "a catalog sub-router declares its own dependencies; the application "
            "gate belongs on the aggregate so nothing escapes it"
        )
        for route in sub_router.routes:
            path = getattr(route, "path", None)
            if path is None:
                continue
            assert path.startswith(prefixes), path


async def test_a_workspace_without_retail_core_is_refused(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset(),
            installation_states={"retail.core": "installed"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_workspace_with_retail_core_gets_through(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
