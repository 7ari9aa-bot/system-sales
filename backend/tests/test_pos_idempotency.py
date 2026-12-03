"""The POS money path honours ``Idempotency-Key`` (a double tap must not double charge).

A cashier taps Pay, the network drops AFTER the server committed the sale, the
client retries. Without a replay guard that second request is a second sale: the
customer is charged twice and the shelf is decremented twice.

``POST /api/v1/orders`` is guarded (``IDEMPOTENT_PATHS``); ``/api/v1/pos`` was
not, so ``sell`` / ``refunds`` / ``returns`` / ``exchanges`` / ``cash-movements``
all re-executed on a retry. These tests mount the REAL POS router behind the REAL
middleware (same pattern as ``test_order_idempotency.py``) and fail if a route is
not opted in.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

from app.core.errors import DomainError, build_error_body
from app.core.idempotency import IDEMPOTENT_PATHS, IdempotencyMiddleware
from app.core.security import create_access_token
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.pos import router as pos_routes
from app.modules.pos.router import router as pos_router
from app.modules.pos.service import PosService
from tests.test_order_idempotency import MemoryStore

KEY_HEADER = "Idempotency-Key"
SESSION = "33333333-3333-3333-3333-333333333333"
REGISTER = "55555555-5555-5555-5555-555555555555"
ORDER = "44444444-4444-4444-4444-444444444444"
VARIANT = "22222222-2222-2222-2222-222222222222"

SELL_BODY = {"items": [{"variant_id": VARIANT, "quantity": 2}]}
OTHER_SELL_BODY = {"items": [{"variant_id": VARIANT, "quantity": 3}]}

# (method path suffix, body, PosService method it must reach exactly once)
MONEY_ROUTES = {
    "sell": (f"/api/v1/pos/registers/{REGISTER}/sales", SELL_BODY, "record_sale"),
    "return": (
        f"/api/v1/pos/sessions/{SESSION}/returns",
        {"order_id": ORDER, "lines": [{"variant_id": VARIANT, "quantity": 1}]},
        "return_sale",
    ),
    "exchange": (
        f"/api/v1/pos/sessions/{SESSION}/exchanges",
        {
            "order_id": ORDER,
            "return_lines": [{"variant_id": VARIANT, "quantity": 1}],
            "new_lines": [{"variant_id": VARIANT, "quantity": 1}],
        },
        "exchange",
    ),
}


def _build_app(store: Any, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=build_error_body(exc))

    app.include_router(pos_router, prefix="/api/v1")
    app.add_middleware(IdempotencyMiddleware, store=store)

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=None,
            user=AuthedUser(id=user_id or uuid.uuid4(), tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes={"pos:write", "pos:read", "orders:write"},
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    # Access is not what these tests are about, and this fixture has no session for
    # the gate to read. The gate itself is covered by test_pos_gate_wiring.
    app.dependency_overrides[pos_routes._pos_gate] = lambda: None
    return app


def test_pos_is_on_the_idempotency_allow_list() -> None:
    """The guard is opt-in by path: a route not on the list is unprotected."""
    assert any(
        p.rstrip("/") == "/api/v1/pos" or "/api/v1/pos".startswith(p) for p in IDEMPOTENT_PATHS
    ), "POS money routes (sell/refund/return/exchange/cash-movement) are not retry-safe"


async def test_sell_replays_and_charges_once(monkeypatch) -> None:
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        n = len(calls)
        return _sale_result(n)

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    app = _build_app(MemoryStore(), uuid.uuid4())
    path = MONEY_ROUTES["sell"][0]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=SELL_BODY, headers={KEY_HEADER: "sell-1"})
        second = await client.post(path, json=SELL_BODY, headers={KEY_HEADER: "sell-1"})

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json() == first.json(), "a retry must return the FIRST sale's receipt"
    assert second.headers.get("idempotency-replayed") == "true"
    assert len(calls) == 1, "a retried Pay tap must not sell twice"


async def test_sell_key_reuse_with_a_different_cart_is_refused(monkeypatch) -> None:
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(1)

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    app = _build_app(MemoryStore(), uuid.uuid4())
    path = MONEY_ROUTES["sell"][0]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        await client.post(path, json=SELL_BODY, headers={KEY_HEADER: "sell-2"})
        conflict = await client.post(path, json=OTHER_SELL_BODY, headers={KEY_HEADER: "sell-2"})

    assert conflict.status_code == 409, conflict.text
    assert len(calls) == 1


def _auth(tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, str]:
    """A real bearer token: the derived-key path reads the ACTOR from it.

    The middleware never trusts the body for identity — it decodes the same
    signed token the route's auth dependency would use, so the derived key is
    per-cashier and cannot be steered by the client.
    """
    return {
        "Authorization": "Bearer "
        + create_access_token(str(user_id), {"tenant_id": str(tenant_id), "role": "owner"})
    }


async def test_a_double_tap_without_a_key_sells_once(monkeypatch) -> None:
    """F-C-001: a client that never sends a key must not double-charge either.

    The guard used to be opt-in by header only, so the commonest POS failure —
    the cashier taps Pay twice, or the till app retries a request whose response
    was lost — recorded two sales, two payments and two stock decrements. The
    sale route now derives its own key from the request body and the signed-in
    cashier over a short window, so the second tap replays the first receipt.
    """
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, user_id)
    path = MONEY_ROUTES["sell"][0]
    headers = _auth(tenant_id, user_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=SELL_BODY, headers=headers)
        second = await client.post(path, json=SELL_BODY, headers=headers)

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json() == first.json(), "the second tap must show the FIRST receipt"
    assert second.headers.get("idempotency-replayed") == "true"
    assert len(calls) == 1, "two identical taps without a header sold twice"


async def test_two_different_carts_without_a_key_are_two_sales(monkeypatch) -> None:
    """The derived key must not swallow a genuine second sale."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, user_id)
    path = MONEY_ROUTES["sell"][0]
    headers = _auth(tenant_id, user_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=SELL_BODY, headers=headers)
        other = await client.post(path, json=OTHER_SELL_BODY, headers=headers)

    assert first.status_code == 201, first.text
    assert other.status_code == 201, other.text
    assert other.headers.get("idempotency-replayed") is None
    assert len(calls) == 2, "a different cart is a different sale"


