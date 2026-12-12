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

``tf`` is field-weighted (title 3; variant title, category, brand,
material, option values, SKU and identifiers 2; description 1) and
``|d|`` is the same weighted token count, so length normalisation
compares like with like. A document is one sellable variant of an active
product (a product with no active variant is one document with empty
variant fields). ``N``, ``df`` and ``avgdl`` are computed over the
caller's tenant corpus only — every active product/variant of that
tenant, never the candidate set and never another tenant — in one
aggregate query whose field set and weights mirror the document above.
``df`` counts corpus documents whose text matches the typed token under
:func:`app.core.sql.arabic_regex` (قمصان counts قميص documents, بيضاء
counts أبيض ones); ASCII tokens additionally need word boundaries, so
the size term ``m`` does not count every document containing the letter.

Fusion: ``RRF(d) = Σ_c w_c / (rrf_k + rank_c(d))`` over the BM25, FTS
(``ts_rank``) and trigram (``word_similarity``) channels, weights in
:class:`RankingConfig`. A channel only ranks documents its own arm
actually returned (a lexical-only hit carries no FTS/trigram rank, and a
zero channel score is not membership); equal channel scores share one
rank and remaining ties break deterministically (title, product id,
variant id), so input order never decides. An exact SKU/barcode match —
whole query or a code token inside a phrase («عايز HERO-M»), with
``-``/``/``/``_``/``.``/space separators and Arabic-Indic digits — is a
tier above fusion: always first, never outvoted by text scores. A
partial code («ERO» for ``HERO-M``) is the tier below exact.

Hard filters (size/colour/material/branch/stock/price/category/brand)
apply BEFORE ranking and before every arm's ``LIMIT`` (the exact arm
filters on the exact variant itself), again per variant row in the outer
query, and a third time in the pure ranker (defence in depth; the ranker
is also the unit-testable contract). Size/colour keys are read under
every stored spelling (``size``/``Size``/``SIZE``/``المقاس``/``مقاس``,
``color``/``colour`` any case/``اللون``/``لون``) and matching is
whole-value, so size ``L`` never admits ``XL``. The lexical arm's product
text covers title, slug, description, material, category and brand; its
variant-own text covers SKU, every option value and identifiers — a
material/brand/category/option word recalls the product even when the
title never mentions it. Price and stock are never indexed text: they
are read fresh from ``product_variants.price`` / ``inventory_balances``
after ranking, and the matched variant is preserved as-is (deactivated
in between ⇒ price/stock ``None``, never a substituted sibling).

Abstention: when no candidate is strong (exact, partial code, trigram
≥ threshold, or BM25 with enough query-term coverage), the result is
empty with a reason code instead of weak guesses dressed as answers:
``empty_query``, ``no_candidates_after_filters``, ``code_not_found``,
``no_term_match`` or ``weak_scores``. Full query-term coverage never
abstains on IDF alone: if every product matches, IDF → 0 by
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


@lru_cache(maxsize=8192)
def _tokenize_cached(value: str) -> tuple[str, ...]:
    return tuple(canonical_term(tok) for tok in _TOKEN_RE.findall(value))


def tokenize(value: str | None) -> list[str]:
    if not value:
        return []
    # Field values repeat across a product's variants (title, material,
    # category, brand, description): caching the tokenisation is the
    # difference between re-reading the catalogue and re-ranking it.
    return list(_tokenize_cached(value))


def normalize_code(value: str | None) -> str:
    """SKU/barcode comparison form: separators and case never decide."""
    if not value:
        return ""
    return re.sub(r"[^0-9A-Za-z]", "", normalize_digits(value)).upper()


