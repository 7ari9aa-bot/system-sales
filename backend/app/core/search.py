"""SearchPort (spec §45): search abstraction — PostgreSQL FTS implementation.

The application layer depends on the port, never on a search engine.
When volume demands it, a Meilisearch/Typesense adapter implements the same
protocol and indexes are fed by the EventLog consumers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import phone_search_candidates, phone_search_digits
from app.core.sql import arabic_regex, like_pattern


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
                    )
                )

        if "product" in wanted:
            # Every typed word must match somewhere — title/slug or a
            # variant's SKU/title/colour/size (option_values JSONB, e.g.
            # {"color": "بيج", "size": "M"}) or barcode — so the dashboard
            # search finds «قميص بيج» and «بيج» itself, not only products
            # whose title carries the colour. Title-only matching was the
            # live failure after the products page was fixed.
            token_binds = {f"pt{i}": arabic_regex(tok) for i, tok in enumerate(term.split())}
            token_sql = "".join(
                f" AND (p.title ~* :{name} OR p.slug ~* :{name} OR EXISTS ("
                "SELECT 1 FROM product_variants v WHERE v.tenant_id = :t "
                "AND v.product_id = p.id AND ("
                f"v.sku ~* :{name} OR v.title ~* :{name} "
                f"OR CAST(v.option_values AS TEXT) ~* :{name} OR EXISTS ("
                "SELECT 1 FROM product_identifiers pi WHERE pi.tenant_id = :t "
                f"AND pi.variant_id = v.id AND pi.value ~* :{name}))))"
                for name in token_binds
            )
            if is_postgres:
                # Snippet explains WHY it matched (the beige variant), so
                # «بيج» does not return a shirt whose title says white with
                # no visible reason.
                any_token = " OR ".join(
                    f"(v.sku ~* :{name} "
                    f"OR CAST(v.option_values AS TEXT) ~* :{name})"
                    for name in token_binds
                )
                sql = (
                    "SELECT p.id, p.title, p.status, ("
                    "SELECT string_agg(DISTINCT trim(both ' ' from "
                    "concat_ws(' · ', v.sku, v.option_values->>'color', "
                    "v.option_values->>'اللون', v.option_values->>'size', "
                    "v.option_values->>'المقاس')), '، ') "
                    "FROM product_variants v WHERE v.tenant_id = :t "
                    f"AND v.product_id = p.id AND ({any_token})) AS snippet "
                    "FROM products p "
                    "WHERE p.tenant_id = :t AND p.status = 'active'"
                    + token_sql
                    + " ORDER BY p.title LIMIT :limit"
                )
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
                hits.append(SearchHit(entity_type="product", entity_id=r.id, title=r.title, snippet=getattr(r, "snippet", None)))

        # Order by relevance, not by entity block: customers used to fill
        # the whole limit before products were appended, so «بيج» could
        # bury the products under customers and the count lied.
        tokens = term.lower().split()

        def relevance(hit: SearchHit) -> tuple:
            title = hit.title.lower()
            if term.lower() in title:
                rank = 0
            elif all(tok in title for tok in tokens):
                rank = 1
            else:
                rank = 2  # matched a variant colour/size/SKU only
            return (rank, 0 if hit.entity_type == "product" else 1, title)

        hits.sort(key=relevance)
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