async def test_two_cashiers_selling_the_same_cart_both_sell(monkeypatch) -> None:
    """The key is per actor: the same basket by two cashiers is two sales."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id = uuid.uuid4()
    cashier_a, cashier_b = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, cashier_a)
    path = MONEY_ROUTES["sell"][0]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=SELL_BODY, headers=_auth(tenant_id, cashier_a))
        second = await client.post(path, json=SELL_BODY, headers=_auth(tenant_id, cashier_b))

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert len(calls) == 2, "two cashiers selling one basket were collapsed into one sale"


async def test_the_derived_window_is_short_and_expires(monkeypatch) -> None:
    """The derived key is a de-duplicator for seconds, not a 7-day lock.

    A shop that legitimately sells the same basket to the next customer must not
    be blocked for a week, so the derived record carries a seconds-long TTL and
    is reclaimed (delete-on-claim) the moment it lapses.
    """
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    store = MemoryStore()
    app = _build_app(store, tenant_id, user_id)
    path = MONEY_ROUTES["sell"][0]
    headers = _auth(tenant_id, user_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        await client.post(path, json=SELL_BODY, headers=headers)
        (record,) = store.records()
        assert record["ttl"] <= 60, f"a {record['ttl']}s window would block the next customer"
        store.expire_all()
        again = await client.post(path, json=SELL_BODY, headers=headers)

    assert again.status_code == 201, again.text
    assert again.headers.get("idempotency-replayed") is None
    assert len(calls) == 2, "an expired derived key must let the next identical sale through"


async def test_an_unauthenticated_double_tap_keeps_the_old_behaviour(monkeypatch) -> None:
    """No signed actor means no derivation: the route's own auth answers."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale_result(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    app = _build_app(MemoryStore(), uuid.uuid4())
    path = MONEY_ROUTES["sell"][0]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        await client.post(path, json=SELL_BODY)
        await client.post(path, json=SELL_BODY)

    assert len(calls) == 2


