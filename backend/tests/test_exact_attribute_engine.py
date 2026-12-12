"""Exact Attribute Engine: adversarial tests.

The claims under test are the ones a surface will repeat to a merchant or a
customer, so each is attacked the way it would break live: a colour in the
title vouching for another variant, size and colour satisfied by two
different variants between them, another tenant's identical SKU, a branch
id from the model, quarantined stock counted as sellable, a price boundary
judged on the base price while the till charges the tier.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError as SchemaValidationError
from sqlalchemy import event

from app.core.db import bind_tenant
from app.modules.catalog.exact_attributes import (
    ExactAttributeEngine,
    ExactAttributesDisabled,
    ExactScope,
    search_exact_attributes,
)
from app.modules.catalog.models import ProductIdentifier, ProductPrice, ProductVariant
from app.modules.catalog.service import CatalogService
from app.modules.errors import NotFoundError, PermissionDeniedError
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.pos.stock_view import StockViewService


@pytest.fixture
def exact_on(monkeypatch):
    monkeypatch.setenv("PRODUCT_EXACT_ATTRIBUTES_ENABLED", "true")


def _scope(tenant_id, surface="assistant", permissions=("products:read",), **kwargs):
    return ExactScope(
        tenant_id=tenant_id,
        surface=surface,
        permission_codes=frozenset(permissions),
        **kwargs,
    )


async def _product(db, tenant_id, title="قميص", *, season=None, material=None, status="active"):
    product = await CatalogService.create_product(
        db,
        tenant_id,
        title=title,
        slug=f"p-{uuid.uuid4().hex[:10]}",
        season=season,
        material=material,
    )
    if status != "draft":
        product = await CatalogService.update_product(db, tenant_id, product.id, status=status)
    return product


async def _variant(db, tenant_id, product_id, *, options=None, price="100.00", sku=None):
    return await CatalogService.add_variant(
        db,
        tenant_id,
        product_id,
        sku=sku or f"SKU-{uuid.uuid4().hex[:8]}",
        price=price,
        option_values=options or {},
        auto_barcode=False,
    )


async def _warehouse(db, tenant_id, code=None):
    warehouse = Warehouse(
        tenant_id=tenant_id, name="فرع", code=code or f"W-{uuid.uuid4().hex[:6]}"
    )
    db.add(warehouse)
    await db.flush()
    return warehouse


async def _balance(
    db, tenant_id, variant_id, warehouse_id, *, on_hand=0, reserved=0, quarantined=0
):
    row = InventoryBalance(
        tenant_id=tenant_id,
        variant_id=variant_id,
        warehouse_id=warehouse_id,
        on_hand=on_hand,
        reserved=reserved,
        quarantined=quarantined,
    )
    db.add(row)
    await db.flush()
    return row


async def _search(db, tenant_id, raw, **scope_kwargs):
    return await ExactAttributeEngine.search(
        db, _scope(tenant_id, **scope_kwargs), ExactAttributeEngine.parse_query(raw)
    )


# ---------------------------------------------------------------------------
# Schema: tenant/branch can never arrive from a model or a client
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "branch_id",
        "warehouse_id",
        "warehouse_ids",
        "workspace_id",
        "location_id",
        "user_id",
        "permission_codes",
        "surface",
        "currency",
    ],
)
def test_scope_fields_are_refused_in_the_query_schema(field):
    with pytest.raises(SchemaValidationError):
        ExactAttributeEngine.parse_query({"sizes": ["M"], field: str(uuid.uuid4())})


@pytest.mark.parametrize(
    "raw",
    [
        {"sizes": [""]},
        {"sizes": ["M"] * 21},
        {"colors": [42]},
        {"sku": "  "},
        {"price_min": "200", "price_max": "100"},
        {"price_min": -1},
        {"price_min": True},
        {"availability": "out_of_stock", "min_available": 1},
        {"limit": True},
        {"limit": 101},
        {"offset": -1},
        {"unknown_filter": "M"},
    ],
)
def test_malformed_queries_are_refused_not_silently_dropped(raw):
    with pytest.raises(SchemaValidationError):
        ExactAttributeEngine.parse_query(raw)


def test_query_normalisation_trims_dedupes_and_folds_digits():
    query = ExactAttributeEngine.parse_query(
        {"sizes": [" m ", "M", "٣٢"], "barcode": "6221 0000-1234", "price_max": 199.99}
    )
    assert query.sizes == ["m", "32"]
    assert query.barcode == "622100001234"
    assert str(query.price_max) == "199.99"


# ---------------------------------------------------------------------------
# Flag off = current paths, engine refuses
# ---------------------------------------------------------------------------


def test_flag_defaults_off():
    from app.core.config import Settings

    assert Settings.model_fields["product_exact_attributes_enabled"].default is False


async def test_flag_off_refuses_and_current_stock_path_still_answers(db, tenant_ctx, monkeypatch):
    monkeypatch.delenv("PRODUCT_EXACT_ATTRIBUTES_ENABLED", raising=False)
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "M"})

    with pytest.raises(ExactAttributesDisabled):
        await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"]})

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="M", limit=10)
    assert [r["variant_id"] for r in rows] == [str(variant.id)]


# ---------------------------------------------------------------------------
# Matched variant: size x colour on ONE row, title never vouches
# ---------------------------------------------------------------------------


async def test_size_and_colour_must_meet_on_the_same_variant(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id, title="قميص بيج")
    beige_large = await _variant(
        db, tenant_ctx.tenant_id, product.id, options={"size": "L", "color": "بيج"}
    )
    grey_medium = await _variant(
        db, tenant_ctx.tenant_id, product.id, options={"size": "M", "color": "رمادي"}
    )

    crossed = await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"], "colors": ["بيج"]})
    assert crossed.total == 0
    assert crossed.items == ()

    # The title says beige; the grey M variant must not inherit that.
    beige = await _search(db, tenant_ctx.tenant_id, {"colors": ["beige"]})
    assert [i.variant_id for i in beige.items] == [beige_large.id]
    assert grey_medium.id not in {i.variant_id for i in beige.items}
    reason = {r.attribute: r for r in beige.items[0].reasons}["color"]
    assert reason.matched and reason.actual == "بيج" and reason.wanted == ["beige"]


async def test_arabic_axis_keys_and_spellings_match_exactly(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(
        db, tenant_ctx.tenant_id, product.id, options={"مقاس": "XL", "لون": "أحمر"}
    )
    await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "XLL", "color": "أحمر"})

    page = await _search(db, tenant_ctx.tenant_id, {"sizes": [" xl "], "colors": ["احمر"]})
    assert [i.variant_id for i in page.items] == [variant.id]
    assert page.items[0].size == "XL" and page.items[0].color == "أحمر"

    numeric = await _variant(
        db, tenant_ctx.tenant_id, product.id, options={"size": "٣٢", "color": "أزرق"}
    )
    by_ascii = await _search(db, tenant_ctx.tenant_id, {"sizes": ["32"]})
    assert [i.variant_id for i in by_ascii.items] == [numeric.id]


async def test_material_and_season_are_exact_labels_with_reasons(db, tenant_ctx, exact_on):
    cotton = await _product(db, tenant_ctx.tenant_id, season="SS26", material="قطن")
    linen = await _product(db, tenant_ctx.tenant_id, season="AW26", material="كتان")
    wanted = await _variant(db, tenant_ctx.tenant_id, cotton.id, options={"size": "M"})
    await _variant(db, tenant_ctx.tenant_id, linen.id, options={"size": "M"})

    page = await _search(
        db, tenant_ctx.tenant_id, {"materials": [" قطن "], "seasons": ["ss26"]}
    )
    assert [i.variant_id for i in page.items] == [wanted.id]
    reasons = {r.attribute: r for r in page.items[0].reasons}
    assert reasons["material"].actual == "قطن" and reasons["material"].matched
    assert reasons["season"].actual == "SS26" and reasons["season"].matched

    assert (await _search(db, tenant_ctx.tenant_id, {"materials": ["قطنية"]})).total == 0


# ---------------------------------------------------------------------------
# Price: boundaries judge the effective (tier) price, hydrated fresh
# ---------------------------------------------------------------------------


async def test_price_boundaries_are_inclusive_and_use_the_tier_price(db, tenant_ctx, exact_on):
    from app.core.tenancy import resolve_tenant_currency

    currency = await resolve_tenant_currency(db, tenant_ctx.tenant_id)
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, price="500.00")
    # The till charges 300 (qty-1 tier); the base 500 must not decide.
    await CatalogService.set_variant_price(db, tenant_ctx.tenant_id, variant.id, "300.00")
    other_currency = "SAR" if currency != "SAR" else "EGP"
    db.add(
        ProductPrice(
            tenant_id=tenant_ctx.tenant_id,
            variant_id=variant.id,
            currency=other_currency,
            unit_price=Decimal("10.00"),
            min_quantity=1,
        )
    )
    await db.flush()

    inside = await _search(
        db, tenant_ctx.tenant_id, {"price_min": "300", "price_max": "300"}, currency=currency
    )
    assert [i.variant_id for i in inside.items] == [variant.id]
    assert inside.items[0].price == "300.00"

    assert (
        await _search(db, tenant_ctx.tenant_id, {"price_max": "299.99"}, currency=currency)
    ).total == 0
    assert (
        await _search(db, tenant_ctx.tenant_id, {"price_min": "300.01"}, currency=currency)
    ).total == 0


async def test_hydration_is_fresh_after_price_and_stock_change(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, price="100.00")
    warehouse = await _warehouse(db, tenant_ctx.tenant_id)
    balance = await _balance(db, tenant_ctx.tenant_id, variant.id, warehouse.id, on_hand=2)

    first = await ExactAttributeEngine.hydrate(
        db, _scope(tenant_ctx.tenant_id), [variant.id]
    )
    assert first[0].price == "100.00" and first[0].available == 2

    variant.price = Decimal("120.00")
    balance.on_hand = 0
    await db.flush()

    second = await ExactAttributeEngine.hydrate(
        db, _scope(tenant_ctx.tenant_id), [variant.id]
    )
    assert second[0].price == "120.00"
    assert second[0].available == 0 and second[0].availability == "out_of_stock"


# ---------------------------------------------------------------------------
# Stock: branch scope, quarantined/reserved, untracked != out
# ---------------------------------------------------------------------------


async def test_branch_stock_never_borrows_from_another_branch(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "M"})
    branch_a = await _warehouse(db, tenant_ctx.tenant_id)
    branch_b = await _warehouse(db, tenant_ctx.tenant_id)
    # A: 5 on hand but all held for inspection. B: 3 sellable, 1 reserved.
    await _balance(
        db, tenant_ctx.tenant_id, variant.id, branch_a.id, on_hand=5, quarantined=5
    )
    await _balance(
        db, tenant_ctx.tenant_id, variant.id, branch_b.id, on_hand=4, reserved=1
    )

    in_a = await _search(
        db,
        tenant_ctx.tenant_id,
        {"availability": "in_stock"},
        warehouse_ids=(branch_a.id,),
    )
    assert in_a.total == 0

    in_b = await _search(
        db,
        tenant_ctx.tenant_id,
        {"availability": "in_stock", "min_available": 3},
        warehouse_ids=(branch_b.id,),
    )
    assert [i.variant_id for i in in_b.items] == [variant.id]
    assert in_b.items[0].available == 3
    assert in_b.items[0].branch_ids_with_stock == (branch_b.id,)

    everywhere = await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"]})
    assert everywhere.items[0].available == 3
    assert everywhere.items[0].on_hand == 9
    assert everywhere.items[0].quarantined == 5


async def test_oversold_branch_does_not_eat_another_branch(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id)
    branch_a = await _warehouse(db, tenant_ctx.tenant_id)
    branch_b = await _warehouse(db, tenant_ctx.tenant_id)
    await _balance(db, tenant_ctx.tenant_id, variant.id, branch_a.id, on_hand=1, reserved=5)
    await _balance(db, tenant_ctx.tenant_id, variant.id, branch_b.id, on_hand=2)

    page = await _search(db, tenant_ctx.tenant_id, {"availability": "in_stock"})
    assert page.items[0].available == 2


async def test_untracked_is_unknown_never_out_of_stock(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    untracked = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "S"})
    tracked_zero = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "M"})
    warehouse = await _warehouse(db, tenant_ctx.tenant_id)
    await _balance(db, tenant_ctx.tenant_id, tracked_zero.id, warehouse.id, on_hand=0)

    out = await _search(db, tenant_ctx.tenant_id, {"availability": "out_of_stock"})
    assert [i.variant_id for i in out.items] == [tracked_zero.id]

    hydrated = await ExactAttributeEngine.hydrate(
        db, _scope(tenant_ctx.tenant_id), [untracked.id]
    )
    assert hydrated[0].availability == "unknown" and hydrated[0].tracked is False


# ---------------------------------------------------------------------------
# SKU / barcode: exact first, tax codes are not barcodes, codes must agree
# ---------------------------------------------------------------------------


async def test_sku_exact_match_outranks_separator_variant(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    separator_twin = await _variant(db, tenant_ctx.tenant_id, product.id, sku="EXACT001")
    exact = await _variant(db, tenant_ctx.tenant_id, product.id, sku="EXACT-001")

    page = await _search(db, tenant_ctx.tenant_id, {"sku": "exact-001"})
    assert [i.variant_id for i in page.items] == [exact.id, separator_twin.id]


async def test_barcode_resolves_one_variant_and_egs_is_not_a_barcode(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    scanned = await _variant(db, tenant_ctx.tenant_id, product.id)
    tax_only = await _variant(db, tenant_ctx.tenant_id, product.id)
    await CatalogService.add_identifier(
        db, tenant_ctx.tenant_id, scanned.id, "ean", "6221000012345"
    )
    db.add(
        ProductIdentifier(
            tenant_id=tenant_ctx.tenant_id, variant_id=tax_only.id, type="egs", value="EGS-999"
        )
    )
    await db.flush()

    page = await _search(db, tenant_ctx.tenant_id, {"barcode": "6221 0000 12345"})
    assert [i.variant_id for i in page.items] == [scanned.id]
    assert page.items[0].barcode == "6221000012345"

    assert (await _search(db, tenant_ctx.tenant_id, {"barcode": "EGS-999"})).total == 0

    # SKU of one variant + barcode of another: no variant satisfies both.
    crossed = await _search(
        db, tenant_ctx.tenant_id, {"sku": tax_only.sku, "barcode": "6221000012345"}
    )
    assert crossed.total == 0


# ---------------------------------------------------------------------------
# Tenant isolation, branch ownership, permissions, customer redaction
# ---------------------------------------------------------------------------


async def test_other_tenant_with_identical_codes_never_leaks(
    db, tenant_ctx, make_tenant, exact_on
):
    product = await _product(db, tenant_ctx.tenant_id)
    mine = await _variant(db, tenant_ctx.tenant_id, product.id, sku="SHARED-1")
    await CatalogService.add_identifier(db, tenant_ctx.tenant_id, mine.id, "ean", "6221000099999")
    my_warehouse = await _warehouse(db, tenant_ctx.tenant_id)
    await _balance(db, tenant_ctx.tenant_id, mine.id, my_warehouse.id, on_hand=1)

    other = await make_tenant(name="Other")
    await bind_tenant(db, other.id)
    other_product = await _product(db, other.id)
    theirs = await _variant(db, other.id, other_product.id, sku="SHARED-1")
    await CatalogService.add_identifier(db, other.id, theirs.id, "ean", "6221000099999")
    their_warehouse = await _warehouse(db, other.id)
    await _balance(db, other.id, theirs.id, their_warehouse.id, on_hand=99)
    await bind_tenant(db, tenant_ctx.tenant_id)

    by_sku = await _search(db, tenant_ctx.tenant_id, {"sku": "SHARED-1"})
    assert [i.variant_id for i in by_sku.items] == [mine.id]
    assert by_sku.items[0].available == 1

    by_barcode = await _search(db, tenant_ctx.tenant_id, {"barcode": "6221000099999"})
    assert [i.variant_id for i in by_barcode.items] == [mine.id]

    hydrated = await ExactAttributeEngine.hydrate(
        db, _scope(tenant_ctx.tenant_id), [theirs.id, mine.id]
    )
    assert [v.variant_id for v in hydrated] == [mine.id]

    with pytest.raises(NotFoundError):
        await ExactAttributeEngine.explain(
            db,
            _scope(tenant_ctx.tenant_id),
            ExactAttributeEngine.parse_query({}),
            theirs.id,
        )
    with pytest.raises(NotFoundError):
        await _search(
            db, tenant_ctx.tenant_id, {}, warehouse_ids=(their_warehouse.id,)
        )


async def test_permissions_gate_merchant_surfaces_and_customer_is_masked(
    db, tenant_ctx, exact_on
):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "M"})
    warehouse = await _warehouse(db, tenant_ctx.tenant_id)
    await _balance(db, tenant_ctx.tenant_id, variant.id, warehouse.id, on_hand=7)

    with pytest.raises(PermissionDeniedError):
        await _search(db, tenant_ctx.tenant_id, {}, permissions=())
    with pytest.raises(PermissionDeniedError):
        await _search(db, tenant_ctx.tenant_id, {}, warehouse_ids=())

    cashier = await _search(
        db, tenant_ctx.tenant_id, {}, surface="cashier", permissions=("orders:read",)
    )
    assert cashier.items[0].available == 7

    customer = await _search(
        db, tenant_ctx.tenant_id, {"sizes": ["M"]}, surface="customer", permissions=()
    )
    item = customer.items[0]
    assert item.availability == "in_stock"
    assert item.available is None and item.on_hand is None
    assert item.branch_ids_with_stock == ()
    availability_reason = {r.attribute: r for r in item.reasons}.get("availability")
    assert availability_reason is None  # not requested, not explained


async def test_archived_and_draft_are_not_answers_but_explain_themselves(
    db, tenant_ctx, exact_on
):
    archived = await _product(db, tenant_ctx.tenant_id, status="archived")
    archived_variant = await _variant(
        db, tenant_ctx.tenant_id, archived.id, options={"size": "M"}
    )
    draft = await _product(db, tenant_ctx.tenant_id, status="draft")
    await _variant(db, tenant_ctx.tenant_id, draft.id, options={"size": "M"})

    assert (await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"]})).total == 0
    assert (
        await _search(
            db, tenant_ctx.tenant_id, {"sizes": ["M"]}, surface="customer", permissions=()
        )
    ).total == 0

    explanation = await ExactAttributeEngine.explain(
        db,
        _scope(tenant_ctx.tenant_id),
        ExactAttributeEngine.parse_query({"sizes": ["M"]}),
        archived_variant.id,
    )
    assert explanation.matched is False
    reasons = {r.attribute: r for r in explanation.reasons}
    assert reasons["sellable"].matched is False
    assert reasons["size"].matched is True


# ---------------------------------------------------------------------------
# Explain parity, pagination, hydrate order, adapter, query budget
# ---------------------------------------------------------------------------


async def test_explain_agrees_with_search_membership(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id, material="قطن", season="SS26")
    variants = [
        await _variant(
            db,
            tenant_ctx.tenant_id,
            product.id,
            options={"size": size, "color": color},
            price=price,
        )
        for size, color, price in [
            ("M", "بيج", "100.00"),
            ("L", "بيج", "100.00"),
            ("M", "رمادي", "900.00"),
            ("M", "بيج", "900.00"),
        ]
    ]
    query = ExactAttributeEngine.parse_query(
        {"sizes": ["M"], "colors": ["بيج"], "price_max": "500", "materials": ["قطن"]}
    )
    page = await ExactAttributeEngine.search(db, _scope(tenant_ctx.tenant_id), query)
    members = {i.variant_id for i in page.items}
    assert members == {variants[0].id}
    for variant in variants:
        explanation = await ExactAttributeEngine.explain(
            db, _scope(tenant_ctx.tenant_id), query, variant.id
        )
        assert explanation.matched == (variant.id in members)
        if not explanation.matched:
            assert any(not r.matched for r in explanation.reasons)


async def test_pagination_reports_total_and_never_overlaps(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    for index in range(5):
        await _variant(
            db, tenant_ctx.tenant_id, product.id, options={"size": "M"}, sku=f"PAGE-{index}"
        )
    first = await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"], "limit": 2, "offset": 0})
    second = await _search(db, tenant_ctx.tenant_id, {"sizes": ["M"], "limit": 2, "offset": 2})
    assert first.total == second.total == 5
    assert first.has_more and second.has_more
    assert not ({i.variant_id for i in first.items} & {i.variant_id for i in second.items})


async def test_hydrate_preserves_order_dedupes_and_drops_inactive(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    first = await _variant(db, tenant_ctx.tenant_id, product.id)
    second = await _variant(db, tenant_ctx.tenant_id, product.id)
    inactive = await _variant(db, tenant_ctx.tenant_id, product.id)
    inactive.is_active = False
    await db.flush()

    hydrated = await ExactAttributeEngine.hydrate(
        db,
        _scope(tenant_ctx.tenant_id),
        [second.id, inactive.id, first.id, second.id],
    )
    assert [v.variant_id for v in hydrated] == [second.id, first.id]


async def test_adapter_takes_scope_from_context_not_arguments(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    variant = await _variant(db, tenant_ctx.tenant_id, product.id, options={"size": "M"})
    ctx = SimpleNamespace(
        tenant_id=tenant_ctx.tenant_id,
        permission_codes={"products:read"},
        currency="EGP",
    )
    page = await search_exact_attributes(db, ctx, "search", {"sizes": ["M"]})
    assert [i.variant_id for i in page.items] == [variant.id]

    with pytest.raises(SchemaValidationError):
        await search_exact_attributes(
            db, ctx, "search", {"sizes": ["M"], "tenant_id": str(uuid.uuid4())}
        )


async def test_search_statement_count_is_bounded_not_per_row(db, tenant_ctx, exact_on):
    product = await _product(db, tenant_ctx.tenant_id)
    warehouse = await _warehouse(db, tenant_ctx.tenant_id)
    variants = [
        ProductVariant(
            tenant_id=tenant_ctx.tenant_id,
            product_id=product.id,
            sku=f"BULK-{index:03d}",
            option_values={"size": "M", "color": "بيج"},
            price=Decimal("100.00"),
            is_active=True,
        )
        for index in range(60)
    ]
    db.add_all(variants)
    await db.flush()
    db.add_all(
        [
            InventoryBalance(
                tenant_id=tenant_ctx.tenant_id,
                variant_id=v.id,
                warehouse_id=warehouse.id,
                on_hand=1,
                reserved=0,
                quarantined=0,
            )
            for v in variants
        ]
    )
    await db.flush()

    statements: list[str] = []
    sync_engine = (await db.connection()).sync_connection

    def _count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(sync_engine, "before_cursor_execute", _count)
    try:
        page = await _search(
            db,
            tenant_ctx.tenant_id,
            {"sizes": ["M"], "colors": ["بيج"], "availability": "in_stock", "limit": 20},
            warehouse_ids=(warehouse.id,),
        )
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count)

    assert page.total == 60 and len(page.items) == 20
    # Warehouse validation + count + page + barcodes. No per-row hydration.
    assert len(statements) <= 5