# A code token: ASCII letters/digits joined by the separators shops type
# between code parts. A trailing sentence dot is not part of the code.
_CODE_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[-/_.][A-Za-z0-9]+)*")
_CODE_WHOLE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_ .]*")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def _query_codes(query: str) -> tuple[str, ...]:
    """Exact-code forms typed in ``query``, or ``()`` when it is prose.

    The whole query being a code («HERO-M», «hero m», «HERO_M», «HERO.M»,
    a barcode, Arabic-Indic digits, even a short «A1») is a code down to
    two characters — the user typed nothing else. Inside a phrase
    («عايز HERO-M لو سمحت», «باركود 6229998887776») a token counts as a
    code when it carries a digit or a separator, or when the phrase is
    Arabic and the token is a Latin word of 3+ characters («عايز HERO»);
    an English prose word («red shirt») never becomes a code, and a
    two-character embedded token must mix letter and digit so «مقاس 32»
    stays a size, not a SKU. Arabic prose itself never becomes a code,
    so «قميص M» cannot exact-match a SKU by accident.
    """
    cleaned = normalize_digits(query.strip())
    if not cleaned:
        return ()
    codes: list[str] = []

    def add(code: str) -> None:
        if code and code not in codes:
            codes.append(code)

    if _CODE_WHOLE_RE.fullmatch(cleaned):
        whole = normalize_code(cleaned)
        if len(whole) >= 2:
            add(whole)
            return tuple(codes)
    has_arabic = bool(_ARABIC_RE.search(cleaned))
    for token in _CODE_TOKEN_RE.findall(cleaned):
        code = normalize_code(token)
        has_digit = any(ch.isdigit() for ch in code)
        has_letter = any(ch.isalpha() for ch in code)
        has_separator = any(ch in token for ch in "-/_.")
        if len(code) >= 3 and (has_digit or has_separator or has_arabic):
            add(code)
        elif len(code) == 2 and has_digit and has_letter:
            add(code)
    return tuple(codes)


def _query_code(query: str) -> str:
    """First exact-code form of a query, or '' (kept for callers/tests)."""
    codes = _query_codes(query)
    return codes[0] if codes else ""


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
    # Channel evidence from SQL (None = that arm did not return this row,
    # so the channel must not rank it).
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
    partial_code_match: bool = False


@dataclass
class RankedResult:
    hits: list[RankedHit]
    abstained: bool
    reason: str | None
    candidates_considered: int
    truncated: bool = False


@dataclass(frozen=True)
class CorpusStats:
    """Tenant-corpus statistics: document count, per-term df, mean length.

    ``doc_freq`` entries are authoritative (a supplied 0 means the term
    is in no corpus document); a term absent from the dict is unknown
    and falls back to the candidate-set frequency. ``avgdl=None`` means
    unknown and falls back to the candidate-set mean. The SQL path
    always supplies every query term and the corpus ``avgdl``.
    """

    doc_count: int
    doc_freq: dict[str, int] = field(default_factory=dict)
    avgdl: float | None = None


# --- Pure ranker -----------------------------------------------------------------

_SIZE_KEYS = ("size", "المقاس", "مقاس")
_COLOR_KEYS = ("color", "colour", "اللون", "لون")


def _option(candidate: Candidate, keys: tuple[str, ...]) -> str | None:
    """Option value under any stored spelling of the axis key.

    Shops store ``size``/``Size``/``SIZE``/``المقاس``/``مقاس`` (and the
    colour equivalents) interchangeably; the axis is the same shelf.
    """
    wanted = {key.lower() for key in keys}
    for key, value in candidate.option_values.items():
        if str(key).strip().lower() in wanted and value is not None and str(value).strip():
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
    fields = (
        (candidate.title, 3.0),
        (candidate.variant_title, 2.0),
        (candidate.category_name, 2.0),
        (candidate.brand_name, 2.0),
        (candidate.material, 2.0),
        *((str(value), 2.0) for value in candidate.option_values.values()),
        (candidate.description, 1.0),
    )
    for value, weight in fields:
        for term in tokenize(value):
            tf[term] = tf.get(term, 0.0) + weight
            length += weight
    # SKU/barcode tokens are document terms too, so a partial-code query
    # («HERO» for HERO-M) scores and covers instead of abstaining — but
    # a code is an identifier, not prose, so it does not lengthen the
    # document (a variant must not lose for carrying a barcode).
    for value in (candidate.sku, *candidate.identifiers):
        for term in tokenize(value):
            tf[term] = tf.get(term, 0.0) + 2.0
    return tf, length


def _candidate_codes(candidate: Candidate) -> tuple[str, ...]:
    codes = [normalize_code(candidate.sku)]
    codes.extend(normalize_code(value) for value in candidate.identifiers)
    return tuple(code for code in codes if code)


def _is_exact(candidate: Candidate, query_codes: tuple[str, ...]) -> bool:
    if candidate.exact_match:
        return True
    return bool(query_codes) and any(code in query_codes for code in _candidate_codes(candidate))