async def test_a_non_sale_pos_route_without_a_key_is_unchanged(monkeypatch) -> None:
    """Derivation is scoped to the sale route, not the whole POS money path."""
    calls: list[int] = []

    async def fake_return(*args, **kwargs):
        calls.append(1)
        return _fake_result("return")

    monkeypatch.setattr(PosService, "return_sale", staticmethod(fake_return))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, user_id)
    path, body, _ = MONEY_ROUTES["return"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=body, headers=_auth(tenant_id, user_id))
        second = await client.post(path, json=body, headers=_auth(tenant_id, user_id))

    assert first.status_code < 500, first.text
    assert second.status_code < 500, second.text
    assert len(calls) == 2, "returns are still opt-in by header"


@pytest.mark.parametrize("name", ["return", "exchange"])
async def test_every_other_pos_money_route_is_retry_safe(monkeypatch, name) -> None:
    """return / exchange: a replay must not repeat the effect."""
    path, body, service_method = MONEY_ROUTES[name]
    calls: list[int] = []

    async def fake(*args, **kwargs):
        calls.append(1)
        return _fake_result(name)

    # A wrong name must FAIL loudly: a skip here would hide an unguarded money route.
    assert hasattr(PosService, service_method), f"PosService.{service_method} does not exist"
    monkeypatch.setattr(PosService, service_method, staticmethod(fake))
    app = _build_app(MemoryStore(), uuid.uuid4())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=body, headers={KEY_HEADER: f"{name}-1"})
        second = await client.post(path, json=body, headers={KEY_HEADER: f"{name}-1"})

    assert first.status_code < 500, first.text
    assert second.headers.get("idempotency-replayed") == "true", (
        f"{name} is not guarded: a retry re-ran the money effect"
    )
    assert len(calls) == 1


def _sale_result(n: int) -> dict:
    return {
        "order_id": uuid.uuid4(),
        "order_number": f"ORD-{n:04d}",
        "receipt_id": uuid.uuid4(),
        "receipt_number": f"POS-{n:04d}",
        "grand_total": "50.00",
    }


def _fake_result(name: str) -> Any:
    """The exact shape each route reads from its service call."""

    if name == "return":
        return {"receipt_id": uuid.uuid4(), "number": "POS-RET-1", "refund_total": "10.00"}
    if name == "exchange":
        return {
            "return_receipt_id": uuid.uuid4(),
            "new_receipt_id": uuid.uuid4(),
            "net": "0.00",
        }
    return {"order_id": uuid.uuid4(), "refund_id": uuid.uuid4(), "amount": "10.00"}


# ---------------------------------------------------------------------------
# DB-backed: the real route, the real service, real stock, real drawer
# ---------------------------------------------------------------------------


async def test_a_retried_sale_is_recorded_once_against_the_database(db, tenant_ctx) -> None:
    """The cashier-visible promise: tap Save twice, the sale is recorded ONCE."""
    import sqlalchemy as sa

    from app.modules.inventory.service import InventoryService
    from app.modules.orders.models import Order
    from tests._pos_helpers import start_day
    from tests.test_order_idempotency import SessionStore
    from tests.test_pos_flow import _register, _sellable_variant

    tenant_id = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    await start_day(db, tenant_ctx, register.id)
    variant = await _sellable_variant(db, tenant_ctx)  # 5 on hand, price 25.00

    app = _build_app(SessionStore(db), tenant_id)

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=db,
            # the receipt row has a real FK to users: the actor must be the seeded owner
            user=AuthedUser(id=tenant_ctx.user.id, tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes={"pos:write", "pos:read", "orders:write"},
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    path = f"/api/v1/pos/registers/{register.id}/sales"
    body = {"items": [{"variant_id": str(variant.id), "quantity": 1}]}
    key = f"sale-{uuid.uuid4().hex}"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(path, json=body, headers={KEY_HEADER: key})
        second = await client.post(path, json=body, headers={KEY_HEADER: key})

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json() == first.json(), "the retry must hand back the SAME receipt"
    assert second.headers.get("idempotency-replayed") == "true"

    orders = (
        (
            await db.execute(
                sa.select(Order).where(Order.tenant_id == tenant_id, Order.channel == "pos")
            )
        )
        .scalars()
        .all()
    )
    assert len(orders) == 1, "two sales were recorded for one tap"

    balances = await InventoryService.list_balances(db, tenant_id)
    mine = [b for b in balances if b.variant_id == variant.id]
    assert mine and mine[0].on_hand == 4, f"stock decremented twice: on_hand={mine[0].on_hand}"
