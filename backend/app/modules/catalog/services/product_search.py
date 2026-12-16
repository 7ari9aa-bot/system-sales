"""Wiring: the one place the contract meets the two engines.

Every surface that has moved to the unified contract (global search,
owner assistant, customer agent) calls :func:`search_products_unified`
with its server-built ``SearchContext``; this module binds the exact
engine and the BM25/RRF ranker to the caller's session and derives the
mode from the two existing flags, both closed by default:

- ``PRODUCT_SEARCH_BM25=off`` + ``PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED=false``
  → ``LEGACY``: surfaces keep today's path byte-for-byte and never call
  here (``unified_search_enabled(surface)`` is their gate).
- One flag on → that engine alone, honouring the full filter superset.
- Both on → exact allowed-set ∩ ranked order, exact code pin first.
- ``PRODUCT_SEARCH_SURFACES`` (default ``global_search``) is the staged
  activation allowlist: a surface not named there stays LEGACY even with
  a flag on, so Exact can be measured on global search alone before the
  owner assistant or customer agent move.

A misspelled BM25 value fails safe to LEGACY with a loud log, matching
``app.core.search._bm25_enabled`` — a typo must never 500 search or
silently enable a new ranking. The exact flag already fails safe in
settings validation.

Catalogue page and cashier stock list have NOT moved (see
docs/PRODUCT_SEARCH_CONTRACT.md): the catalogue needs total-count +
sort + status=all semantics the contract does not carry, and the POS
stock view is a full variant listing with reorder levels, not a
search. Both still benefit from the shared Arabic vocabulary fixes in
``app.core.sql``.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import product_search_ranking as _ranking
from app.core.product_search_contract import (
    ProductSearchRequest,
    ProductSearchResult,
    SearchContext,
    SearchMode,
    Surface,
    UnifiedProductSearch,
    exact_query_kwargs,
    ranked_filter_kwargs,
    resolve_mode,
)
from app.core.product_search_ranking import ProductSearchFilters as RankedFilters
from app.modules.catalog.services import exact_attributes as _exact
from app.modules.catalog.services.exact_attributes import ExactAttributeQuery

logger = logging.getLogger(__name__)


# Single-entry parse cache: staged_surfaces() runs on every gated
# search (gate + unified call), and an unknown entry must log ONCE per
# distinct raw value, not once per search forever.
_STAGED_SURFACES_CACHE: tuple[str, frozenset[Surface]] | None = None


def staged_surfaces() -> frozenset[Surface]:
    """Surfaces allowed to leave legacy when a search flag is on.

    Parsed from PRODUCT_SEARCH_SURFACES (default global_search only).
    Unknown names are logged (once per distinct value) and ignored — a
    typo stages less, never more, and never 500s search.
    """
    global _STAGED_SURFACES_CACHE
    from app.core.config import get_settings

    raw = str(getattr(get_settings(), "product_search_surfaces", "global_search") or "")
    if _STAGED_SURFACES_CACHE is not None and _STAGED_SURFACES_CACHE[0] == raw:
        return _STAGED_SURFACES_CACHE[1]
    surfaces: set[Surface] = set()
    for name in raw.split(","):
        name = name.strip().lower()
        if not name:
            continue
        try:
            surfaces.add(Surface(name))
        except ValueError:
            logger.error("PRODUCT_SEARCH_SURFACES entry %r is not a surface; ignoring it", name)
    parsed = frozenset(surfaces)
    _STAGED_SURFACES_CACHE = (raw, parsed)
    return parsed


def current_mode(surface: Surface | str) -> SearchMode:
    """Mode from settings, fail-safe closed on a misspelled BM25 value.

    A surface outside the staged allowlist is LEGACY regardless of the
    flags. The surface is REQUIRED: a caller that forgets it must fail
    loudly at the call site, not silently bypass the staging allowlist
    and move every surface at once — the exact failure the allowlist
    exists to prevent. Call sites may pass the surface name as a string
    so they need no new import edge just to ask the gate.
    """
    from app.core.config import get_settings

    try:
        surface = Surface(surface)
    except ValueError:
        logger.error("unknown product search surface %r; staying legacy", surface)
        return SearchMode.LEGACY
    if surface not in staged_surfaces():
        return SearchMode.LEGACY
    settings = get_settings()
    try:
        return resolve_mode(
            bm25_setting=str(getattr(settings, "product_search_bm25", "off")).strip().lower(),
            exact_enabled=bool(getattr(settings, "product_search_exact_attributes_enabled", False)),
        )
    except ValueError:
        logger.error(
            "PRODUCT_SEARCH_BM25 must be 'off' or 'on', got %r; unified search stays legacy",
            getattr(settings, "product_search_bm25", None),
        )
        return SearchMode.LEGACY


def unified_search_enabled(surface: Surface | str) -> bool:
    """True when this surface should route through the contract at all."""
    return current_mode(surface) is not SearchMode.LEGACY


async def search_products_unified(
    session: AsyncSession,
    context: SearchContext,
    request: ProductSearchRequest,
) -> ProductSearchResult:
    """Contract search with both engines bound to ``session``.

    Tenant comes only from ``context`` (server-built); the engines
    receive it from there, never from the request or query text.
    """

    async def exact_engine(ctx: SearchContext, req: ProductSearchRequest):
        kwargs = exact_query_kwargs(req)
        # A code inside a phrase («عايز HERO-M لو سمحت») is an exact pin,
        # not free text: token-AND would demand «عايز» on the shelf too.
        from app.core.product_search_ranking import _query_codes

        if _query_codes(req.query):
            kwargs["phrase"] = req.query
            kwargs["text"] = None
        return await _exact.exact_attribute_search(
            session, ctx.tenant_id, ExactAttributeQuery(**kwargs)
        )

    async def ranked_engine(ctx: SearchContext, req: ProductSearchRequest):
        return await _ranking.search_products_ranked(
            session,
            ctx.tenant_id,
            req.query,
            filters=RankedFilters(**ranked_filter_kwargs(req)),
            limit=min(1000, max(200, (req.limit + req.offset) * 2)),
        )

    service = UnifiedProductSearch(
        mode=current_mode(context.surface),
        exact_engine=exact_engine,
        ranked_engine=ranked_engine,
    )
    return await service.search(context, request)
