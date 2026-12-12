"""BM25 + RRF product ranking over the existing FTS/trigram candidates.

Why this exists: PostgreSQL FTS (``ts_rank``) is not BM25 — it has no IDF
and no document-length normalisation, so a word appearing in half the
catalogue scores like a word appearing in one product. ParadeDB's
``pg_search`` would give real BM25 but is AGPL/commercial and is not
available on self-managed Supabase, so no extension is assumed here.
Instead the candidate arms that already exist (exact SKU/barcode, the
``search_ts`` GIN index, the ``pg_trgm`` title index, and the Arabic
token-AND lexical arm from :mod:`app.core.search`) retrieve a bounded
candidate set, and this module re-ranks it in the backend with documented
Okapi BM25 fused with the FTS/trigram channel ranks by reciprocal rank
fusion (RRF).

Formula (Okapi BM25, Robertson IDF)::

    score(d, q) = Σ_t IDF(t) · tf(t,d)·(k1+1) / (tf(t,d) + k1·(1-b+b·|d|/avgdl))
    IDF(t)      = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))

``tf`` is field-weighted (title 3, category/brand/material/variant 2,
description 1) and ``|d|`` is the same weighted token count, so length
normalisation compares like with like. ``N``/``df`` come from the tenant's
active catalogue (one aggregate query); ``df`` is floored by the document
frequency inside the candidate set, because the FTS ``df`` lookup cannot
see spelling variants (أبيض stored, ابيض asked) and an unseen term would
otherwise get a maximal, dishonest IDF. ``avgdl`` is the candidate-set
mean — a bounded, deterministic approximation, stated as such.

Fusion: ``RRF(d) = Σ_c w_c / (rrf_k + rank_c(d))`` over the BM25, FTS
(``ts_rank``) and trigram (``word_similarity``) channels, weights in
:class:`RankingConfig`. An exact SKU/barcode match is a separate tier
above fusion — it is always first, never outvoted by text scores.

Hard filters (size/colour/material/branch/stock/price/category/brand)
apply BEFORE ranking, in SQL and again in the pure ranker (defence in
depth; the ranker is also the unit-testable contract). Price and stock
are never part of the indexed text: they are read fresh from
``product_variants.price`` / ``inventory_balances`` in the same query
that hydrates the hits, so a hit can never quote a stale indexed price.

Abstention: when no candidate is strong (exact, trigram ≥ threshold, or
BM25 with enough query-term coverage), the result is empty with a reason
code instead of weak guesses dressed as answers. Full query-term coverage
never abstains on IDF alone: if every product matches, IDF → 0 by
construction and the absolute score collapses although the match is real.

Tenant always comes from the caller (server-side session context), never
from the query text, and every SQL arm filters ``tenant_id`` explicitly
on top of RLS. Behind ``PRODUCT_SEARCH_BM25`` (default ``off`` = current
behaviour byte-for-byte); see :mod:`app.core.search`.
"""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import SYNONYM_GROUPS, arabic_regex, arabic_skeleton, normalize_digits

# --- Arabic-aware tokenisation -------------------------------------------------
# Same folding family as app.core.sql.arabic_regex (hamza/ة/ى/ؤ/چ variants,
# tashkeel and tatweel dropped, Arabic-Indic digits), applied to both the
# query and the document so قمصان/قميص, كتانية/كتان and بيضاء/أبيض meet.
_MARKS = "ًٌٍَُِّْٰـ"
_MARKS_TABLE = {ord(c): None for c in _MARKS}
_FOLD = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و", "چ": "ج"}
)
_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u0600-\u06FF]+")
_PLURAL_SUFFIXES = ("ات", "ان", "ين", "ون", "يز")
_SYNONYM_CANON: dict[str, str] = {}
for _group in SYNONYM_GROUPS:
    _canon = _group[0].translate(_MARKS_TABLE).translate(_FOLD).lower()
    for _word in _group:
        _SYNONYM_CANON[_word.translate(_MARKS_TABLE).translate(_FOLD).lower()] = _canon


