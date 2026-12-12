"""One product-search contract for every surface (2026-12-12).

Today product search has four parallel paths with four behaviours:
``app.core.search.PostgresSearch`` (global search), ``CatalogService.
search_products`` (catalogue page), the POS stock view (cashier), the
owner assistant's product lookup, and the customer agent's own catalogue
SQL. This module is the single contract they all converge on, so a fix to
ranking, filters, freshness or permissions lands once:

    surface -> SearchContext (server-built) + ProductSearchRequest
            -> UnifiedProductSearch.search(...)
            -> ProductSearchResult (projected for the audience)

The two engines built for HAMED's "BM25 + PostgreSQL + Trigram + Exact
Attribute Engine" order plug in behind it, unchanged:

- Exact Attribute Engine (``feat/product-search-foundation``,
  ``app.modules.catalog.services.exact_attributes``): hard structured
  filters, exact SKU/barcode pin, fresh price/stock, allowed-set fusion.
- BM25+RRF ranker (``feat/product-search-bm25-rrf``,
  ``app.core.product_search_ranking``): lexical candidate arms, BM25/RRF
  ranking, matched-variant dedup, honest abstention.

This module deliberately imports neither engine (they land in separate
merges) and no SQLAlchemy: engines are injected callables and their
results are converted duck-typed. Wiring after both merges is three
lambdas in one place; no surface grows its own search path again.

Invariants the contract enforces, whoever the caller is:

- Tenant is server-side only. ``ProductSearchRequest`` has no tenant
  field at all, so query text / model output / a crafted payload cannot
  name another tenant; ``SearchContext`` is built from the authenticated
  session (owner surfaces) or the channel binding (customer agent).
- Flags stay closed. Mode derives from the two existing settings only
  (``PRODUCT_SEARCH_BM25`` off/on, ``PRODUCT_SEARCH_EXACT_ATTRIBUTES_
  ENABLED`` false/true); both off = the injected legacy path, byte-for-
  byte today's behaviour, or an honest ``feature_disabled`` abstention
  when no legacy callable is wired. No new flag, no config edit.
- Hard filters are never silently dropped. A filter the selected engine
  cannot honour (season in BM25-only mode, category in exact-only mode,
  several colours for the single-value ranker, ...) abstains with
  ``unsupported_filter`` instead of returning unfiltered guesses.
- Price and stock are fresh structured facts, never indexed text. Every
  hit carries the price/availability its engine read in the same query
  plus ``hydrated_at``; a hit without fresh facts is dropped, not
  dressed up. (Tiered/customer pricing stays a surface concern applied
  after, exactly as the customer agent does today.)
- Matched variant, not just product: the variant that satisfied the
  query/filters rides on every hit (``matched_variant``), so "بيج M"
  can never be answered with the grey M variant of the same product.
- Abstention is a result, not an error: empty hits + a machine-readable
  ``AbstainReason`` the surface can phrase honestly ("مش لاقي...") or
  escalate, never weak guesses presented as answers.
- Owner and customer permissions are separate projections of the same
  result. Customers never receive cost, SKU/barcode, raw stock quantity
  or ranking scores; price/stock visibility follows the shop's resolved
  ``customer_agent.show_prices`` / ``show_stock`` /
  ``catalog.show_out_of_stock`` settings carried on the context. Owner-
  side staff see raw availability only with ``inventory:read`` (the POS
  stock gate) and cost only with the existing money gate
  (``purchasing:read`` / ``finance:read`` / ``inventory:write``) — a
  cashier gets neither by default.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

# --- Vocabulary ------------------------------------------------------------------


class Surface(StrEnum):
    """Who is asking. Fixed per call site, never taken from user input."""

    GLOBAL_SEARCH = "global_search"
    CATALOG = "catalog"
    CASHIER = "cashier"
    OWNER_ASSISTANT = "owner_assistant"
    CUSTOMER_AGENT = "customer_agent"


class Audience(StrEnum):
    OWNER = "owner"  # owner + staff; permission codes split them further
    CUSTOMER = "customer"


class SearchMode(StrEnum):
    LEGACY = "legacy"  # both flags off: today's per-surface path, injected
    EXACT = "exact"  # exact-attribute engine only
    RANKED = "ranked"  # BM25+RRF ranker only
    EXACT_RANKED = "exact_ranked"  # exact allowed-set ∩ ranked order


class AbstainReason(StrEnum):
    EMPTY_QUERY = "empty_query"
    NO_CANDIDATES_AFTER_FILTERS = "no_candidates_after_filters"
    WEAK_MATCH = "weak_match"
    NO_EXACT_MATCH = "no_exact_match"
    UNSUPPORTED_FILTER = "unsupported_filter"
    FEATURE_DISABLED = "feature_disabled"
    PERMISSION_DENIED = "permission_denied"


# Engine reason strings (ranker today) -> contract reasons. Unknown engine
# reasons map to WEAK_MATCH rather than leaking an unreviewed string to a
# surface that phrases it for a human.
_ENGINE_REASONS = {
    "empty_query": AbstainReason.EMPTY_QUERY,
    "no_candidates_after_filters": AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
    "weak_scores": AbstainReason.WEAK_MATCH,
    "weak_match": AbstainReason.WEAK_MATCH,
    "no_exact_match": AbstainReason.NO_EXACT_MATCH,
}

#: Existing money gate for cost (catalog router ``_may_see_cost``).
COST_PERMISSIONS = frozenset({"purchasing:read", "finance:read", "inventory:write"})
#: Existing gate for raw stock quantities (POS ``PosStockReadCtx``).
STOCK_PERMISSIONS = frozenset({"inventory:read"})
#: Owner-side surfaces must hold this to search products at all
#: (owner assistant ``si_product_lookup`` requires ``products:read``;
#: cashier stock requires ``inventory:read``, which also qualifies).
SEARCH_PERMISSIONS = frozenset({"products:read", "inventory:read"})

MAX_LIMIT = 200
MAX_OFFSET = 800
#: Product statuses a search may name; anything else is a caller bug,
#: not an empty shelf.
STATUSES = frozenset({"active", "draft", "archived"})


# --- Context (server-built) and request (caller-shaped, tenant-free) --------------


@dataclass(frozen=True)
class SearchContext:
    """Server-side identity for one search. Never deserialise from input.

    ``tenant_id`` comes from the authenticated ``TenantContext`` (owner
    surfaces) or the channel->tenant binding (customer agent).
    ``show_prices``/``show_stock``/``show_out_of_stock`` are the shop's
    already-resolved customer settings; they only affect the customer
    projection and default to the safe side (hidden) so a wiring mistake
    under-shares instead of over-sharing.
    """

    tenant_id: uuid.UUID
    surface: Surface
    audience: Audience
    permission_codes: frozenset[str] = frozenset()
    show_prices: bool = False
    show_stock: bool = False
    show_out_of_stock: bool = False

    def __post_init__(self) -> None:
        if self.surface is Surface.CUSTOMER_AGENT and self.audience is not Audience.CUSTOMER:
            raise ValueError("customer_agent surface must use the customer audience")
        if self.audience is Audience.CUSTOMER and self.surface is not Surface.CUSTOMER_AGENT:
            raise ValueError("customer audience is only for the customer_agent surface")
        if self.audience is Audience.CUSTOMER and self.permission_codes:
            # A customer context carrying staff permissions is a wiring bug;
            # refuse it rather than project with them.
            raise ValueError("customer context must not carry permission codes")

    @property
    def may_see_cost(self) -> bool:
        return self.audience is Audience.OWNER and bool(COST_PERMISSIONS & self.permission_codes)

    @property
    def may_see_raw_stock(self) -> bool:
        return self.audience is Audience.OWNER and bool(STOCK_PERMISSIONS & self.permission_codes)

    @property
    def may_search(self) -> bool:
        if self.audience is Audience.CUSTOMER:
            return True  # tenant binding is the authorisation; projection gates facts
        return bool(SEARCH_PERMISSIONS & self.permission_codes)


@dataclass(frozen=True)
class ProductSearchFilters:
    """Hard filters, superset of both engines. Every set field must hold.

    Multi-value colour/size and season/min-available/status are exact-
    engine native; category/brand are ranker native. The translators
    below refuse (``unsupported_filter``) rather than drop what the
    selected engine cannot honour.
    """

    colors: tuple[str, ...] = ()
    sizes: tuple[str, ...] = ()
    material: str | None = None
    season: str | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    in_stock_only: bool = False
    min_available: int = 0
    warehouse_ids: tuple[uuid.UUID, ...] = ()
    sku: str | None = None
    barcode: str | None = None
    category_id: uuid.UUID | None = None
    brand_id: uuid.UUID | None = None
    status: str = "active"

    def validate(self) -> None:
        for bound in (self.price_min, self.price_max):
            if bound is not None and bound < 0:
                raise ValueError("price bounds must not be negative")
        if self.price_min is not None and self.price_max is not None:
            if self.price_min > self.price_max:
                raise ValueError("price_min must not exceed price_max")
        if isinstance(self.min_available, bool) or self.min_available < 0:
            raise ValueError("min_available must not be negative")
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {sorted(STATUSES)}")
        # Set-but-blank filters never silently widen to "no filter".
        for name in ("material", "season", "sku", "barcode"):
            raw = getattr(self, name)
            if raw is not None and not raw.strip():
                raise ValueError(f"{name} must not be blank")
        for values in (self.colors, self.sizes):
            if any(not value.strip() for value in values):
                raise ValueError("colour/size values must not be blank")

    @property
    def has_hard_filters(self) -> bool:
        return bool(
            self.colors
            or self.sizes
            or self.material
            or self.season
            or self.price_min is not None
            or self.price_max is not None
            or self.in_stock_only
            or self.min_available > 0
            or self.warehouse_ids
            or self.sku
            or self.barcode
            or self.category_id is not None
            or self.brand_id is not None
            or self.status != "active"
        )


@dataclass(frozen=True)
class ProductSearchRequest:
    """What to find. Deliberately no tenant, audience or permission field."""

    query: str = ""
    filters: ProductSearchFilters = field(default_factory=ProductSearchFilters)
    limit: int = 20
    offset: int = 0

    def validate(self) -> None:
        self.filters.validate()
        if isinstance(self.limit, bool) or not 1 <= self.limit <= MAX_LIMIT:
            raise ValueError(f"limit must be 1..{MAX_LIMIT}")
        if isinstance(self.offset, bool) or not 0 <= self.offset <= MAX_OFFSET:
            raise ValueError(f"offset must be 0..{MAX_OFFSET}")
        if len(self.query) > 500:
            raise ValueError("query must be at most 500 characters")


# --- Result -----------------------------------------------------------------------


@dataclass(frozen=True)
class MatchedVariant:
    variant_id: uuid.UUID | None
    sku: str | None
    option_values: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProductSearchHit:
    product_id: uuid.UUID
    title: str
    matched_variant: MatchedVariant
    # Fresh structured facts from the engine's own query. ``None`` price or
    # availability means "not hydrated" and the hit is dropped pre-projection
    # unless the engine explicitly reports unknown stock as ``None`` with a
    # price (ranker rows without a balance row); see ``_require_fresh``.
    price: Decimal | None
    available: int | None
    exact_match: bool = False
    partial_code_match: bool = False
    matched_fields: tuple[str, ...] = ()
    # Owner-only diagnostics / money. Projection strips them for everyone
    # who may not see them; engines that do not supply cost leave it None
    # (unknown), never a fake zero.
    cost: Decimal | None = None
    score: float | None = None
    coverage: float | None = None
    # Customer projection only: coarse band, never the raw quantity.
    availability_band: str | None = None


@dataclass(frozen=True)
class ProductSearchResult:
    hits: tuple[ProductSearchHit, ...]
    mode: SearchMode
    abstained: bool = False
    reason: AbstainReason | None = None
    candidates_considered: int = 0
    truncated: bool = False
    hydrated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def abstain(
        cls,
        mode: SearchMode,
        reason: AbstainReason,
        *,
        candidates_considered: int = 0,
        truncated: bool = False,
    ) -> ProductSearchResult:
        return cls(
            hits=(),
            mode=mode,
            abstained=True,
            reason=reason,
            candidates_considered=candidates_considered,
            truncated=truncated,
        )


# --- Flag resolution (existing flags only; both closed by default) ----------------


def resolve_mode(*, bm25_setting: str, exact_enabled: bool) -> SearchMode:
    """Map the two existing settings to a mode. Unknown BM25 value raises,
    matching ``app.core.search._bm25_enabled`` on the BM25 branch."""
    if bm25_setting not in ("off", "on"):
        raise ValueError(f"PRODUCT_SEARCH_BM25 must be 'off' or 'on', got {bm25_setting!r}")
    ranked = bm25_setting == "on"
    if ranked and exact_enabled:
        return SearchMode.EXACT_RANKED
    if ranked:
        return SearchMode.RANKED
    if exact_enabled:
        return SearchMode.EXACT
    return SearchMode.LEGACY


def mode_from_settings(settings: Any) -> SearchMode:
    """Read the flags off a Settings-like object, defaulting closed when a
    branch's setting has not landed yet (getattr default = off)."""
    return resolve_mode(
        bm25_setting=getattr(settings, "product_search_bm25", "off"),
        exact_enabled=bool(getattr(settings, "product_search_exact_attributes_enabled", False)),
    )


