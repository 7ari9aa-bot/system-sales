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

from app.core.contact_norm import email_candidates, phone_search_candidates, phone_search_digits
from app.core.sql import (
    arabic_name_regex,
    arabic_regex,
    like_pattern,
    meaningful_tokens,
    normalize_digits,
)

logger = logging.getLogger(__name__)


@dataclass
class SearchHit:
    entity_type: str
    entity_id: uuid.UUID
    title: str
    snippet: str | None = None
    rank: float = 0.0
    #: Per-group mode only: more hits exist in this hit's group than the
    #: group cap returned. The arm fetched cap+1 rows to know, so a group
    #: that exactly fills the cap is complete and never claims «أول N».
    group_truncated: bool = False


#: The read permission each searchable entity's own screen requires. A
#: caller without it never sees that entity in search either — search is
#: a window onto the same records, not a side door around RBAC. (Before
#: this map existed, /search answered customers and products to ANY
#: tenant member, including the billing-only role.)
ENTITY_PERMISSIONS = {
    "product": "products:read",
    "customer": "customers:read",
    "order": "orders:read",
    "conversation": "conversations:read",
}

#: Stable group order for the palette (products first: the shelf is what
#: a shop searches most), used only to break rank ties.
_ENTITY_ORDER = {"product": 0, "customer": 1, "order": 2, "conversation": 3}