def fold_text(value: str) -> str:
    return normalize_digits(value).translate(_MARKS_TABLE).translate(_FOLD).lower()


@lru_cache(maxsize=8192)
def canonical_term(token: str) -> str:
    """One token -> the canonical term BM25 counts.

    Synonym groups collapse to one term (بيضاء = أبيض = beige-family), and
    a broken plural / nisba adjective collapses to its consonant skeleton
    (قمصان = قميص, كتانية = كتان) under the same guard arabic_regex uses:
    a short singular skeleton is a different name (أحمد ≠ محمد), so only
    plural/nisba forms or long skeletons widen.
    """
    folded = fold_text(token)
    if folded in _SYNONYM_CANON:
        return _SYNONYM_CANON[folded]
    # Term EQUALITY on the skeleton (not substring): قمصان = قميص = قمص and
    # كتانية = كتان = كتن, while أحمد (حمد) != محمد (محمد). Root-sharing
    # words (كتاب/كاتب) meet too — acceptable recall for a shop catalogue,
    # and BM25 coverage/IDF still separates them from exact-title hits.
    skeleton = arabic_skeleton(token)
    if skeleton and any("\u0600" <= ch <= "\u06ff" for ch in folded):
        return skeleton
    return folded


def tokenize(value: str | None) -> list[str]:
    if not value:
        return []
    return [canonical_term(tok) for tok in _TOKEN_RE.findall(value)]


def normalize_code(value: str | None) -> str:
    """SKU/barcode comparison form: separators and case never decide."""
    if not value:
        return ""
    return re.sub(r"[^0-9A-Za-z]", "", normalize_digits(value)).upper()


def _query_code(query: str) -> str:
    """Exact-code form of a query, or '' when it is prose.

    ASCII letters/digits with dash/slash/space separators only («HERO-M»,
    «hero m», a barcode, Arabic-Indic digits). Arabic prose never becomes
    a code, so «قميص M» cannot exact-match a SKU by accident.
    """
    cleaned = normalize_digits(query.strip())
    if not cleaned or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-/ ]*", cleaned):
        return ""
    code = normalize_code(cleaned)
    return code if len(code) >= 3 else ""


# --- Contracts -------------------------------------------------------------------


@dataclass(frozen=True)
class RankingConfig:
    k1: float = 1.2
    b: float = 0.75
    rrf_k: int = 60
    weight_bm25: float = 1.0
    weight_fts: float = 0.6
    weight_trgm: float = 0.8
    # Candidate bounds: each SQL arm and the pure ranker are capped, so a
    # pathological query cannot turn into an unbounded scan/sort.
    arm_limit: int = 200
    max_variant_rows: int = 1000
    max_candidates: int = 1000
    max_query_terms: int = 8
    trgm_threshold: float = 0.3
    # Abstention: a non-exact, non-trigram hit needs this BM25 (or full
    # coverage) and at least this fraction of the query terms present.
    min_bm25: float = 1.0
    min_coverage: float = 0.5
    tail_fraction: float = 0.25


@dataclass(frozen=True)
class ProductSearchFilters:
    size: str | None = None
    color: str | None = None
    material: str | None = None
    warehouse_id: uuid.UUID | None = None
    in_stock_only: bool = False
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    category_id: uuid.UUID | None = None
    brand_id: uuid.UUID | None = None


@dataclass
class Candidate:
    product_id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    description: str | None = None
    category_name: str | None = None
    brand_name: str | None = None
    material: str | None = None
    category_id: uuid.UUID | None = None
    brand_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    sku: str | None = None
    variant_title: str | None = None
    option_values: dict = field(default_factory=dict)
    identifiers: tuple[str, ...] = ()
    # Fresh structured facts (never indexed text).
    price: Decimal | None = None
    available_stock: int | None = None
    stock_by_warehouse: dict[str, int] = field(default_factory=dict)
    # Channel evidence from SQL (None = arm did not return this row).
    exact_match: bool = False
    fts_rank: float | None = None
    trgm_similarity: float | None = None