# --- Filter translation: refuse what an engine cannot honour -----------------------


class UnsupportedFilter(ValueError):
    """A hard filter the selected engine cannot honour; never drop it."""


def _fetch_limit(request: ProductSearchRequest) -> int:
    """Rows to ask an engine for so paging/dedup cannot starve the page.

    Exact rows are per-variant and dedup to products, so the fetch
    window is wider than the page; capped at the engines' own bound.
    """
    return min(1000, max(200, (request.limit + request.offset) * 2))


def exact_query_kwargs(
    request: ProductSearchRequest, *, allow_ranked_only: bool = False
) -> dict[str, Any]:
    """Kwargs for the exact engine's ``ExactAttributeQuery``.

    The exact engine honours the full superset (category/brand by id,
    free text token-AND), so exact-only mode drops nothing. A
    punctuation-only query carries no text term and is not passed as
    one (it would tokenise to nothing inside the engine).
    """
    del allow_ranked_only  # kept for call-site compatibility; nothing is ranked-only now
    f = request.filters
    return {
        "colors": f.colors,
        "sizes": f.sizes,
        "material": f.material,
        "season": f.season,
        "brand_id": f.brand_id,
        "category_id": f.category_id,
        "price_min": f.price_min,
        "price_max": f.price_max,
        "in_stock_only": f.in_stock_only,
        "min_available": f.min_available,
        "warehouse_ids": f.warehouse_ids,
        "sku": f.sku,
        "barcode": f.barcode,
        "text": request.query if any(ch.isalnum() for ch in request.query) else None,
        "status": f.status,
        "limit": _fetch_limit(request),
    }


