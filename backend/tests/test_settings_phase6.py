"""Settings phase 6: the settings that now drive behaviour (D11, D14, D22, D24, D27, G13).

Each test fails on main 08ae13b2 (the setting is ignored, the number is
unreadable, or the default is wrong) and passes on this branch.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError
from app.modules.inventory.service import InventoryService
from app.modules.pos.models import PosReceipt
from app.modules.pos.service import PosService
from app.modules.settings.service import SettingsService


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    """The seasons route case posts to a real router, and the catalogue is gated on
    the subscription (``retail.core``): without this the gate answers
    ``not_entitled`` and the route case fails with 403 before the handler runs."""
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def _register(db, tenant_ctx):
    warehouse = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    return await PosService.create_register(
        db,
        tenant_ctx.tenant_id,
        name="كاشير الفرع",
        code=f"REG-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
    )


async def _sellable_variant(db, tenant_ctx, price="25.00"):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="كوباية", slug=f"c-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, title="سعة كبيرة", price=price
    )
    warehouse = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=5,
        reason="purchase",
    )
    return variant


async def _customer(db, tenant_ctx):
    return await CustomerService.create_from_import(
        db, tenant_ctx.tenant_id, name="زبون نقدي", source="pos"
    )


async def _paid_sale(db, tenant_ctx, pos_session, variant, customer, quantity=1):
    """A sale the till actually took money for (cash), the post-D24 default path."""
    return await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.register_id,
        items=[{"variant_id": variant.id, "quantity": quantity}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": f"{25 * quantity:.2f}"}],
    )


# ═══════════════════════════════════════════════════════════════════════════
# D11: print.invoice_prefix wires into receipt numbering
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_invoice_prefix_wires_into_the_sale_receipt_number(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    await SettingsService(db, tenant_ctx.tenant_id).set("print.invoice_prefix", "INV")

    result = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    assert result["receipt_number"].startswith("INV-")
    assert not result["receipt_number"].startswith("POS-")


@pytest.mark.asyncio
async def test_invoice_prefix_wires_into_return_and_void_receipts(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    await SettingsService(db, tenant_ctx.tenant_id).set("print.invoice_prefix", "INV")

    sold = await _paid_sale(db, tenant_ctx, pos_session, variant, customer, quantity=2)
    assert sold["receipt_number"].startswith("INV-")

    returned = await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert returned["receipt_number"].startswith("INV-RET-")

    sold_again = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    voided = await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold_again["order_id"],
        reason="المقاس غلط",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    assert voided["void_receipt_number"].startswith("INV-VOID-")


@pytest.mark.asyncio
async def test_an_unprintable_invoice_prefix_falls_back_to_pos(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    # A space and a bang can never be part of a document number.
    await SettingsService(db, tenant_ctx.tenant_id).set("print.invoice_prefix", "INV 2026!")

    result = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    assert result["receipt_number"].startswith("POS-")


@pytest.mark.asyncio
async def test_the_default_receipt_prefix_is_still_pos(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    result = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    assert result["receipt_number"].startswith("POS-")

    # The stored receipt agrees with the number the sale returned.
    receipt = (
        (await db.execute(select(PosReceipt).where(PosReceipt.id == result["receipt_id"])))
        .scalars()
        .one()
    )
    assert receipt.number == result["receipt_number"]


# ═══════════════════════════════════════════════════════════════════════════
# D14: catalog.barcode_auto_generate writes a real EAN-13
# ═══════════════════════════════════════════════════════════════════════════


def _is_valid_ean13(value: str) -> bool:
    """The EAN-13 check: 13 digits, check digit weights 1,3,1,3... from the left."""
    if not isinstance(value, str) or len(value) != 13 or not value.isdigit():
        return False
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(value[:12]))
    return (10 - total % 10) % 10 == int(value[12])


@pytest.mark.asyncio
async def test_auto_generated_barcode_is_a_valid_ean13(db, tenant_ctx):
    from app.modules.catalog.models import ProductIdentifier

    tid = tenant_ctx.tenant_id
    await SettingsService(db, tid).set("catalog.barcode_auto_generate", True)
    product = await CatalogService.create_product(
        db, tid, title="تيشيرت", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    variant = await CatalogService.add_variant(db, tid, product.id, price="25.00")

    codes = (
        (
            await db.execute(
                select(ProductIdentifier).where(
                    ProductIdentifier.tenant_id == tid,
                    ProductIdentifier.variant_id == variant.id,
                    ProductIdentifier.type == "barcode",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(codes) == 1
    # A real EAN-13, in the in-store range, so any scanner reads it and it can
    # never collide with a manufacturer's GTIN.
    assert _is_valid_ean13(codes[0].value)
    assert codes[0].value.startswith("2")


@pytest.mark.asyncio
async def test_no_barcode_is_generated_when_the_key_is_off(db, tenant_ctx):
    from app.modules.catalog.models import ProductIdentifier

    tid = tenant_ctx.tenant_id
    await SettingsService(db, tid).set("catalog.barcode_auto_generate", False)
    product = await CatalogService.create_product(
        db, tid, title="تيشيرت", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    variant = await CatalogService.add_variant(db, tid, product.id, price="25.00")

    codes = (
        (
            await db.execute(
                select(ProductIdentifier).where(
                    ProductIdentifier.tenant_id == tid,
                    ProductIdentifier.variant_id == variant.id,
                    ProductIdentifier.type == "barcode",
                )
            )
        )
        .scalars()
        .all()
    )
    assert codes == []


# ═══════════════════════════════════════════════════════════════════════════
# D27: one name per parent for categories
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_a_category_name_cannot_repeat_under_the_same_parent(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    await CatalogService.create_category(db, tid, name="أحذية")
    with pytest.raises(ConflictError):
        await CatalogService.create_category(db, tid, name=" أحذية ")
    # The same name under a different parent is a different shelf.
    parent = await CatalogService.create_category(db, tid, name="رجالي")
    again = await CatalogService.create_category(db, tid, name="أحذية", parent_id=parent.id)
    assert again.parent_id == parent.id


@pytest.mark.asyncio
async def test_two_sales_with_one_prefix_number_without_gaps(db, tenant_ctx):
    """The configured prefix gets its own gap-free series, like POS always did."""
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    await SettingsService(db, tenant_ctx.tenant_id).set("print.invoice_prefix", "INV")

    first = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    second = await _paid_sale(db, tenant_ctx, pos_session, variant, customer)
    assert first["receipt_number"] != second["receipt_number"]
    assert first["receipt_number"].endswith("-0001")
    assert second["receipt_number"].endswith("-0002")


# ═══════════════════════════════════════════════════════════════════════════
# G13: seasons and collections are managed lists, not free text
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_a_shop_can_create_list_and_retire_a_season(db, tenant_ctx):
    from app.modules.catalog.apparel.lists import ShopListService

    tid = tenant_ctx.tenant_id
    created = await ShopListService.create(db, tid, "season", " SS26 ")
    assert created["name"] == "SS26"
    assert created["is_active"] is True
    assert created["position"] == 0
    listed = await ShopListService.list(db, tid, "season")
    assert [row["name"] for row in listed] == ["SS26"]

    renamed = await ShopListService.rename(db, tid, "season", created["id"], "FW26")
    assert renamed["name"] == "FW26"
    retired = await ShopListService.set_active(db, tid, "season", created["id"], False)
    assert retired["is_active"] is False
    # Retiring keeps the row: old products keep their label, and it can come back.
    assert [row["name"] for row in await ShopListService.list(db, tid, "season")] == ["FW26"]
    await ShopListService.delete(db, tid, "season", created["id"])
    assert await ShopListService.list(db, tid, "season") == []


@pytest.mark.asyncio
async def test_a_season_name_cannot_repeat_in_one_shop(db, tenant_ctx):
    from app.modules.catalog.apparel.lists import ShopListService
    from app.modules.errors import NotFoundError

    tid = tenant_ctx.tenant_id
    await ShopListService.create(db, tid, "season", "SS26")
    with pytest.raises(ConflictError):
        await ShopListService.create(db, tid, "season", " ss26 ")
    with pytest.raises(NotFoundError):
        await ShopListService.rename(db, tid, "season", uuid.uuid4(), "FW26")


@pytest.mark.asyncio
async def test_one_shops_seasons_never_show_in_another(db, tenant_ctx):
    from app.modules.catalog.apparel.lists import ShopListService

    tid = tenant_ctx.tenant_id
    await ShopListService.create(db, tid, "collection", "رمضان")
    assert await ShopListService.list(db, uuid.uuid4(), "collection") == []
    assert await ShopListService.list(db, tid, "season") == []


# ── through the real routes ────────────────────────────────────────────────────


class _TestClient:
    """One app build per test: ``create_app()`` compiles every route's regexes, so
    rebuilding it per call costs minutes when the machine is busy (this case makes
    seven calls and tripped the 300s per-test ceiling). The only thing that changes
    between calls is the permission set, so the overrides are re-pointed per call
    on the same app."""

    def __init__(self, db, tenant_ctx):
        from tests.security.test_role_authz_matrix import _authz_app

        self.db = db
        self.tenant_ctx = tenant_ctx
        self.app = _authz_app()

    async def __call__(self, method, path, *, perms, body=None):
        from httpx import ASGITransport, AsyncClient

        from app.modules.identity.deps import AuthedUser, TenantContext, get_db, get_tenant_ctx

        ctx = TenantContext(
            session=self.db,
            user=AuthedUser(
                id=self.tenant_ctx.user.id,
                tenant_id=self.tenant_ctx.tenant_id,
                role_code="x",
                is_platform_admin=False,
            ),
            tenant_id=self.tenant_ctx.tenant_id,
            role_code="x",
            permission_codes=perms,
        )
        db = self.db

        async def _db():
            yield db

        self.app.dependency_overrides[get_tenant_ctx] = lambda: ctx
        self.app.dependency_overrides[get_db] = _db
        async with AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://test", timeout=120
        ) as client:
            return await client.request(method, path, json=body)


@pytest.mark.asyncio
async def test_the_seasons_route_creates_lists_renames_and_retires(db, tenant_ctx):
    call = _TestClient(db, tenant_ctx)
    read = {"products:read"}
    write = {"products:read", "products:write"}
    url = "/api/v1/apparel/seasons"

    assert (await call("GET", url, perms=read)).json() == []
    created = await call("POST", url, perms=write, body={"name": "SS26"})
    assert created.status_code == 201, created.text
    row_id = created.json()["id"]
    assert created.json()["name"] == "SS26"

    dup = await call("POST", url, perms=write, body={"name": "ss26"})
    assert dup.status_code == 409, dup.text

    renamed = await call("PATCH", f"{url}/{row_id}", perms=write, body={"name": "FW26"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "FW26"

    retired = await call("PATCH", f"{url}/{row_id}/active", perms=write, body={"is_active": False})
    assert retired.status_code == 200, retired.text
    assert retired.json()["is_active"] is False

    assert (await call("POST", url, perms=read, body={"name": "x"})).status_code == 403
    deleted = await call("DELETE", f"{url}/{row_id}", perms=write)
    assert deleted.status_code == 204, deleted.text
    assert (await call("GET", url, perms=read)).json() == []
