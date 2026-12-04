"""F-R-009 / F-R-010: the derived POS key must protect the till the product ships.

F-R-009. The derived key was bound to an ``Authorization: Bearer`` header only.
The web client authenticates with the httpOnly ``access_token`` COOKIE
(``frontend/src/lib/api.js`` uses ``credentials: "include"`` and sends no
header), so every sale from the real till — the only place a double tap
happens — got no key at all, and the F-C-001 fix protected nothing in practice.

F-R-010. The 10 s window was written at CLAIM time. A first sale slower than
10 s therefore stored its receipt into an already-lapsed record, and the
cashier's retry (the exact case the window exists for) sold a second time. The
window is now re-armed when the outcome is recorded, so it covers the seconds
after the receipt exists.

These tests mount the REAL POS router behind the REAL middleware, the same way
``test_pos_idempotency.py`` does, so they fail if either half regresses.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

from app.core.errors import DomainError, build_error_body
from app.core.idempotency import ACCESS_COOKIE, IdempotencyMiddleware
from app.core.security import create_access_token, create_refresh_token
from app.modules.identity.cookies import ACCESS_COOKIE as IDENTITY_ACCESS_COOKIE
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.pos import router as pos_routes
from app.modules.pos.router import router as pos_router
from app.modules.pos.service import PosService
from tests.test_order_idempotency import MemoryStore

REGISTER = "55555555-5555-5555-5555-555555555555"
VARIANT = "22222222-2222-2222-2222-222222222222"
SELL_BODY = {"items": [{"variant_id": VARIANT, "quantity": 2}]}
SELL_PATH = f"/api/v1/pos/registers/{REGISTER}/sales"


def _claims(tenant_id: uuid.UUID) -> dict[str, Any]:
    return {"tenant_id": str(tenant_id), "role": "owner"}


def _cookie(tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, str]:
    """Exactly what the browser sends: a session cookie, no Authorization."""
    token = create_access_token(str(user_id), _claims(tenant_id))
    return {"Cookie": f"{ACCESS_COOKIE}={token}"}


def _build_app(store: Any, tenant_id: uuid.UUID, user_id: uuid.UUID) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=build_error_body(exc))

    app.include_router(pos_router, prefix="/api/v1")
    app.add_middleware(IdempotencyMiddleware, store=store)

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=None,
            user=AuthedUser(id=user_id, tenant_id=tenant_id, role_code="owner"),
            tenant_id=tenant_id,
            role_code="owner",
            permission_codes={"pos:write", "pos:read", "orders:write"},
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    app.dependency_overrides[pos_routes._pos_gate] = lambda: None
    return app


def _sale(n: int) -> dict[str, Any]:
    """The exact shape ``record_sale`` returns (the route's response model)."""
    return {
        "order_id": uuid.uuid4(),
        "order_number": f"ORD-{n:04d}",
        "receipt_id": uuid.uuid4(),
        "receipt_number": f"POS-{n:04d}",
        "grand_total": "50.00",
    }


def test_the_cookie_name_matches_the_identity_module() -> None:
    """``app.core`` may not import a feature module, so the string is duplicated.

    A rename in ``identity.cookies`` would silently switch the derived key off
    again; this pin is what makes that rename fail loudly.
    """
    assert ACCESS_COOKIE == IDENTITY_ACCESS_COOKIE == "access_token"


async def test_a_cookie_authenticated_double_tap_sells_once(monkeypatch) -> None:
    """The shipped client's auth style must get the double-tap guarantee."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, user_id)
    headers = _cookie(tenant_id, user_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)
        second = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.headers.get("idempotency-replayed") == "true", (
        "a cookie-authenticated retry was executed instead of replayed (F-R-009)"
    )
    assert len(calls) == 1, "the browser client's double tap sold twice"


async def test_two_cookie_cashiers_selling_one_basket_both_sell(monkeypatch) -> None:
    """The cookie path must still bind the key to the ACTOR, not to the shop."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id = uuid.uuid4()
    cashier_a, cashier_b = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, cashier_a)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        await client.post(SELL_PATH, json=SELL_BODY, headers=_cookie(tenant_id, cashier_a))
        second = await client.post(SELL_PATH, json=SELL_BODY, headers=_cookie(tenant_id, cashier_b))

    assert second.status_code == 201, second.text
    assert second.headers.get("idempotency-replayed") is None
    assert len(calls) == 2, "two cashiers selling one basket were collapsed into one sale"


async def test_a_refresh_cookie_mints_no_key(monkeypatch) -> None:
    """Only an access token identifies an actor; a refresh token must not."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    store = MemoryStore()
    app = _build_app(store, tenant_id, user_id)
    token = create_refresh_token(str(user_id), _claims(tenant_id))
    headers = {"Cookie": f"{ACCESS_COOKIE}={token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        await client.post(SELL_PATH, json=SELL_BODY, headers=headers)

    assert store.records() == [], "a refresh token minted a derived sale key"


async def test_the_window_is_rearmed_when_a_slow_sale_completes(monkeypatch) -> None:
    """F-R-010: a first sale slower than the window must still be replayable.

    The store lapses every record WHILE the sale runs, which is exactly what a
    claim-time TTL does to a sale that takes longer than ten seconds. The
    receipt is then stored, and the cashier's retry must replay it rather than
    charge again.
    """
    calls: list[dict] = []
    store = MemoryStore()

    async def slow_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        # Ten-plus seconds pass inside the handler: the claim-time window lapses.
        store.expire_all()
        return _sale(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(slow_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(store, tenant_id, user_id)
    headers = _cookie(tenant_id, user_id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)
        (record,) = store.records()
        assert record["expires_at"] > datetime.now(UTC), (
            "completion did not re-arm the derived window (F-R-010)"
        )
        retry = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)

    assert first.status_code == 201, first.text
    assert retry.status_code == 201, retry.text
    assert retry.headers.get("idempotency-replayed") == "true", (
        "a slow first sale left the retry unprotected"
    )
    assert len(calls) == 1, "a slow sale followed by a retry charged twice"


@pytest.mark.parametrize("header_name", ["Authorization", "Cookie"])
async def test_both_auth_styles_are_guarded(monkeypatch, header_name: str) -> None:
    """A client may send either; a double tap is replayed in both cases."""
    calls: list[dict] = []

    async def fake_sell(session, tenant_id, register_id, **kwargs):
        calls.append(kwargs)
        return _sale(len(calls))

    monkeypatch.setattr(PosService, "record_sale", staticmethod(fake_sell))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    app = _build_app(MemoryStore(), tenant_id, user_id)
    token = create_access_token(str(user_id), _claims(tenant_id))
    headers = (
        {"Authorization": f"Bearer {token}"}
        if header_name == "Authorization"
        else {"Cookie": f"{ACCESS_COOKIE}={token}"}
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        first = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)
        second = await client.post(SELL_PATH, json=SELL_BODY, headers=headers)

    assert first.status_code == 201, first.text
    assert second.headers.get("idempotency-replayed") == "true"
    assert len(calls) == 1
