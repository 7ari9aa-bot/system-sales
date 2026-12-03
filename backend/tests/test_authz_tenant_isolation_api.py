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


async def _entitle(db, tenant_id, application_keys) -> None:
    """Give a tenant one live subscription that includes each named application."""
    from app.modules.applications.models import PlanApplicationInclusion
    from app.modules.billing.models import Plan, Subscription

    plan = (
        (await db.execute(sa.select(Plan).where(Plan.code == "basic").limit(1))).scalars().first()
    )
    if plan is None:  # a shop with no plans seeded: nothing to buy, nothing to gate
        return
    db.add(Subscription(tenant_id=tenant_id, plan_id=plan.id, status="active"))
    for key in application_keys:
        db.add(
            PlanApplicationInclusion(
                tenant_id=tenant_id, plan_id=plan.id, application_key=key
            )
        )
    await db.flush()


async def _second_tenant(db, owner_password_hash: str, apps=("retail.core",)):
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
    if tuple(apps) == ("retail.core",):
        await entitle_retail_core(db, tenant.id)
    else:
        await _entitle(db, tenant.id, apps)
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


# ── inventory ────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_touch_tenant_a_inventory(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.inventory.service import InventoryService

    await bind_tenant(db, tenant_ctx.tenant_id)
    warehouse = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    _shift, variant, _customer = await till(db, tenant_ctx)
    before = await InventoryService.list_balances(db, tenant_ctx.tenant_id, variant_id=variant.id)
    assert before, "A's saleable variant has no balance to defend"

    ctx_b = await _second_tenant(db, owner_password_hash)

    balances = await _call(ctx_b, "GET", "/api/v1/inventory/balances")
    assert balances.status_code == 200, balances.text[:200]
    assert all(
        str(row["variant_id"]) != str(variant.id) for row in balances.json()
    ), "B's balances show A's variant"

    warehouses = await _call(ctx_b, "GET", "/api/v1/inventory/warehouses")
    assert warehouses.status_code == 200, warehouses.text[:200]
    assert all(row["id"] != str(warehouse.id) for row in warehouses.json()), (
        "B lists A's warehouse"
    )

    # A foreign warehouse id answers 404 or an EMPTY 200 — never a row. The empty 200 is not an
    # oracle: it is the same answer as a warehouse of B's own with no bins yet.
    locations = await _call(
        ctx_b, "GET", f"/api/v1/inventory/warehouses/{warehouse.id}/locations"
    )
    assert locations.status_code in (200, 404), (
        f"B read A's warehouse locations: {locations.status_code} {locations.text[:200]}"
    )
    if locations.status_code == 200:
        assert locations.json() == [], f"B's list of A's bins is not empty: {locations.text[:200]}"

    moved = await _call(
        ctx_b,
        "POST",
        "/api/v1/inventory/movements",
        body={
            "variant_id": str(variant.id),
            "warehouse_id": str(warehouse.id),
            "direction": "in",
            "quantity": 5,
            "reason": "adjustment",
        },
    )
    assert moved.status_code == 404, (
        f"B moved stock in A's warehouse: {moved.status_code} {moved.text[:200]}"
    )

    await bind_tenant(db, tenant_ctx.tenant_id)
    after = await InventoryService.list_balances(db, tenant_ctx.tenant_id, variant_id=variant.id)
    assert [(b.on_hand, b.reserved) for b in after] == [
        (b.on_hand, b.reserved) for b in before
    ], "A's stock changed after B's attempt"