def _is_partial_code(candidate: Candidate, query_codes: tuple[str, ...]) -> bool:
    """A typed code that is a proper substring of this variant's code.

    Needs 3+ characters (a 2-character substring matches half the shelf).
    A purely numeric code still counts: typing the first barcode digits
    you can read is a partial scan, not prose.
    """
    for query_code in query_codes:
        if len(query_code) < 3:
            continue
        for code in _candidate_codes(candidate):
            if query_code != code and query_code in code:
                return True
    return False


def _tie_key(candidate: Candidate) -> tuple[str, bytes, bytes]:
    # UUID bytes order identically to their string form, without paying
    # to format two UUIDs per candidate on the hot path.
    return (
        candidate.title.lower(),
        candidate.product_id.bytes,
        candidate.variant_id.bytes if candidate.variant_id else b"",
    )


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
    query_codes = _query_codes(query)
    if not terms and not query_codes:
        return RankedResult([], True, "empty_query", 0)

    scoped = [c for c in candidates if c.tenant_id == tenant_id]
    considered = len(scoped)
    # Hard filters before the candidate cap: filtered-out rows must not
    # spend the bound and crowd out admissible ones. Exact/partial rows
    # survive truncation; the rest of the pre-cap order is deterministic
    # (channel evidence, then title/product/variant), never input order.
    admissible = [c for c in scoped if _passes_filters(c, filters)]
    if not admissible:
        if not scoped:
            # The arms found nothing at all: say whether a code was
            # typed (and missed) or the words simply match nothing.
            reason = "code_not_found" if query_codes else "no_term_match"
        else:
            reason = "no_candidates_after_filters"
        return RankedResult([], True, reason, considered)
    truncated = len(admissible) > config.max_candidates
    if truncated:
        admissible.sort(
            key=lambda c: (
                0 if _is_exact(c, query_codes) else 1 if _is_partial_code(c, query_codes) else 2,
                -(c.fts_rank or 0.0),
                -(c.trgm_similarity or 0.0),
                *_tie_key(c),
            )
        )
        admissible = admissible[: config.max_candidates]

    docs = [_document_terms(c) for c in admissible]
    if stats is not None and stats.avgdl:
        avgdl = stats.avgdl
    else:
        avgdl = (sum(length for _, length in docs) / len(docs)) if docs else 1.0
    avgdl = avgdl or 1.0
    doc_count = stats.doc_count if stats is not None and stats.doc_count > 0 else len(admissible)
    supplied_df = stats.doc_freq if stats is not None else {}

    candidate_df = (
        {}
        if all(term in supplied_df for term in terms)
        else {term: sum(1 for other_tf, _ in docs if term in other_tf) for term in terms}
    )
    idf_by_term = {}
    for term in terms:
        # A supplied df (including 0) is the tenant corpus speaking;
        # only an unknown term falls back to the candidate frequency.
        df = supplied_df[term] if term in supplied_df else candidate_df[term]
        df = min(doc_count, max(0, df))
        idf_by_term[term] = math.log(1.0 + (doc_count - df + 0.5) / (df + 0.5))
    scored: list[dict] = []
    for candidate, (tf, length) in zip(admissible, docs, strict=True):
        bm25 = 0.0
        present = 0
        for term in terms:
            freq = tf.get(term, 0.0)
            if freq <= 0:
                continue
            present += 1
            denom = freq + config.k1 * (1.0 - config.b + config.b * length / avgdl)
            bm25 += idf_by_term[term] * freq * (config.k1 + 1.0) / denom
        # Coordination factor (classic Lucene coord): a document matching
        # every query term must not lose to a shorter partial match that
        # happens to carry the one rare term.
        coverage = (present / len(terms)) if terms else 0.0
        bm25 *= coverage
        exact = _is_exact(candidate, query_codes)
        scored.append(
            {
                "candidate": candidate,
                "bm25": bm25,
                "coverage": coverage,
                "exact": exact,
                "partial": not exact and _is_partial_code(candidate, query_codes),
                "rrf": 0.0,
                "tie": _tie_key(candidate),
            }
        )

    # RRF over channel ranks (1-based). Membership is the arm's word: a
    # missing or zero channel score contributes nothing. Equal scores
    # share one rank (1 + number of strictly better documents).
    def assign_rrf(weight: float, value) -> None:
        entries = [
            (score, row) for row in scored if (score := value(row)) is not None and score > 0
        ]
        # Equal scores share a rank, so tie order inside a channel
        # cannot change any RRF value; the final sort breaks ties.
        entries.sort(key=lambda entry: -entry[0])
        rank = 0
        previous: float | None = None
        for position, (score, row) in enumerate(entries, start=1):
            if previous is None or score != previous:
                rank = position
                previous = score
            row["rrf"] += weight / (config.rrf_k + rank)

    assign_rrf(config.weight_bm25, lambda r: r["bm25"])
    assign_rrf(config.weight_fts, lambda r: r["candidate"].fts_rank)
    assign_rrf(config.weight_trgm, lambda r: r["candidate"].trgm_similarity)

    # Exact tier first, then partial code, then fused score; every tie
    # breaks deterministically so the matched variant is stable.
    scored.sort(
        key=lambda r: (
            0 if r["exact"] else 1 if r["partial"] else 2,
            -r["rrf"],
            -r["bm25"],
            *r["tie"],
        )
    )

    best_bm25 = max((r["bm25"] for r in scored), default=0.0)

    def strong(row: dict) -> bool:
        if row["exact"] or row["partial"]:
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
        if query_codes and not any(r["exact"] or r["partial"] for r in scored):
            reason = "code_not_found"
        elif all(r["coverage"] == 0 for r in scored) and not any(
            (r["candidate"].trgm_similarity or 0) >= config.trgm_threshold for r in scored
        ):
            reason = "no_term_match"
        else:
            reason = "weak_scores"
        return RankedResult([], True, reason, considered, truncated)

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
                partial_code_match=row["partial"],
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
# inside every arm, before its LIMIT, so an arm never spends its bound on
# products the filters would throw away; the outer query re-checks them
# per variant row. Each arm also reports its membership, and only member
# rows carry that channel's score into RRF.