@dataclass
class RankedHit:
    product_id: uuid.UUID
    title: str
    variant_id: uuid.UUID | None
    matched_sku: str | None
    option_values: dict
    price: Decimal | None
    available_stock: int | None
    exact_match: bool
    bm25: float
    coverage: float
    rrf: float
    trgm_similarity: float | None = None


@dataclass
class RankedResult:
    hits: list[RankedHit]
    abstained: bool
    reason: str | None
    candidates_considered: int
    truncated: bool = False


@dataclass(frozen=True)
class CorpusStats:
    doc_count: int
    doc_freq: dict[str, int] = field(default_factory=dict)


# --- Pure ranker -----------------------------------------------------------------

_SIZE_KEYS = ("size", "المقاس", "مقاس")
_COLOR_KEYS = ("color", "colour", "اللون", "لون")


def _option(candidate: Candidate, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = candidate.option_values.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _passes_filters(candidate: Candidate, filters: ProductSearchFilters) -> bool:
    if filters.size is not None:
        value = _option(candidate, _SIZE_KEYS)
        if value is None or fold_text(value.strip()) != fold_text(filters.size.strip()):
            return False
    if filters.color is not None:
        value = _option(candidate, _COLOR_KEYS)
        if value is None or canonical_term(value.strip()) != canonical_term(filters.color.strip()):
            return False
    if filters.material is not None:
        if candidate.material is None or canonical_term(
            candidate.material.strip()
        ) != canonical_term(filters.material.strip()):
            return False
    if filters.category_id is not None and candidate.category_id != filters.category_id:
        return False
    if filters.brand_id is not None and candidate.brand_id != filters.brand_id:
        return False
    if filters.min_price is not None and (
        candidate.price is None or candidate.price < filters.min_price
    ):
        return False
    if filters.max_price is not None and (
        candidate.price is None or candidate.price > filters.max_price
    ):
        return False
    if filters.warehouse_id is not None:
        # Branch filter: this variant is stocked at that branch (a balance
        # row exists); in_stock_only additionally demands sellable units.
        if str(filters.warehouse_id) not in candidate.stock_by_warehouse:
            return False
    if filters.in_stock_only:
        if filters.warehouse_id is not None:
            available = candidate.stock_by_warehouse.get(str(filters.warehouse_id), 0)
        else:
            available = candidate.available_stock
            if available is None:
                available = sum(candidate.stock_by_warehouse.values())
        if not available or available <= 0:
            return False
    return True


def _document_terms(candidate: Candidate) -> tuple[dict[str, float], float]:
    """Field-weighted term frequencies and weighted document length."""
    tf: dict[str, float] = {}
    length = 0.0

    def add(value: str | None, weight: float) -> None:
        nonlocal length
        for term in tokenize(value):
            tf[term] = tf.get(term, 0.0) + weight
            length += weight

    add(candidate.title, 3.0)
    add(candidate.variant_title, 2.0)
    add(candidate.category_name, 2.0)
    add(candidate.brand_name, 2.0)
    add(candidate.material, 2.0)
    for value in candidate.option_values.values():
        add(str(value), 2.0)
    add(candidate.description, 1.0)
    return tf, length


def _is_exact(candidate: Candidate, query_code: str) -> bool:
    if candidate.exact_match:
        return True
    if not query_code:
        return False
    if normalize_code(candidate.sku) == query_code:
        return True
    return any(normalize_code(value) == query_code for value in candidate.identifiers)


def rank_candidates(
    candidates: list[Candidate],
    tenant_id: uuid.UUID,
    query: str,
    *,
    filters: ProductSearchFilters | None = None,
    stats: CorpusStats | None = None,
    limit: int = 20,
    config: RankingConfig | None = None,
) -> RankedResult:
    """Rank bounded candidates; hard filters and tenant scope first."""
    config = config or RankingConfig()
    filters = filters or ProductSearchFilters()
    terms = list(dict.fromkeys(tokenize(query)))[: config.max_query_terms]
    query_code = _query_code(query)

    scoped = [c for c in candidates if c.tenant_id == tenant_id]
    considered = len(scoped)
    truncated = considered > config.max_candidates
    # Exact rows survive truncation: sort them first before capping.
    scoped.sort(key=lambda c: 0 if _is_exact(c, query_code) else 1)
    scoped = [c for c in scoped[: config.max_candidates] if _passes_filters(c, filters)]
    if not scoped:
        return RankedResult([], True, "no_candidates_after_filters", considered, truncated)
    if not terms and not query_code:
        return RankedResult([], True, "empty_query", considered, truncated)

    docs = [_document_terms(c) for c in scoped]
    avgdl = (sum(length for _, length in docs) / len(docs)) if docs else 1.0
    avgdl = avgdl or 1.0
    doc_count = max(stats.doc_count if stats else 0, len(scoped))
    supplied_df = stats.doc_freq if stats else {}

    candidate_df = {term: sum(1 for other_tf, _ in docs if term in other_tf) for term in terms}
    scored: list[dict] = []
    for candidate, (tf, length) in zip(scoped, docs, strict=True):
        bm25 = 0.0
        present = 0
        for term in terms:
            freq = tf.get(term, 0.0)
            if freq <= 0:
                continue
            present += 1
            df = min(doc_count, max(supplied_df.get(term, 0), candidate_df[term]))
            idf = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))
            denom = freq + config.k1 * (1.0 - config.b + config.b * length / avgdl)
            bm25 += idf * freq * (config.k1 + 1.0) / denom
        # Coordination factor (classic Lucene coord): a document matching
        # every query term must not lose to a shorter partial match that
        # happens to carry the one rare term.
        coverage = (present / len(terms)) if terms else 0.0
        bm25 *= coverage
        scored.append(
            {
                "candidate": candidate,
                "bm25": bm25,
                "coverage": coverage,
                "exact": _is_exact(candidate, query_code),
            }
        )

    # RRF over channel ranks (1-based; absent channel contributes 0).
    def assign_rrf(key: str, weight: float, value) -> None:
        ranked = sorted(
            (row for row in scored if value(row) is not None),
            key=lambda row: value(row),
            reverse=True,
        )
        for rank, row in enumerate(ranked, start=1):
            row["rrf"] = row.get("rrf", 0.0) + weight / (config.rrf_k + rank)

    assign_rrf("bm25", config.weight_bm25, lambda r: r["bm25"] if r["bm25"] > 0 else None)
    assign_rrf("fts", config.weight_fts, lambda r: r["candidate"].fts_rank)
    assign_rrf("trgm", config.weight_trgm, lambda r: r["candidate"].trgm_similarity)
    for row in scored:
        row.setdefault("rrf", 0.0)

    # Exact tier first, always; then fused score; stable tie-breaks.
    scored.sort(
        key=lambda r: (
            0 if r["exact"] else 1,
            -r["rrf"],
            -r["bm25"],
            r["candidate"].title.lower(),
            str(r["candidate"].variant_id or ""),
        )
    )

    best_bm25 = max((r["bm25"] for r in scored), default=0.0)

    def strong(row: dict) -> bool:
        if row["exact"]:
            return True
        similarity = row["candidate"].trgm_similarity
        if similarity is not None and similarity >= config.trgm_threshold:
            # A typo match still needs real term coverage unless the
            # similarity is overwhelming (قميش كتان: كتان covers half).
            if row["coverage"] >= config.min_coverage or similarity >= 0.6:
                return True
        return (
            row["coverage"] >= config.min_coverage
            and row["bm25"] > 0
            and (row["bm25"] >= config.min_bm25 or row["coverage"] >= 1.0)
            and row["bm25"] >= config.tail_fraction * best_bm25
        )

    kept = [row for row in scored if strong(row)]
    if not kept:
        return RankedResult([], True, "weak_scores", considered, truncated)

    hits: list[RankedHit] = []
    seen_products: set[uuid.UUID] = set()
    for row in kept:
        candidate = row["candidate"]
        if candidate.product_id in seen_products:
            continue  # matched variant = best-ranked variant of the product
        seen_products.add(candidate.product_id)
        hits.append(
            RankedHit(
                product_id=candidate.product_id,
                title=candidate.title,
                variant_id=candidate.variant_id,
                matched_sku=candidate.sku,
                option_values=dict(candidate.option_values),
                price=candidate.price,
                available_stock=candidate.available_stock,
                exact_match=row["exact"],
                bm25=row["bm25"],
                coverage=row["coverage"],
                rrf=row["rrf"],
                trgm_similarity=candidate.trgm_similarity,
            )
        )
        if len(hits) >= max(1, limit):
            break
    return RankedResult(hits, False, None, considered, truncated)