# ── orders: cancel and refund ────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_cancel_or_refund_tenant_a_orders(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.orders.service import OrderService

    await bind_tenant(db, tenant_ctx.tenant_id)
    _shift, variant, customer = await till(db, tenant_ctx)
    order = await OrderService.create_order(
        db, tenant_ctx.tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 1}]
    )
    status_before = order.status
    ctx_b = await _second_tenant(db, owner_password_hash)

    read = await _call(ctx_b, "GET", f"/api/v1/orders/{order.id}")
    assert read.status_code == 404, (
        f"B read A's order: {read.status_code} {read.text[:200]}"
    )

    cancel = await _call(ctx_b, "POST", f"/api/v1/orders/{order.id}/cancel")
    assert cancel.status_code == 404, (
        f"B cancelled A's order: {cancel.status_code} {cancel.text[:200]}"
    )

    refund = await _call(
        ctx_b,
        "POST",
        f"/api/v1/orders/{order.id}/payments/{uuid.uuid4()}/refunds",
        body={"amount": "1.00", "reason": "hijack"},
    )
    assert refund.status_code == 404, (
        f"B refunded against A's order: {refund.status_code} {refund.text[:200]}"
    )

    listing = await _call(ctx_b, "GET", "/api/v1/orders")
    assert listing.status_code == 200, listing.text[:200]
    assert str(order.id) not in listing.text, "B's order list shows A's order"

    await bind_tenant(db, tenant_ctx.tenant_id)
    fresh = await OrderService.get(db, tenant_ctx.tenant_id, order.id)
    assert fresh.status == status_before, "A's order moved after B's attempt"


# ── customers ────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_edit_tenant_a_customers(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.customers.service import CustomerService

    await bind_tenant(db, tenant_ctx.tenant_id)
    customer = await CustomerService.create_customer(
        db, tenant_ctx.tenant_id, name="عميل أ", phone="01098765432"
    )
    ctx_b = await _second_tenant(db, owner_password_hash, apps=("retail.core", "customer.engagement"))

    read = await _call(ctx_b, "GET", f"/api/v1/customers/{customer.id}")
    assert read.status_code == 404, f"B read A's customer: {read.status_code} {read.text[:200]}"

    rename = await _call(
        ctx_b, "PATCH", f"/api/v1/customers/{customer.id}", body={"name": "hijack"}
    )
    assert rename.status_code == 404, (
        f"B renamed A's customer: {rename.status_code} {rename.text[:200]}"
    )

    blocked = await _call(ctx_b, "POST", f"/api/v1/customers/{customer.id}/block")
    assert blocked.status_code == 404, (
        f"B blocked A's customer: {blocked.status_code} {blocked.text[:200]}"
    )

    listing = await _call(ctx_b, "GET", "/api/v1/customers")
    assert listing.status_code == 200, listing.text[:200]
    assert str(customer.id) not in listing.text, "B's customer list shows A's customer"

    await bind_tenant(db, tenant_ctx.tenant_id)
    fresh = await CustomerService.get(db, tenant_ctx.tenant_id, customer.id)
    assert fresh.name == "عميل أ" and not fresh.is_blocked


# ── conversations (inbox) ────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_assign_tenant_a_conversations(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.conversations.models import Conversation
    from app.modules.customers.service import CustomerService

    await bind_tenant(db, tenant_ctx.tenant_id)
    customer = await CustomerService.create_customer(
        db, tenant_ctx.tenant_id, name="عميل محادثة", phone="01000000001"
    )
    conversation = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        channel="whatsapp",
        status="open",
    )
    db.add(conversation)
    await db.flush()

    ctx_b = await _second_tenant(db, owner_password_hash)

    messages = await _call(ctx_b, "GET", f"/api/v1/conversations/{conversation.id}/messages")
    assert messages.status_code == 404, (
        f"B read A's conversation: {messages.status_code} {messages.text[:200]}"
    )

    assigned = await _call(
        ctx_b, "POST", f"/api/v1/conversations/{conversation.id}/assign", body={"user_id": None}
    )
    assert assigned.status_code == 404, (
        f"B assigned A's conversation: {assigned.status_code} {assigned.text[:200]}"
    )

    inbox = await _call(ctx_b, "GET", "/api/v1/inbox")
    assert inbox.status_code == 200, inbox.text[:200]
    assert str(conversation.id) not in inbox.text, "B's inbox shows A's conversation"

    await bind_tenant(db, tenant_ctx.tenant_id)
    row = (
        await db.execute(sa.text("SELECT status FROM conversations WHERE id = :i"), {"i": conversation.id})
    ).first()
    assert row is not None and row[0] == "open"