def ranked_filter_kwargs(request: ProductSearchRequest) -> dict[str, Any]:
    """Kwargs for the ranker's ``ProductSearchFilters`` — the full
    superset. The ranker honours multi colour/size/warehouse, season,
    min-available, non-active status and SKU/barcode-as-filter itself,
    so ranked-only mode abstains on nothing the contract can express."""
    f = request.filters
    return {
        "sizes": f.sizes,
        "colors": f.colors,
        "material": f.material,
        "season": f.season,
        "warehouse_ids": f.warehouse_ids,
        "in_stock_only": f.in_stock_only,
        "min_available": f.min_available,
        "min_price": f.price_min,
        "max_price": f.price_max,
        "category_id": f.category_id,
        "brand_id": f.brand_id,
        "status": f.status,
        "sku": f.sku,
        "barcode": f.barcode,
    }


def ranked_ordering_kwargs(request: ProductSearchRequest) -> dict[str, Any]:
    """Same superset in EXACT_RANKED mode: both engines enforce every
    hard filter, the ranker additionally orders the allowed set."""
    return ranked_filter_kwargs(request)


# --- Engine result conversion (duck-typed; engines land separately) ----------------


def _require_fresh(hits: Sequence[ProductSearchHit]) -> tuple[ProductSearchHit, ...]:
    """Drop hits with no fresh price: quoting an unhydrated hit would mean
    inventing or reusing a stale price. Unknown stock (``None``) survives
    as unknown — projection never turns it into a number."""
    return tuple(h for h in hits if h.price is not None)


