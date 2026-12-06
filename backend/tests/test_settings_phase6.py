"""Settings phase 6: the settings that now drive behaviour (D11, D14, D22, D24, D27).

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