# --- SQL candidate retrieval + fresh hydration ------------------------------------
#
# Four bounded arms, unioned by product: exact code, FTS (search_ts GIN),
# trigram (pg_trgm title GIN), and the Arabic token-AND lexical arm (the
# same matched-variant semantics as app.core.search: a word some variant
# matches by colour/size/SKU/barcode is variant-scoped). Hard filters are
# pushed into the outer query so ranking only ever sees admissible rows.


def _lexical_arm(token_names: list[str]) -> str:
    def own(name: str, alias: str = "v") -> str:
        # Option values via the known axes (colour/size, EN+AR keys) —
        # jsonb_each_text per variant/token was the lexical arm's hot spot.
        options = (
            f"concat_ws(' ', {alias}.option_values->>'color', "
            f"{alias}.option_values->>'اللون', {alias}.option_values->>'size', "
            f"{alias}.option_values->>'المقاس')"
        )
        return (
            f"(coalesce({alias}.sku, '') ~* :{name} "
            f"OR {options} ~* :{name} OR EXISTS ("
            "SELECT 1 FROM product_identifiers pi WHERE pi.tenant_id = :t "
            f"AND pi.variant_id = {alias}.id AND pi.value ~* :{name}))"
        )

    # Variant-own matches are computed ONCE per variant/token and rolled
    # up per product (scoped = some variant owns this word). The naive
    # correlated form re-scans every variant for every token of every
    # product — measured ~0.8s on 2k products; this form is one pass.
    own_cols = ", ".join(f"{own(n)} AS m{i}" for i, n in enumerate(token_names))
    scoped_cols = ", ".join(f"bool_or(m{i}) AS s{i}" for i in range(len(token_names)))
    satisfied = " AND ".join(
        f"(vm.m{i} OR ((p.title ~* :{n} OR p.slug ~* :{n} "
        f"OR coalesce(vm.vtitle, '') ~* :{n}) AND NOT sc.s{i}))"
        for i, n in enumerate(token_names)
    )
    title_all = " AND ".join(f"p.title ~* :{n}" for n in token_names)
    return (
        "SELECT lexical.id FROM ("
        "WITH vm AS MATERIALIZED ("
        "SELECT v.product_id, v.title AS vtitle, " + own_cols + " "
        "FROM product_variants v WHERE v.tenant_id = :t), "
        "sc AS MATERIALIZED (SELECT product_id, " + scoped_cols + " FROM vm GROUP BY product_id) "
        "SELECT DISTINCT p.id FROM products p "
        "LEFT JOIN sc ON sc.product_id = p.id "
        "LEFT JOIN vm ON vm.product_id = p.id "
        "WHERE p.tenant_id = :t AND p.status = 'active' AND ("
        f"({satisfied}) "
        "OR (sc.product_id IS NULL AND (" + title_all + "))) "
        "LIMIT :arm_limit) lexical"
    )


