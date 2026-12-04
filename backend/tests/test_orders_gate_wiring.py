"""The orders router answers to the product that sells it — and says so out loud.

Orders are the shop's sales records; they exist because ``retail.core`` was bought.
The gate is declared once, on the aggregate router in ``orders/routers/_deps.py``,
because every orders sub-router decorates that same object.

This file exists because of F-B-207. ``tests/test_order_idempotency.py`` replaces
this gate for its DB-free cases (no session, no subscription to sell), and an
override is exactly the kind of thing that hides a route which lost its gate. So
the shape is pinned here: the aggregate declares ``_sales_gate``, no sub-router
carries dependencies of its own, and the gate refuses an unentitled account and
admits an entitled one.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.orders import router as orders_routes
from app.modules.orders.routers import _deps as orders_deps


def _gate():
    for dependency in orders_routes.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_sales_gate":
            return dependency.dependency
    raise AssertionError("the orders router is mounted without an application gate")


async def test_the_orders_router_declares_its_gate() -> None:
    assert _gate() is orders_deps._sales_gate


async def test_every_orders_sub_router_is_mounted_behind_the_aggregate_gate() -> None:
    # The aggregate carries the gate; a sub-router that declared its own dependencies, or was
    # mounted straight on the app, would escape it — so the shape is asserted, not assumed.
    included = orders_routes.router.routes
    assert included, "the orders aggregate has no routes"
    gate_name = "_sales_gate"
    for entry in included:
        sub_router = getattr(entry, "original_router", None)
        if sub_router is None:
            # A route mounted straight on the aggregate: FastAPI copies the aggregate's
            # own dependencies onto every APIRoute it creates, so the gate is already in
            # that route's list. Pin its presence instead of its absence.
            assert any(
                getattr(d.dependency, "__name__", "") == gate_name for d in entry.dependencies
            ), f"{entry.path} answers without the application gate"
            continue
        assert not sub_router.dependencies, (
            "an orders sub-router declares its own dependencies; the application gate "
            "belongs on the aggregate so nothing escapes it"
        )
        assert sub_router.routes, "an empty sub-router is dead wiring"


async def test_the_gate_refuses_an_account_that_never_bought_retail_core(monkeypatch) -> None:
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


async def test_the_gate_admits_a_shop_that_bought_retail_core(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    result = await _gate()(ctx)
    assert result.allowed is True


async def test_a_context_with_no_session_is_named_not_a_repository_attribute_error() -> None:
    """F-B-207's real lesson: the gate must say what is wrong with the context.

    ``gather_facts`` dereferences the session on its first query, so a context built
    without one used to surface as ``AttributeError: 'NoneType' object has no attribute
    'execute'`` *inside applications/repository.py* — and Phase 1 filed it twice as a
    repository bug. No production path builds such a context (``get_tenant_ctx`` is the
    only constructor and always passes the request session), so the gate fails loudly
    and by name instead of blaming the repository.
    """
    ctx = SimpleNamespace(session=None, tenant_id=uuid.uuid4(), workspace_id=None)
    with pytest.raises(RuntimeError, match="session"):
        await _gate()(ctx)