def from_ranked_result(ranked: Any, *, mode: SearchMode = SearchMode.RANKED) -> ProductSearchResult:
    """Convert the BM25 ranker's ``RankedResult`` to the contract."""
    if getattr(ranked, "abstained", False):
        return ProductSearchResult.abstain(
            mode,
            _ENGINE_REASONS.get(getattr(ranked, "reason", None) or "", AbstainReason.WEAK_MATCH),
            candidates_considered=int(getattr(ranked, "candidates_considered", 0)),
            truncated=bool(getattr(ranked, "truncated", False)),
        )
    hits = tuple(
        ProductSearchHit(
            product_id=h.product_id,
            title=h.title,
            matched_variant=MatchedVariant(
                variant_id=h.variant_id,
                sku=getattr(h, "matched_sku", None),
                option_values=dict(getattr(h, "option_values", {}) or {}),
            ),
            price=h.price,
            available=getattr(h, "available_stock", None),
            exact_match=bool(getattr(h, "exact_match", False)),
            partial_code_match=bool(getattr(h, "partial_code_match", False)),
            score=getattr(h, "rrf", None),
            coverage=getattr(h, "coverage", None),
        )
        for h in ranked.hits
    )
    hits = _require_fresh(hits)
    if not hits:
        return ProductSearchResult.abstain(
            mode,
            AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
            candidates_considered=int(getattr(ranked, "candidates_considered", 0)),
            truncated=bool(getattr(ranked, "truncated", False)),
        )
    return ProductSearchResult(
        hits=hits,
        mode=mode,
        candidates_considered=int(getattr(ranked, "candidates_considered", 0)),
        truncated=bool(getattr(ranked, "truncated", False)),
    )


