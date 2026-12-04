"""Order creation honours ``Idempotency-Key`` (the money path, M11).

``POST /api/v1/orders`` is on the idempotency allow-list (``IDEMPOTENT_PATHS``
in ``app/core/idempotency.py``), so a client retry carrying the SAME
``Idempotency-Key`` must return the FIRST order rather than creating a second
one: a duplicated order is a duplicated charge AND a doubled stock hold.

``tests/test_request_integrity.py`` proves the middleware in isolation (a fake
endpoint behind a fake store) and the store in isolation. Neither proves the
REAL orders route is guarded — the repo's own roadmap calls that out as its
dominant failure mode: "built, tested in isolation, and never called". These
tests close that gap at the two levels that matter:

* ``test_order_creation_*`` — DB-free: the real router, mounted at the real
  path, behind the real middleware. Fails if the endpoint is not opted in.
* ``test_order_creation_is_idempotent_against_the_database`` — DB-backed: the
  same route against Postgres with the real store, the real service and the
  real stock reservation (skips locally when no database URL is configured).
"""

from __future__ import annotations

import base64
import inspect
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError, build_error_body
from app.core.idempotency import (
    CONFLICT,
    DERIVED_KEY_TTL,
    IN_PROGRESS,
    KEY_TTL,
    NEW,
    REPLAY,
    DbIdempotencyStore,
    IdempotencyClaim,
    IdempotencyMiddleware,
    IdempotencyService,
)
from app.modules.applications.dependencies import GateResult
from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.models import Order
from app.modules.orders.router import router as orders_router
from app.modules.orders.routers._deps import _sales_gate
from app.modules.orders.service import OrderService
from app.modules.platform.models import OutboxEvent
from tests._pos_helpers import entitle_retail_core

ORDERS_PATH = "/api/v1/orders"
KEY_HEADER = "Idempotency-Key"

_ITEM = {"variant_id": "22222222-2222-2222-2222-222222222222", "quantity": 2}
ORDER_BODY = {
    "customer_id": "11111111-1111-1111-1111-111111111111",
    "items": [_ITEM],
}
# Same key, DIFFERENT body: a client bug, not a retry — must be refused.
OTHER_BODY = {
    "customer_id": "11111111-1111-1111-1111-111111111111",
    "items": [{**_ITEM, "quantity": 3}],
}


# ---------------------------------------------------------------------------
# Test doubles / app wiring
# ---------------------------------------------------------------------------


def _lapsed(record: dict[str, Any]) -> bool:
    """True when this record's retention window has elapsed."""
    return record["expires_at"] <= datetime.now(UTC)


class MemoryStore:
    """In-memory stand-in for ``DbIdempotencyStore`` with the same CONTRACT.

    The contract is the signature as much as the outcomes: the middleware
    passes ``ttl`` for a server-derived key (F-C-001), and a double that still
    only took ``scope``/``key``/``request_hash`` raised ``TypeError`` inside the
    fail-closed branch, so every derived-key request answered 503
    ``idempotency_unavailable`` and the feature looked broken (F-R-004). The
    real store had gained the argument; only the fake had not.

    So this fake mirrors the real store on both counts: it accepts the same
    keyword arguments (``test_store_doubles_accept_the_middleware_arguments``
    binds the real call to every double) and it honours ``expires_at`` the same
    way ``IdempotencyService.begin`` does — delete-on-claim, so a lapsed key is
    free again.
    """

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], dict[str, Any]] = {}

    async def begin(
        self,
        *,
        scope: str,
        key: str,
        request_hash: str,
        ttl: timedelta | None = None,
    ) -> IdempotencyClaim:
        record = self._records.get((scope, key))
        if record is not None and _lapsed(record):
            # Delete-on-claim, exactly as the real service reclaims an expired
            # row: the window elapsed, so the key is free again.
            del self._records[(scope, key)]
            record = None
        if record is None:
            window = ttl or KEY_TTL
            self._records[(scope, key)] = {
                "hash": request_hash,
                "response": None,
                "ttl": window.total_seconds(),
                "expires_at": datetime.now(UTC) + window,
            }
            return IdempotencyClaim(NEW)
        if record["hash"] != request_hash:
            return IdempotencyClaim(CONFLICT)
        if record["response"] is None:
            return IdempotencyClaim(IN_PROGRESS)
        return IdempotencyClaim(REPLAY, record["response"])

    def records(self) -> list[dict[str, Any]]:
        """Every live record, so a test can assert on the window it carries."""
        return list(self._records.values())

    def expire_all(self) -> None:
        """Lapse every record, as if its retention window had elapsed."""
        past = datetime.now(UTC) - timedelta(seconds=1)
        for record in self._records.values():
            record["expires_at"] = past

    async def complete(
        self,
        *,
        scope: str,
        key: str,
        status_code: int,
        body: bytes,
        content_type: str,
        ttl: timedelta | None = None,
    ) -> None:
        record = self._records[(scope, key)]
        record["response"] = {
            "status": status_code,
            "body": base64.b64encode(body).decode(),
            "content_type": content_type,
        }
        if ttl is not None:
            # F-R-010: the real store re-arms the window at completion; the
            # double must too, or the test cannot see the difference.
            record["ttl"] = ttl.total_seconds()
            record["expires_at"] = datetime.now(UTC) + ttl

    async def fail(self, *, scope: str, key: str, status_code: int | None = None) -> None:
        self._records.pop((scope, key), None)

    async def release(self, *, scope: str, key: str) -> None:
        self._records.pop((scope, key), None)