# ── marketing ────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_tenant_a_campaigns(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.marketing.models import Campaign

    await bind_tenant(db, tenant_ctx.tenant_id)
    campaign = Campaign(
        tenant_id=tenant_ctx.tenant_id, name="حملة أ", provider="meta", status="draft"
    )
    db.add(campaign)
    await db.flush()

    ctx_b = await _second_tenant(db, owner_password_hash, apps=("retail.core", "growth.marketing"))

    listing = await _call(ctx_b, "GET", "/api/v1/marketing/campaigns")
    assert listing.status_code == 200, listing.text[:200]
    assert str(campaign.id) not in listing.text, "B's campaign list shows A's campaign"

    conversions = await _call(
        ctx_b, "GET", f"/api/v1/marketing/campaigns/{campaign.id}/conversions"
    )
    assert conversions.status_code == 404, (
        f"B read A's campaign: {conversions.status_code} {conversions.text[:200]}"
    )


# ── analytics ────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_never_sees_tenant_a_retention_choice(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.analytics.retention import CHOOSABLE_DATA_CLASSES

    data_class = sorted(CHOOSABLE_DATA_CLASSES)[0]
    # Tenant A must hold the core product before its own write route can be judged on
    # isolation: the plan gate answers 403 too, and that 403 would hide the answer.
    await bind_tenant(db, tenant_ctx.tenant_id)
    await entitle_retail_core(db, tenant_ctx.tenant_id)
    ctx_a = await ctx_for(db, tenant_ctx, "owner")

    wrote = await _call(
        ctx_a,
        "PUT",
        f"/api/v1/analytics/retention/policies/{data_class}",
        body={"retention_days": 30, "status": "active"},
    )
    assert wrote.status_code == 200, wrote.text[:300]

    mine = await _call(ctx_a, "GET", "/api/v1/analytics/retention")
    assert mine.status_code == 200, mine.text[:300]
    a_row = next(p for p in mine.json()["policies"] if p["data_class"] == data_class)
    assert a_row["status"] == "active" and a_row["retention_days"] == 30

    ctx_b = await _second_tenant(db, owner_password_hash)
    theirs = await _call(ctx_b, "GET", "/api/v1/analytics/retention")
    assert theirs.status_code == 200, theirs.text[:300]
    b_row = next(p for p in theirs.json()["policies"] if p["data_class"] == data_class)
    assert b_row["status"] is None and b_row["chosen"] is False, (
        f"B's retention position adopted A's choice: {b_row}"
    )


# ── expenses: void ───────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_void_tenant_a_expenses(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.expenses.service import ExpenseService

    await bind_tenant(db, tenant_ctx.tenant_id)
    category = await ExpenseService.create_category(db, tenant_ctx.tenant_id, "إيجار")
    expense = await ExpenseService.create(
        db,
        tenant_ctx.tenant_id,
        category_id=category.id,
        description="إيجار المحل",
        amount="1500.00",
        payment_method="cash",
    )
    ctx_b = await _second_tenant(db, owner_password_hash)

    read = await _call(ctx_b, "GET", f"/api/v1/expenses/{expense.id}")
    assert read.status_code == 404, f"B read A's expense: {read.status_code} {read.text[:200]}"

    voided = await _call(
        ctx_b, "POST", f"/api/v1/expenses/{expense.id}/void", body={"reason": "hijack"}
    )
    assert voided.status_code == 404, (
        f"B voided A's expense: {voided.status_code} {voided.text[:200]}"
    )

    listing = await _call(ctx_b, "GET", "/api/v1/expenses")
    assert listing.status_code == 200, listing.text[:200]
    assert str(expense.id) not in listing.text, "B's expense list shows A's expense"

    totals = await _call(ctx_b, "GET", "/api/v1/expenses/totals")
    assert totals.status_code == 200, totals.text[:200]
    assert totals.json()["total"] == "0.00" and totals.json()["count"] == 0, (
        f"B's expense totals include A's spending: {totals.text[:200]}"
    )

    await bind_tenant(db, tenant_ctx.tenant_id)
    fresh = await ExpenseService.get(db, tenant_ctx.tenant_id, expense.id)
    assert fresh.voided_at is None, "A's expense was voided by B"


