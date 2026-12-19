"""Website catalog contract + BOPIS + draft-cart checkout links.

One selling path, pinned end to end because each break in it costs a sale
or oversells stock:

- the catalog gives every variant its ``variant_id``, its OWN price and its
  OWN stock, in the TENANT's currency (a Saudi shop quoted EGP while its
  orders booked SAR, and a storefront could display a size it could never
  order because no variant id was exposed);
- a pickup (BOPIS) order reserves atomically AT the chosen point, whatever
  the shop's reserve timing, and records where the customer collects;
- a draft cart is a merchant-built basket behind a link: priced by the
  server at open and again at checkout, reserved atomically at checkout,
  idempotent on retry, and safe to expire/cancel because it held no stock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select, text

from app.core.errors import (
    ConflictError,
    DomainError,
    InsufficientStockError,
    NotFoundError,
    ValidationError,
    build_error_body,
)
from app.core.user_messages import arabic_for
from app.modules.catalog import website_platform as catalog_bridge
from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import InventoryLot, InventoryReservation, Warehouse
from app.modules.inventory.service import (
    ChannelAllocationService,
    InventoryReservationService,
    InventoryService,
)
from app.modules.inventory.services.valuation import ValuationService
from app.modules.orders import draft_carts
from app.modules.orders import website_orders as orders_bridge
from app.modules.orders.models import DraftCart, Order
from app.modules.orders.service import OrderService
from app.modules.settings.service import SettingsService
from tests._entitle import entitle_core_shop


async def _warehouse(db, tenant_id, *, name="فرع مدينة نصر", address="شارع مصطفى النحاس"):
    wh = Warehouse(
        tenant_id=tenant_id,
        name=name,
        code=f"WH-{uuid.uuid4().hex[:6].upper()}",
        address=address,
    )
    db.add(wh)
    await db.flush()
    return wh


async def _product_with_variants(db, tenant_id):
    product = await CatalogService.create_product(
        db, tenant_id, title="قميص", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    small = await CatalogService.add_variant(
        db,
        tenant_id,
        product.id,
        price="100.00",
        sku="SH-S",
        option_values={"size": "S", "color": "أبيض"},
    )
    large = await CatalogService.add_variant(
        db,
        tenant_id,
        product.id,
        price="130.00",
        sku="SH-L",
        option_values={"size": "L", "color": "أبيض"},
    )
    return product, small, large


async def _stock(db, tenant_id, variant_id, warehouse_id, quantity):
    await InventoryService.move(
        db,
        tenant_id,
        variant_id,
        warehouse_id,
        direction="in",
        quantity=quantity,
        reason="purchase",
    )


async def _available_at(db, variant_id, warehouse_id) -> int:
    row = (
        await db.execute(
            text(
                "SELECT COALESCE(SUM(GREATEST(on_hand - quarantined - reserved, 0)), 0) "
                "FROM inventory_balances WHERE variant_id = :v AND warehouse_id = :w"
            ),
            {"v": variant_id, "w": warehouse_id},
        )
    ).scalar_one()
    return int(row)


def _ctx(db, tenant_ctx, permission_codes=None):
    return SimpleNamespace(
        session=db,
        tenant_id=tenant_ctx.tenant_id,
        user=SimpleNamespace(id=tenant_ctx.user.id),
        permission_codes=permission_codes or {"orders:read", "orders:write"},
    )


# ---------------------------------------------------------------------------
# The catalog contract
# ---------------------------------------------------------------------------


async def test_catalog_exposes_every_variant_with_its_own_price_stock_and_currency(
    db, tenant_ctx
) -> None:
    t = tenant_ctx.tenant_id
    tenant_ctx.tenant.currency = "SAR"
    await db.flush()
    product, small, large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 4)
    await _stock(db, t, large.id, branch.id, 2)
    await InventoryService.reserve(db, t, large.id, branch.id, quantity=1)

    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    assert result["currency"] == "SAR"
    assert result["pickupPoints"] == [
        {"id": str(branch.id), "name": "فرع مدينة نصر", "address": "شارع مصطفى النحاس"}
    ]
    served = {p["id"]: p for p in result["products"]}[str(product.id)]
    assert served["price"] == {"amount": "100.00", "currency": "SAR"}
    assert served["priceVaries"] is True
    assert sorted(served["sizes"]) == ["L", "S"]
    assert served["stock"] == 4 + (2 - 1)
    by_id = {v["variant_id"]: v for v in served["variants"]}
    assert set(by_id) == {str(small.id), str(large.id)}
    assert by_id[str(small.id)]["id"] == str(small.id)
    assert by_id[str(small.id)]["price"] == {"amount": "100.00", "currency": "SAR"}
    assert by_id[str(small.id)]["stock"] == 4
    assert by_id[str(small.id)]["size"] == "S"
    assert by_id[str(large.id)]["price"] == {"amount": "130.00", "currency": "SAR"}
    assert by_id[str(large.id)]["stock"] == 1
    assert by_id[str(large.id)]["optionValues"] == {"size": "L", "color": "أبيض"}


async def test_catalog_stock_excludes_quarantined_units(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)
    await db.execute(
        text(
            "UPDATE inventory_balances SET quarantined = 2 "
            "WHERE variant_id = :v AND warehouse_id = :w"
        ),
        {"v": small.id, "w": branch.id},
    )
    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    served = {p["id"]: p for p in result["products"]}[str(product.id)]
    by_id = {v["variant_id"]: v for v in served["variants"]}
    assert by_id[str(small.id)]["stock"] == 3  # 5 on hand, 2 held for inspection
    assert served["stock"] == 3


async def test_a_variant_id_from_the_catalog_books_that_exact_variant(db, tenant_ctx) -> None:
    """The contract closes: what the catalog displays is what the order takes."""
    t = tenant_ctx.tenant_id
    _product, _small, large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, large.id, branch.id, 3)
    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    variant_id = next(
        v["variant_id"] for p in result["products"] for v in p["variants"] if v["size"] == "L"
    )
    out = await orders_bridge.website_platform_create_order(
        body=orders_bridge.WebsiteOrderIn(
            external_ref="SITE-L-1",
            customer={"name": "Mona", "phone": "+201001234567"},
            items=[{"variant_id": variant_id, "quantity": 2}],
        ),
        key_tenant=t,
        db=db,
    )
    assert out.grand_total == Decimal("260.00")  # the L price, not the floor
    assert await _available_at(db, large.id, branch.id) == 1


# ---------------------------------------------------------------------------
# BOPIS through the website order door
# ---------------------------------------------------------------------------


def _website_body(variant_id, *, qty=1, ref=None, fulfillment=None):
    return orders_bridge.WebsiteOrderIn(
        external_ref=ref or f"web-{uuid.uuid4().hex[:8]}",
        customer={"name": "Mona", "phone": "+201001234567"},
        items=[{"variant_id": str(variant_id), "quantity": qty}],
        fulfillment=fulfillment,
    )


async def test_pickup_reserves_at_the_chosen_point_not_the_default(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    default_branch = await _warehouse(db, t, name="الفرع الرئيسي")
    pickup_branch = await _warehouse(db, t, name="فرع المعادي", address="شارع ٩")
    await _stock(db, t, small.id, default_branch.id, 5)
    await _stock(db, t, small.id, pickup_branch.id, 3)

    out = await orders_bridge.website_platform_create_order(
        body=_website_body(
            small.id,
            qty=2,
            fulfillment={"type": "pickup", "pickup_point_id": str(pickup_branch.id)},
        ),
        key_tenant=t,
        db=db,
    )
    assert out.fulfillment_type == "pickup"
    assert out.pickup_point_id == pickup_branch.id
    assert out.pickup_point_name == "فرع المعادي"
    assert out.pickup_point_address == "شارع ٩"
    assert await _available_at(db, small.id, pickup_branch.id) == 1
    assert await _available_at(db, small.id, default_branch.id) == 5  # untouched
    order = (await db.execute(select(Order).where(Order.id == out.order_id))).scalar_one()
    assert order.fulfillment_type == "pickup"
    assert order.pickup_warehouse_id == pickup_branch.id
    assert order.process_state == "stock_reserved"


async def test_pickup_refuses_when_the_point_cannot_fill_the_cart(db, tenant_ctx) -> None:
    """Stock at another branch does not make a pickup promise true."""
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    elsewhere = await _warehouse(db, t, name="فرع آخر")
    pickup_branch = await _warehouse(db, t, name="فرع الاستلام")
    await _stock(db, t, small.id, elsewhere.id, 10)
    await _stock(db, t, small.id, pickup_branch.id, 1)
    with pytest.raises(DomainError):
        await orders_bridge.website_platform_create_order(
            body=_website_body(
                small.id,
                qty=2,
                fulfillment={"type": "pickup", "pickup_point_id": str(pickup_branch.id)},
            ),
            key_tenant=t,
            db=db,
        )
    assert (await db.execute(select(func.count()).select_from(Order))).scalar_one() == 0
    assert await _available_at(db, small.id, pickup_branch.id) == 1
    assert await _available_at(db, small.id, elsewhere.id) == 10


async def test_pickup_without_a_point_and_delivery_with_one_are_refused(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)
    with pytest.raises(ValidationError):
        await orders_bridge.website_platform_create_order(
            body=_website_body(small.id, fulfillment={"type": "pickup"}),
            key_tenant=t,
            db=db,
        )
    with pytest.raises(ValidationError):
        await orders_bridge.website_platform_create_order(
            body=_website_body(
                small.id,
                fulfillment={"type": "delivery", "pickup_point_id": str(branch.id)},
            ),
            key_tenant=t,
            db=db,
        )
    with pytest.raises(PydanticValidationError):
        _website_body(small.id, fulfillment={"type": "teleport"})


async def test_an_inactive_pickup_point_is_refused(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)
    branch.is_active = False
    await db.flush()
    with pytest.raises(ConflictError):
        await orders_bridge.website_platform_create_order(
            body=_website_body(
                small.id,
                fulfillment={"type": "pickup", "pickup_point_id": str(branch.id)},
            ),
            key_tenant=t,
            db=db,
        )


# ---------------------------------------------------------------------------
# Draft carts
# ---------------------------------------------------------------------------


async def _make_draft(db, tenant_ctx, items, **kwargs):
    await entitle_core_shop(db, tenant_ctx.tenant_id)
    return await draft_carts.create_draft_cart(
        _ctx(db, tenant_ctx),
        draft_carts.DraftCartCreateIn(items=items, **kwargs),
    )


def _token_of(created: dict) -> str:
    return created["checkout_path"].removeprefix("/checkout/")


async def test_draft_link_is_priced_by_the_server_and_books_a_pickup_order(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 4)
    await _stock(db, t, large.id, branch.id, 2)

    created = await _make_draft(
        db,
        tenant_ctx,
        [
            {"variant_id": str(small.id), "quantity": 1},
            {"variant_id": str(large.id), "quantity": 1},
        ],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    assert created["status"] == "open"
    assert created["subtotal"] == "230.00"
    token = _token_of(created)

    # Only the hash is stored; the token itself is nowhere in the row.
    row = (await db.execute(select(DraftCart))).scalar_one()
    assert row.token_hash != token and token not in row.token_hash

    opened = await draft_carts.public_draft_cart(token, db=db)
    assert opened["status"] == "open"
    assert opened["subtotal"] == "230.00"
    assert opened["pickup_points"][0]["can_fulfill"] is True

    out = await draft_carts.public_draft_checkout(
        token,
        draft_carts.DraftCheckoutIn(
            customer={},
            fulfillment_type="pickup",
            pickup_point_id=branch.id,
        ),
        db=db,
    )
    assert out["already_completed"] is False
    assert out["grand_total"] == "230.00"
    assert out["fulfillment_type"] == "pickup"
    assert out["pickup_point_name"] == "فرع مدينة نصر"
    assert await _available_at(db, small.id, branch.id) == 3
    assert await _available_at(db, large.id, branch.id) == 1

    # A retry of the same link returns the same order, reserving nothing twice.
    again = await draft_carts.public_draft_checkout(
        token,
        draft_carts.DraftCheckoutIn(customer={}, fulfillment_type="pickup"),
        db=db,
    )
    assert again["already_completed"] is True
    assert again["order_id"] == out["order_id"]
    assert await _available_at(db, small.id, branch.id) == 3
    assert (await db.execute(select(func.count()).select_from(Order))).scalar_one() == 1

    reopened = await draft_carts.public_draft_cart(token, db=db)
    assert reopened["status"] == "completed"
    assert reopened["order"]["number"] == out["number"]


async def test_draft_checkout_cannot_name_a_price(db, tenant_ctx) -> None:
    with pytest.raises(PydanticValidationError):
        draft_carts.DraftCheckoutIn(
            customer={"name": "A", "phone": "+201001234567"},
            fulfillment_type="pickup",
            grand_total="1.00",
        )
    with pytest.raises(PydanticValidationError):
        draft_carts.DraftCartCreateIn(
            items=[{"variant_id": str(uuid.uuid4()), "quantity": 1, "unit_price": "1.00"}]
        )


async def test_draft_checkout_refuses_whole_when_stock_ran_out(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)
    await _stock(db, t, large.id, branch.id, 1)
    created = await _make_draft(
        db,
        tenant_ctx,
        [
            {"variant_id": str(small.id), "quantity": 2},
            {"variant_id": str(large.id), "quantity": 2},
        ],
        customer_name="منى",
        customer_phone="+201001234567",
    )
    with pytest.raises(DomainError):
        await draft_carts.public_draft_checkout(
            _token_of(created),
            draft_carts.DraftCheckoutIn(
                customer={},
                fulfillment_type="pickup",
                pickup_point_id=branch.id,
            ),
            db=db,
        )
    # Nothing booked, nothing held — including the fillable line.
    assert (await db.execute(select(func.count()).select_from(Order))).scalar_one() == 0
    assert await _available_at(db, small.id, branch.id) == 5
    assert await _available_at(db, large.id, branch.id) == 1
    row = (await db.execute(select(DraftCart))).scalar_one()
    assert row.status == "open"  # the customer may retry after a restock


async def test_expired_and_cancelled_links_refuse_checkout(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)

    expired = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        expires_in_hours=1,
    )
    row = (
        await db.execute(select(DraftCart).where(DraftCart.id == uuid.UUID(expired["id"])))
    ).scalar_one()
    from datetime import UTC, datetime, timedelta

    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db.flush()
    opened = await draft_carts.public_draft_cart(_token_of(expired), db=db)
    assert opened["status"] == "expired"
    with pytest.raises(ConflictError):
        await draft_carts.public_draft_checkout(
            _token_of(expired),
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=db,
        )

    cancelled = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
    )
    out = await draft_carts.cancel_draft_cart(_ctx(db, tenant_ctx), uuid.UUID(cancelled["id"]))
    assert out["status"] == "cancelled"
    with pytest.raises(ConflictError):
        await draft_carts.public_draft_checkout(
            _token_of(cancelled),
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=db,
        )
    assert await _available_at(db, small.id, branch.id) == 5


async def test_an_unknown_link_is_not_found(db, tenant_ctx) -> None:
    await entitle_core_shop(db, tenant_ctx.tenant_id)
    with pytest.raises(NotFoundError):
        await draft_carts.public_draft_cart("not-a-real-token", db=db)


async def test_delivery_checkout_needs_an_address_and_reserves(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 3)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 2}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="delivery",
    )
    with pytest.raises(ValidationError):
        await draft_carts.public_draft_checkout(
            _token_of(created),
            draft_carts.DraftCheckoutIn(customer={}, fulfillment_type="delivery"),
            db=db,
        )
    out = await draft_carts.public_draft_checkout(
        _token_of(created),
        draft_carts.DraftCheckoutIn(
            customer={},
            fulfillment_type="delivery",
            shipping_address={"address": "١٢ شارع التحرير", "city": "القاهرة"},
        ),
        db=db,
    )
    assert out["fulfillment_type"] == "delivery"
    assert out["pickup_point_id"] is None
    assert await _available_at(db, small.id, branch.id) == 1
    order = (
        await db.execute(select(Order).where(Order.id == uuid.UUID(out["order_id"])))
    ).scalar_one()
    assert order.shipping_address == {"address": "١٢ شارع التحرير", "city": "القاهرة"}
    assert order.shipping_total == 0  # no invented delivery fee


async def test_a_draft_cannot_be_built_from_an_unavailable_variant(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    await CatalogService.update_variant(db, t, small.id, is_active=False)
    with pytest.raises(ValidationError):
        await _make_draft(db, tenant_ctx, [{"variant_id": str(small.id), "quantity": 1}])
    with pytest.raises(ValidationError):
        await _make_draft(db, tenant_ctx, [{"variant_id": str(uuid.uuid4()), "quantity": 1}])


# ---------------------------------------------------------------------------
# Review blockers: pricing/stock truth, PII, reservation lifetime, races
# ---------------------------------------------------------------------------


async def test_catalog_price_is_the_min_quantity_one_tier(db, tenant_ctx) -> None:
    """A min_quantity=1 ladder tier is the one-unit price create_order
    captures; the catalog must quote it, not the bare variant price."""
    t = tenant_ctx.tenant_id
    product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 3)
    await CatalogService.set_variant_price(db, t, small.id, "80.00", min_quantity=1)

    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    served = {p["id"]: p for p in result["products"]}[str(product.id)]
    by_id = {v["variant_id"]: v for v in served["variants"]}
    assert by_id[str(small.id)]["price"]["amount"] == "80.00"
    assert served["price"]["amount"] == "80.00"

    out = await orders_bridge.website_platform_create_order(
        body=_website_body(small.id, qty=1), key_tenant=t, db=db
    )
    assert out.grand_total == Decimal("80.00")


async def test_catalog_and_draft_stock_exclude_inactive_and_expired(db, tenant_ctx) -> None:
    """Stock is reserve()'s arithmetic: active warehouses only, expired
    batches subtracted for a shop that tracks expiry."""
    t = tenant_ctx.tenant_id
    await SettingsService(db, t).set("business.vertical", "pharmacy")
    product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    closed = await _warehouse(db, t, name="فرع مغلق")
    await _stock(db, t, small.id, closed.id, 10)
    closed.is_active = False
    await db.flush()
    now = datetime.now(UTC)
    for qty, days, code in ((4, -3, "OLD"), (2, 60, "NEW")):
        lot = InventoryLot(
            tenant_id=t, variant_id=small.id, lot_code=code, expires_at=now + timedelta(days=days)
        )
        db.add(lot)
        await db.flush()
        await ValuationService.create_cost_layer(
            db,
            t,
            variant_id=small.id,
            warehouse_id=branch.id,
            quantity=qty,
            unit_cost=Decimal("40"),
            lot_id=lot.id,
        )
    await _stock(db, t, small.id, branch.id, 6)

    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    served = {p["id"]: p for p in result["products"]}[str(product.id)]
    by_id = {v["variant_id"]: v for v in served["variants"]}
    assert by_id[str(small.id)]["stock"] == 2  # not 6, not 16
    assert served["stock"] == 2

    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 3}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    opened = await draft_carts.public_draft_cart(_token_of(created), db=db)
    assert opened["items"][0]["stock"] == 2
    assert opened["items"][0]["available"] is False
    assert opened["pickup_points"][0]["can_fulfill"] is False


async def test_channel_allocation_caps_catalog_and_draft_promise(db, tenant_ctx) -> None:
    """Stock allocated to another channel is not this surface's to promise:
    the catalog (website) and the draft link (draft_cart) read the same
    allocation cap reserve() enforces, so neither shows units its own
    checkout would refuse."""
    t = tenant_ctx.tenant_id
    product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)
    await ChannelAllocationService.set_allocation(
        db, t, warehouse_id=branch.id, variant_id=small.id, channel="pos", quantity=5
    )

    result = await catalog_bridge.website_platform_products(key_tenant=t, db=db, limit=100)
    served = {p["id"]: p for p in result["products"]}[str(product.id)]
    by_id = {v["variant_id"]: v for v in served["variants"]}
    assert by_id[str(small.id)]["stock"] == 0

    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    opened = await draft_carts.public_draft_cart(_token_of(created), db=db)
    assert opened["items"][0]["stock"] == 0
    point = {p["id"]: p for p in opened["pickup_points"]}[str(branch.id)]
    assert point["can_fulfill"] is False

    # Reallocating to the draft channel makes the promise real again.
    await ChannelAllocationService.set_allocation(
        db, t, warehouse_id=branch.id, variant_id=small.id, channel="pos", quantity=2
    )
    await ChannelAllocationService.set_allocation(
        db, t, warehouse_id=branch.id, variant_id=small.id, channel="draft_cart", quantity=3
    )
    opened = await draft_carts.public_draft_cart(_token_of(created), db=db)
    assert opened["items"][0]["stock"] == 3
    point = {p["id"]: p for p in opened["pickup_points"]}[str(branch.id)]
    assert point["can_fulfill"] is True


async def test_never_counted_variant_cannot_be_promised(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    opened = await draft_carts.public_draft_cart(_token_of(created), db=db)
    assert opened["items"][0]["stock"] is None
    assert opened["items"][0]["available"] is False
    assert opened["pickup_points"][0]["can_fulfill"] is False


async def test_merchant_draft_pii_needs_pii_read(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    await entitle_core_shop(db, t)
    created = await draft_carts.create_draft_cart(
        _ctx(db, tenant_ctx),
        draft_carts.DraftCartCreateIn(
            items=[{"variant_id": str(small.id), "quantity": 1}],
            customer_name="منى",
            customer_phone="+201001234567",
            note="العنوان عند الباب",
        ),
    )
    assert created["customer"] == {"name": "منى", "phone": None}
    assert created["note"] is None

    draft_id = uuid.UUID(created["id"])
    listed = await draft_carts.list_draft_carts(_ctx(db, tenant_ctx))
    assert listed["items"][0]["customer"]["phone"] is None
    assert listed["items"][0]["note"] is None
    read = await draft_carts.get_draft_cart(_ctx(db, tenant_ctx), draft_id)
    assert read["customer"]["phone"] is None
    cancelled = await draft_carts.cancel_draft_cart(_ctx(db, tenant_ctx), draft_id)
    assert cancelled["customer"]["phone"] is None
    assert cancelled["note"] is None

    pii_ctx = _ctx(db, tenant_ctx, {"orders:read", "orders:write", "pii:read"})
    shown = await draft_carts.get_draft_cart(pii_ctx, draft_id)
    assert shown["customer"]["phone"] == "+201001234567"
    assert shown["note"] == "العنوان عند الباب"


async def test_public_link_hides_customer_data_when_closed_or_stale(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 5)

    async def _draft_with_pii():
        return await _make_draft(
            db,
            tenant_ctx,
            [{"variant_id": str(small.id), "quantity": 1}],
            customer_name="منى",
            customer_phone="+201001234567",
            note="ملاحظة خاصة",
            fulfillment_type="pickup",
            pickup_point_id=branch.id,
        )

    cancelled = await _draft_with_pii()
    await draft_carts.cancel_draft_cart(_ctx(db, tenant_ctx), uuid.UUID(cancelled["id"]))
    opened = await draft_carts.public_draft_cart(_token_of(cancelled), db=db)
    assert opened["customer"] == {"name": None, "phone": None}
    assert opened["note"] is None
    assert opened["pickup_points"] == []
    assert opened["items"] == []

    expired = await _draft_with_pii()
    row = (
        await db.execute(select(DraftCart).where(DraftCart.id == uuid.UUID(expired["id"])))
    ).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db.flush()
    opened = await draft_carts.public_draft_cart(_token_of(expired), db=db)
    assert opened["status"] == "expired"
    assert opened["customer"] == {"name": None, "phone": None}
    assert opened["note"] is None

    completed = await _draft_with_pii()
    await draft_carts.public_draft_checkout(
        _token_of(completed),
        draft_carts.DraftCheckoutIn(
            customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
        ),
        db=db,
    )
    opened = await draft_carts.public_draft_cart(_token_of(completed), db=db)
    assert opened["customer"]["phone"] == "+201001234567"
    assert opened["order"] is not None
    # Past the completed-link window the bearer link is a dead receipt.
    row = (
        await db.execute(select(DraftCart).where(DraftCart.id == uuid.UUID(completed["id"])))
    ).scalar_one()
    row.completed_at = datetime.now(UTC) - timedelta(hours=73)
    await db.flush()
    opened = await draft_carts.public_draft_cart(_token_of(completed), db=db)
    assert opened["status"] == "completed"
    assert opened["customer"] == {"name": None, "phone": None}
    assert opened["note"] is None
    assert opened["order"] is None
    assert opened["items"] == []
    # A POST replay past the window must not resurrect the summary either.
    with pytest.raises(ConflictError):
        await draft_carts.public_draft_checkout(
            _token_of(completed),
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=db,
        )


async def test_delivery_draft_names_no_pickup_point(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    with pytest.raises(ValidationError):
        await _make_draft(
            db,
            tenant_ctx,
            [{"variant_id": str(small.id), "quantity": 1}],
            fulfillment_type="delivery",
            pickup_point_id=branch.id,
        )
    with pytest.raises(ValidationError):
        await _make_draft(
            db,
            tenant_ctx,
            [{"variant_id": str(small.id), "quantity": 1}],
            pickup_point_id=branch.id,
        )


async def _reservations(db, order_id):
    return (
        (
            await db.execute(
                select(InventoryReservation).where(InventoryReservation.order_id == order_id)
            )
        )
        .scalars()
        .all()
    )


async def test_pickup_hold_lives_until_fulfillment_not_ttl(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 3)
    out = await orders_bridge.website_platform_create_order(
        body=_website_body(
            small.id, qty=2, fulfillment={"type": "pickup", "pickup_point_id": str(branch.id)}
        ),
        key_tenant=t,
        db=db,
    )
    rows = await _reservations(db, out.order_id)
    assert rows and all(r.expires_at is None for r in rows)
    # Even a legacy row stamped with a past TTL is exempt from the sweep.
    for r in rows:
        r.expires_at = datetime.now(UTC) - timedelta(minutes=30)
    await db.flush()
    assert await InventoryReservationService.expire_stale(db, t) == 0
    assert await _available_at(db, small.id, branch.id) == 1
    order = await OrderService.change_status(db, t, out.order_id, "confirmed")
    assert order.status == "confirmed"
    assert await _available_at(db, small.id, branch.id) == 1


async def test_draft_delivery_hold_has_no_ttl(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 2)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="delivery",
    )
    out = await draft_carts.public_draft_checkout(
        _token_of(created),
        draft_carts.DraftCheckoutIn(
            customer={},
            fulfillment_type="delivery",
            shipping_address={"address": "١٢ شارع التحرير"},
        ),
        db=db,
    )
    rows = await _reservations(db, uuid.UUID(out["order_id"]))
    assert rows and all(r.expires_at is None for r in rows)


async def test_confirm_re_reserves_a_lapsed_pickup_hold(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 3)
    out = await orders_bridge.website_platform_create_order(
        body=_website_body(
            small.id, qty=2, fulfillment={"type": "pickup", "pickup_point_id": str(branch.id)}
        ),
        key_tenant=t,
        db=db,
    )
    # Simulate the old sweep freeing the hold under the pending order.
    await db.execute(
        text("UPDATE inventory_reservations SET status = 'EXPIRED' WHERE order_id = :oid"),
        {"oid": out.order_id},
    )
    await db.execute(
        text(
            "UPDATE inventory_balances SET reserved = reserved - 2 "
            "WHERE variant_id = :v AND warehouse_id = :w"
        ),
        {"v": small.id, "w": branch.id},
    )
    await db.flush()
    assert await _available_at(db, small.id, branch.id) == 3
    order = await OrderService.change_status(db, t, out.order_id, "confirmed")
    assert order.status == "confirmed"
    assert await _available_at(db, small.id, branch.id) == 1
    rows = await _reservations(db, out.order_id)
    assert any(r.status == "ACTIVE" and r.expires_at is None for r in rows)
    # The lapsed rows are superseded, never left for convert() to sum on
    # top of the fresh hold: payment deducts the 2 units exactly once.
    assert not any(r.status == "EXPIRED" for r in rows)
    await InventoryReservationService.convert(db, t, out.order_id)
    on_hand = (
        await db.execute(
            text(
                "SELECT on_hand FROM inventory_balances WHERE variant_id = :v AND warehouse_id = :w"
            ),
            {"v": small.id, "w": branch.id},
        )
    ).scalar_one()
    assert on_hand == 1  # 3 stocked - 2 sold, not 3 - 4


async def test_confirm_refuses_when_the_promised_stock_is_gone(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 2)
    out = await orders_bridge.website_platform_create_order(
        body=_website_body(
            small.id, qty=2, fulfillment={"type": "pickup", "pickup_point_id": str(branch.id)}
        ),
        key_tenant=t,
        db=db,
    )
    await db.execute(
        text("UPDATE inventory_reservations SET status = 'EXPIRED' WHERE order_id = :oid"),
        {"oid": out.order_id},
    )
    await db.execute(
        text(
            "UPDATE inventory_balances SET reserved = 0 WHERE variant_id = :v AND warehouse_id = :w"
        ),
        {"v": small.id, "w": branch.id},
    )
    await db.flush()
    # Someone else takes the shelf in the meantime.
    await InventoryService.reserve(db, t, small.id, branch.id, quantity=2)
    with pytest.raises(InsufficientStockError):
        await OrderService.change_status(db, t, out.order_id, "confirmed")
    order = (await db.execute(select(Order).where(Order.id == out.order_id))).scalar_one()
    assert order.status == "pending"


async def test_delivery_order_refuses_an_inactive_warehouse(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 2)
    branch.is_active = False
    await db.flush()
    customer = await OrderService.customer_for_channel_order(
        db, t, phone="+201001234567", name="منى", source="draft_cart"
    )
    with pytest.raises(ConflictError):
        await OrderService.create_order(
            db,
            t,
            customer.id,
            [{"variant_id": str(small.id), "quantity": 1}],
            channel="draft_cart",
            shipping_address={"address": "١٢ شارع التحرير"},
            warehouse_id=branch.id,
            fulfillment_type="delivery",
            reserve_always=True,
        )


async def test_checkout_sees_completed_through_a_stale_session(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    """Session A holds the draft as open; B completes it; A's checkout must
    re-read (populate_existing) and return B's order, never book a second."""
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 2)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    token = _token_of(created)
    async with app_sessions_on_test_connection() as stale:
        held = (
            await stale.execute(select(DraftCart).where(DraftCart.id == uuid.UUID(created["id"])))
        ).scalar_one()
        assert held.status == "open"
        first = await draft_carts.public_draft_checkout(
            token,
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=db,
        )
        second = await draft_carts.public_draft_checkout(
            token,
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=stale,
        )
        assert second["already_completed"] is True
        assert second["order_id"] == first["order_id"]
        assert (await db.execute(select(func.count()).select_from(Order))).scalar_one() == 1
        assert await _available_at(db, small.id, branch.id) == 1


