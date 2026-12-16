"""SearchPort (spec §45): search abstraction — PostgreSQL FTS implementation.

The application layer depends on the port, never on a search engine.
When volume demands it, a Meilisearch/Typesense adapter implements the same
protocol and indexes are fed by the EventLog consumers.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import phone_search_candidates, phone_search_digits
from app.core.sql import arabic_regex, like_pattern

logger = logging.getLogger(__name__)


@dataclass
class SearchHit:
    entity_type: str
    entity_id: uuid.UUID
    title: str
    snippet: str | None = None
    rank: float = 0.0


class SearchPort(Protocol):
    async def search(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        *,
        entity_types: list[str] | None = None,
        limit: int = 20,
    ) -> list[SearchHit]: ...

    async def delete_from_index(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> int:
        """§131: remove a customer's data from the search index on deletion.

        For PostgresSearch the index is the customers/products table itself
        (soft-deleted rows are filtered by `deleted_at IS NULL`). For an
        external engine (Meilisearch/Typesense) this deletes the document
        from the engine's index. Returns the number of entries removed.
        """
        ...


def _unified_enabled() -> bool:
    """Either flag on AND global search staged → the unified contract arm."""
    from app.core.product_search_contract import Surface
    from app.modules.catalog.services.product_search import unified_search_enabled

    return unified_search_enabled(Surface.GLOBAL_SEARCH)


def _bm25_enabled() -> bool:
    """PRODUCT_SEARCH_BM25 gate; a bad value never 500s search.

    Only an explicit ``on`` enables the ranked arm. Anything else —
    ``off``, or a typo'd value an operator set — keeps the current
    search behaviour, with the misconfiguration logged loudly instead
    of raised into the request path.
    """
    from app.core.config import get_settings

    mode = str(get_settings().product_search_bm25).strip().lower()
    if mode == "on":
        return True
    if mode != "off":
        logger.error(
            "PRODUCT_SEARCH_BM25 must be 'off' or 'on', got %r; ranked arm stays off",
            mode,
        )
    return False


class PostgresSearch:
    """The §45 adapter that ships: a contains-match over the live tables.

    Tenant-scoped twice over — the RLS GUC and an explicit `tenant_id` filter —
    and the caller's term is data, never a pattern (`like_pattern` escapes the
    `%`/`_` it types and each statement declares the escape character).

    This is NOT full-text search, whatever the name suggests: no tsvector, no
    trigram index, no relevance ranking — customers come back alphabetical and
    products in heap order. The FTS half of §45 is an open gap, not this class.
    """

    async def search(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        *,
        entity_types: list[str] | None = None,
        limit: int = 20,
    ) -> list[SearchHit]:
        term = query.strip()
        if not term:
            return []
        pattern = like_pattern(term)
        wanted = set(entity_types or ("customer", "product"))
        hits: list[SearchHit] = []

        bind = getattr(session, "bind", None)
        dialect = getattr(bind, "dialect", None)
        dialect_name = getattr(dialect, "name", None)
        is_postgres = dialect_name == "postgresql"

        if "customer" in wanted:
            # Phones are stored canonical (+20…/+966…) and typed local
            # (010…/0512…): the raw term alone never substring-matches the
            # stored form. The same search normalisation every other
            # surface uses (contact_norm) supplies the forms to try.
            phone_patterns = {like_pattern(v) for v in phone_search_candidates(term)}
            if national := phone_search_digits(term):
                phone_patterns.add(like_pattern(national))
            phone_binds = {f"pq{i}": p for i, p in enumerate(sorted(phone_patterns))}
            phone_sql = "".join(rf" OR phone ILIKE :{name} ESCAPE '\'" for name in phone_binds)
            if is_postgres:
                sql = (
                    "SELECT id, name, email, phone FROM customers "
                    "WHERE tenant_id = :t AND deleted_at IS NULL AND ("
                    "search_ts @@ websearch_to_tsquery('simple', :raw_q) "
                    r"OR name ILIKE :q ESCAPE '\' OR email ILIKE :q ESCAPE '\'"
                    r" OR phone ILIKE :q ESCAPE '\'" + phone_sql + ") "
                    "ORDER BY ts_rank("
                    "search_ts, websearch_to_tsquery('simple', :raw_q)"
                    ") DESC, name LIMIT :limit"
                )
            else:
                sql = (
                    "SELECT id, name, email, phone FROM customers "
                    "WHERE tenant_id = :t AND deleted_at IS NULL AND ("
                    r"name ILIKE :q ESCAPE '\' OR email ILIKE :q ESCAPE '\'"
                    r" OR phone ILIKE :q ESCAPE '\'" + phone_sql + ") "
                    "ORDER BY name LIMIT :limit"
                )
            rows = (
                await session.execute(
                    text(sql),
                    {
                        "t": tenant_id,
                        "q": pattern,
                        "raw_q": term,
                        "limit": limit,
                        **phone_binds,
                    },
                )
            ).all()
            for r in rows:
                hits.append(
                    SearchHit(
                        entity_type="customer",
                        entity_id=r.id,
                        title=r.name,
                        snippet=r.email or r.phone,
                        rank=(
                            0.0
                            if term.lower() in r.name.lower()
                            else 1.0
                            if all(tok in r.name.lower() for tok in term.lower().split())
                            else 3.0
                        ),
                    )
                )

        if "product" in wanted and is_postgres and _unified_enabled():
            # Either search flag on: the unified contract (exact and/or
            # BM25+RRF) answers products. Both off (default) never
            # reaches here — the arm below is the current behaviour.
            # The route already authorised a tenant member; the snippet
            # carries only SKU/colour/size, never price/stock/cost.
            from app.core.product_search_contract import (
                Audience,
                ProductSearchRequest,
                SearchContext,
                Surface,
            )
            from app.modules.catalog.services.product_search import (
                search_products_unified,
            )

            result = await search_products_unified(
                session,
                SearchContext(
                    tenant_id=tenant_id,
                    surface=Surface.GLOBAL_SEARCH,
                    audience=Audience.OWNER,
                    permission_codes=frozenset({"products:read"}),
                ),
                ProductSearchRequest(query=term, limit=max(1, min(limit, 200))),
            )
            if result.abstained:
                logger.info(
                    "product search abstained: reason=%s candidates=%s mode=%s",
                    result.reason,
                    result.candidates_considered,
                    result.mode,
                )
            for i, hit in enumerate(result.hits):
                options = {
                    str(key).strip().lower(): value
                    for key, value in hit.matched_variant.option_values.items()
                }
                snippet = " · ".join(
                    str(part)
                    for part in (
                        hit.matched_variant.sku,
                        options.get("color")
                        or options.get("colour")
                        or options.get("اللون")
                        or options.get("لون"),
                        options.get("size") or options.get("المقاس") or options.get("مقاس"),
                    )
                    if part
                )
                tier = 0.0 if hit.exact_match else 0.5 if hit.partial_code_match else 1.0
                hits.append(
                    SearchHit(
                        entity_type="product",
                        entity_id=hit.product_id,
                        title=hit.title,
                        snippet=snippet or None,
                        rank=tier + i * 0.001,
                    )
                )
        elif "product" in wanted:
            # AND means ONE variant: «بيج M» must not match a product whose
            # beige variant is L and whose grey variant is M (each word
            # matched a different variant — the live OR failure). A word
            # some variant matches by colour/size/SKU/barcode is
            # variant-scoped (title cannot vouch for other variants, live13);
            # a word no variant matches (قميص) may match the title. The
            # snippet lists only variants satisfying EVERY word, so it is
            # the matched-only explanation, never any-token variants.
            tokens = term.split()
            token_binds = {f"pt{i}": arabic_regex(tok) for i, tok in enumerate(tokens)}

            def own(name: str, alias: str = "v") -> str:
                return (
                    f"(coalesce({alias}.sku, '') ~* :{name} "
                    f"OR EXISTS (SELECT 1 FROM jsonb_each_text("
                    f"coalesce({alias}.option_values, '{{}}'::jsonb)) ov "
                    f"WHERE ov.value ~* :{name}) OR EXISTS ("
                    "SELECT 1 FROM product_identifiers pi WHERE pi.tenant_id = :t "
                    f"AND pi.variant_id = {alias}.id AND pi.value ~* :{name}))"
                )

            def scoped(name: str) -> str:
                return (
                    "EXISTS (SELECT 1 FROM product_variants sv "
                    "WHERE sv.tenant_id = :t AND sv.product_id = p.id AND " + own(name, "sv") + ")"
                )

            def satisfied(name: str) -> str:
                return (
                    f"({own(name)} OR ((p.title ~* :{name} OR p.slug ~* :{name} "
                    f"OR coalesce(v.title, '') ~* :{name}) AND NOT {scoped(name)}))"
                )

            all_satisfied = " AND ".join(satisfied(n) for n in token_binds)
            any_own = " OR ".join(own(n) for n in token_binds)
            all_own = " AND ".join(own(n) for n in token_binds)
            title_all = " AND ".join(f"p.title ~* :{n}" for n in token_binds)
            if is_postgres:
                sql = (
                    "SELECT p.id, p.title, p.status, ("
                    "SELECT string_agg(DISTINCT trim(both ' ' from "
                    "concat_ws(' · ', v.sku, v.option_values->>'color', "
                    "v.option_values->>'اللون', v.option_values->>'size', "
                    "v.option_values->>'المقاس')), '، ') "
                    "FROM product_variants v WHERE v.tenant_id = :t "
                    f"AND v.product_id = p.id AND ({all_satisfied}) "
                    f"AND ({any_own})) AS snippet, "
                    "CASE WHEN p.title ~* :phrase THEN 0 "
                    f"WHEN ({title_all}) THEN 1 "
                    "WHEN EXISTS (SELECT 1 FROM product_variants v "
                    "WHERE v.tenant_id = :t AND v.product_id = p.id "
                    f"AND ({all_own})) THEN 2 ELSE 3 END AS rank "
                    "FROM products p "
                    "WHERE p.tenant_id = :t AND p.status = 'active' AND ("
                    "EXISTS (SELECT 1 FROM product_variants v "
                    "WHERE v.tenant_id = :t AND v.product_id = p.id "
                    f"AND ({all_satisfied})) "
                    "OR (NOT EXISTS (SELECT 1 FROM product_variants v "
                    "WHERE v.tenant_id = :t AND v.product_id = p.id) "
                    f"AND ({title_all}))) "
                    "ORDER BY rank, p.title LIMIT :limit"
                )
                token_binds["phrase"] = arabic_regex(term)
            else:
                sql = (
                    "SELECT p.id, p.title, p.status FROM products p "
                    "WHERE p.tenant_id = :t AND p.status = 'active' "
                    r"AND p.title ILIKE :q ESCAPE '\' LIMIT :limit"
                )
                token_binds = {}
            rows = (
                await session.execute(
                    text(sql),
                    {"t": tenant_id, "q": pattern, "limit": limit, **token_binds},
                )
            ).all()
            for r in rows:
                hits.append(
                    SearchHit(
                        entity_type="product",
                        entity_id=r.id,
                        title=r.title,
                        snippet=getattr(r, "snippet", None),
                        rank=float(getattr(r, "rank", 3)),
                    )
                )

        # Order by relevance, not by entity block: exact phrase, then all
        # words in the title/name, then one variant matching every word
        # (بيج M on the same variant), then title+variant mixes. Products
        # before customers only inside the same rank.
        hits.sort(key=lambda h: (h.rank, 0 if h.entity_type == "product" else 1, h.title.lower()))
        return hits[:limit]

    async def delete_from_index(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> int:
        """§131: for PostgresSearch the index IS the table. Soft-deleted rows
        are already filtered by `deleted_at IS NULL` in search(). This method
        is a no-op for the PG implementation — the tombstone set by the
        domain layer (step 1 of propagate_customer_deletion) already hides
        the row from search. For an external engine, this would delete the
        document from the engine's index.
        """
        return 0


def get_search() -> SearchPort:
    """Port accessor — swap for an external engine adapter later."""
    return PostgresSearch()