# Option-axis keys under every spelling shops store them with, bare
# Arabic (مقاس/لون) included — the SQL mirror of _SIZE_KEYS/_COLOR_KEYS.
_SIZE_SQL_KEYS = ("size", "Size", "SIZE", "المقاس", "مقاس")
_COLOR_SQL_KEYS = (
    "color",
    "Color",
    "COLOR",
    "colour",
    "Colour",
    "COLOUR",
    "اللون",
    "لون",
)
# Arabic-Indic + Persian digits, for stored codes typed on those keyboards.
_DIGIT_TRANSLATE = "'٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789'"


def _option_sql(alias: str, keys: tuple[str, ...]) -> str:
    parts = ", ".join(f"{alias}.option_values->>'{key}'" for key in keys)
    return f"coalesce({parts}, '')"


def _code_sql(expr: str) -> str:
    """SQL mirror of normalize_code: digits folded, separators dropped."""
    return (
        f"regexp_replace(translate(upper(coalesce({expr}, '')), "
        f"{_DIGIT_TRANSLATE}), '[^A-Z0-9]', '', 'g')"
    )


def _anchored_regex(value: str, *, nisba_suffix: bool = False) -> str:
    """Whole-value filter pattern: size L must not admit XL by substring."""
    suffix = r"(?:ي[ةه])?" if nisba_suffix else ""
    return f"^(?:{arabic_regex(value.strip())}){suffix}$"


