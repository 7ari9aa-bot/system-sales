"""The clothing pack end to end: a full test sale on a test account.

The proof the pack system works: apply the clothing pack, sell a seeded size×colour variant on
the till — with the pack's own payment setting on (``pos.take_payments``) and cash tendered —
check the receipt and the stock, return one piece, check the refund and the stock coming back.
Sale → receipt → stock → return, with the clothing pack applied.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.vertical_packs import apply_pack
from app.modules.catalog.apparel.matrix import color_of, size_of
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import InventoryBalance
from app.modules.pos.models import PosReceipt
from app.modules.pos.service import PosService
from tests.test_pos_returns import _customer, _register

pytestmark = pytest.mark.asyncio


async def _seeded_variant(db, tid, slug: str, size: str, colour: str):
    product_id = (
        await db.execute(select(Product.id).where(Product.tenant_id == tid, Product.slug == slug))
    ).scalar_one()
    variants = list(
        (
            await db.execute(select(ProductVariant).where(ProductVariant.product_id == product_id))
        ).scalars()
    )
    return next(
        v
        for v in variants
        if size_of(v.option_values) == size and color_of(v.option_values) == colour
    )


async def _on_hand(db, variant_id) -> int:
    total = (
        await db.execute(
            select(func.coalesce(func.sum(InventoryBalance.on_hand), 0)).where(
                InventoryBalance.variant_id == variant_id
            )
        )
    ).scalar_one()
    return int(total)


async def _receipt(db, receipt_id):
    return (await db.execute(select(PosReceipt).where(PosReceipt.id == receipt_id))).scalars().one()


async def test_a_full_test_sale_on_the_clothing_pack(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)

    variant = await _seeded_variant(db, tid, "cotton-tshirt", "M", "أسود")
    assert Decimal(variant.price) == Decimal("450.00")
    assert await _on_hand(db, variant.id) == 20

    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(db, tid, register.id)
    customer = await _customer(db, tenant_ctx)

    # The sale: two pieces of the seeded variant, cash tendered, pack's payment setting on.
    sold = await PosService.record_sale(
        db,
        tid,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 2}],
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
        payments=[{"method": "cash", "amount": "900.00"}],
    )
    assert Decimal(sold["grand_total"]) == Decimal("900.00")
    assert sold["receipt_number"]
    assert sold["paid"] == "900.00"

    # The receipt: a sale receipt for this order.
    receipt = await _receipt(db, sold["receipt_id"])
    assert receipt.kind == "sale"
    assert receipt.order_id == sold["order_id"]
    assert receipt.session_id == shift.id

    # The stock: two pieces gone from the seeded variant's balance.
    assert await _on_hand(db, variant.id) == 18

    # The return: one piece back, refunded at the price it was sold at.
    result = await PosService.return_sale(
        db,
        tid,
        shift.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert Decimal(result["refunded_total"]) == Decimal("450.00")
    assert result["receipt_number"].startswith("POS-RET-")

    return_receipt = await _receipt(db, result["receipt_id"])
    assert return_receipt.kind == "return"
    assert return_receipt.order_id == sold["order_id"]

    # The stock: the returned piece is back on the shelf.
    assert await _on_hand(db, variant.id) == 19
