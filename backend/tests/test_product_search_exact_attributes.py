"""Exact Attribute Engine — golden Egyptian catalogue, hard-filter contract.

Unit half: the external-channel fusion contract (RRF, allowed-set drop,
abstention) and query validation — no database.
DB half: a small Egyptian shop seeded per test; every hard filter must
exclude what it excludes (wrong size on another variant, out of stock,
over price, other branch, other tenant), SKU/barcode pin first, and
price/stock come back fresh. DB tests skip without a database and fail
under REQUIRE_DB=1, per conftest — a skip here is not green.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.catalog.services.exact_attributes import (
    ExactAttributeQuery,
    ExternalCandidate,
    merge_external_channels,
)

# ---------------------------------------------------------------- unit


def test_fusion_drops_candidates_outside_allowed_set():
    allowed = uuid.uuid4()
    outsider = uuid.uuid4()  # e.g. another tenant's variant, or wrong size
    hits = merge_external_channels(
        [
            ExternalCandidate(variant_id=outsider, channel="image", rank=1),
            ExternalCandidate(variant_id=allowed, channel="image", rank=2),
            ExternalCandidate(variant_id=allowed, channel="text_embedding", rank=1),
        ],
        allowed_variant_ids={allowed},
    )
    assert [h.variant_id for h in hits] == [allowed]
    assert hits[0].channels == ("image", "text_embedding")


def test_fusion_abstains_below_min_score_and_is_deterministic():
    a, b = uuid.uuid4(), uuid.uuid4()
    candidates = [
        ExternalCandidate(variant_id=b, channel="ocr", rank=50),
        ExternalCandidate(variant_id=a, channel="ocr", rank=50),
    ]
    assert merge_external_channels(candidates, min_score=0.02) == []
    hits = merge_external_channels(candidates)
    assert [h.variant_id for h in hits] == sorted([a, b], key=str)


def test_fusion_rejects_zero_rank():
    with pytest.raises(ValueError):
        merge_external_channels(
            [ExternalCandidate(variant_id=uuid.uuid4(), channel="image", rank=0)]
        )


def test_query_validation():
    with pytest.raises(ValueError):
        ExactAttributeQuery(price_min=Decimal("500"), price_max=Decimal("100")).validate()
    with pytest.raises(ValueError):
        ExactAttributeQuery(min_available=-1).validate()


# ------------------------------------------------------------------- DB


async def _seed_shop(db, tenant_id):
    """قميص قطن (أحمر M/L, أزرق M) + بنطلون جينز, two branches, one barcode."""
    from app.modules.catalog.models import Product, ProductIdentifier, ProductVariant
    from app.modules.inventory.models import InventoryBalance, Warehouse

    shirt = Product(
        tenant_id=tenant_id,
        title="قميص قطن رجالي",
        slug=f"shirt-{uuid.uuid4().hex[:8]}",
        status="active",
        material="قطن",
        season="صيفي",
    )
    jeans = Product(
        tenant_id=tenant_id,
        title="بنطلون جينز",
        slug=f"jeans-{uuid.uuid4().hex[:8]}",
        status="active",
        material="جينز",
        season="شتوي",
    )
    db.add_all([shirt, jeans])
    await db.flush()

    def variant(product, sku, options, price):
        return ProductVariant(
            tenant_id=tenant_id,
            product_id=product.id,
            sku=sku,
            title=product.title,
            option_values=options,
            price=Decimal(price),
            is_active=True,
        )

    red_m = variant(shirt, "SH-RED-M", {"اللون": "أحمر", "المقاس": "M"}, "450")
    red_l = variant(shirt, "SH-RED-L", {"color": "أحمر", "size": "L"}, "470")
    blue_m = variant(shirt, "SH-BLU-M", {"color": "أزرق", "size": "M"}, "450")
    jeans_32 = variant(jeans, "JN-32", {"color": "كحلي", "size": "32"}, "800")
    db.add_all([red_m, red_l, blue_m, jeans_32])
    await db.flush()

    nasr = Warehouse(tenant_id=tenant_id, name="فرع مدينة نصر", code=f"NSR{uuid.uuid4().hex[:6]}")
    maadi = Warehouse(tenant_id=tenant_id, name="فرع المعادي", code=f"MDI{uuid.uuid4().hex[:6]}")
    db.add_all([nasr, maadi])
    await db.flush()

    db.add_all(
        [
            # red M: 5 on hand at Nasr, 2 reserved -> 3 available there.
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=nasr.id,
                variant_id=red_m.id,
                on_hand=5,
                reserved=2,
                quarantined=0,
            ),
            # red L: only at Maadi.
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=maadi.id,
                variant_id=red_l.id,
                on_hand=4,
                reserved=0,
                quarantined=1,
            ),
            # blue M: physically there but all quarantined -> 0 available.
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=nasr.id,
                variant_id=blue_m.id,
                on_hand=3,
                reserved=0,
                quarantined=3,
            ),
            ProductIdentifier(
                tenant_id=tenant_id, variant_id=red_m.id, type="barcode", value="6221234567890"
            ),
        ]
    )
    await db.flush()
    return {
        "shirt": shirt,
        "jeans": jeans,
        "red_m": red_m,
        "red_l": red_l,
        "blue_m": blue_m,
        "jeans_32": jeans_32,
        "nasr": nasr,
        "maadi": maadi,
    }


async def test_color_and_size_are_one_variant_not_two(tenant_ctx):
    from app.modules.catalog.services.exact_attributes import exact_attribute_search

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(colors=("أحمر",), sizes=("M",)),
    )
    # أحمر exists (M and L) and M exists (أحمر and أزرق); only red-M is both.
    assert [h.variant_id for h in hits] == [shop["red_m"].id]
    assert hits[0].price == Decimal("450")
    assert hits[0].available == 3  # 5 - 2 reserved, fresh


async def test_in_stock_and_branch_are_hard(tenant_ctx):
    from app.modules.catalog.services.exact_attributes import exact_attribute_search

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(colors=("أزرق",), in_stock_only=True),
    )
    assert hits == []  # all quarantined -> not sellable, never returned

    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(sizes=("L",), warehouse_ids=(shop["nasr"].id,), in_stock_only=True),
    )
    assert hits == []  # red L lives in Maadi only

    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(sizes=("L",), warehouse_ids=(shop["maadi"].id,), in_stock_only=True),
    )
    assert [h.variant_id for h in hits] == [shop["red_l"].id]
    assert hits[0].available == 3  # 4 - 1 quarantined


async def test_material_season_price_are_hard(tenant_ctx):
    from app.modules.catalog.services.exact_attributes import exact_attribute_search

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(material="قطن", season="صيفي", price_max=Decimal("460")),
    )
    assert {h.variant_id for h in hits} == {shop["red_m"].id, shop["blue_m"].id}

    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(material="قطن", price_min=Decimal("1000")),
    )
    assert hits == []


async def test_sku_and_barcode_pin_exact_first(tenant_ctx):
    from app.modules.catalog.services.exact_attributes import exact_attribute_search

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    hits = await exact_attribute_search(
        tenant_ctx.session, tenant_ctx.tenant_id, ExactAttributeQuery(sku="sh-red-m")
    )
    assert [h.variant_id for h in hits] == [shop["red_m"].id]
    assert hits[0].exact_pin is True

    hits = await exact_attribute_search(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        ExactAttributeQuery(barcode="6221234567890"),
    )
    assert [h.variant_id for h in hits] == [shop["red_m"].id]
    assert hits[0].exact_pin is True


async def test_other_tenant_never_leaks(tenant_ctx, make_tenant):
    from app.core.db import bind_tenant
    from app.modules.catalog.services.exact_attributes import exact_attribute_search

    await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}")
    await bind_tenant(tenant_ctx.session, other.id)
    hits = await exact_attribute_search(
        tenant_ctx.session,
        other.id,
        ExactAttributeQuery(colors=("أحمر",), sku="SH-RED-M", barcode="6221234567890"),
    )
    assert hits == []