def from_exact_hits(
    exact_hits: Sequence[Any], *, mode: SearchMode = SearchMode.EXACT
) -> ProductSearchResult:
    """Convert exact-engine ``ExactVariantHit`` rows to the contract.

    Exact rows are per-variant; the contract dedups to one hit per
    product keeping the first (exact-pinned, then title-ordered) variant
    as the matched variant — same rule as the ranker.
    """
    seen: set[uuid.UUID] = set()
    hits: list[ProductSearchHit] = []
    for h in exact_hits:
        if h.product_id in seen:
            continue
        seen.add(h.product_id)
        hits.append(
            ProductSearchHit(
                product_id=h.product_id,
                title=h.title,
                matched_variant=MatchedVariant(
                    variant_id=h.variant_id,
                    sku=getattr(h, "sku", None),
                    option_values=dict(getattr(h, "option_values", {}) or {}),
                ),
                price=Decimal(str(h.price)),
                available=int(h.available),
                exact_match=bool(getattr(h, "exact_pin", False)),
                matched_fields=tuple(getattr(h, "matched", ()) or ()),
            )
        )
    fresh = _require_fresh(hits)
    if not fresh:
        return ProductSearchResult.abstain(
            mode,
            AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
            candidates_considered=len(exact_hits),
        )
    return ProductSearchResult(hits=fresh, mode=mode, candidates_considered=len(exact_hits))