# ── purchasing ───────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_edit_tenant_a_suppliers(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.purchasing.service import SupplierService

    await bind_tenant(db, tenant_ctx.tenant_id)
    supplier = await SupplierService.create(
        db, tenant_ctx.tenant_id, name="مورد أ", phone="+201000000001"
    )
    ctx_b = await _second_tenant(db, owner_password_hash, apps=("retail.core", "retail.purchasing"))

    read = await _call(ctx_b, "GET", f"/api/v1/suppliers/{supplier.id}")
    assert read.status_code == 404, f"B read A's supplier: {read.status_code} {read.text[:200]}"

    renamed = await _call(
        ctx_b, "PATCH", f"/api/v1/suppliers/{supplier.id}", body={"name": "hijack"}
    )
    assert renamed.status_code == 404, (
        f"B renamed A's supplier: {renamed.status_code} {renamed.text[:200]}"
    )

    listing = await _call(ctx_b, "GET", "/api/v1/suppliers")
    assert listing.status_code == 200, listing.text[:200]
    assert str(supplier.id) not in listing.text, "B's supplier list shows A's supplier"

    await bind_tenant(db, tenant_ctx.tenant_id)
    fresh = await SupplierService.get(db, tenant_ctx.tenant_id, supplier.id)
    assert fresh.name == "مورد أ"


# ── imports ──────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_start_tenant_a_import_sessions(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.imports.models import ImportSession

    await bind_tenant(db, tenant_ctx.tenant_id)
    session_row = ImportSession(
        tenant_id=tenant_ctx.tenant_id,
        kind="products",
        status="analyzed",
        file_name="أسعار أ.xlsx",
        options={},
        mapping={},
        stats={},
    )
    db.add(session_row)
    await db.flush()

    ctx_b = await _second_tenant(db, owner_password_hash)

    read = await _call(ctx_b, "GET", f"/api/v1/imports/sessions/{session_row.id}")
    assert read.status_code == 404, (
        f"B read A's import session: {read.status_code} {read.text[:200]}"
    )

    started = await _call(ctx_b, "POST", f"/api/v1/imports/sessions/{session_row.id}/start")
    assert started.status_code == 404, (
        f"B started A's import: {started.status_code} {started.text[:200]}"
    )

    listing = await _call(ctx_b, "GET", "/api/v1/imports/sessions")
    assert listing.status_code == 200, listing.text[:200]
    assert str(session_row.id) not in listing.text, "B's import list shows A's session"

    await bind_tenant(db, tenant_ctx.tenant_id)
    row = (
        await db.execute(
            sa.text("SELECT status FROM import_sessions WHERE id = :i"), {"i": session_row.id}
        )
    ).first()
    assert row is not None and row[0] == "analyzed"


# ── pricing ──────────────────────────────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_archive_tenant_a_price_lists(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.pricing.service import PricingService

    await bind_tenant(db, tenant_ctx.tenant_id)
    price_list = await PricingService(db, tenant_ctx.tenant_id).create_price_list(
        name="قائمة أ", code=f"LA{uuid.uuid4().hex[:4].upper()}"
    )
    ctx_b = await _second_tenant(db, owner_password_hash)

    listing = await _call(ctx_b, "GET", "/api/v1/pricing/price-lists")
    assert listing.status_code == 200, listing.text[:200]
    assert str(price_list.id) not in listing.text, "B's price lists show A's list"

    items = await _call(ctx_b, "GET", f"/api/v1/pricing/price-lists/{price_list.id}/items")
    assert items.status_code == 404, (
        f"B read A's price list: {items.status_code} {items.text[:200]}"
    )

    archived = await _call(
        ctx_b, "POST", f"/api/v1/pricing/price-lists/{price_list.id}/archive"
    )
    assert archived.status_code == 404, (
        f"B archived A's price list: {archived.status_code} {archived.text[:200]}"
    )

    await bind_tenant(db, tenant_ctx.tenant_id)
    # Archiving is a status transition (PriceList.status), not a timestamp column.
    row = (
        await db.execute(
            sa.text("SELECT status FROM price_lists WHERE id = :i"), {"i": price_list.id}
        )
    ).first()
    assert row is not None and row[0] == "active", "A's price list was archived by B"


# ── customer accounts (credit ledger) ────────────────────────────────────────────────────────