def _filter_sql(filters: ProductSearchFilters, binds: dict) -> str:
    clauses: list[str] = []
    if filters.size is not None:
        binds["f_size"] = arabic_regex(filters.size)
        clauses.append(
            "(coalesce(v.option_values->>'size', v.option_values->>'المقاس', '') ~* :f_size)"
        )
    if filters.color is not None:
        binds["f_color"] = arabic_regex(filters.color)
        clauses.append(
            "(coalesce(v.option_values->>'color', v.option_values->>'اللون', '') ~* :f_color)"
        )
    if filters.material is not None:
        binds["f_material"] = arabic_regex(filters.material)
        clauses.append("(coalesce(p.material, '') ~* :f_material)")
    if filters.category_id is not None:
        binds["f_category"] = filters.category_id
        clauses.append("p.category_id = :f_category")
    if filters.brand_id is not None:
        binds["f_brand"] = filters.brand_id
        clauses.append("p.brand_id = :f_brand")
    if filters.min_price is not None:
        binds["f_min_price"] = filters.min_price
        clauses.append("v.price >= :f_min_price")
    if filters.max_price is not None:
        binds["f_max_price"] = filters.max_price
        clauses.append("v.price <= :f_max_price")
    if filters.warehouse_id is not None:
        binds["f_warehouse"] = filters.warehouse_id
        stock = "ib.on_hand - ib.quarantined - ib.reserved"
        condition = f"AND {stock} > 0" if filters.in_stock_only else ""
        clauses.append(
            "EXISTS (SELECT 1 FROM inventory_balances ib WHERE ib.tenant_id = :t "
            f"AND ib.variant_id = v.id AND ib.warehouse_id = :f_warehouse {condition})"
        )
    elif filters.in_stock_only:
        clauses.append(
            "EXISTS (SELECT 1 FROM inventory_balances ib WHERE ib.tenant_id = :t "
            "AND ib.variant_id = v.id "
            "AND ib.on_hand - ib.quarantined - ib.reserved > 0)"
        )
    return (" AND " + " AND ".join(clauses)) if clauses else ""