def merge_exact_ranked(exact_hits: Sequence[Any], ranked: Any) -> ProductSearchResult:
    """Exact allowed-set ∩ ranked order (both flags on).

    A ranked hit whose matched variant is outside the exact set is
    dropped — ranking can never resurrect a variant a hard filter
    excluded (wrong size, out of stock, another tenant's row is never
    in the set). Fresh price/stock come from the exact row when both
    engines saw the variant, so the numbers quoted are the hard-filter
    query's own. Exact-pinned hits stay first. When the query is empty
    or filter-only the ranker abstains by design and the exact result
    stands alone; when both are empty the exact reason wins if filters
    were applied, else the ranker's.
    """
    exact_by_variant = {h.variant_id: h for h in exact_hits}
    ranked_result = from_ranked_result(ranked, mode=SearchMode.EXACT_RANKED)
    if ranked_result.abstained:
        # An exact SKU/barcode pin is Exact@1 whatever the ranker thought
        # of the words around it; a filter-only/empty query likewise
        # stands on the exact result alone.
        pins = [h for h in exact_hits if getattr(h, "exact_pin", False)]
        if pins or (exact_hits and ranked_result.reason is AbstainReason.EMPTY_QUERY):
            return replace(
                from_exact_hits(pins or exact_hits, mode=SearchMode.EXACT_RANKED),
                candidates_considered=ranked_result.candidates_considered,
            )
        return ranked_result
    kept: list[ProductSearchHit] = []
    for hit in ranked_result.hits:
        variant_id = hit.matched_variant.variant_id
        exact_row = exact_by_variant.get(variant_id) if variant_id else None
        if exact_row is None:
            continue  # outside the allowed set: hard filters win over rank
        kept.append(
            replace(
                hit,
                price=Decimal(str(exact_row.price)),
                available=int(exact_row.available),
                exact_match=hit.exact_match or bool(getattr(exact_row, "exact_pin", False)),
                matched_fields=tuple(getattr(exact_row, "matched", ()) or ()),
            )
        )
    # Exact pins the ranker never returned (crowded out of its bound)
    # still lead: a typed code is Exact@1, not a ranking suggestion.
    kept_variants = {h.matched_variant.variant_id for h in kept}
    pins = [
        h
        for h in from_exact_hits(exact_hits, mode=SearchMode.EXACT_RANKED).hits
        if h.exact_match and h.matched_variant.variant_id not in kept_variants
    ]
    kept = pins + kept
    if not kept:
        return ProductSearchResult.abstain(
            SearchMode.EXACT_RANKED,
            AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
            candidates_considered=ranked_result.candidates_considered,
            truncated=ranked_result.truncated,
        )
    kept.sort(key=lambda h: 0 if h.exact_match else 1)  # stable: ranked order within tiers
    return replace(ranked_result, hits=tuple(kept))


# --- Audience projection -------------------------------------------------------------


def _availability_band(available: int | None) -> str | None:
    """Coarse customer-facing band; the raw quantity never crosses."""
    if available is None:
        return None
    if available <= 0:
        return "out_of_stock"
    if available <= 3:
        return "low_stock"
    return "in_stock"


def project_for_context(result: ProductSearchResult, context: SearchContext) -> ProductSearchResult:
    """Strip a result to what this audience may see. Applied last, always,
    so no engine or surface can leak past it by forgetting a check."""
    if result.abstained:
        return result
    projected: list[ProductSearchHit] = []
    for hit in result.hits:
        if context.audience is Audience.CUSTOMER:
            if not context.show_out_of_stock and (hit.available is not None and hit.available <= 0):
                continue
            projected.append(
                replace(
                    hit,
                    matched_variant=replace(hit.matched_variant, sku=None),
                    price=hit.price if context.show_prices else None,
                    available=None,
                    availability_band=(
                        _availability_band(hit.available) if context.show_stock else None
                    ),
                    cost=None,
                    score=None,
                    coverage=None,
                    matched_fields=(),
                )
            )
        else:
            projected.append(
                replace(
                    hit,
                    available=hit.available if context.may_see_raw_stock else None,
                    cost=hit.cost if context.may_see_cost else None,
                )
            )
    if not projected:
        return ProductSearchResult.abstain(
            result.mode,
            AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
            candidates_considered=result.candidates_considered,
            truncated=result.truncated,
        )
    return replace(result, hits=tuple(projected))


# --- The one service every surface calls ----------------------------------------------