async def test_tenant_b_cannot_read_or_charge_tenant_a_customer_accounts(
    db, tenant_ctx, owner_password_hash
) -> None:
    from app.modules.customer_accounts.service import CustomerAccountService
    from app.modules.customers.service import CustomerService

    await bind_tenant(db, tenant_ctx.tenant_id)
    customer = await CustomerService.create_customer(
        db, tenant_ctx.tenant_id, name="عميل آجل", phone="01000000002"
    )
    await CustomerAccountService.open_account(
        db, tenant_ctx.tenant_id, customer.id, credit_limit="500.00"
    )
    entry = await CustomerAccountService.charge(
        db, tenant_ctx.tenant_id, customer.id, sale_total="120.00", paid_now="0"
    )
    assert entry is not None

    ctx_b = await _second_tenant(db, owner_password_hash)

    read = await _call(ctx_b, "GET", f"/api/v1/customer-accounts/{customer.id}")
    assert read.status_code == 404, (
        f"B read A's customer account: {read.status_code} {read.text[:200]}"
    )

    statement = await _call(ctx_b, "GET", f"/api/v1/customer-accounts/{customer.id}/statement")
    assert statement.status_code == 404, (
        f"B read A's ledger: {statement.status_code} {statement.text[:200]}"
    )

    paid = await _call(
        ctx_b,
        "POST",
        f"/api/v1/customer-accounts/{customer.id}/payments",
        body={"amount": "10.00"},
    )
    # 409 is the module's own answer for "this customer has no credit account here", and
    # from B's side of the RLS boundary that is exactly what A's customer looks like. The
    # refusal must not carry A's state either way (no balance, no ledger figure).
    assert paid.status_code in (404, 409), (
        f"B paid into A's account: {paid.status_code} {paid.text[:200]}"
    )
    assert "120" not in paid.text, f"the refusal echoed A's balance: {paid.text[:200]}"

    await bind_tenant(db, tenant_ctx.tenant_id)
    assert await CustomerAccountService.balance(db, tenant_ctx.tenant_id, customer.id) == 120


# ── roles: manager on write routes, staff on owner-only reads ────────────────────────────────


async def test_a_manager_writes_operations_but_not_owner_only_money_rules(
    db, tenant_ctx
) -> None:
    await bind_tenant(db, tenant_ctx.tenant_id)
    await entitle_retail_core(db, tenant_ctx.tenant_id)
    manager = await ctx_for(db, tenant_ctx, "manager")
    assert "products:write" in manager.permission_codes
    assert "settings:write" not in manager.permission_codes
    assert "finance:read" not in manager.permission_codes

    created = await _call(
        manager,
        "POST",
        "/api/v1/products",
        body={"title": "منتج المدير", "slug": f"m-{uuid.uuid4().hex[:8]}"},
    )
    assert created.status_code in (200, 201), (
        f"manager could not create a product: {created.status_code} {created.text[:200]}"
    )

    deposit = await _call(
        manager,
        "POST",
        "/api/v1/orders/deposit-policies",
        body={"name": "قاعدة", "deposit_type": "percentage", "deposit_value": 10},
    )
    assert deposit.status_code == 403, (
        f"manager changed an owner-only money rule: {deposit.status_code} {deposit.text[:200]}"
    )

    finance = await _call(manager, "GET", "/api/v1/financial/accounts")
    assert finance.status_code == 403, (
        f"manager read the owner-only chart of accounts: {finance.status_code}"
    )


async def test_staff_is_refused_owner_only_finance_reads_and_allowed_analytics(
    db, tenant_ctx
) -> None:
    await bind_tenant(db, tenant_ctx.tenant_id)
    await entitle_retail_core(db, tenant_ctx.tenant_id)
    staff = await ctx_for(db, tenant_ctx, "staff")
    assert "finance:read" not in staff.permission_codes

    for path in (
        "/api/v1/financial/accounts",
        "/api/v1/financial/transactions",
        "/api/v1/financial/trial-balance",
    ):
        r = await _call(staff, "GET", path)
        assert r.status_code == 403, f"staff read {path}: {r.status_code} {r.text[:200]}"

    owner = await ctx_for(db, tenant_ctx, "owner")
    assert "finance:read" in owner.permission_codes
    for path in ("/api/v1/financial/accounts", "/api/v1/financial/trial-balance"):
        r = await _call(owner, "GET", path)
        assert r.status_code == 200, f"owner refused {path}: {r.status_code} {r.text[:200]}"

    # Not a blanket refusal: staff keeps the reads its role really holds.
    analytics = await _call(staff, "GET", "/api/v1/analytics/retention")
    assert analytics.status_code == 200, (
        f"staff lost an analytics read it holds: {analytics.status_code} {analytics.text[:200]}"
    )
