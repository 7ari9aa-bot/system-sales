"""Adversarial product-search suite (integration branch).

The 42-xfail adversarial pass over the pre-integration engines, turned
into assertions on the merged contract: punctuation must never 500 a
tsquery or widen into the catalogue, identifier TYPE is part of a
code's identity (Exact@1), ال is stripped before synonym lookup,
material/season/brand/category recall by attribute, Egyptian
vocabulary, limit/validation/RRF abuse, warehouse + negative stock,
and tenant isolation across every surface that moved to the contract
(global search, owner assistant, customer agent) in every flag mode.

DB tests skip without a database and fail under REQUIRE_DB=1 (conftest);
xfail reports are exempt from that rewrite by design.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

import pytest

# --------------------------------------------------------------------- unit


def test_punctuation_only_is_not_a_query():
    from app.core.product_search_ranking import (
        ProductSearchFilters,
        RankingConfig,
        candidate_sql,
    )
    from app.core.sql import arabic_regex
    from app.modules.catalog.services.exact_attributes import ExactAttributeQuery

    _sql, binds = candidate_sql("!!!", ProductSearchFilters(), RankingConfig())
    assert binds["fts_q"] == ""  # to_tsquery never receives operators
    assert ":fts_q <> ''" in _sql
    for query in (
        ExactAttributeQuery(sku="!!!"),
        ExactAttributeQuery(barcode="؟؟؟"),
        ExactAttributeQuery(phrase="!!!"),
        ExactAttributeQuery(text="!!!"),
        ExactAttributeQuery(colors=("",)),
        ExactAttributeQuery(material="  "),
    ):
        with pytest.raises(ValueError):
            query.validate()
    # Punctuation in a term is data, never regex syntax.
    assert re.search(arabic_regex("100%_off"), "sale 100%_off", re.IGNORECASE)
    assert not re.search(arabic_regex("(a+)+"), "aaaa")


def test_article_stripped_before_synonyms():
    from app.core.product_search_ranking import canonical_term
    from app.core.sql import arabic_regex

    for typed, stored in (
        ("البيج", "بيج"),
        ("البيضاء", "أبيض"),
        ("الأحمر", "أحمر"),
        ("القميص", "قميص كتان"),
        ("والأسود", "أسود"),
        ("الشتوي", "شتاء"),
    ):
        assert re.search(arabic_regex(typed), stored), (typed, stored)
    assert canonical_term("البيضاء") == canonical_term("أبيض")
    assert canonical_term("الأبيض") == canonical_term("بيضا")
    assert canonical_term("البنطلون") == canonical_term("بناطيل")


def test_egyptian_vocabulary_canonical_and_regex():
    from app.core.product_search_ranking import canonical_term
    from app.core.sql import arabic_regex

    pairs = [
        ("تيشرت", "تيشيرت قطن"),
        ("بنطال", "بنطلون جينز"),
        ("جاكت", "جاكيت شتوي"),
        ("شنطة", "حقيبة جلد"),
        ("جزمة", "كوتشي رياضي"),
        ("جيبة", "تنورة صيفي"),
        ("ترنج", "ترينج رياضي"),
        ("رصاصي", "رمادي"),
        ("موف", "بنفسجي"),
        ("بينك", "وردي"),
        ("لبني", "سماوي"),
    ]
    for typed, stored in pairs:
        assert re.search(arabic_regex(typed), stored), (typed, stored)
        assert canonical_term(typed) == canonical_term(stored.split()[0]), (typed, stored)
    assert canonical_term("لارج") == "l"
    assert canonical_term("ميديم") == "m"


def test_limit_and_validation_abuse():
    from app.core.product_search_contract import (
        ProductSearchFilters as ContractFilters,
    )
    from app.core.product_search_contract import (
        ProductSearchRequest,
    )
    from app.core.product_search_ranking import (
        ProductSearchFilters,
        RankingConfig,
        rank_candidates,
    )
    from app.modules.catalog.services.exact_attributes import ExactAttributeQuery

    for bad in (0, -1, 1001, True):
        with pytest.raises(ValueError):
            ExactAttributeQuery(limit=bad).validate()
        with pytest.raises(ValueError):
            rank_candidates([], uuid.uuid4(), "قميص", limit=bad)
    with pytest.raises(ValueError):
        ProductSearchRequest(limit=0).validate()
    with pytest.raises(ValueError):
        ProductSearchRequest(limit=201).validate()
    with pytest.raises(ValueError):
        ProductSearchRequest(offset=-1).validate()
    with pytest.raises(ValueError):
        ProductSearchRequest(offset=10_000).validate()
    with pytest.raises(ValueError):
        ContractFilters(price_min=Decimal("-5")).validate()
    with pytest.raises(ValueError):
        ContractFilters(status="deleted").validate()
    with pytest.raises(ValueError):
        ContractFilters(sku=" ").validate()
    with pytest.raises(ValueError):
        ProductSearchFilters(min_price=Decimal("9"), max_price=Decimal("1")).validate()
    with pytest.raises(ValueError):
        ProductSearchFilters(min_available=-2).validate()
    with pytest.raises(ValueError):
        RankingConfig(rrf_k=-1).validate()
    with pytest.raises(ValueError):
        RankingConfig(weight_bm25=-0.5).validate()
    with pytest.raises(ValueError):
        RankingConfig(b=1.5).validate()


def test_rrf_duplicate_votes_do_not_inflate():
    from app.modules.catalog.services.exact_attributes import (
        ExternalCandidate,
        merge_external_channels,
    )

    spammer, honest = uuid.uuid4(), uuid.uuid4()
    hits = merge_external_channels(
        [
            ExternalCandidate(variant_id=spammer, channel="image", rank=1),
            ExternalCandidate(variant_id=spammer, channel="image", rank=1),
            ExternalCandidate(variant_id=spammer, channel="image", rank=1),
            ExternalCandidate(variant_id=honest, channel="image", rank=2),
            ExternalCandidate(variant_id=honest, channel="text", rank=2),
        ]
    )
    # One vote per (variant, channel): two real channels beat repetition.
    assert hits[0].variant_id == honest
    with pytest.raises(ValueError):
        merge_external_channels([], rrf_k=-1)
    with pytest.raises(ValueError):
        merge_external_channels([], channel_weights={"image": -1.0})


def test_ranker_duplicate_candidate_rows_vote_once():
    from app.core.product_search_ranking import Candidate, rank_candidates

    tenant = uuid.uuid4()
    pid, vid = uuid.uuid4(), uuid.uuid4()
    row = Candidate(
        product_id=pid,
        tenant_id=tenant,
        title="قميص كتان",
        variant_id=vid,
        sku="HERO-M",
        price=Decimal("450"),
        available_stock=3,
        fts_rank=0.9,
    )
    result = rank_candidates([row, row, row], tenant, "قميص كتان")
    assert not result.abstained
    assert result.candidates_considered == 1
    assert len(result.hits) == 1


# ----------------------------------------------------------------------- DB


async def _seed_shop(db, tenant_id):
    """Egyptian shop: attribute words live outside titles on purpose."""
    from app.modules.catalog.models import (
        Brand,
        Category,
        Product,
        ProductIdentifier,
        ProductVariant,
    )
    from app.modules.inventory.models import InventoryBalance, Warehouse

    brand = Brand(tenant_id=tenant_id, name="النيل")
    category = Category(tenant_id=tenant_id, name="قمصان")
    db.add_all([brand, category])
    await db.flush()

    def product(title, **kw):
        return Product(
            tenant_id=tenant_id,
            title=title,
            slug=f"s-{uuid.uuid4().hex[:10]}",
            status="active",
            **kw,
        )

    shirt = product(
        "قميص أبيض", material="كتان", season="صيفي", brand_id=brand.id, category_id=category.id
    )
    jeans = product("بنطلون أسود", material="دنيم", season="شتوي")
    tee = product("تيشيرت قطن", material="قطن", season="صيفي")
    bag = product("حقيبة جلد", material="جلد")
    shoe = product("حذاء رياضي")
    dress = product("فستان شيفون", material="شيفون", season="صيفي")
    db.add_all([shirt, jeans, tee, bag, shoe, dress])
    await db.flush()

    def variant(prod, sku, options, price="500"):
        return ProductVariant(
            tenant_id=tenant_id,
            product_id=prod.id,
            sku=sku,
            title=prod.title,
            option_values=options,
            price=Decimal(price),
            is_active=True,
        )

    hero_m = variant(shirt, "HERO-M", {"اللون": "بيج", "المقاس": "M"}, "650")
    hero_l = variant(shirt, "HERO-L", {"color": "أبيض", "size": "L"}, "650")
    jeans_32 = variant(jeans, "JN-32", {"color": "كحلي", "size": "32"}, "800")
    tee_red = variant(tee, "TS-RED-M", {"color": "أحمر", "size": "M"}, "300")
    bag_1 = variant(bag, "BAG-1", {"color": "بني"})
    shoe_42 = variant(shoe, "SHOE-42", {"color": "أبيض", "size": "42"})
    dress_s = variant(dress, "DR-PNK-S", {"color": "وردي", "size": "S"})
    db.add_all([hero_m, hero_l, jeans_32, tee_red, bag_1, shoe_42, dress_s])
    await db.flush()

    nasr = Warehouse(tenant_id=tenant_id, name="مدينة نصر", code=f"NSR{uuid.uuid4().hex[:6]}")
    maadi = Warehouse(tenant_id=tenant_id, name="المعادي", code=f"MDI{uuid.uuid4().hex[:6]}")
    db.add_all([nasr, maadi])
    await db.flush()

    db.add_all(
        [
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=nasr.id,
                variant_id=hero_m.id,
                on_hand=5,
                reserved=0,
                quarantined=0,
            ),
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=maadi.id,
                variant_id=hero_l.id,
                on_hand=2,
                reserved=0,
                quarantined=0,
            ),
            # Oversold: available is negative at Nasr, positive at Maadi,
            # negative in total. It exists; it is not in stock.
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=nasr.id,
                variant_id=jeans_32.id,
                on_hand=1,
                reserved=5,
                quarantined=0,
            ),
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=maadi.id,
                variant_id=jeans_32.id,
                on_hand=2,
                reserved=0,
                quarantined=0,
            ),
            InventoryBalance(
                tenant_id=tenant_id,
                warehouse_id=nasr.id,
                variant_id=tee_red.id,
                on_hand=0,
                reserved=0,
                quarantined=0,
            ),
            ProductIdentifier(
                tenant_id=tenant_id,
                variant_id=hero_m.id,
                type="barcode",
                value="6229998887776",
            ),
            # Same values, wrong types, other variants: never a pin.
            ProductIdentifier(
                tenant_id=tenant_id,
                variant_id=jeans_32.id,
                type="egs",
                value="6229998887776",
            ),
            ProductIdentifier(
                tenant_id=tenant_id,
                variant_id=jeans_32.id,
                type="external",
                value="HERO-M",
            ),
        ]
    )
    await db.flush()
    return locals()


async def test_identifier_type_is_part_of_the_code_exact_at_1(tenant_ctx):
    from app.modules.catalog.services.exact_attributes import (
        ExactAttributeQuery,
        exact_attribute_search,
    )

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    for query in (
        ExactAttributeQuery(barcode="6229998887776"),
        ExactAttributeQuery(phrase="باركود 6229998887776"),
        ExactAttributeQuery(sku="HERO-M"),
        ExactAttributeQuery(phrase="عايز HERO-M لو سمحت"),
    ):
        hits = await exact_attribute_search(db, tid, query)
        assert hits and hits[0].variant_id == shop["hero_m"].id, query
        assert hits[0].exact_pin is True
        assert shop["jeans_32"].id not in [h.variant_id for h in hits], query


async def test_attribute_recall_material_season_brand_category(tenant_ctx):
    from app.core.product_search_ranking import search_products_ranked
    from app.modules.catalog.services.exact_attributes import (
        ExactAttributeQuery,
        exact_attribute_search,
    )

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    # None of these words is in the shirt's title «قميص أبيض».
    for word in ("كتان", "كتانية", "صيفي", "النيل", "قمصان"):
        ranked = await search_products_ranked(db, tid, word)
        assert not ranked.abstained, (word, ranked.reason)
        assert shop["shirt"].id in [h.product_id for h in ranked.hits], word
        exact = await exact_attribute_search(db, tid, ExactAttributeQuery(text=word))
        assert shop["shirt"].id in [h.product_id for h in exact], word
    for query in (
        ExactAttributeQuery(material="كتان"),
        ExactAttributeQuery(season="صيفي"),
        ExactAttributeQuery(brand="النيل"),
        ExactAttributeQuery(category="قمصان"),
        ExactAttributeQuery(brand_id=shop["brand"].id),
        ExactAttributeQuery(category_id=shop["category"].id),
    ):
        hits = await exact_attribute_search(db, tid, query)
        assert shop["shirt"].id in [h.product_id for h in hits], query


async def test_egyptian_golden_queries_db(tenant_ctx):
    from app.core.product_search_ranking import search_products_ranked

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    golden = [
        ("تيشرت أحمر", "tee"),
        ("بنطال جينز", "jeans"),
        ("شنطة جلد", "bag"),
        ("جزمة رياضية", "shoe"),
        ("فستان بينك", "dress"),
        ("القميص الكتان البيج", "shirt"),
        ("قميص لارج", "shirt"),
    ]
    for query, expected in golden:
        result = await search_products_ranked(db, tid, query)
        assert not result.abstained, (query, result.reason)
        assert result.hits[0].product_id == shop[expected].id, query


async def test_punctuation_query_abstains_never_500(tenant_ctx):
    from app.core.product_search_ranking import search_products_ranked
    from app.core.search import PostgresSearch

    await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    for query in ("!!!", "؟؟؟", "...", "قميص !!!"):
        result = await search_products_ranked(db, tid, query)
        if query == "قميص !!!":
            assert not result.abstained
        else:
            assert result.abstained and result.reason == "empty_query"
    hits = await PostgresSearch().search(
        db,
        tid,
        "!!!",
        entity_types=["product"],
        permission_codes=frozenset({"products:read"}),
        allowed_channels=frozenset(),
    )
    assert hits == []


async def test_warehouse_and_negative_stock(tenant_ctx):
    from app.core.product_search_ranking import ProductSearchFilters, search_products_ranked
    from app.modules.catalog.services.exact_attributes import (
        ExactAttributeQuery,
        exact_attribute_search,
    )

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    nasr, maadi = shop["nasr"], shop["maadi"]

    # Unfiltered: the oversold variant exists with its fresh negative.
    hits = await exact_attribute_search(db, tid, ExactAttributeQuery(sku="JN-32"))
    assert hits[0].available == -2
    # In-stock is a SUM, not one positive branch row.
    hits = await exact_attribute_search(
        db, tid, ExactAttributeQuery(sku="JN-32", in_stock_only=True)
    )
    assert hits == []
    ranked = await search_products_ranked(
        db, tid, "بنطلون", filters=ProductSearchFilters(in_stock_only=True)
    )
    assert shop["jeans"].id not in [h.product_id for h in ranked.hits]
    # Named branch: stocked there (negative included), counted there only.
    hits = await exact_attribute_search(
        db, tid, ExactAttributeQuery(sku="JN-32", warehouse_ids=(maadi.id,))
    )
    assert hits[0].available == 2
    hits = await exact_attribute_search(
        db, tid, ExactAttributeQuery(sku="JN-32", warehouse_ids=(nasr.id,), in_stock_only=True)
    )
    assert hits == []
    # A branch with no balance row for the variant does not match it.
    hits = await exact_attribute_search(
        db, tid, ExactAttributeQuery(sku="HERO-M", warehouse_ids=(maadi.id,))
    )
    assert hits == []
    # min_available across named branches.
    hits = await exact_attribute_search(
        db, tid, ExactAttributeQuery(min_available=3, warehouse_ids=(nasr.id, maadi.id))
    )
    assert shop["hero_m"].id in [h.variant_id for h in hits]
    assert shop["jeans_32"].id not in [h.variant_id for h in hits]


async def test_ranked_honours_full_filter_superset(tenant_ctx):
    from app.core.product_search_ranking import ProductSearchFilters, search_products_ranked

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    result = await search_products_ranked(
        db,
        tid,
        "قميص",
        filters=ProductSearchFilters(
            season="صيفي",
            colors=("بيج", "أبيض"),
            sizes=("M", "L"),
            warehouse_ids=(shop["nasr"].id, shop["maadi"].id),
            min_available=1,
        ),
    )
    assert not result.abstained
    assert result.hits[0].product_id == shop["shirt"].id
    # SKU/barcode as filters pin the variant, type-checked.
    result = await search_products_ranked(
        db, tid, "قميص", filters=ProductSearchFilters(barcode="6229998887776")
    )
    assert [h.variant_id for h in result.hits] == [shop["hero_m"].id]
    result = await search_products_ranked(
        db, tid, "بنطلون", filters=ProductSearchFilters(sku="HERO-M")
    )
    assert result.abstained or shop["jeans"].id not in [h.product_id for h in result.hits]


async def test_unified_surfaces_all_modes_and_tenant_isolation(
    tenant_ctx, make_tenant, monkeypatch
):
    from app.core.config import get_settings
    from app.core.db import bind_tenant
    from app.core.product_search_contract import (
        Audience,
        ProductSearchRequest,
        SearchContext,
        Surface,
    )
    from app.core.search import PostgresSearch
    from app.modules.catalog.services.product_search import search_products_unified

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    settings = get_settings()
    modes = [
        ("off", True),  # exact only
        ("on", False),  # ranked only
        ("on", True),  # exact + ranked
    ]
    for bm25, exact in modes:
        monkeypatch.setattr(settings, "product_search_bm25", bm25)
        monkeypatch.setattr(settings, "product_search_exact_attributes_enabled", exact)
        ctx = SearchContext(
            tenant_id=tid,
            surface=Surface.GLOBAL_SEARCH,
            audience=Audience.OWNER,
            permission_codes=frozenset({"products:read", "inventory:read"}),
        )
        result = await search_products_unified(
            db, ctx, ProductSearchRequest(query="عايز HERO-M لو سمحت")
        )
        assert not result.abstained, (bm25, exact, result.reason)
        assert result.hits[0].matched_variant.variant_id == shop["hero_m"].id
        assert result.hits[0].exact_match is True
        hits = await PostgresSearch().search(
            db,
            tid,
            "قميص كتان",
            entity_types=["product"],
            permission_codes=frozenset({"products:read"}),
            allowed_channels=frozenset(),
        )
        assert hits and hits[0].entity_id == shop["shirt"].id, (bm25, exact)
        punct = await PostgresSearch().search(
            db,
            tid,
            "!!!",
            entity_types=["product"],
            permission_codes=frozenset({"products:read"}),
            allowed_channels=frozenset(),
        )
        assert punct == []

    # Another tenant sees none of it, in the strongest mode.
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}")
    await bind_tenant(db, other.id)
    ctx = SearchContext(
        tenant_id=other.id,
        surface=Surface.GLOBAL_SEARCH,
        audience=Audience.OWNER,
        permission_codes=frozenset({"products:read", "inventory:read"}),
    )
    for query in ("HERO-M", "6229998887776", "قميص كتان", "النيل"):
        result = await search_products_unified(db, ctx, ProductSearchRequest(query=query))
        assert result.abstained or not result.hits, query
    await bind_tenant(db, tid)


async def test_customer_and_owner_surfaces_unified(tenant_ctx, monkeypatch):
    from app.core.config import get_settings
    from app.modules.ai.agents.customer.tools.catalog import _search_catalog
    from app.modules.ai.agents.sales_intelligence import tools as si_tools

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id
    settings = get_settings()
    monkeypatch.setattr(settings, "product_search_bm25", "on")
    monkeypatch.setattr(settings, "product_search_exact_attributes_enabled", True)

    found = await _search_catalog(db, tid, query="تيشرت أحمر")
    assert found["results"], found
    assert found["results"][0]["product_id"] == str(shop["tee"].id)

    # Owner assistant: contract finds, legacy hydration answers.
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    with asking_with({"products:read", "purchasing:read"}):
        detail = await si_tools._si_product_detail(db, tid, query="قميص كتان", limit=5)
    assert detail["status"] == "ok", detail
    assert detail["matches"][0]["product_id"] == str(shop["shirt"].id)


async def test_customer_out_of_stock_setting_bites(tenant_ctx, monkeypatch):
    """show_stock on + show_out_of_stock off must hide empty variants,
    not every variant (the availability map has no on_hand key)."""
    from app.modules.ai.agents.customer.tools.catalog import _search_catalog
    from app.modules.settings.service import SettingsService

    shop = await _seed_shop(tenant_ctx.session, tenant_ctx.tenant_id)
    db, tid = tenant_ctx.session, tenant_ctx.tenant_id

    async def fake_value(self, key):
        return {
            "customer_agent.show_prices": True,
            "customer_agent.show_stock": True,
            "catalog.show_out_of_stock": False,
        }[key]

    monkeypatch.setattr(SettingsService, "value", fake_value)
    found = await _search_catalog(db, tid, query="تيشيرت")
    # The tee's only variant is empty: hidden, and nothing else crashes in.
    assert all(r["product_id"] != str(shop["tee"].id) for r in found["results"])
    found = await _search_catalog(db, tid, query="قميص")
    assert any(r["product_id"] == str(shop["shirt"].id) for r in found["results"])