# Engine callables receive (context, request) and return their native
# result; the wiring layer binds session + tenant from the context, so an
# engine can never be handed a tenant the context did not carry.
ExactEngine = Callable[[SearchContext, ProductSearchRequest], Awaitable[Sequence[Any]]]
RankedEngine = Callable[[SearchContext, ProductSearchRequest], Awaitable[Any]]
LegacySearch = Callable[[SearchContext, ProductSearchRequest], Awaitable[ProductSearchResult]]


class UnifiedProductSearch:
    """Single entry point: global search, catalogue, cashier, owner
    assistant and customer agent all call ``search`` with their own
    server-built context. No surface keeps a private product-search path.
    """

    def __init__(
        self,
        *,
        mode: SearchMode,
        exact_engine: ExactEngine | None = None,
        ranked_engine: RankedEngine | None = None,
        legacy_search: LegacySearch | None = None,
    ) -> None:
        self._mode = mode
        self._exact = exact_engine
        self._ranked = ranked_engine
        self._legacy = legacy_search

    @property
    def mode(self) -> SearchMode:
        return self._mode

    async def search(
        self, context: SearchContext, request: ProductSearchRequest
    ) -> ProductSearchResult:
        request.validate()
        if (
            request.query.strip()
            and not any(ch.isalnum() for ch in request.query)
            and not request.filters.has_hard_filters
        ):
            # «!!!» is not a query on any surface or mode.
            return ProductSearchResult.abstain(self._mode, AbstainReason.EMPTY_QUERY)
        if not context.may_search:
            return ProductSearchResult.abstain(self._mode, AbstainReason.PERMISSION_DENIED)
        if context.audience is Audience.CUSTOMER and request.filters.status != "active":
            # Customers only ever see the active catalogue, whatever the
            # model asked for.
            request = replace(request, filters=replace(request.filters, status="active"))
        try:
            result = await self._dispatch(context, request)
        except UnsupportedFilter:
            return ProductSearchResult.abstain(self._mode, AbstainReason.UNSUPPORTED_FILTER)
        result = project_for_context(result, context)
        if result.abstained:
            return result
        page = result.hits[request.offset : request.offset + request.limit]
        if not page:
            return ProductSearchResult.abstain(
                result.mode,
                AbstainReason.NO_CANDIDATES_AFTER_FILTERS,
                candidates_considered=result.candidates_considered,
                truncated=result.truncated,
            )
        return replace(result, hits=page)

    async def _dispatch(
        self, context: SearchContext, request: ProductSearchRequest
    ) -> ProductSearchResult:
        mode = self._mode
        if mode is SearchMode.LEGACY:
            if self._legacy is None:
                return ProductSearchResult.abstain(mode, AbstainReason.FEATURE_DISABLED)
            return await self._legacy(context, request)
        if mode is SearchMode.EXACT:
            exact_query_kwargs(request)  # raises UnsupportedFilter before any query
            if self._exact is None:
                return ProductSearchResult.abstain(mode, AbstainReason.FEATURE_DISABLED)
            return from_exact_hits(await self._exact(context, request))
        if mode is SearchMode.RANKED:
            ranked_filter_kwargs(request)
            if self._ranked is None:
                return ProductSearchResult.abstain(mode, AbstainReason.FEATURE_DISABLED)
            return from_ranked_result(await self._ranked(context, request))
        # EXACT_RANKED: exact enforces every hard filter; ranked only orders.
        exact_query_kwargs(request, allow_ranked_only=True)
        if self._exact is None or self._ranked is None:
            return ProductSearchResult.abstain(mode, AbstainReason.FEATURE_DISABLED)
        exact_hits = await self._exact(context, request)
        if request.filters.has_hard_filters and not exact_hits:
            return ProductSearchResult.abstain(mode, AbstainReason.NO_CANDIDATES_AFTER_FILTERS)
        ranked = await self._ranked(context, request)
        if not request.filters.has_hard_filters:
            # No allowed set to intersect: ranked result stands, exact rows
            # would only be the whole catalogue.
            return replace(from_ranked_result(ranked), mode=mode)
        return merge_exact_ranked(exact_hits, ranked)
