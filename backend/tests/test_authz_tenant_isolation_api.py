"""Tenant B, and a wrong role, at the HTTP boundary — not through the services.

Every other isolation test in this suite calls a service directly. A router is a different door:
the permission dependency, the tenant resolution and the RLS binding are all real here; only
authentication and the request session are swapped, exactly as in the other HTTP-surface tests.

The attack is always the same shape: tenant A owns real rows, tenant B holds A's ids and asks for
them over HTTP. A 403 would be ambiguous (the plan gate also answers 403), so both tenants are
entitled first and the assertion is "A's row is invisible" — 404 — not merely "refused".
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient

from app.core.db import bind_tenant
from app.core.idempotency import IdempotencyMiddleware
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.catalog.service import CatalogService
from app.modules.identity.deps import TenantContext, get_db, get_tenant_ctx
from app.modules.identity.models import Role, Tenant, TenantUser, User
from tests._pos_helpers import ctx_for, entitle_retail_core, till

pytestmark = pytest.mark.asyncio


def _app(ctx, authenticated: bool = True):
    app = create_app()
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session():
        yield ctx.session

    app.dependency_overrides[get_db] = _session
    if authenticated:
        app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    return app


async def _call(ctx, method, path, *, body=None, authenticated=True):
    transport = ASGITransport(app=_app(ctx, authenticated=authenticated))
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        return await c.request(method, path, json=body)


async def _permission_codes(db, role_code: str) -> set[str]:
    return set(
        (
            await db.execute(
                sa.text(
                    "SELECT p.code FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                    "JOIN permissions p ON p.id = rp.permission_id WHERE r.code = :c"
                ),
                {"c": role_code},
            )
        ).scalars()
    )


async def _second_tenant(db, owner_password_hash: str):
    """Tenant B: a real tenant, a real owner, entitled to the shop — created inside the test tx."""
    role = (await db.execute(sa.select(Role).where(Role.code == "owner"))).scalar_one()
    tenant = Tenant(slug=f"b-{uuid.uuid4().hex[:10]}", name="Tenant B")
    user = User(
        email=f"b-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=owner_password_hash,
        full_name="B Owner",
    )
    db.add_all([tenant, user])
    await db.flush()
    await db.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
    )
    db.add(TenantUser(tenant_id=tenant.id, user_id=user.id, role_id=role.id))
    await db.flush()
    # B must be bound before its own subscription rows are written: they are tenant-scoped.
    await bind_tenant(db, tenant.id)
    await entitle_retail_core(db, tenant.id)
    codes = await _permission_codes(db, "owner")
    return TenantContext(
        session=db,
        user=user,
        tenant_id=tenant.id,
        role_code="owner",
        permission_codes=codes,
    )


async def _seed_a_product(db, tenant_ctx) -> uuid.UUID:
    await bind_tenant(db, tenant_ctx.tenant_id)
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="سلعة أ", slug=f"a-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    return product.id


async def test_an_unauthenticated_caller_gets_nothing(db, tenant_ctx) -> None:
    product_id = await _seed_a_product(db, tenant_ctx)
    ctx = await ctx_for(db, tenant_ctx, "owner")

    for method, path in (
        ("GET", "/api/v1/products"),
        ("GET", f"/api/v1/products/{product_id}"),
        ("GET", "/api/v1/settings/effective"),
        ("GET", "/api/v1/orders"),
    ):
        r = await _call(ctx, method, path, authenticated=False)
        assert r.status_code in (401, 403), f"{method} {path} answered {r.status_code}"


async def test_tenant_b_cannot_read_or_rename_tenant_a_products(
    db, tenant_ctx, owner_password_hash
) -> None:
    product_id = await _seed_a_product(db, tenant_ctx)
    ctx_b = await _second_tenant(db, owner_password_hash)

    read = await _call(ctx_b, "GET", f"/api/v1/products/{product_id}")
    assert read.status_code == 404, f"B read A's product: {read.status_code} {read.text[:200]}"

    rename = await _call(ctx_b, "PATCH", f"/api/v1/products/{product_id}", body={"title": "hijack"})
    assert rename.status_code == 404, f"B renamed A's product: {rename.text[:200]}"

    listing = await _call(ctx_b, "GET", "/api/v1/products")
    assert listing.status_code == 200, listing.text[:200]
    payload = listing.json()
    rows = payload.get("items", payload) if isinstance(payload, dict) else payload
    assert all(str(row.get("id")) != str(product_id) for row in rows), "B's list shows A's product"

    # A is untouched.
    await bind_tenant(db, tenant_ctx.tenant_id)
    fresh = await CatalogService.get_product(db, tenant_ctx.tenant_id, product_id)
    assert fresh.title == "سلعة أ"


async def test_tenant_b_cannot_sell_on_tenant_a_register(db, tenant_ctx, owner_password_hash) -> None:
    shift, variant, _customer = await till(db, tenant_ctx)
    ctx_b = await _second_tenant(db, owner_password_hash)

    r = await _call(
        ctx_b,
        "POST",
        f"/api/v1/pos/registers/{shift.register_id}/sales",
        body={"items": [{"variant_id": str(variant.id), "quantity": 1}]},
    )
    assert r.status_code == 404, f"B sold on A's register: {r.status_code} {r.text[:200]}"

    await bind_tenant(db, tenant_ctx.tenant_id)
    orders = (
        await db.execute(
            sa.text("SELECT count(*) FROM orders WHERE tenant_id = :t"), {"t": tenant_ctx.tenant_id}
        )
    ).scalar_one()
    assert orders == 0, f"A has {orders} orders after B's attempt"


async def test_a_staff_user_cannot_create_a_product(db, tenant_ctx) -> None:
    staff = await ctx_for(db, tenant_ctx, "staff")
    r = await _call(
        staff,
        "POST",
        "/api/v1/products",
        body={"title": "منتج", "slug": f"s-{uuid.uuid4().hex[:8]}"},
    )
    assert r.status_code == 403, f"staff created a product: {r.status_code} {r.text[:200]}"


async def test_settings_written_by_b_never_change_a(db, tenant_ctx, owner_password_hash) -> None:
    key = "catalog.default_tax_rate"
    ctx_a = await ctx_for(db, tenant_ctx, "owner")
    before = await _call(ctx_a, "GET", f"/api/v1/settings/effective/{key}")
    assert before.status_code == 200, before.text[:200]
    a_value = before.json()["value"]

    ctx_b = await _second_tenant(db, owner_password_hash)
    wrote = await _call(ctx_b, "PUT", f"/api/v1/settings/{key}", body={"value": 5})
    assert wrote.status_code in (200, 201), wrote.text[:200]

    await bind_tenant(db, tenant_ctx.tenant_id)
    after = await _call(ctx_a, "GET", f"/api/v1/settings/effective/{key}")
    assert after.status_code == 200, after.text[:200]
    assert after.json()["value"] == a_value, "B's write reached A's shop"


# ── financial: the shop's own money ───────────────────────────────────────────────────────────


async def _seed_a_account(db, tenant_ctx, code: str) -> uuid.UUID:
    from app.modules.financial.service import FinancialService

    await bind_tenant(db, tenant_ctx.tenant_id)
    acc = await FinancialService.create_account(
        db, tenant_ctx.tenant_id, code=code, name="حساب أ", account_type="ASSET", currency="SAR"
    )
    return acc.account_id


async def test_financial_routes_refuse_the_unauthenticated_and_the_wrong_role(
    db, tenant_ctx
) -> None:
    ctx_owner = await ctx_for(db, tenant_ctx, "owner")
    for method, path in (
        ("GET", "/api/v1/financial/accounts"),
        ("GET", "/api/v1/financial/transactions"),
        ("GET", "/api/v1/financial/trial-balance"),
    ):
        r = await _call(ctx_owner, method, path, authenticated=False)
        assert r.status_code in (401, 403), f"{method} {path} answered {r.status_code}"

    # A cashier holds neither finance:read nor settings:write: reads and writes are both refused.
    ctx_staff = await ctx_for(db, tenant_ctx, "staff")
    assert "finance:read" not in ctx_staff.permission_codes
    for method, path, body in (
        ("GET", "/api/v1/financial/accounts", None),
        ("GET", "/api/v1/financial/trial-balance", None),
        (
            "POST",
            "/api/v1/financial/accounts",
            {"code": "9999", "name": "x", "account_type": "ASSET", "currency": "SAR"},
        ),
    ):
        r = await _call(ctx_staff, method, path, body=body)
        assert r.status_code == 403, f"staff {method} {path} answered {r.status_code}"


@pytest.mark.xfail(
    strict=False,
    reason="F-C-219 is still open on main: the ledger accepts another shop's account_id. "
    "Fixed on audit/remediation (290f347); this test turns green after the integration merge.",
)
async def test_tenant_b_cannot_see_or_post_against_tenant_a_accounts(
    db, tenant_ctx, owner_password_hash
) -> None:
    a_code = f"A{uuid.uuid4().hex[:6]}"
    a_account = await _seed_a_account(db, tenant_ctx, a_code)
    ctx_b = await _second_tenant(db, owner_password_hash)

    # B's chart of accounts must not list A's account.
    listing = await _call(ctx_b, "GET", "/api/v1/financial/accounts")
    assert listing.status_code == 200, listing.text[:200]
    assert all(
        str(row["account_id"]) != str(a_account) for row in listing.json()["items"]
    ), "B's chart of accounts lists A's account"

    # F-C-219: B posts a balanced entry using A's account id. The ledger must refuse it and must
    # not echo A's account code back.
    await _call(ctx_b, "POST", "/api/v1/financial/accounts/seed-default")
    own = await _call(ctx_b, "GET", "/api/v1/financial/accounts")
    own_id = own.json()["items"][0]["account_id"]
    r = await _call(
        ctx_b,
        "POST",
        "/api/v1/financial/transactions",
        body={
            "reference_type": "manual",
            "currency": "SAR",
            "entries": [
                {"account_id": str(a_account), "entry_type": "DEBIT", "amount": "10.0000"},
                {"account_id": own_id, "entry_type": "CREDIT", "amount": "10.0000"},
            ],
        },
    )
    assert r.status_code in (400, 404, 422), (
        f"B posted into A's account: {r.status_code} {r.text[:300]}"
    )
    # The leak F-C-219 describes is A's account CODE echoed back. The caller's own id appearing in
    # a "not found" message tells B nothing it did not already hold.
    assert a_code not in r.text, "the response leaks tenant A's account code"


# ── every in-scope list surface answers an unauthenticated caller with nothing ───────────────


async def test_no_in_scope_list_route_answers_without_a_tenant(db, tenant_ctx) -> None:
    """A walk over the other in-scope read surfaces: inventory, expenses, pricing, customers.

    Cheap by design (no data seeded, no writes): the point is that no list route is reachable
    before a tenant is resolved, so a missing dependency cannot hide behind a seeded fixture.
    """
    ctx = await ctx_for(db, tenant_ctx, "owner")
    paths = (
        "/api/v1/inventory/balances",
        "/api/v1/inventory/warehouses",
        "/api/v1/inventory/movements",
        "/api/v1/expenses",
        "/api/v1/expenses/categories",
        "/api/v1/pricing/price-lists",
        "/api/v1/pricing/discount-rules",
        "/api/v1/customers",
    )
    answered = {}
    for path in paths:
        r = await _call(ctx, "GET", path, authenticated=False)
        answered[path] = r.status_code
        assert r.status_code in (401, 403), f"{path} answered {r.status_code} unauthenticated"