def _filter_fragments(filters: ProductSearchFilters, binds: dict) -> tuple[str, str]:
    """(arm_sql, row_sql) hard-filter fragments; binds filled in place.

    ``arm_sql`` gates a product row ``p`` (variant-level filters become
    an EXISTS over that product's active variants); ``row_sql`` gates a
    concrete product+variant row ``p``/``v``. Both are ``" AND ..."`` or
    empty. The exact arm uses ``row_sql`` so the exact variant itself —
    not a sibling — must satisfy the filters.
    """
    product_clauses: list[str] = []
    if filters.material is not None:
        # كتان filter, كتانية stored (and vice versa) is the same fabric.
        binds["f_material"] = _anchored_regex(filters.material, nisba_suffix=True)
        product_clauses.append("(btrim(coalesce(p.material, '')) ~* :f_material)")
    if filters.category_id is not None:
        binds["f_category"] = filters.category_id
        product_clauses.append("p.category_id = :f_category")
    if filters.brand_id is not None:
        binds["f_brand"] = filters.brand_id
        product_clauses.append("p.brand_id = :f_brand")

    def variant_clauses(alias: str) -> list[str]:
        clauses: list[str] = []
        if filters.size is not None:
            clauses.append(f"(btrim({_option_sql(alias, _SIZE_SQL_KEYS)}) ~* :f_size)")
        if filters.color is not None:
            clauses.append(f"(btrim({_option_sql(alias, _COLOR_SQL_KEYS)}) ~* :f_color)")
        if filters.min_price is not None:
            clauses.append(f"{alias}.price >= :f_min_price")
        if filters.max_price is not None:
            clauses.append(f"{alias}.price <= :f_max_price")
        if filters.warehouse_id is not None:
            stock = "ib.on_hand - ib.quarantined - ib.reserved"
            condition = f"AND {stock} > 0" if filters.in_stock_only else ""
            clauses.append(
                "EXISTS (SELECT 1 FROM inventory_balances ib WHERE ib.tenant_id = :t "
                f"AND ib.variant_id = {alias}.id AND ib.warehouse_id = :f_warehouse "
                f"{condition})"
            )
        elif filters.in_stock_only:
            clauses.append(
                "EXISTS (SELECT 1 FROM inventory_balances ib WHERE ib.tenant_id = :t "
                f"AND ib.variant_id = {alias}.id "
                "AND ib.on_hand - ib.quarantined - ib.reserved > 0)"
            )
        return clauses

    if filters.size is not None:
        binds["f_size"] = _anchored_regex(filters.size)
    if filters.color is not None:
        binds["f_color"] = _anchored_regex(filters.color)
    if filters.min_price is not None:
        binds["f_min_price"] = filters.min_price
    if filters.max_price is not None:
        binds["f_max_price"] = filters.max_price
    if filters.warehouse_id is not None:
        binds["f_warehouse"] = filters.warehouse_id

    arm_clauses = list(product_clauses)
    if variant_clauses("fv"):
        arm_clauses.append(
            "EXISTS (SELECT 1 FROM product_variants fv WHERE fv.tenant_id = :t "
            "AND fv.product_id = p.id AND fv.is_active AND "
            + " AND ".join(variant_clauses("fv"))
            + ")"
        )
    row_clauses = product_clauses + variant_clauses("v")

    def join(clauses: list[str]) -> str:
        return (" AND " + " AND ".join(clauses)) if clauses else ""

    return join(arm_clauses), join(row_clauses)


def _options_lateral(alias: str, variant_alias: str) -> str:
    """Every option value of a variant as one text, computed once."""
    return (
        f"LEFT JOIN LATERAL (SELECT string_agg(ov.value, ' ') AS options_text "
        f"FROM jsonb_each_text(coalesce({variant_alias}.option_values, "
        f"'{{}}'::jsonb)) ov) {alias} ON true"
    )


