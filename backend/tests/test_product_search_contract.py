"""Contract tests: one product-search path for every surface.

Pure tests, no database: fake engines return the native shapes of the
exact-attribute engine and the BM25 ranker (duck-typed), and the contract
must merge, abstain and project them identically whoever asks.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

import pytest

from app.core.product_search_contract import (
    AbstainReason,
    Audience,
    MatchedVariant,
    ProductSearchFilters,
    ProductSearchHit,
    ProductSearchRequest,
    ProductSearchResult,
    SearchContext,
    SearchMode,
    Surface,
    UnifiedProductSearch,
    exact_query_kwargs,
    from_exact_hits,
    from_ranked_result,
    merge_exact_ranked,
    mode_from_settings,
    project_for_context,
    ranked_filter_kwargs,
    resolve_mode,
)

TENANT = uuid.uuid4()
P1, P2 = uuid.uuid4(), uuid.uuid4()
V1, V2, V3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def owner_ctx(*perms: str, surface: Surface = Surface.OWNER_ASSISTANT) -> SearchContext:
    return SearchContext(
        tenant_id=TENANT,
        surface=surface,
        audience=Audience.OWNER,
        permission_codes=frozenset(perms),
    )


def customer_ctx(**kw) -> SearchContext:
    return SearchContext(
        tenant_id=TENANT,
        surface=Surface.CUSTOMER_AGENT,
        audience=Audience.CUSTOMER,
        **kw,
    )


@dataclass
class FakeExactHit:
    product_id: uuid.UUID
    variant_id: uuid.UUID
    title: str
    sku: str | None = "SKU-1"
    option_values: dict = field(default_factory=lambda: {"color": "بيج", "size": "M"})
    price: Decimal = Decimal("499")
    available: int = 7
    exact_pin: bool = False
    matched: tuple = ("color", "size")


@dataclass
class FakeRankedHit:
    product_id: uuid.UUID
    title: str
    variant_id: uuid.UUID | None
    matched_sku: str | None = "SKU-1"
    option_values: dict = field(default_factory=lambda: {"color": "بيج", "size": "M"})
    price: Decimal | None = Decimal("499")
    available_stock: int | None = 7
    exact_match: bool = False
    bm25: float = 2.0
    coverage: float = 1.0
    rrf: float = 0.03


@dataclass
class FakeRankedResult:
    hits: list
    abstained: bool = False
    reason: str | None = None
    candidates_considered: int = 10
    truncated: bool = False


def run(coro):
    return asyncio.run(coro)


# --- Flags: both closed by default, unknown value raises -----------------------


def test_mode_resolution_defaults_closed():
    assert resolve_mode(bm25_setting="off", exact_enabled=False) is SearchMode.LEGACY
    assert resolve_mode(bm25_setting="on", exact_enabled=False) is SearchMode.RANKED
    assert resolve_mode(bm25_setting="off", exact_enabled=True) is SearchMode.EXACT
    assert resolve_mode(bm25_setting="on", exact_enabled=True) is SearchMode.EXACT_RANKED
    with pytest.raises(ValueError):
        resolve_mode(bm25_setting="yes", exact_enabled=False)


def test_mode_from_settings_missing_attrs_is_legacy():
    class Bare:
        pass

    assert mode_from_settings(Bare()) is SearchMode.LEGACY


def test_legacy_without_wiring_abstains_feature_disabled():
    svc = UnifiedProductSearch(mode=SearchMode.LEGACY)
    result = run(svc.search(owner_ctx("products:read"), ProductSearchRequest(query="قميص")))
    assert result.abstained and result.reason is AbstainReason.FEATURE_DISABLED


def test_legacy_path_is_used_when_flags_off():
    async def legacy(ctx, req):
        return ProductSearchResult(
            hits=(
                ProductSearchHit(
                    product_id=P1,
                    title="قميص",
                    matched_variant=MatchedVariant(V1, "SKU-1"),
                    price=Decimal("10"),
                    available=3,
                ),
            ),
            mode=SearchMode.LEGACY,
        )

    svc = UnifiedProductSearch(mode=SearchMode.LEGACY, legacy_search=legacy)
    result = run(
        svc.search(owner_ctx("products:read", "inventory:read"), ProductSearchRequest(query="قميص"))
    )
    assert not result.abstained and result.hits[0].available == 3


# --- Tenant / context safety -----------------------------------------------------


def test_request_has_no_tenant_field():
    assert "tenant_id" not in ProductSearchRequest.__dataclass_fields__
    assert "tenant" not in ProductSearchFilters.__dataclass_fields__


def test_customer_context_cannot_carry_permissions_or_owner_surface():
    with pytest.raises(ValueError):
        SearchContext(
            TENANT,
            Surface.CUSTOMER_AGENT,
            Audience.CUSTOMER,
            permission_codes=frozenset({"finance:read"}),
        )
    with pytest.raises(ValueError):
        SearchContext(TENANT, Surface.CATALOG, Audience.CUSTOMER)
    with pytest.raises(ValueError):
        SearchContext(TENANT, Surface.CUSTOMER_AGENT, Audience.OWNER)


def test_owner_without_search_permission_abstains():
    svc = UnifiedProductSearch(mode=SearchMode.EXACT, exact_engine=lambda c, r: _exact([]))
    result = run(svc.search(owner_ctx("orders:write"), ProductSearchRequest(query="x")))
    assert result.abstained and result.reason is AbstainReason.PERMISSION_DENIED


async def _exact(hits):
    return hits


# --- Filter translation refuses silent drops --------------------------------------


def test_both_engines_honour_the_full_filter_superset():
    # Integration: exact gained category/brand/text, the ranker gained
    # season/min-available/multi/status/SKU-barcode — single-engine
    # modes drop nothing and abstain on nothing expressible.
    exact = exact_query_kwargs(
        ProductSearchRequest(query="قميص", filters=ProductSearchFilters(category_id=P1))
    )
    assert exact["category_id"] == P1 and exact["text"] == "قميص"
    ranked = ranked_filter_kwargs(
        ProductSearchRequest(
            filters=ProductSearchFilters(season="صيفي", colors=("بيج", "أسود"), min_available=2)
        )
    )
    assert ranked["season"] == "صيفي"
    assert ranked["colors"] == ("بيج", "أسود")
    assert ranked["min_available"] == 2


def test_season_filter_reaches_ranked_engine_not_abstention():
    async def ranked(ctx, req):
        assert req.filters.season == "صيفي"
        return FakeRankedResult([FakeRankedHit(P1, "قميص", V1)])

    svc = UnifiedProductSearch(mode=SearchMode.RANKED, ranked_engine=ranked)
    result = run(
        svc.search(
            owner_ctx("products:read"),
            ProductSearchRequest(query="قميص", filters=ProductSearchFilters(season="صيفي")),
        )
    )
    assert not result.abstained


# --- Conversion, freshness, abstention reasons -------------------------------------


def test_ranked_abstention_reason_maps():
    result = from_ranked_result(FakeRankedResult([], abstained=True, reason="weak_scores"))
    assert result.abstained and result.reason is AbstainReason.WEAK_MATCH
    result = from_ranked_result(FakeRankedResult([], abstained=True, reason="empty_query"))
    assert result.reason is AbstainReason.EMPTY_QUERY


def test_unhydrated_hit_without_fresh_price_is_dropped():
    ranked = FakeRankedResult([FakeRankedHit(P1, "قميص", V1, price=None)])
    result = from_ranked_result(ranked)
    assert result.abstained
    assert result.reason is AbstainReason.NO_CANDIDATES_AFTER_FILTERS


def test_exact_dedups_to_matched_variant_per_product():
    result = from_exact_hits(
        [FakeExactHit(P1, V1, "قميص"), FakeExactHit(P1, V2, "قميص"), FakeExactHit(P2, V3, "بنطلون")]
    )
    assert [h.product_id for h in result.hits] == [P1, P2]
    assert result.hits[0].matched_variant.variant_id == V1


# --- Exact ∩ ranked: allowed set wins, fresh facts from exact row ------------------


def test_merge_drops_ranked_hit_outside_allowed_set():
    exact = [FakeExactHit(P1, V1, "قميص", price=Decimal("450"), available=2)]
    ranked = FakeRankedResult(
        [
            FakeRankedHit(P2, "قميص تاني", V3, price=Decimal("999")),
            FakeRankedHit(P1, "قميص", V1, price=Decimal("499")),
        ]
    )
    result = merge_exact_ranked(exact, ranked)
    assert [h.product_id for h in result.hits] == [P1]
    assert result.hits[0].price == Decimal("450")  # exact row's fresh price
    assert result.hits[0].available == 2


def test_merge_filter_only_query_uses_exact_result():
    exact = [FakeExactHit(P1, V1, "قميص")]
    ranked = FakeRankedResult([], abstained=True, reason="empty_query")
    result = merge_exact_ranked(exact, ranked)
    assert not result.abstained and result.hits[0].product_id == P1


def test_exact_ranked_service_short_circuits_empty_allowed_set():
    calls = []

    async def ranked(ctx, req):
        calls.append(1)
        return FakeRankedResult([FakeRankedHit(P1, "قميص", V1)])

    svc = UnifiedProductSearch(
        mode=SearchMode.EXACT_RANKED,
        exact_engine=lambda c, r: _exact([]),
        ranked_engine=ranked,
    )
    result = run(
        svc.search(
            owner_ctx("products:read"),
            ProductSearchRequest(
                query="قميص", filters=ProductSearchFilters(sizes=("M",), in_stock_only=True)
            ),
        )
    )
    assert result.abstained and result.reason is AbstainReason.NO_CANDIDATES_AFTER_FILTERS
    assert calls == []  # ranker never runs against an empty allowed set


# --- Audience projection: owner / cashier / customer --------------------------------


def _result_with_money() -> ProductSearchResult:
    return ProductSearchResult(
        hits=(
            ProductSearchHit(
                product_id=P1,
                title="قميص كتان",
                matched_variant=MatchedVariant(V1, "SKU-1", {"color": "بيج", "size": "M"}),
                price=Decimal("499"),
                available=7,
                cost=Decimal("210"),
                score=0.03,
                coverage=1.0,
            ),
        ),
        mode=SearchMode.EXACT_RANKED,
    )


def test_customer_never_gets_cost_sku_raw_stock_or_score():
    ctx = customer_ctx(show_prices=True, show_stock=True, show_out_of_stock=True)
    hit = project_for_context(_result_with_money(), ctx).hits[0]
    assert hit.price == Decimal("499")
    assert hit.available is None and hit.availability_band == "in_stock"
    assert hit.cost is None and hit.score is None and hit.coverage is None
    assert hit.matched_variant.sku is None
    assert hit.matched_variant.option_values["size"] == "M"  # matched variant survives


def test_customer_price_stock_hidden_when_shop_settings_off():
    hit = project_for_context(_result_with_money(), customer_ctx()).hits[0]
    assert hit.price is None and hit.availability_band is None


def test_customer_out_of_stock_dropped_unless_shop_shows_it():
    result = ProductSearchResult(
        hits=(
            ProductSearchHit(P1, "قميص", MatchedVariant(V1, "SKU-1"), Decimal("499"), available=0),
        ),
        mode=SearchMode.EXACT,
    )
    hidden = project_for_context(result, customer_ctx(show_prices=True, show_stock=True))
    assert hidden.abstained
    shown = project_for_context(
        result, customer_ctx(show_prices=True, show_stock=True, show_out_of_stock=True)
    )
    assert shown.hits[0].availability_band == "out_of_stock"


def test_cashier_gets_no_cost_and_stock_only_with_inventory_read():
    cashier = owner_ctx("products:read", surface=Surface.CASHIER)
    hit = project_for_context(_result_with_money(), cashier).hits[0]
    assert hit.cost is None and hit.available is None

    cashier_stock = owner_ctx("products:read", "inventory:read", surface=Surface.CASHIER)
    hit = project_for_context(_result_with_money(), cashier_stock).hits[0]
    assert hit.available == 7 and hit.cost is None  # stock yes, cost still no

    owner = owner_ctx("products:read", "inventory:read", "purchasing:read")
    hit = project_for_context(_result_with_money(), owner).hits[0]
    assert hit.cost == Decimal("210")


def test_customer_status_forced_active():
    seen = {}

    async def exact(ctx, req):
        seen["status"] = req.filters.status
        return [FakeExactHit(P1, V1, "قميص")]

    svc = UnifiedProductSearch(mode=SearchMode.EXACT, exact_engine=exact)
    run(
        svc.search(
            customer_ctx(show_prices=True),
            ProductSearchRequest(filters=ProductSearchFilters(status="draft")),
        )
    )
    assert seen["status"] == "active"


def test_paging_applies_after_projection():
    async def exact(ctx, req):
        return [FakeExactHit(P1, V1, "أ"), FakeExactHit(P2, V3, "ب")]

    svc = UnifiedProductSearch(mode=SearchMode.EXACT, exact_engine=exact)
    result = run(
        svc.search(
            owner_ctx("products:read", "inventory:read"),
            ProductSearchRequest(limit=1, offset=1),
        )
    )
    assert [h.product_id for h in result.hits] == [P2]


def test_staged_surfaces_default_global_search_only(monkeypatch):
    """Exact-first staging: a flag on must not move every surface at once."""
    from app.core.config import get_settings
    from app.core.product_search_contract import SearchMode, Surface
    from app.modules.catalog.services.product_search import current_mode, staged_surfaces

    get_settings.cache_clear()

    monkeypatch.setenv("PRODUCT_SEARCH_BM25", "off")
    monkeypatch.setenv("PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED", "true")
    monkeypatch.delenv("PRODUCT_SEARCH_SURFACES", raising=False)
    assert staged_surfaces() == frozenset({Surface.GLOBAL_SEARCH})
    assert current_mode(Surface.GLOBAL_SEARCH) is SearchMode.EXACT
    assert current_mode(Surface.OWNER_ASSISTANT) is SearchMode.LEGACY
    assert current_mode(Surface.CUSTOMER_AGENT) is SearchMode.LEGACY

    monkeypatch.setenv("PRODUCT_SEARCH_SURFACES", "global_search, owner_assistant, bogus")
    get_settings.cache_clear()
    assert current_mode(Surface.OWNER_ASSISTANT) is SearchMode.EXACT
    assert current_mode(Surface.CUSTOMER_AGENT) is SearchMode.LEGACY

    # env_ignore_empty: an empty value cannot stage nothing — the operator
    # stages nothing with a name that matches no surface.
    monkeypatch.setenv("PRODUCT_SEARCH_SURFACES", "none")
    get_settings.cache_clear()
    assert current_mode(Surface.GLOBAL_SEARCH) is SearchMode.LEGACY
    get_settings.cache_clear()


def test_staged_surfaces_unknown_entry_logs_once_and_surface_is_required(monkeypatch, caplog):
    """An unknown PRODUCT_SEARCH_SURFACES entry logs once per distinct
    value (not once per search), and the gate cannot be asked without a
    surface — forgetting it must not bypass the staging allowlist."""
    import logging

    from app.core.config import get_settings
    from app.modules.catalog.services import product_search
    from app.modules.catalog.services.product_search import current_mode, staged_surfaces

    monkeypatch.setenv("PRODUCT_SEARCH_SURFACES", "global_search,bogus-entry")
    get_settings.cache_clear()
    monkeypatch.setattr(product_search, "_STAGED_SURFACES_CACHE", None)
    with caplog.at_level(logging.ERROR, logger="app.modules.catalog.services.product_search"):
        staged_surfaces()
        staged_surfaces()
        staged_surfaces()
    assert caplog.text.count("bogus-entry") == 1
    with pytest.raises(TypeError):
        current_mode()  # type: ignore[call-arg]
    get_settings.cache_clear()
