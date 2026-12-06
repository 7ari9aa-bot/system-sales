"""`PosService.get_receipt`: the receipt carries what the returns screen needs to show.

A return is verified against the variant that was actually sold — size M, colour black — and
against the customer who bought it, so the receipt must carry the variant's size/colour on
each line and the order's customer name. Before this, both were blank: the lines carried no
size/colour at all and the order carried no customer, so the returns page showed empty
المقاس/اللون columns and called every buyer "عميل نقدي".
"""

from __future__ import annotations

import uuid

import pytest

from tests._pos_sell import sell as pos_sell
from tests.test_pos_returns import _customer, _register

pytestmark = pytest.mark.asyncio


async def _variant_with_options(db, tenant_ctx, price="450.00", stock=10):
    """A sellable variant of a shirt in size M, colour black."""
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService
    from tests.test_pos_returns import _warehouse

    warehouse = await _warehouse(db, tenant_ctx)
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="تيشيرت", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variant = await CatalogService.add_variant(
        db,
        tenant_ctx.tenant_id,
        product.id,
        title="تيشيرت أسود M",
        price=price,
        option_values={"المقاس": "M", "اللون": "أسود"},
    )
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=stock,
        reason="purchase",
    )
    return variant


async def _sell_named(db, tenant_ctx, session_id):

    variant = await _variant_with_options(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        session_id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    return variant, customer, sold


async def test_sale_receipt_lines_carry_size_colour_and_customer(db, tenant_ctx):
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    _variant, customer, sold = await _sell_named(db, tenant_ctx, session.id)

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])

    assert receipt["order"]["customer_name"] == customer.name
    [line] = receipt["lines"]
    assert line["size"] == "M"
    assert line["color"] == "أسود"


async def test_return_receipt_lines_carry_size_and_colour(db, tenant_ctx):
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant, _customer, sold = await _sell_named(db, tenant_ctx, session.id)

    result = await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, result["receipt_id"])
    [line] = receipt["lines"]
    assert line["size"] == "M"
    assert line["color"] == "أسود"


async def test_receipt_without_options_reads_blank_size_and_the_walk_in_customer(db, tenant_ctx):
    from app.modules.pos.service import PosService
    from tests.test_pos_returns import _sellable_variant

    register = await _register(db, tenant_ctx)
    session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        session.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])

    # No one was named on the sale, so it books to the tenant's shared walk-in customer —
    # a real name, not a blank the screen has to invent.
    assert receipt["order"]["customer_name"] == "زبون نقدي"
    [line] = receipt["lines"]
    assert line["size"] is None
    assert line["color"] is None