def _lexical_arm(token_names: list[str], arm_filter_sql: str) -> str:
    def own(name: str) -> str:
        # Variant-own text: SKU, EVERY option value (any key, so a
        # خامة/قماش option recalls too) and identifiers.
        return (
            f"(coalesce(v.sku, '') ~* :{name} "
            f"OR coalesce(opts.options_text, '') ~* :{name} OR EXISTS ("
            "SELECT 1 FROM product_identifiers pi WHERE pi.tenant_id = :t "
            f"AND pi.variant_id = v.id AND pi.value ~* :{name}))"
        )

    # Variant-own matches are computed ONCE per variant/token and rolled
    # up per product (scoped = some variant owns this word). The naive
    # correlated form re-scans every variant for every token of every
    # product — measured ~0.8s on 2k products; this form is one pass.
    own_cols = ", ".join(f"{own(n)} AS m{i}" for i, n in enumerate(token_names))
    scoped_cols = ", ".join(f"bool_or(m{i}) AS s{i}" for i in range(len(token_names)))
    # Product text: a material/brand/category/description word recalls
    # the product even when the title never mentions it.
    product_text = "concat_ws(' ', p.title, p.slug, p.description, p.material, cat.name, br.name)"
    satisfied = " AND ".join(
        f"(vm.m{i} OR (({product_text} ~* :{n} "
        f"OR coalesce(vm.vtitle, '') ~* :{n}) AND NOT sc.s{i}))"
        for i, n in enumerate(token_names)
    )
    product_all = " AND ".join(f"{product_text} ~* :{n}" for n in token_names)
    return (
        "SELECT lexical.id FROM ("
        "WITH vm AS MATERIALIZED ("
        "SELECT v.product_id, v.title AS vtitle, " + own_cols + " "
        "FROM product_variants v " + _options_lateral("opts", "v") + " "
        "WHERE v.tenant_id = :t AND v.is_active), "
        "sc AS MATERIALIZED (SELECT product_id, " + scoped_cols + " FROM vm GROUP BY product_id) "
        "SELECT DISTINCT p.id, p.title FROM products p "
        "LEFT JOIN categories cat ON cat.id = p.category_id AND cat.tenant_id = :t "
        "LEFT JOIN brands br ON br.id = p.brand_id AND br.tenant_id = :t "
        "LEFT JOIN sc ON sc.product_id = p.id "
        "LEFT JOIN vm ON vm.product_id = p.id "
        "WHERE p.tenant_id = :t AND p.status = 'active'" + arm_filter_sql + " AND ("
        f"({satisfied}) "
        "OR (sc.product_id IS NULL AND (" + product_all + "))) "
        "ORDER BY p.title, p.id "
        "LIMIT :arm_limit) lexical"
    )