def candidate_sql(
    query: str, filters: ProductSearchFilters, config: RankingConfig
) -> tuple[str, dict]:
    """The bounded candidate query and its binds (unit-testable shape)."""
    tokens = query.split()[: config.max_query_terms]
    token_binds = {f"pt{i}": arabic_regex(tok) for i, tok in enumerate(tokens)}
    # FTS matches stored lexemes, so it gets the raw (folded-only) tokens;
    # canonical/skeleton terms are BM25's vocabulary, not search_ts's.
    fts_terms = [t for t in dict.fromkeys(fold_text(tok) for tok in _TOKEN_RE.findall(query)) if t]
    binds: dict = {
        "raw_q": query.strip(),
        "code": _query_code(query),
        "fts_q": " | ".join(fts_terms) or "''",
        "arm_limit": config.arm_limit,
        "row_limit": config.max_variant_rows,
        "trgm_threshold": config.trgm_threshold,
        **token_binds,
    }
    lexical = (
        _lexical_arm(list(token_binds))
        if token_binds
        else "SELECT p.id FROM products p WHERE false"
    )
    filter_sql = _filter_sql(filters, binds)
    # Stock columns only when a stock/branch filter needs them pre-rank;
    # otherwise price/stock are hydrated fresh for the final hits only
    # (per-candidate inventory subqueries were a measured hot spot).
    needs_stock = filters.in_stock_only or filters.warehouse_id is not None
    stock_cols = (
        """
           (SELECT coalesce(sum(ib.on_hand - ib.quarantined - ib.reserved), 0)
            FROM inventory_balances ib
            WHERE ib.tenant_id = :t AND ib.variant_id = v.id) AS available_stock,
           (SELECT coalesce(jsonb_object_agg(
                ib.warehouse_id::text, ib.on_hand - ib.quarantined - ib.reserved),
                '{}'::jsonb)
            FROM inventory_balances ib
            WHERE ib.tenant_id = :t AND ib.variant_id = v.id) AS stock_by_warehouse,"""
        if needs_stock
        else """
           NULL AS available_stock,
           '{}'::jsonb AS stock_by_warehouse,"""
    )
    sql = f"""
    WITH exact_ids AS MATERIALIZED (
        SELECT DISTINCT v.product_id AS id FROM product_variants v
        WHERE v.tenant_id = :t AND :code <> '' AND (
            regexp_replace(upper(coalesce(v.sku, '')), '[^A-Z0-9]', '', 'g') = :code
            OR EXISTS (SELECT 1 FROM product_identifiers pi
                       WHERE pi.tenant_id = :t AND pi.variant_id = v.id
                       AND regexp_replace(upper(pi.value), '[^A-Z0-9]', '', 'g') = :code))
        LIMIT :arm_limit
    ), fts_ids AS MATERIALIZED (
        SELECT p.id FROM products p
        WHERE p.tenant_id = :t AND p.status = 'active'
          AND p.search_ts @@ to_tsquery('simple', :fts_q)
        ORDER BY ts_rank(p.search_ts, to_tsquery('simple', :fts_q)) DESC
        LIMIT :arm_limit
    ), trgm_ids AS MATERIALIZED (
        SELECT p.id FROM products p
        WHERE p.tenant_id = :t AND p.status = 'active'
          AND word_similarity(:raw_q, p.title) >= :trgm_threshold
        ORDER BY word_similarity(:raw_q, p.title) DESC
        LIMIT :arm_limit
    ), lexical_ids AS MATERIALIZED ({lexical}
    ), candidate_ids AS MATERIALIZED (
        SELECT id, bool_or(src = 'lexical') AS lexical FROM (
            SELECT id, 'exact' AS src FROM exact_ids
            UNION ALL SELECT id, 'fts' FROM fts_ids
            UNION ALL SELECT id, 'trgm' FROM trgm_ids
            UNION ALL SELECT id, 'lexical' FROM lexical_ids
        ) arms GROUP BY id
    )
    SELECT p.id AS product_id, p.title, p.description, p.material,
           p.category_id, p.brand_id,
           cat.name AS category_name, br.name AS brand_name,
           v.id AS variant_id, v.sku, v.title AS variant_title,
           coalesce(v.option_values, '{{}}'::jsonb) AS option_values,
           v.price,{stock_cols}
           (:code <> '' AND (
               regexp_replace(upper(coalesce(v.sku, '')), '[^A-Z0-9]', '', 'g') = :code
               OR EXISTS (SELECT 1 FROM product_identifiers pi
                          WHERE pi.tenant_id = :t AND pi.variant_id = v.id
                          AND regexp_replace(upper(pi.value), '[^A-Z0-9]', '', 'g') = :code)
           )) AS exact_match,
           ts_rank(p.search_ts, to_tsquery('simple', :fts_q)) AS fts_rank,
           word_similarity(:raw_q, p.title) AS trgm_similarity
    FROM candidate_ids ci
    JOIN products p ON p.id = ci.id AND p.tenant_id = :t AND p.status = 'active'
    LEFT JOIN categories cat ON cat.id = p.category_id AND cat.tenant_id = :t
    LEFT JOIN brands br ON br.id = p.brand_id AND br.tenant_id = :t
    LEFT JOIN product_variants v
           ON v.product_id = p.id AND v.tenant_id = :t AND v.is_active
    WHERE true{filter_sql}
    ORDER BY exact_match DESC, ci.lexical DESC, fts_rank DESC NULLS LAST,
             trgm_similarity DESC NULLS LAST, p.title
    LIMIT :row_limit
    """
    return sql, binds