async def test_cancel_never_overwrites_a_completed_draft(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 2)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    async with app_sessions_on_test_connection() as stale:
        held = (
            await stale.execute(select(DraftCart).where(DraftCart.id == uuid.UUID(created["id"])))
        ).scalar_one()
        assert held.status == "open"
        await draft_carts.public_draft_checkout(
            _token_of(created),
            draft_carts.DraftCheckoutIn(
                customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
            ),
            db=db,
        )
        with pytest.raises(ConflictError):
            await draft_carts.cancel_draft_cart(_ctx(stale, tenant_ctx), uuid.UUID(created["id"]))
        row = (
            await db.execute(
                select(DraftCart)
                .where(DraftCart.id == uuid.UUID(created["id"]))
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert row.status == "completed"


async def test_expiry_never_overwrites_a_completed_draft(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    created = await _make_draft(
        db, tenant_ctx, [{"variant_id": str(small.id), "quantity": 1}], expires_in_hours=1
    )
    draft_id = uuid.UUID(created["id"])
    async with app_sessions_on_test_connection() as stale:
        held = (await stale.execute(select(DraftCart).where(DraftCart.id == draft_id))).scalar_one()
        # Another transaction completes it and its expiry passes meanwhile.
        await db.execute(
            text(
                "UPDATE draft_carts SET status = 'completed', "
                "expires_at = now() - interval '1 hour' WHERE id = :id"
            ),
            {"id": draft_id},
        )
        await db.flush()
        held.expires_at = datetime.now(UTC) - timedelta(hours=1)
        refreshed = await draft_carts._refresh_expiry(stale, held)
        assert refreshed.status == "completed"
        row = (
            await db.execute(
                select(DraftCart)
                .where(DraftCart.id == draft_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert row.status == "completed"


async def test_list_expiry_is_seen_through_a_stale_session(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    created = await _make_draft(
        db, tenant_ctx, [{"variant_id": str(small.id), "quantity": 1}], expires_in_hours=1
    )
    draft_id = uuid.UUID(created["id"])
    await db.execute(
        text("UPDATE draft_carts SET expires_at = now() - interval '1 hour' WHERE id = :id"),
        {"id": draft_id},
    )
    await db.flush()
    async with app_sessions_on_test_connection() as stale:
        held = (await stale.execute(select(DraftCart).where(DraftCart.id == draft_id))).scalar_one()
        assert held.status == "open"  # stale identity-map state
        listed = await draft_carts.list_draft_carts(_ctx(stale, tenant_ctx))
    assert listed["items"][0]["status"] == "expired"


async def test_external_ref_conflict_returns_the_twin_order(db, tenant_ctx) -> None:
    """A twin checkout already booked the order (external_ref taken) while
    this draft still reads open: checkout returns that order, not a 500,
    and its own holds roll back."""
    t = tenant_ctx.tenant_id
    _product, small, _large = await _product_with_variants(db, t)
    branch = await _warehouse(db, t)
    await _stock(db, t, small.id, branch.id, 3)
    created = await _make_draft(
        db,
        tenant_ctx,
        [{"variant_id": str(small.id), "quantity": 1}],
        customer_name="منى",
        customer_phone="+201001234567",
        fulfillment_type="pickup",
        pickup_point_id=branch.id,
    )
    first = await draft_carts.public_draft_checkout(
        _token_of(created),
        draft_carts.DraftCheckoutIn(
            customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
        ),
        db=db,
    )
    assert await _available_at(db, small.id, branch.id) == 2
    # Rewind only the draft flag: the order and its external_ref remain.
    await db.execute(
        text(
            "UPDATE draft_carts SET status = 'open', completed_order_id = NULL, "
            "completed_at = NULL WHERE id = :id"
        ),
        {"id": uuid.UUID(created["id"])},
    )
    await db.flush()
    second = await draft_carts.public_draft_checkout(
        _token_of(created),
        draft_carts.DraftCheckoutIn(
            customer={}, fulfillment_type="pickup", pickup_point_id=branch.id
        ),
        db=db,
    )
    assert second["already_completed"] is True
    assert second["order_id"] == first["order_id"]
    assert (await db.execute(select(func.count()).select_from(Order))).scalar_one() == 1
    assert await _available_at(db, small.id, branch.id) == 2


def test_public_refusals_are_fusha_without_internal_ids() -> None:
    messages = [
        "insufficient stock to reserve this order",
        "this checkout link is not valid",
        "this checkout link was cancelled and cannot be completed",
        "this checkout link has expired and cannot be completed",
        "the customer name and phone are required to place the order",
        "choose a pickup point to collect from",
        "a delivery order needs an address",
        "this customer cannot place an order",
        "this pickup point is not active; the customer cannot collect there",
        "variant not found",
        "warehouse not found",
        "this line is not on sale",
        "a line in this basket is not available for sale in this shop",
        "invalid website-platform key",
        "not_entitled",
    ]
    for message in messages:
        arabic = arabic_for(message)
        assert arabic, message
        assert not any("a" <= ch.lower() <= "z" for ch in arabic), (message, arabic)
    body = build_error_body(InsufficientStockError("insufficient stock to reserve this order"))
    assert body["error"]["message"] == "لا تتوفر الكمية المطلوبة من أحد الأصناف حاليًا"


def test_public_group_is_narrowed_to_draft_carts() -> None:
    from app.core.route_map.scan import ScannedRoute

    def group(path):
        return ScannedRoute("GET", path, "orders", "public", ()).group

    assert group("/api/v1/public/draft-carts/{token}") == "public/draft-carts"
    assert group("/api/v1/public/telemetry") == "public"
    assert group("/api/v1/public/contact-leads") == "public"
    assert group("/api/v1/orders") == "orders"
