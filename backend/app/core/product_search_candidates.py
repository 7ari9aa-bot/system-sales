"""Product candidate generation over Postgres FTS + pg_trgm (flag-gated).

This is the recall layer a later ranker (exact-attribute / BM25-style
scoring) consumes: given what a shop typed, return the products that could
plausibly be meant, each with the evidence that surfaced it — an exact code
hit, an FTS rank, a trigram score. It deliberately does NOT decide the final
order or answer; ranking policy belongs to the caller, and structured facts
(price, stock) are never read here, let alone folded into search text.

Why three arms, because each covers a failure the others structurally miss:

- **Exact code** — a SKU/barcode typed with different separators or
  Arabic-Indic digits (``R ٠٠٢٩٩٩`` for ``R-002999``) is one code, compared
  compacted on both sides against expression indexes. This is identity, not
  similarity, so it outranks everything.
- **FTS** — ``search_norm_ts`` (migration fe2026121208) is the Arabic-folded
  weighted tsvector: title/slug/material/season/description on the product,
  title/SKU/option-values on the variant. The query ANDs its words and ORs
  each word's shelf synonyms (``beige`` finds «بيج»), prefix-matching words
  of 3+ letters so a half-typed word still recalls. A word may live on the
  product («قميص») while another lives on the variant («M»), so the arm
  matches the concatenated vectors, not either alone.
- **pg_trgm** — one-letter typos («قميس» for «قميص», «تيشرت» for «تيشيرت»)
  share no token with the stored word, so FTS cannot see them at any weight.
  ``word_similarity`` scores the typed word against the best-matching word
  inside the stored title (whole-title ``similarity`` dilutes a one-word
  typo below any sane threshold), and the ``<%`` operator keeps the arm on
  the GIN trigram indexes over the folded title/SKU/brand/category.

Tenant isolation is explicit in every arm (``tenant_id = :t``) on top of RLS:
the candidate set is a read surface like any other, and a cross-tenant
candidate would leak a competitor's catalogue into ranking. Only ``active``
products are candidates; draft/archived rows are not sellable answers.

Planner steering, measured not guessed: at catalogue scale (3k products)
the default cost model prefers a seq scan evaluating ``word_similarity`` on
every tenant row (~70ms/arm on throttled CPU) over the GIN trigram index
(~0.2ms), because ``random_page_cost=4`` prices GIN pages like a spinning
disk. ``fetch_product_candidates`` therefore sets ``enable_seqscan=off`` and
``random_page_cost=1.1`` for its one statement and restores the session's
previous values afterwards — the query is index-shaped by design, and the
steering is scoped to it, never leaked into the caller's transaction.

Gating: ``Settings.product_search_fts_trgm_enabled`` (default off). Nothing
in the live search path calls this yet — flag off means today's behaviour,
byte for byte. The caller that wires it in owns the flag check.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import (
    SYNONYM_GROUPS,
    compact_code_sql,
    compact_code_text,
    normalize_search_text,
)

# Folded synonym groups: the stored side is folded, so the query side must
# offer folded forms («بيضاء» stored folds to «بيضاء» -> «بيضا»; offering the
# unfolded form would query a lexeme the index never contains).
_FOLDED_SYNONYMS: dict[str, tuple[str, ...]] = {}
for _group in SYNONYM_GROUPS:
    _folded = tuple(dict.fromkeys(normalize_search_text(word) for word in _group))
    for _word in _folded:
        _FOLDED_SYNONYMS[_word] = _folded

# A tsquery lexeme: letters/digits only. Everything the caller typed that is
# tsquery syntax (& | ! : * ( ) ') is data, never syntax — it is stripped
# here, so a search box can never widen or break the query.
_LEXEME = re.compile(r"[0-9a-z\u0621-\u064a\u066e-\u06d3]+")

# word_similarity at/above this recalls a candidate. Measured on the shelf
# spellings: قميس/قميص = 0.6, تيشرت/تيشيرت = 0.5; unrelated Arabic words sit
# well under 0.3. The GUC is set transaction-locally per fetch, never
# session-wide, so no other query inherits a loosened threshold.
_WORD_SIMILARITY_THRESHOLD = "0.3"


@dataclass(frozen=True)
class ProductCandidate:
    """One recalled product and the evidence that recalled it."""

    product_id: uuid.UUID
    title: str
    exact_code: bool
    fts_rank: float
    trgm_score: float


def query_tokens(query: str) -> list[str]:
    """Folded query words, tsquery syntax stripped, order kept, deduped."""
    seen: dict[str, None] = {}
    for token in _LEXEME.findall(normalize_search_text(query)):
        seen.setdefault(token)
    return list(seen)


def build_tsquery(query: str) -> str | None:
    """An AND-of-words, OR-of-synonyms tsquery string, or None if no words.

    Words of 3+ letters prefix-match (``قمي:*`` recalls «قميص» mid-typing);
    shorter words match exactly, because a 1-2 letter prefix («m:*») recalls
    half the catalogue and a size letter means itself.
    """
    clauses = _tsquery_clauses(query)
    return " & ".join(clauses) if clauses else None


def _tsquery_clauses(query: str) -> list[str]:
    clauses: list[str] = []
    for token in query_tokens(query):
        forms = _FOLDED_SYNONYMS.get(token, (token,))
        parts = [f"{form}:*" if len(form) >= 3 else form for form in forms]
        clauses.append("(" + " | ".join(parts) + ")" if len(parts) > 1 else parts[0])
    return clauses


def build_tsquery_any(query: str) -> str | None:
    """The OR-of-words form: a prefilter, never a match verdict.

    The product+variant arm ANDs across the concatenated vectors, which no
    single GIN index can answer; requiring each side to match at least one
    word first lets both GIN indexes narrow the join before the concat
    check runs.
    """
    clauses = _tsquery_clauses(query)
    return " | ".join(clauses) if clauses else None


def _is_code_like(query: str) -> bool:
    """Letters/digits/separators only — the shape of a SKU or barcode."""
    stripped = query.strip()
    return bool(stripped) and all(
        ch.isascii() and (ch.isalnum() or ch in "-/ ") or ch in "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
        for ch in stripped
    )


async def fetch_product_candidates(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: str,
    *,
    limit: int = 50,
) -> list[ProductCandidate]:
    """Recall candidate products for ``query`` inside one tenant.

    Ordered exact-code first, then FTS rank, then trigram score — a stable
    evidence order for the ranker downstream, not a relevance verdict.
    """
    tokens = query_tokens(query)
    tsquery = build_tsquery(query)
    code = compact_code_text(query) if _is_code_like(query) else ""
    if not tokens and len(code) < 3:
        return []

    binds: dict[str, object] = {"t": tenant_id, "limit": limit}
    arms: list[str] = []

    if len(code) >= 3:
        binds["code"] = code
        arms.append(
            "SELECT v.product_id AS pid, 1 AS exact, 0.0 AS fts, 0.0 AS trgm "
            "FROM product_variants v "
            f"WHERE v.tenant_id = :t AND {compact_code_sql('v.sku')} = :code"
        )
        arms.append(
            "SELECT v.product_id AS pid, 1 AS exact, 0.0 AS fts, 0.0 AS trgm "
            "FROM product_identifiers pi "
            "JOIN product_variants v ON v.id = pi.variant_id AND v.tenant_id = :t "
            f"WHERE pi.tenant_id = :t AND {compact_code_sql('pi.value')} = :code"
        )

    if tsquery is not None:
        binds["tsq"] = tsquery
        binds["tsq_any"] = build_tsquery_any(query)
        # Product words + variant words together («قميص M»): the concatenated
        # vector is what must satisfy the AND. The product-only arm covers
        # products with no variant rows at all.
        arms.append(
            "SELECT p.id AS pid, 0 AS exact, "
            "ts_rank(p.search_norm_ts, to_tsquery('simple', :tsq)) AS fts, 0.0 AS trgm "
            "FROM products p "
            "WHERE p.tenant_id = :t AND p.status = 'active' "
            "AND p.search_norm_ts @@ to_tsquery('simple', :tsq)"
        )
        arms.append(
            "SELECT v.product_id AS pid, 0 AS exact, "
            "ts_rank(v.search_norm_ts, to_tsquery('simple', :tsq)) AS fts, 0.0 AS trgm "
            "FROM product_variants v "
            "WHERE v.tenant_id = :t "
            "AND v.search_norm_ts @@ to_tsquery('simple', :tsq)"
        )
        arms.append(
            "SELECT v.product_id AS pid, 0 AS exact, "
            "ts_rank(p.search_norm_ts || v.search_norm_ts, "
            "to_tsquery('simple', :tsq)) AS fts, 0.0 AS trgm "
            "FROM product_variants v "
            "JOIN products p ON p.id = v.product_id AND p.tenant_id = :t "
            "WHERE v.tenant_id = :t AND p.status = 'active' "
            "AND p.search_norm_ts @@ to_tsquery('simple', :tsq_any) "
            "AND v.search_norm_ts @@ to_tsquery('simple', :tsq_any) "
            "AND (p.search_norm_ts || v.search_norm_ts) @@ to_tsquery('simple', :tsq)"
        )

    # Trigram arms, one OR-branch per typed word. word_similarity finds the
    # best word inside the stored text; <% is its index-backed operator form
    # (threshold set below, transaction-locally).
    token_binds = {f"tok{i}": token for i, token in enumerate(tokens) if len(token) >= 3}
    binds.update(token_binds)
    if token_binds:

        def trgm_arm(select_pid: str, from_where: str, expr: str) -> str:
            score = (
                "GREATEST("
                + ", ".join(f"word_similarity(:{name}, {expr})" for name in token_binds)
                + ")"
            )
            match = " OR ".join(f":{name} <% {expr}" for name in token_binds)
            return (
                f"SELECT {select_pid} AS pid, 0 AS exact, 0.0 AS fts, {score} AS trgm "
                f"FROM {from_where} AND ({match})"
            )

        arms.append(
            trgm_arm(
                "p.id",
                "products p WHERE p.tenant_id = :t AND p.status = 'active'",
                "p.title_norm",
            )
        )
        arms.append(
            trgm_arm(
                "v.product_id",
                "product_variants v WHERE v.tenant_id = :t",
                "v.title_norm",
            )
        )
        arms.append(
            trgm_arm(
                "v.product_id",
                "product_variants v WHERE v.tenant_id = :t",
                "v.sku_norm",
            )
        )
        arms.append(
            trgm_arm(
                "p.id",
                "products p JOIN brands b ON b.id = p.brand_id AND b.tenant_id = :t "
                "WHERE p.tenant_id = :t AND p.status = 'active'",
                "b.name_norm",
            )
        )
        arms.append(
            trgm_arm(
                "p.id",
                "products p JOIN categories c ON c.id = p.category_id AND c.tenant_id = :t "
                "WHERE p.tenant_id = :t AND p.status = 'active'",
                "c.name_norm",
            )
        )

    if not arms:
        return []

    sql = (
        "WITH arms AS (" + " UNION ALL ".join(arms) + ") "
        "SELECT p.id AS product_id, p.title AS title, "
        "bool_or(a.exact = 1) AS exact_code, "
        "max(a.fts) AS fts_rank, max(a.trgm) AS trgm_score "
        "FROM arms a "
        "JOIN products p ON p.id = a.pid AND p.tenant_id = :t AND p.status = 'active' "
        "GROUP BY p.id, p.title "
        "ORDER BY exact_code DESC, fts_rank DESC, trgm_score DESC, p.title "
        "LIMIT :limit"
    )
    previous = (
        await session.execute(
            text(
                "SELECT current_setting('enable_seqscan') AS seqscan, "
                "current_setting('random_page_cost') AS rpc, "
                "current_setting('pg_trgm.word_similarity_threshold', true) AS thr"
            )
        )
    ).one()
    try:
        await session.execute(
            text(
                "SELECT set_config('enable_seqscan', 'off', false), "
                "set_config('random_page_cost', '1.1', false), "
                "set_config('pg_trgm.word_similarity_threshold', :thr, false)"
            ),
            {"thr": _WORD_SIMILARITY_THRESHOLD},
        )
        rows = (await session.execute(text(sql), binds)).all()
    finally:
        await session.execute(
            text(
                "SELECT set_config('enable_seqscan', :seqscan, false), "
                "set_config('random_page_cost', :rpc, false), "
                "set_config('pg_trgm.word_similarity_threshold', :thr, false)"
            ),
            {
                "seqscan": previous.seqscan,
                "rpc": previous.rpc,
                "thr": previous.thr or "0.6",
            },
        )
    return [
        ProductCandidate(
            product_id=r.product_id,
            title=r.title,
            exact_code=bool(r.exact_code),
            fts_rank=float(r.fts_rank or 0.0),
            trgm_score=float(r.trgm_score or 0.0),
        )
        for r in rows
    ]