def candidate_sql(
    query: str, filters: ProductSearchFilters, config: RankingConfig
) -> tuple[str, dict]:
    """The bounded candidate query and its binds (unit-testable shape)."""
    raw_tokens = [tok.strip(".,;:!?؟،؛()[]{}\"'") for tok in query.split()]
    tokens = list(dict.fromkeys(tok for tok in raw_tokens if tok))[: config.max_query_terms]

    def token_regex(token: str) -> str:
        # A code typed with _ or . separators («HERO_M») must match the
        # stored dash form in the lexical arm too, not only exact.
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-/_.]*", token):
            token = re.sub(r"[_.]+", "-", token)
        return arabic_regex(token)

    token_binds = {f"pt{i}": token_regex(tok) for i, tok in enumerate(tokens)}
    # FTS matches stored lexemes, so it gets the raw (folded-only) tokens;
    # canonical/skeleton terms are BM25's vocabulary, not search_ts's.
    fts_terms = [t for t in dict.fromkeys(fold_text(tok) for tok in _TOKEN_RE.findall(query)) if t]
    binds: dict = {
        "raw_q": query.strip(),
        # [''] sentinel: ANY() needs a typed list; the <> '' guards in
        # SQL keep an empty stored code from matching it.
        "codes": list(_query_codes(query)) or [""],
        "fts_q": " | ".join(fts_terms),
        "arm_limit": config.arm_limit,
        "row_limit": config.max_variant_rows,
        "trgm_threshold": config.trgm_threshold,
        **token_binds,
    }
    arm_filter_sql, row_filter_sql = _filter_fragments(filters, binds)
    lexical = (
        _lexical_arm(list(token_binds), arm_filter_sql)
        if token_binds
        else "SELECT p.id FROM products p WHERE false"
    )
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
    # How many query tokens this variant itself matches: the matched
    # variant must survive the row LIMIT ahead of its siblings.
    variant_match = (
        " + ".join(
            "(CASE WHEN concat_ws(' ', v.sku, v.title, opts.options_text) "
            f"~* :{name} THEN 1 ELSE 0 END)"
            for name in token_binds
        )
        if token_binds
        else "0"
    )
    exact_variant = (
        f"({_code_sql('v.sku')} <> '' AND {_code_sql('v.sku')} = ANY(:codes) "
        "OR EXISTS (SELECT 1 FROM product_identifiers pi "
        "WHERE pi.tenant_id = :t AND pi.variant_id = v.id "
        f"AND {_code_sql('pi.value')} <> '' AND {_code_sql('pi.value')} = ANY(:codes)))"
    )
    sql = f"""
    WITH exact_ids AS MATERIALIZED (
        SELECT DISTINCT v.product_id AS id FROM product_variants v
        JOIN products p ON p.id = v.product_id AND p.tenant_id = :t
             AND p.status = 'active'
        WHERE v.tenant_id = :t AND v.is_active AND {exact_variant}{row_filter_sql}
        ORDER BY 1
        LIMIT :arm_limit
    ), fts_ids AS MATERIALIZED (
        SELECT p.id FROM products p
        WHERE p.tenant_id = :t AND p.status = 'active'
          AND :fts_q <> '' AND p.search_ts @@ to_tsquery('simple', :fts_q){arm_filter_sql}
        ORDER BY ts_rank(p.search_ts, to_tsquery('simple', :fts_q)) DESC, p.id
        LIMIT :arm_limit
    ), trgm_ids AS MATERIALIZED (
        SELECT p.id FROM products p
        WHERE p.tenant_id = :t AND p.status = 'active'
          AND word_similarity(:raw_q, p.title) >= :trgm_threshold{arm_filter_sql}
        ORDER BY word_similarity(:raw_q, p.title) DESC, p.id
        LIMIT :arm_limit
    ), lexical_ids AS MATERIALIZED ({lexical}
    ), candidate_ids AS MATERIALIZED (
        SELECT id,
               bool_or(src = 'exact') AS exact_src,
               bool_or(src = 'fts') AS fts_src,
               bool_or(src = 'trgm') AS trgm_src,
               bool_or(src = 'lexical') AS lexical_src
        FROM (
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
           (SELECT coalesce(array_agg(pi.value ORDER BY pi.value), '{{}}'::text[])
            FROM product_identifiers pi
            WHERE pi.tenant_id = :t AND pi.variant_id = v.id) AS identifiers,
           v.price,{stock_cols}
           {exact_variant} AS exact_match,
           CASE WHEN ci.fts_src
                THEN ts_rank(p.search_ts, to_tsquery('simple', :fts_q)) END AS fts_rank,
           CASE WHEN ci.trgm_src
                THEN word_similarity(:raw_q, p.title) END AS trgm_similarity,
           ({variant_match}) AS variant_match_count
    FROM candidate_ids ci
    JOIN products p ON p.id = ci.id AND p.tenant_id = :t AND p.status = 'active'
    LEFT JOIN categories cat ON cat.id = p.category_id AND cat.tenant_id = :t
    LEFT JOIN brands br ON br.id = p.brand_id AND br.tenant_id = :t
    LEFT JOIN product_variants v
           ON v.product_id = p.id AND v.tenant_id = :t AND v.is_active
    {_options_lateral("opts", "v")}
    WHERE true{row_filter_sql}
    ORDER BY exact_match DESC, variant_match_count DESC, ci.lexical_src DESC,
             fts_rank DESC NULLS LAST, trgm_similarity DESC NULLS LAST,
             p.title, p.id, v.id NULLS LAST
    LIMIT :row_limit
    """
    return sql, binds


def _word_count_sql(expr: str) -> str:
    return (
        f"(CASE WHEN btrim(coalesce({expr}, '')) = '' THEN 0 "
        f"ELSE cardinality(regexp_split_to_array(btrim({expr}), '\\s+')) END)"
    )