class SessionStore:
    """The REAL ``IdempotencyService``, bound to the test's transaction.

    The middleware's own store opens (and commits) its own session; inside a
    test that transaction has to stay rolled back, so the store plumbing is
    swapped for the test session while the store LOGIC is unchanged.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def begin(
        self,
        *,
        scope: str,
        key: str,
        request_hash: str,
        ttl: timedelta | None = None,
    ) -> IdempotencyClaim:
        # ``ttl`` must be forwarded, not swallowed: dropping it here would let a
        # server-derived key claim the full 7-day retention instead of seconds.
        return await IdempotencyService.begin(
            self._session, scope=scope, key=key, request_hash=request_hash, ttl=ttl
        )

    async def complete(
        self,
        *,
        scope: str,
        key: str,
        status_code: int,
        body: bytes,
        content_type: str,
        ttl: timedelta | None = None,
    ) -> None:
        await IdempotencyService.complete(
            self._session,
            scope=scope,
            key=key,
            status_code=status_code,
            body=body,
            content_type=content_type,
            ttl=ttl,
        )

    async def fail(self, *, scope: str, key: str, status_code: int | None = None) -> None:
        await IdempotencyService.fail(self._session, scope=scope, key=key, status_code=status_code)

    async def release(self, *, scope: str, key: str) -> None:
        await IdempotencyService.release(self._session, scope=scope, key=key)


# The keyword arguments the middleware builds for each request class. A derived
# key also carries ``ttl`` (a seconds-long window); a client-supplied key does not.
_CLIENT_KEY_CALL = {"scope": "s", "key": "k", "request_hash": "h"}
_DERIVED_KEY_CALL = {**_CLIENT_KEY_CALL, "ttl": DERIVED_KEY_TTL}
_COMPLETE_CALL = {"scope": "s", "key": "k", "status_code": 201, "body": b"{}",
                  "content_type": "application/json"}


def test_store_doubles_accept_the_arguments_the_middleware_passes() -> None:
    """A double whose ``begin`` signature drifts from the real store is a lie.

    F-R-004: ``DbIdempotencyStore.begin`` gained ``ttl`` for the server-derived
    POS key, but ``MemoryStore.begin`` and ``SessionStore.begin`` did not, so
    every derived-key request in these tests raised ``TypeError`` inside the
    middleware's fail-closed branch and answered 503 ``idempotency_unavailable``
    — the feature looked broken while the product code was correct. Binding the
    exact call the middleware makes to every store catches that drift at
    collection time instead of as a puzzling 503 in a behaviour test.
    """
    stores = (MemoryStore(), SessionStore(None), DbIdempotencyStore())  # type: ignore[arg-type]
    for store in stores:
        for call in (_CLIENT_KEY_CALL, _DERIVED_KEY_CALL):
            # ``bind`` raises TypeError when a parameter is missing or unknown.
            inspect.signature(store.begin).bind(**call)
            # F-R-010: ``complete`` gained ``ttl`` too (the derived window is
            # re-armed when the receipt is stored), so the same drift guard
            # applies to the completion call.
            inspect.signature(store.complete).bind(**{**_COMPLETE_CALL, "ttl": DERIVED_KEY_TTL})
            inspect.signature(store.complete).bind(**_COMPLETE_CALL)

    # And the doubles must not silently DROP the window: a swallowed ttl would
    # give a double-tap key the full 7-day retention and refuse the next sale.
    assert inspect.signature(SessionStore.begin).parameters["ttl"].default is None, (
        "SessionStore must forward ttl, not ignore it"
    )


def _build_app(
    *,
    store: Any,
    tenant_id: uuid.UUID,
    session: Any,
    user_id: uuid.UUID | None = None,
    gate: bool = True,
) -> FastAPI:
    """The real orders router behind the real idempotency middleware.

    Auth is replaced by a pre-built ``TenantContext`` so the test can focus on
    the idempotency wiring; the route, its path and the middleware are the
    production ones.

    ``user_id`` is for a test whose route writes an ``audit_logs`` row: that
    column has a real FK to ``users``, so the actor must be a seeded user, not
    the throwaway uuid a middleware test is free to invent.

    The router-level product gate (``_sales_gate``) is overridden. It asks the
    database about the account, its workspace, installations and capabilities;
    the DB-free cases here pass ``session=None`` on purpose, so without the
    override the gate raises before the route under test runs (and the DB-backed
    cases, whose tenant buys nothing, would answer 403 instead of asserting the
    retry contract). The gate keeps its own coverage in
    ``tests/test_pos_gate_wiring.py`` and the applications suite, so overriding
    it here cannot hide a gate regression: every assertion below is about the
    idempotency wiring.
    """
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=build_error_body(exc))

    app.include_router(orders_router, prefix="/api/v1")
    app.add_middleware(IdempotencyMiddleware, store=store)

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=session,
            user=AuthedUser(id=user_id or uuid.uuid4(), tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes={"orders:write"},
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx

    if gate:
        # F-B-207: the orders router carries the `retail.core` product gate, which reads the
        # tenant's subscription from a session. A DB-free test has no session and no
        # subscription to sell, so the gate cannot be *answered* here — it can only be
        # replaced. That is safe only because two other tests hold the shape it would hide:
        # `test_orders_gate_wiring.py` pins `_sales_gate` on the orders aggregate (so the
        # override cannot mask a route that lost its gate), and the DB-backed tests below
        # run the REAL gate (`gate=False`) against an entitled tenant.
        async def _gate() -> GateResult:
            return GateResult(True, "test")

        app.dependency_overrides[_sales_gate] = _gate
    return app


def _counting_create_order(created: list[uuid.UUID]):
    """``OrderService.create_order`` stand-in that records every call."""

    async def create_order(
        session: Any,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        items: list[dict],
        *,
        channel: str | None = None,
        shipping_address: dict | None = None,
        warehouse_id: uuid.UUID | None = None,
        # This stand-in is about the MIDDLEWARE, not the money: it takes what the
        # route passes so a new service kwarg cannot make these three tests red.
        **_kwargs: Any,
    ) -> Any:
        order_id = uuid.uuid4()
        created.append(order_id)
        return SimpleNamespace(
            id=order_id,
            number=f"ORD-TEST-{len(created):04d}",
            status="pending",
            subtotal="50.00",
            discount_total="0.00",
            shipping_total="0.00",
            tax_total="0.00",
            grand_total="50.00",
            currency="EGP",
        )

    return create_order


async def _post(client: AsyncClient, body: dict, key: str | None):
    headers = {KEY_HEADER: key} if key else {}
    return await client.post(ORDERS_PATH, json=body, headers=headers)


# ---------------------------------------------------------------------------
# DB-free: the real route behind the real middleware
# ---------------------------------------------------------------------------


async def test_order_creation_replays_and_creates_one_order(monkeypatch) -> None:
    created: list[uuid.UUID] = []
    monkeypatch.setattr(OrderService, "create_order", _counting_create_order(created))
    app = _build_app(store=MemoryStore(), tenant_id=uuid.uuid4(), session=None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await _post(client, ORDER_BODY, "order-key-1")
        second = await _post(client, ORDER_BODY, "order-key-1")

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json() == first.json(), "a retry must return the FIRST order"
    assert second.headers.get("idempotency-replayed") == "true"
    assert len(created) == 1, "a retried request must not create a second order"


async def test_order_creation_rejects_key_reuse_with_a_different_body(monkeypatch) -> None:
    created: list[uuid.UUID] = []
    monkeypatch.setattr(OrderService, "create_order", _counting_create_order(created))
    app = _build_app(store=MemoryStore(), tenant_id=uuid.uuid4(), session=None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _post(client, ORDER_BODY, "order-key-2")
        conflict = await _post(client, OTHER_BODY, "order-key-2")

    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "conflict"
    assert len(created) == 1, "a rejected reuse must not reach the route again"


async def test_order_creation_without_the_header_is_unchanged(monkeypatch) -> None:
    """Opt-in: a client that sends no key keeps the plain, retryable semantics."""
    created: list[uuid.UUID] = []
    monkeypatch.setattr(OrderService, "create_order", _counting_create_order(created))
    app = _build_app(store=MemoryStore(), tenant_id=uuid.uuid4(), session=None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await _post(client, ORDER_BODY, None)
        second = await _post(client, ORDER_BODY, None)

    assert first.status_code == 201 and second.status_code == 201
    assert second.json() != first.json()
    assert len(created) == 2


# ---------------------------------------------------------------------------
# DB-backed: real store, real service, real stock reservation
# ---------------------------------------------------------------------------


async def _seed_checkout(db: AsyncSession, tenant_id: uuid.UUID):
    customer = await CustomerService.get_or_create_by_identity(
        db, tenant_id, "whatsapp", f"wa-{uuid.uuid4().hex[:10]}", name="Idem Buyer"
    )
    warehouse = Warehouse(
        tenant_id=tenant_id, name="Idem WH", code=f"WH-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(warehouse)
    await db.flush()
    product = await CatalogService.create_product(
        db, tenant_id, title="Idem Widget", slug=f"iw-{uuid.uuid4().hex[:10]}"
    )
    # §M4: checkout refuses a draft product (and `draft` is the default), so the
    # fixture publishes it — the retry contract below is about the idempotency
    # store, not about sellability.
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db, tenant_id, product.id, sku=f"IWG-{uuid.uuid4().hex[:6].upper()}", price="25.50"
    )
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=10,
        reason="purchase",
    )
    return customer, variant, warehouse


async def test_order_creation_is_idempotent_against_the_database(db, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    customer, variant, warehouse = await _seed_checkout(db, tenant_id)
    # The REAL `retail.core` gate runs here (no override): the account has bought the
    # product, so the route is reached through the same gate production uses.
    await entitle_retail_core(db, tenant_id)
    app = _build_app(store=SessionStore(db), tenant_id=tenant_id, session=db, gate=False)
    key = f"order-{uuid.uuid4().hex}"
    payload = {
        "customer_id": str(customer.id),
        "items": [{"variant_id": str(variant.id), "quantity": 3}],
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await _post(client, payload, key)
        second = await _post(client, payload, key)

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json() == first.json(), "a retry must return the FIRST order"
    order_id = uuid.UUID(first.json()["id"])

    orders = (
        (
            await db.execute(
                sa.select(Order).where(
                    Order.tenant_id == tenant_id, Order.customer_id == customer.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(orders) == 1, "the retry must not create a second order"

    # The stock hold is part of the same unit of work as the order: replayed
    # requests must not reserve it twice.
    balance = (
        await db.execute(
            sa.select(InventoryBalance).where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.variant_id == variant.id,
                InventoryBalance.warehouse_id == warehouse.id,
            )
        )
    ).scalar_one()
    assert balance.reserved == 3

    # ...and the order.created event is staged exactly once.
    events = (
        (await db.execute(sa.select(OutboxEvent).where(OutboxEvent.aggregate_id == order_id)))
        .scalars()
        .all()
    )
    assert len(events) == 1


async def test_order_creation_conflicts_on_key_reuse_against_the_database(db, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    customer, variant, _warehouse = await _seed_checkout(db, tenant_id)
    await entitle_retail_core(db, tenant_id)
    app = _build_app(store=SessionStore(db), tenant_id=tenant_id, session=db, gate=False)
    key = f"order-{uuid.uuid4().hex}"
    payload = {
        "customer_id": str(customer.id),
        "items": [{"variant_id": str(variant.id), "quantity": 1}],
    }
    other = {
        "customer_id": str(customer.id),
        "items": [{"variant_id": str(variant.id), "quantity": 2}],
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await _post(client, payload, key)
        conflict = await _post(client, other, key)

    assert first.status_code == 201, first.text
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "conflict"

    orders = (
        (
            await db.execute(
                sa.select(Order).where(
                    Order.tenant_id == tenant_id, Order.customer_id == customer.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(orders) == 1