class SearchPort(Protocol):
    async def search(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        *,
        entity_types: list[str] | None = None,
        limit: int = 20,
        permission_codes: frozenset[str],
        allowed_channels: frozenset[str] | None,
        per_group: int | None = None,
    ) -> list[SearchHit]:
        """Search the caller's window onto the tenant's records.

        ``permission_codes`` is required and has no default: the old
        ``None`` meant "every group, PII included", so a caller that
        forgot it silently searched as an owner. ``allowed_channels``
        is the per-user channel visibility the inbox enforces (None =
        every channel, owner/manager; a set = only those providers;
        empty = no conversation is visible) — the caller resolves it
        (``platform.services.channel_access.allowed_providers``) because
        core must not import platform.
        """
        ...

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
        permission_codes: frozenset[str],
        allowed_channels: frozenset[str] | None,
        per_group: int | None = None,
    ) -> list[SearchHit]:
        term = query.strip()
        # Punctuation/tashkeel-only terms («--», a stray diacritic) clean
        # down to an empty regex, and an empty regex matches every row:
        # they search nothing. The token cap bounds the SQL any term can
        # make an arm build (see meaningful_tokens).
        tokens = meaningful_tokens(term)
        if not tokens:
            return []
        pattern = like_pattern(term)
        # entity_types=[] is a real answer (no group entitled/permitted),
        # never "all of them": only None means every group.
        wanted = {
            kind
            for kind in set(ENTITY_PERMISSIONS if entity_types is None else entity_types)
            if ENTITY_PERMISSIONS.get(kind) in permission_codes
        }
        # per_group caps EACH entity group (the palette discloses a
        # truncated group as "first N — narrow the search"); without
        # it, `limit` caps the merged list exactly as before. Arms
        # fetch one row past the cap so truncation is known, not
        # guessed from a full group.
        group_limit = per_group if per_group is not None else limit
        fetch_limit = group_limit + 1 if per_group is not None else group_limit
        reveal_pii = "pii:read" in permission_codes
        hits: list[SearchHit] = []

        def arm(rows: list) -> tuple[list, bool]:
            truncated = per_group is not None and len(rows) > group_limit
            return (rows[:group_limit] if truncated else rows), truncated

        bind = getattr(session, "bind", None)
        dialect = getattr(bind, "dialect", None)
        dialect_name = getattr(dialect, "name", None)
        is_postgres = dialect_name == "postgresql"

        if "customer" in wanted:
            # Phones are stored canonical (+20…/+966…) and typed local
            # (010…/0512…): the raw term alone never substring-matches the
            # stored form. The same search normalisation every other
            # surface uses (contact_norm) supplies the forms to try.
            # §146: substring contact matching is pii:read work — without
            # it this arm was a probing oracle for the redacted phone/
            # email (type fragments, watch who appears). A non-PII caller
            # matches contacts EXACTLY (the full number/address they were
            # handed) and names by substring, exactly as the customers
            # list now does.
            contact_binds: dict[str, str] = {}
            if reveal_pii:
                phone_patterns = {like_pattern(v) for v in phone_search_candidates(term)}
                if national := phone_search_digits(term):
                    phone_patterns.add(like_pattern(national))
                contact_binds = {f"pq{i}": p for i, p in enumerate(sorted(phone_patterns))}
                contact_sql = r" OR email ILIKE :q ESCAPE '\'" + "".join(
                    rf" OR phone ILIKE :{name} ESCAPE '\'" for name in contact_binds
                )
            else:
                exact = phone_search_candidates(term)
                contact_binds = {f"pq{i}": v for i, v in enumerate(exact)}
                contact_sql = "".join(f" OR phone = :{name}" for name in contact_binds)
                emails = email_candidates(term)
                email_binds = {f"eq{i}": v.lower() for i, v in enumerate(emails)}
                contact_binds.update(email_binds)
                contact_sql += "".join(f" OR lower(email) = :{name}" for name in email_binds)
            # A person's name matches spelling variants only
            # (arabic_name_regex): the product widening turned «محمود»
            # into «محمد» through the skeleton and «حقيبة» into «شنطة»
            # through synonyms. Tokenized AND, so «سارة خالد» finds
            # «سارة محمد خالد». Merged-away duplicates never surface:
            # their record lives on the survivor, and the dead row is
            # a destination that no longer opens.
            if is_postgres:
                name_binds = {f"nt{i}": arabic_name_regex(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(f"name ~* :{name}" for name in name_binds)
                # search_ts carries email/phone tokens: without pii:read
                # the FTS arm reads the NAME vector only, or a token of
                # the address would confirm the row the snippet hides.
                fts_sql = (
                    "search_ts @@ websearch_to_tsquery('simple', :raw_q) "
                    if reveal_pii
                    else "to_tsvector('simple', coalesce(name, '')) "
                    "@@ websearch_to_tsquery('simple', :raw_q) "
                )
                rank_sql = (
                    "search_ts" if reveal_pii else "to_tsvector('simple', coalesce(name, ''))"
                )
                sql = (
                    "SELECT id, name, email, phone FROM customers "
                    "WHERE tenant_id = :t AND deleted_at IS NULL "
                    "AND merged_into_customer_id IS NULL AND ("
                    + fts_sql
                    + f"OR ({name_sql})"
                    + (r" OR phone ILIKE :q ESCAPE '\'" if reveal_pii else "")
                    + contact_sql
                    + ") "
                    f"ORDER BY ts_rank({rank_sql}, "
                    "websearch_to_tsquery('simple', :raw_q)"
                    ") DESC, name LIMIT :limit"
                )
            else:
                name_binds = {f"nt{i}": like_pattern(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(rf"name ILIKE :{name} ESCAPE '\'" for name in name_binds)
                sql = (
                    "SELECT id, name, email, phone FROM customers "
                    "WHERE tenant_id = :t AND deleted_at IS NULL "
                    "AND merged_into_customer_id IS NULL AND ("
                    f"({name_sql})"
                    + (r" OR phone ILIKE :q ESCAPE '\'" if reveal_pii else "")
                    + contact_sql
                    + ") "
                    "ORDER BY name LIMIT :limit"
                )
            rows, truncated = arm(
                (
                    await session.execute(
                        text(sql),
                        {
                            "t": tenant_id,
                            "q": pattern,
                            "raw_q": term,
                            "limit": fetch_limit,
                            **name_binds,
                            **contact_binds,
                        },
                    )
                ).all()
            )
            for r in rows:
                hits.append(
                    SearchHit(
                        entity_type="customer",
                        entity_id=r.id,
                        title=r.name,
                        # §146: phone/email are PII — the same redaction
                        # the customers screen applies without pii:read.
                        snippet=(r.email or r.phone) if reveal_pii else None,
                        rank=(
                            0.0
                            if term.lower() in r.name.lower()
                            else 1.0
                            if all(tok.lower() in r.name.lower() for tok in tokens)
                            else 3.0
                        ),
                        group_truncated=truncated,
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
                ProductSearchRequest(query=term, limit=max(1, min(fetch_limit, 200))),
            )
            if result.abstained:
                logger.info(
                    "product search abstained: reason=%s candidates=%s mode=%s",
                    result.reason,
                    result.candidates_considered,
                    result.mode,
                )
            unified_hits, truncated = arm(list(result.hits))
            for i, hit in enumerate(unified_hits):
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
                        group_truncated=truncated,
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
                token_binds["phrase"] = arabic_regex(" ".join(tokens))
            else:
                sql = (
                    "SELECT p.id, p.title, p.status FROM products p "
                    "WHERE p.tenant_id = :t AND p.status = 'active' "
                    r"AND p.title ILIKE :q ESCAPE '\' LIMIT :limit"
                )
                token_binds = {}
            rows, truncated = arm(
                (
                    await session.execute(
                        text(sql),
                        {"t": tenant_id, "q": pattern, "limit": fetch_limit, **token_binds},
                    )
                ).all()
            )
            for r in rows:
                hits.append(
                    SearchHit(
                        entity_type="product",
                        entity_id=r.id,
                        title=r.title,
                        snippet=getattr(r, "snippet", None),
                        rank=float(getattr(r, "rank", 3)),
                        group_truncated=truncated,
                    )
                )

        if "order" in wanted:
            # Orders/invoices by number: the order number itself, the POS
            # receipt number printed on the invoice, or the customer's
            # name. arabic_regex normalises Arabic-Indic digits and makes
            # separators optional, so «٠٠٢٩٩٩» and «R 002999» both land.
            # (tenant_id, number) is unique on both tables — no new index.
            # The customer join is LEFT and live-only: a privacy-deleted
            # or merged-away customer's name must neither match nor ride
            # along as the snippet, while the order itself stays findable
            # by its own and its receipt's number. The name arm is
            # tokenized AND under name folding, like the customer arm.
            if is_postgres:
                name_binds = {f"ont{i}": arabic_name_regex(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(f"c.name ~* :{name}" for name in name_binds)
                sql = (
                    "SELECT o.id, o.number, c.name AS customer_name, "
                    "CASE WHEN upper(o.number) = upper(:exact) THEN 0 "
                    "WHEN EXISTS (SELECT 1 FROM pos_receipts r "
                    "WHERE r.tenant_id = :t AND r.order_id = o.id "
                    "AND upper(r.number) = upper(:exact)) THEN 0 "
                    "WHEN o.number ~* :rx THEN 1 ELSE 2 END AS rank "
                    "FROM orders o LEFT JOIN customers c "
                    "ON c.id = o.customer_id AND c.tenant_id = :t "
                    "AND c.deleted_at IS NULL "
                    "AND c.merged_into_customer_id IS NULL "
                    "WHERE o.tenant_id = :t AND o.deleted_at IS NULL AND ("
                    f"o.number ~* :rx OR (c.id IS NOT NULL AND ({name_sql})) OR EXISTS ("
                    "SELECT 1 FROM pos_receipts r WHERE r.tenant_id = :t "
                    "AND r.order_id = o.id AND r.number ~* :rx)) "
                    "ORDER BY rank, o.placed_at DESC NULLS LAST, o.number "
                    "LIMIT :limit"
                )
            else:
                name_binds = {f"ont{i}": like_pattern(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(rf"c.name ILIKE :{name} ESCAPE '\'" for name in name_binds)
                sql = (
                    "SELECT o.id, o.number, c.name AS customer_name, 2 AS rank "
                    "FROM orders o LEFT JOIN customers c "
                    "ON c.id = o.customer_id AND c.tenant_id = :t "
                    "AND c.deleted_at IS NULL "
                    "AND c.merged_into_customer_id IS NULL "
                    "WHERE o.tenant_id = :t AND o.deleted_at IS NULL AND ("
                    r"o.number ILIKE :q ESCAPE '\' "
                    f"OR (c.id IS NOT NULL AND ({name_sql}))) "
                    "ORDER BY o.number LIMIT :limit"
                )
            rows, truncated = arm(
                (
                    await session.execute(
                        text(sql),
                        {
                            "t": tenant_id,
                            "q": pattern,
                            "rx": arabic_regex(term),
                            "exact": normalize_digits(term),
                            "limit": fetch_limit,
                            **name_binds,
                        },
                    )
                ).all()
            )
            for r in rows:
                hits.append(
                    SearchHit(
                        entity_type="order",
                        entity_id=r.id,
                        title=r.number,
                        snippet=r.customer_name,
                        rank=float(r.rank),
                        group_truncated=truncated,
                    )
                )

        if "conversation" in wanted and allowed_channels != frozenset():
            # Conversations by the customer's name (name folding,
            # tokenized AND) or phone (same canonical forms as the
            # customer arm). Merged and deleted rows never surface:
            # their history lives on the survivor the inbox opens —
            # and a merged/deleted CUSTOMER's conversation is the same
            # tombstone. Channel visibility is the inbox's own rule,
            # resolved by the caller: a channel an admin disabled for
            # this user is absent here exactly as in the inbox, not a
            # side door around it.
            # Same §146 rule as the customer arm: substring phone
            # matching only with pii:read, exact full number otherwise.
            if reveal_pii:
                phone_patterns = {like_pattern(v) for v in phone_search_candidates(term)}
                if national := phone_search_digits(term):
                    phone_patterns.add(like_pattern(national))
                phone_binds = {f"cp{i}": p for i, p in enumerate(sorted(phone_patterns))}
                phone_sql = "".join(
                    rf" OR c.phone ILIKE :{name} ESCAPE '\'" for name in phone_binds
                )
            else:
                phone_binds = {f"cp{i}": v for i, v in enumerate(phone_search_candidates(term))}
                phone_sql = "".join(f" OR c.phone = :{name}" for name in phone_binds)
            channel_binds: dict[str, str] = {}
            channel_sql = ""
            if allowed_channels is not None:
                channel_binds = {
                    f"ch{i}": provider for i, provider in enumerate(sorted(allowed_channels))
                }
                channel_sql = (
                    " AND cv.channel IN (" + ", ".join(f":{name}" for name in channel_binds) + ")"
                )
            if is_postgres:
                name_binds = {f"cnt{i}": arabic_name_regex(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(f"c.name ~* :{name}" for name in name_binds)
                sql = (
                    "SELECT cv.id, cv.channel, c.name AS customer_name, c.phone "
                    "FROM conversations cv JOIN customers c "
                    "ON c.id = cv.customer_id AND c.tenant_id = :t "
                    "WHERE cv.tenant_id = :t AND cv.deleted_at IS NULL "
                    "AND cv.merged_into_conversation_id IS NULL "
                    "AND c.deleted_at IS NULL "
                    "AND c.merged_into_customer_id IS NULL"
                    + channel_sql
                    + f" AND (({name_sql})"
                    + phone_sql
                    + ") ORDER BY cv.last_message_at DESC NULLS LAST "
                    "LIMIT :limit"
                )
            else:
                name_binds = {f"cnt{i}": like_pattern(tok) for i, tok in enumerate(tokens)}
                name_sql = " AND ".join(rf"c.name ILIKE :{name} ESCAPE '\'" for name in name_binds)
                sql = (
                    "SELECT cv.id, cv.channel, c.name AS customer_name, c.phone "
                    "FROM conversations cv JOIN customers c "
                    "ON c.id = cv.customer_id AND c.tenant_id = :t "
                    "WHERE cv.tenant_id = :t AND cv.deleted_at IS NULL "
                    "AND cv.merged_into_conversation_id IS NULL "
                    "AND c.deleted_at IS NULL "
                    "AND c.merged_into_customer_id IS NULL"
                    + channel_sql
                    + f" AND (({name_sql})"
                    + phone_sql
                    + ") ORDER BY c.name LIMIT :limit"
                )
            rows, truncated = arm(
                (
                    await session.execute(
                        text(sql),
                        {
                            "t": tenant_id,
                            "q": pattern,
                            "limit": fetch_limit,
                            **name_binds,
                            **channel_binds,
                            **phone_binds,
                        },
                    )
                ).all()
            )
            for r in rows:
                # Snippet carries the channel code; the client renders
                # its localised name. Phone joins it only with pii:read.
                snippet = r.channel
                if reveal_pii and r.phone:
                    snippet = f"{r.channel} · {r.phone}"
                hits.append(
                    SearchHit(
                        entity_type="conversation",
                        entity_id=r.id,
                        title=r.customer_name,
                        snippet=snippet,
                        rank=1.0,
                        group_truncated=truncated,
                    )
                )

        # Order by relevance, not by entity block: exact phrase, then all
        # words in the title/name, then one variant matching every word
        # (بيج M on the same variant), then title+variant mixes. Products
        # before customers only inside the same rank. The sort is stable
        # and has no title tiebreak: within a rank and group the SQL
        # order stands — recency for orders/conversations, not the
        # alphabet.
        hits.sort(key=lambda h: (h.rank, _ENTITY_ORDER.get(h.entity_type, 9)))
        return hits if per_group is not None else hits[:limit]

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
