"""UX pass part 2, findings 5/6/7/10 (live 2026-12-08).

5. A product created with cost 60 and 4 pieces reopened in the edit form
   with empty cost / 0 pieces: the catalog payload carried neither the
   variant's recorded cost nor its stock, so no screen could hydrate them.
6. A customer name typed at the till (no phone, not picked from search)
   was discarded and the sale booked to the shared walk-in «زبون نقدي».
7. The receipt order carried no tax figures, so no tax line could print.
10. The receipt order carried no returned total, so the sales log could
    only show the gross after a full return.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.catalog.routers.products import _variant_extras
from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.inventory.service import InventoryService
from app.modules.pos.service import PosService
from app.modules.purchasing.service import CostService
from tests._pos_sell import sell

pytestmark = pytest.mark.asyncio


async def _till(db, tenant_id, *, price="110.00", stock=10):
    warehouse = await InventoryService.get_default_warehouse(db, tenant_id)
    register = await PosService.create_register(
        db,
        tenant_id,
        name="كاشير",
        code=f"REG-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
    )
    till = await PosService.open_session(db, tenant_id, register.id)
    product = await CatalogService.create_product(
        db, tenant_id, title="قميص اختبار UX", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db,
        tenant_id,
        product.id,
        title="قميص",
        price=price,
        option_values={"المقاس": "M", "اللون": "أسود"},
    )
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=stock,
        reason="purchase",
    )
    return till, product, variant, warehouse


async def test_variant_extras_carry_recorded_cost_and_stock(db, tenant_ctx) -> None:
    _, _, variant, _ = await _till(db, tenant_ctx.tenant_id, stock=1)
    await CostService.set_opening(db, tenant_ctx.tenant_id, variant.id, unit_cost=Decimal("60.00"))

    extras = await _variant_extras(db, tenant_ctx.tenant_id, [variant.id])

    assert extras[str(variant.id)] == {"unit_cost": "60.0000", "stock": 1}


async def test_variant_extras_unknown_cost_is_none_not_zero(db, tenant_ctx) -> None:
    _, _, variant, _ = await _till(db, tenant_ctx.tenant_id, stock=4)

    extras = await _variant_extras(db, tenant_ctx.tenant_id, [variant.id])

    assert extras[str(variant.id)] == {"unit_cost": None, "stock": 4}


async def _order_customer(db, order_id):
    return (
        await db.execute(
            text(
                "SELECT c.id, c.name FROM orders o "
                "JOIN customers c ON c.id = o.customer_id WHERE o.id = :i"
            ),
            {"i": order_id},
        )
    ).one()


async def test_a_typed_name_alone_books_the_sale_to_that_customer(db, tenant_ctx) -> None:
    till, _, variant, _ = await _till(db, tenant_ctx.tenant_id)

    sold = await sell(
        db,
        tenant_ctx.tenant_id,
        till.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_name="عميل اختبار UX",
    )

    customer = await _order_customer(db, sold["order_id"])
    assert customer.name == "عميل اختبار UX"
    assert sold["customer_notice"] is None
    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])
    assert receipt["order"]["customer_name"] == "عميل اختبار UX"


async def test_a_typed_name_matching_one_customer_reuses_them(db, tenant_ctx) -> None:
    till, _, variant, _ = await _till(db, tenant_ctx.tenant_id)
    known = await CustomerService.create_from_import(
        db, tenant_ctx.tenant_id, name="عميل اختبار UX", source="manual"
    )

    sold = await sell(
        db,
        tenant_ctx.tenant_id,
        till.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_name="  عميل اختبار UX  ",
    )

    assert (await _order_customer(db, sold["order_id"])).id == known.id


async def test_a_typed_name_matching_many_creates_and_tells_the_cashier(db, tenant_ctx) -> None:
    till, _, variant, _ = await _till(db, tenant_ctx.tenant_id)
    for _ in range(2):
        await CustomerService.create_from_import(
            db, tenant_ctx.tenant_id, name="أحمد", source="manual"
        )

    sold = await sell(
        db,
        tenant_ctx.tenant_id,
        till.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_name="أحمد",
    )

    assert (await _order_customer(db, sold["order_id"])).name == "أحمد"
    assert sold["customer_notice"] == "name_duplicate_created"


async def test_receipt_order_carries_tax_and_returned_total(db, tenant_ctx) -> None:
    till, _, variant, _ = await _till(db, tenant_ctx.tenant_id, stock=4)
    sold = await sell(
        db,
        tenant_ctx.tenant_id,
        till.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_name="عميل اختبار UX",
    )
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        till.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])

    assert Decimal(receipt["order"]["returned_total"]) == Decimal("110.00")
    assert Decimal(receipt["order"]["tax_total"]) >= 0
    assert Decimal(receipt["order"]["tax_included"]) >= 0
    assert receipt["lines"][0]["size"] == "M"
    assert receipt["lines"][0]["color"] == "أسود"