async def _corpus_stats(
    session: AsyncSession, tenant_id: uuid.UUID, query: str, config: RankingConfig
) -> CorpusStats:
    """Tenant-corpus N/df/avgdl in ONE aggregate query.

    Documents mirror the ranker's: one active variant of an active
    product (variant-less product = one document), same fields, same
    weights. Only this tenant's rows are counted — IDF and length
    normalisation never see another shop's catalogue or merely the
    candidate set.
    """
    pairs: dict[str, str] = {}
    for token in _TOKEN_RE.findall(query):
        pairs.setdefault(canonical_term(token), token)
    pairs = dict(list(pairs.items())[: config.max_query_terms])
    binds: dict = {"t": tenant_id}
    df_filters = []
    for i, token in enumerate(pairs.values()):
        pattern = arabic_regex(token)
        if token.isascii():
            # Word boundaries: the size term «m» must not count every
            # document whose Latin text contains the letter.
            pattern = rf"\m(?:{pattern})\M"
        binds[f"df{i}"] = pattern
        df_filters.append(f"count(*) FILTER (WHERE doc_text ~* :df{i}) AS df_{i}")
    doc_len = " + ".join(
        [
            f"3 * {_word_count_sql('p.title')}",
            f"2 * {_word_count_sql('v.title')}",
            f"2 * {_word_count_sql('cat.name')}",
            f"2 * {_word_count_sql('br.name')}",
            f"2 * {_word_count_sql('p.material')}",
            f"2 * {_word_count_sql('opts.options_text')}",
            f"1 * {_word_count_sql('p.description')}",
        ]
    )
    select = ", ".join(["count(*) AS n", "coalesce(avg(doc_len), 0) AS avgdl", *df_filters])
    row = (
        await session.execute(
            text(
                "WITH docs AS MATERIALIZED ("
                "SELECT concat_ws(' ', p.title, p.description, p.material, "
                "cat.name, br.name, v.title, v.sku, opts.options_text, "
                "ids.identifiers_text) AS doc_text, "
                f"({doc_len}) AS doc_len "
                "FROM products p "
                "LEFT JOIN categories cat ON cat.id = p.category_id AND cat.tenant_id = :t "
                "LEFT JOIN brands br ON br.id = p.brand_id AND br.tenant_id = :t "
                "LEFT JOIN product_variants v ON v.product_id = p.id "
                "AND v.tenant_id = :t AND v.is_active "
                + _options_lateral("opts", "v")
                + " LEFT JOIN LATERAL (SELECT string_agg(pi.value, ' ') "
                "AS identifiers_text FROM product_identifiers pi "
                "WHERE pi.tenant_id = :t AND pi.variant_id = v.id) ids ON true "
                "WHERE p.tenant_id = :t AND p.status = 'active') "
                f"SELECT {select} FROM docs"
            ),
            binds,
        )
    ).one()
    doc_count = int(row.n or 0)
    avgdl = float(row.avgdl or 0) or None
    return CorpusStats(
        doc_count=doc_count,
        doc_freq={term: int(getattr(row, f"df_{i}") or 0) for i, term in enumerate(pairs)},
        avgdl=avgdl if doc_count else None,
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
    Price/stock on each hit are the live structured values read after
    ranking, not anything from an index; with a branch filter the stock
    is that branch's, and a matched variant deactivated in between keeps
    its identity with ``None`` facts instead of a substituted sibling.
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
            identifiers=tuple(r.identifiers or ()),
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
    stats = await _corpus_stats(session, tenant_id, query, config)
    result = rank_candidates(
        candidates, tenant_id, query, filters=filters, stats=stats, limit=limit, config=config
    )
    if (
        result.abstained
        and result.candidates_considered == 0
        and result.reason == "no_term_match"
        and filters != ProductSearchFilters()
    ):
        # The arms already applied the hard filters, so an empty
        # candidate set under active filters is the filters speaking.
        result.reason = "no_candidates_after_filters"
    # Fresh hydration for the final hits only: live price + available
    # stock from the structured tables, read after ranking.
    variant_ids = [h.variant_id for h in result.hits if h.variant_id is not None]
    if variant_ids:
        binds = {"t": tenant_id, "ids": variant_ids}
        branch = ""
        if filters.warehouse_id is not None:
            binds["f_warehouse"] = filters.warehouse_id
            branch = " AND ib.warehouse_id = :f_warehouse"
        fresh = (
            await session.execute(
                text(
                    "SELECT v.id, v.price, "
                    "coalesce(sum(ib.on_hand - ib.quarantined - ib.reserved), 0) "
                    "AS available_stock FROM product_variants v "
                    "LEFT JOIN inventory_balances ib "
                    "ON ib.tenant_id = :t AND ib.variant_id = v.id" + branch + " "
                    "WHERE v.tenant_id = :t AND v.is_active AND v.id = ANY(:ids) "
                    "GROUP BY v.id, v.price"
                ),
                binds,
            )
        ).all()
        by_id = {r.id: r for r in fresh}
        for hit in result.hits:
            if hit.variant_id is None:
                continue
            row = by_id.get(hit.variant_id)
            if row is None:
                # Deactivated/deleted since candidate retrieval: keep the
                # matched variant, admit the facts are unknown.
                hit.price = None
                hit.available_stock = None
            else:
                hit.price = row.price
                hit.available_stock = int(row.available_stock)
    return result