async def _corpus_stats(
    session: AsyncSession, tenant_id: uuid.UUID, terms: list[str]
) -> CorpusStats:
    """Tenant catalogue size + per-term df in ONE aggregate query."""
    binds: dict = {"t": tenant_id}
    filters = []
    for i, term in enumerate(terms):
        binds[f"df{i}"] = term
        filters.append(
            f"count(*) FILTER (WHERE search_ts @@ plainto_tsquery('simple', :df{i})) AS df_{i}"
        )
    select = ", ".join(["count(*) AS n", *filters])
    row = (
        await session.execute(
            text(f"SELECT {select} FROM products WHERE tenant_id = :t AND status = 'active'"),
            binds,
        )
    ).one()
    return CorpusStats(
        doc_count=int(row.n or 0),
        doc_freq={term: int(getattr(row, f"df_{i}") or 0) for i, term in enumerate(terms)},
    )


async def search_products_ranked(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: str,
    *,
    filters: ProductSearchFilters | None = None,
    limit: int = 20,
    config: RankingConfig | None = None,
) -> RankedResult:
    """Postgres candidate retrieval + BM25/RRF ranking + fresh facts.

    ``tenant_id`` is server-side context, never parsed from ``query``.
    Price/stock on each hit are the live structured values read in the
    candidate query, not anything from an index.
    """
    config = config or RankingConfig()
    filters = filters or ProductSearchFilters()
    if not query.strip():
        return RankedResult([], True, "empty_query", 0)
    sql, binds = candidate_sql(query, filters, config)
    binds["t"] = tenant_id
    rows = (await session.execute(text(sql), binds)).all()
    candidates = [
        Candidate(
            product_id=r.product_id,
            tenant_id=tenant_id,
            title=r.title,
            description=r.description,
            category_name=r.category_name,
            brand_name=r.brand_name,
            material=r.material,
            category_id=r.category_id,
            brand_id=r.brand_id,
            variant_id=r.variant_id,
            sku=r.sku,
            variant_title=r.variant_title,
            option_values=dict(r.option_values or {}),
            price=r.price,
            available_stock=int(r.available_stock) if r.available_stock is not None else None,
            stock_by_warehouse={
                str(k): int(v) for k, v in dict(r.stock_by_warehouse or {}).items()
            },
            exact_match=bool(r.exact_match),
            fts_rank=float(r.fts_rank) if r.fts_rank is not None else None,
            trgm_similarity=(float(r.trgm_similarity) if r.trgm_similarity is not None else None),
        )
        for r in rows
    ]
    terms = list(dict.fromkeys(tokenize(query)))[: config.max_query_terms]
    stats = await _corpus_stats(session, tenant_id, terms)
    result = rank_candidates(
        candidates, tenant_id, query, filters=filters, stats=stats, limit=limit, config=config
    )
    # Fresh hydration for the final hits only: live price + available
    # stock from the structured tables, read after ranking.
    variant_ids = [h.variant_id for h in result.hits if h.variant_id is not None]
    if variant_ids:
        fresh = (
            await session.execute(
                text(
                    "SELECT v.id, v.price, "
                    "coalesce(sum(ib.on_hand - ib.quarantined - ib.reserved), 0) "
                    "AS available_stock FROM product_variants v "
                    "LEFT JOIN inventory_balances ib "
                    "ON ib.tenant_id = :t AND ib.variant_id = v.id "
                    "WHERE v.tenant_id = :t AND v.id = ANY(:ids) "
                    "GROUP BY v.id, v.price"
                ),
                {"t": tenant_id, "ids": variant_ids},
            )
        ).all()
        by_id = {r.id: r for r in fresh}
        for hit in result.hits:
            row = by_id.get(hit.variant_id)
            if row is not None:
                hit.price = row.price
                hit.available_stock = int(row.available_stock)
    return result
