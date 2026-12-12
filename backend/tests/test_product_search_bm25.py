"""Golden tests: BM25 + RRF product ranking (flag off = current behaviour).

Egyptian shop Arabic, broken plurals, nisba adjectives, gendered colours,
typos (trigram channel), exact SKU/barcode supremacy, hard filters before
ranking, matched-variant correctness, tenant isolation, honest abstention,
and a latency budget on a synthetic catalogue. Pure-ranker tests need no
database; the SQL shape is asserted statically and the flag-off path is
exercised with a fake session.
"""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid
from decimal import Decimal

import pytest

from app.core.product_search_ranking import (
    Candidate,
    CorpusStats,
    ProductSearchFilters,
    RankingConfig,
    candidate_sql,
    canonical_term,
    rank_candidates,
    tokenize,
)

TENANT = uuid.uuid4()
OTHER = uuid.uuid4()
BRANCH = uuid.uuid4()


def cand(
    title,
    *,
    tenant=TENANT,
    sku=None,
    options=None,
    price=None,
    stock=None,
    material=None,
    description=None,
    identifiers=(),
    exact=False,
    fts=None,
    trgm=None,
    product_id=None,
    category=None,
    brand=None,
):
    return Candidate(
        product_id=product_id or uuid.uuid4(),
        tenant_id=tenant,
        title=title,
        description=description,
        category_name=category,
        brand_name=brand,
        material=material,
        variant_id=uuid.uuid4(),
        sku=sku,
        option_values=options or {},
        identifiers=identifiers,
        price=Decimal(price) if price is not None else None,
        available_stock=stock,
        stock_by_warehouse={str(BRANCH): stock} if stock is not None else {},
        exact_match=exact,
        fts_rank=fts,
        trgm_similarity=trgm,
    )


def catalogue():
    return [
        cand(
            "قميص كتان أبيض فاخر",
            sku="HERO-M",
            material="كتان",
            options={"color": "أبيض", "size": "M"},
            price=650,
            stock=4,
            identifiers=("6229998887776",),
            description="قميص صيفي خفيف",
        ),
        cand(
            "قميص قطن أزرق",
            sku="SH-BLU-L",
            material="قطن",
            options={"color": "أزرق", "size": "L"},
            price=450,
            stock=9,
        ),
        cand(
            "بنطلون جينز أسود",
            sku="JN-BLK-32",
            material="جينز",
            options={"color": "أسود", "size": "32"},
            price=800,
            stock=0,
        ),
        cand(
            "فستان شيفون أحمر",
            sku="DR-RED-S",
            material="شيفون",
            options={"color": "أحمر", "size": "S"},
            price=1200,
            stock=3,
        ),
        cand(
            "بلوزة كتان بيج",
            sku="BL-BGE-M",
            material="كتان",
            options={"color": "بيج", "size": "M"},
            price=520,
            stock=6,
        ),
        cand(
            "جاكيت صوف رمادي",
            sku="JK-GRY-XL",
            material="صوف",
            options={"color": "رمادي", "size": "XL"},
            price=1500,
            stock=2,
        ),
    ]


STATS = CorpusStats(doc_count=2000, doc_freq={})


def rank(query, candidates=None, **kwargs):
    kwargs.setdefault("stats", STATS)
    return rank_candidates(
        candidates if candidates is not None else catalogue(), TENANT, query, **kwargs
    )


# --- Arabic canonicalisation ---------------------------------------------------


def test_canonical_terms_meet_across_spellings():
    assert canonical_term("قمصان") == canonical_term("قميص")
    assert canonical_term("بناطيل") == canonical_term("بنطلون")
    assert canonical_term("كتانية") == canonical_term("كتان")
    assert canonical_term("بيضاء") == canonical_term("أبيض")
    assert canonical_term("سوداء") == canonical_term("أسود")
    assert canonical_term("احمر") == canonical_term("أحمر")
    assert canonical_term("حقيبه") == canonical_term("حقيبة")
    # A short singular skeleton is a different name, never widened.
    assert canonical_term("أحمد") != canonical_term("محمد")
    assert tokenize("قميص ٠٠٢") == [canonical_term("قميص"), "002"]


# --- Golden Egyptian queries -----------------------------------------------------


@pytest.mark.parametrize(
    "query,expected_sku",
    [
        ("قمصان كتانية بيضاء", "HERO-M"),  # plural + nisba + gendered colour
        ("قميص كتان ابيض", "HERO-M"),  # hamza-less spelling
        ("بناطيل جينز سوداء", "JN-BLK-32"),  # broken plural + gendered colour
        ("فساتين حمراء", "DR-RED-S"),
        ("بلوزة بيج", "BL-BGE-M"),
        ("جاكيت صوف", "JK-GRY-XL"),
        ("قميص قطن", "SH-BLU-L"),
    ],
)
def test_golden_egyptian_queries_rank_expected_first(query, expected_sku):
    result = rank(query)
    assert not result.abstained, result.reason
    assert result.hits[0].matched_sku == expected_sku
    assert result.hits[0].coverage == 1.0


def test_bm25_idf_rare_term_beats_common_term():
    # «كتان» appears in 2 docs, «قميص» in 2; make قميص common via stats df.
    stats = CorpusStats(doc_count=2000, doc_freq={canonical_term("قميص"): 1500})
    result = rank("قميص كتان", stats=stats)
    assert result.hits[0].matched_sku == "HERO-M"
    # Length normalisation: same terms, shorter document wins.
    short = cand("قميص كتان", sku="SHORT")
    long = cand("قميص كتان " + "وصف طويل مكرر " * 12, sku="LONG", description="كلام كتير " * 20)
    result = rank("قميص كتان", [long, short])
    assert result.hits[0].matched_sku == "SHORT"


def test_typo_query_uses_trigram_channel():
    candidates = catalogue()
    candidates[0].trgm_similarity = 0.67  # قميش كتان ~ قميص كتان أبيض فاخر
    result = rank("قميش كتان", candidates)
    assert not result.abstained
    assert result.hits[0].matched_sku == "HERO-M"


def test_rrf_weights_are_configurable():
    a = cand("قميص كتان", sku="A", fts=0.9, trgm=0.1)
    b = cand("قميص كتان أبيض", sku="B", fts=0.1, trgm=0.9)
    fused = rank("قميص كتان", [a, b])
    assert fused.hits[0].rrf >= fused.hits[1].rrf
    trgm_heavy = RankingConfig(weight_bm25=0.0, weight_fts=0.0, weight_trgm=5.0)
    result = rank("قميص كتان", [a, b], config=trgm_heavy)
    assert result.hits[0].matched_sku == "B"


# --- Exact supremacy -------------------------------------------------------------


@pytest.mark.parametrize("query", ["HERO-M", "hero m", "6229998887776", "٦٢٢٩٩٩٨٨٨٧٧٧٦"])
def test_exact_sku_and_barcode_always_first(query):
    candidates = catalogue()
    # A text-stronger rival must never outvote the exact code.
    rival = cand("HERO-M قميص كتان أبيض فاخر", sku="RIVAL", fts=9.9, trgm=0.99)
    result = rank(query, [rival, *candidates])
    assert result.hits[0].matched_sku == "HERO-M"
    assert result.hits[0].exact_match is True


def test_exact_survives_candidate_truncation():
    fillers = [cand(f"قميص موديل {i}", sku=f"F-{i}") for i in range(50)]
    hero = cand("قميص كتان", sku="HERO-M")
    result = rank("HERO-M", [*fillers, hero], config=RankingConfig(max_candidates=10))
    assert result.truncated is True
    assert result.hits[0].matched_sku == "HERO-M"
    assert result.candidates_considered == 51


# --- Hard filters before ranking ---------------------------------------------------


def test_filters_are_hard_and_pre_ranking():
    assert rank("قميص", filters=ProductSearchFilters(size="XXL")).abstained
    result = rank("قميص كتان", filters=ProductSearchFilters(size="M", color="أبيض"))
    assert [h.matched_sku for h in result.hits] == ["HERO-M"]
    result = rank("قميص", filters=ProductSearchFilters(material="كتانية"))
    assert [h.matched_sku for h in result.hits] == ["HERO-M"]
    result = rank("قميص كتان", filters=ProductSearchFilters(max_price=Decimal(600)))
    assert all(h.price <= 600 for h in result.hits)
    assert "HERO-M" not in [h.matched_sku for h in result.hits]
    result = rank("بنطلون", filters=ProductSearchFilters(in_stock_only=True))
    assert result.abstained  # only match has zero available stock
    result = rank(
        "قميص كتان",
        filters=ProductSearchFilters(warehouse_id=BRANCH, in_stock_only=True),
    )
    assert result.hits[0].matched_sku == "HERO-M"
    assert result.hits[0].available_stock == 4
    other_branch = rank("قميص كتان", filters=ProductSearchFilters(warehouse_id=uuid.uuid4()))
    assert other_branch.abstained


def test_matched_variant_is_the_filter_satisfying_one():
    product_id = uuid.uuid4()
    beige_l = cand(
        "قميص كتان",
        sku="BEIGE-L",
        product_id=product_id,
        options={"color": "بيج", "size": "L"},
        price=500,
        stock=5,
    )
    white_m = cand(
        "قميص كتان",
        sku="WHITE-M",
        product_id=product_id,
        options={"color": "أبيض", "size": "M"},
        price=550,
        stock=5,
    )
    result = rank(
        "قميص كتان", [beige_l, white_m], filters=ProductSearchFilters(color="أبيض", size="M")
    )
    assert [h.matched_sku for h in result.hits] == ["WHITE-M"]
    # Without filters the product appears once, with its best variant.
    result = rank("قميص كتان", [beige_l, white_m])
    assert len(result.hits) == 1


# --- Isolation + abstention --------------------------------------------------------


def test_tenant_isolation_in_ranker():
    foreign = cand("قميص كتان أبيض فاخر", tenant=OTHER, sku="HERO-M", exact=True)
    result = rank("HERO-M", [foreign, *catalogue()])
    assert all(h.matched_sku != "HERO-M" or h.exact_match for h in result.hits)
    assert len([h for h in result.hits if h.matched_sku == "HERO-M"]) == 1
    only_foreign = rank("قميص كتان", [foreign])
    assert only_foreign.abstained and not only_foreign.hits


@pytest.mark.parametrize("query", ["موبايل سامسونج", "ثلاجة كبيرة", ""])
def test_weak_or_empty_query_abstains_honestly(query):
    result = rank(query)
    assert result.abstained and result.hits == [] and result.reason


def test_full_coverage_never_abstains_on_collapsed_idf():
    # Every candidate matches every term -> IDF ~ 0 -> absolute BM25 tiny,
    # but the match is exact and must not abstain.
    candidates = [cand("قميص كتان", sku=f"S-{i}") for i in range(5)]
    stats = CorpusStats(
        doc_count=5, doc_freq={canonical_term("قميص"): 5, canonical_term("كتان"): 5}
    )
    result = rank("قميص كتان", candidates, stats=stats)
    assert not result.abstained and len(result.hits) == 5


# --- SQL shape + flag --------------------------------------------------------------


def test_candidate_sql_is_tenant_scoped_bounded_and_fresh():
    sql, binds = candidate_sql(
        "قميص كتان",
        ProductSearchFilters(
            size="M", warehouse_id=BRANCH, in_stock_only=True, max_price=Decimal(700)
        ),
        RankingConfig(),
    )
    # Every arm tenant-scoped; bounds present; price/stock from structured
    # tables, never from search_ts text.
    assert sql.count("tenant_id = :t") >= 8
    assert "LIMIT :arm_limit" in sql and "LIMIT :row_limit" in sql
    assert "inventory_balances" in sql and "v.price" in sql
    assert "word_similarity" in sql and "search_ts @@" in sql
    assert "on_hand - ib.quarantined - ib.reserved" in sql
    assert binds["arm_limit"] == 200 and binds["row_limit"] == 1000


def test_flag_off_is_current_behaviour_and_bad_flag_raises(monkeypatch):
    from app.core import search as search_mod
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "product_search_bm25", "off")
    assert search_mod._bm25_enabled() is False
    monkeypatch.setattr(settings, "product_search_bm25", "on")
    assert search_mod._bm25_enabled() is True
    monkeypatch.setattr(settings, "product_search_bm25", "banana")
    with pytest.raises(ValueError):
        search_mod._bm25_enabled()


def test_flag_off_search_never_calls_ranked_arm(monkeypatch):
    from app.core import search as search_mod
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "product_search_bm25", "off")

    class FakeResult:
        def all(self):
            return []

    class FakeSession:
        bind = None  # non-Postgres dialect -> legacy arm, no ranked call

        async def execute(self, *args, **kwargs):
            return FakeResult()

    hits = asyncio.run(
        search_mod.PostgresSearch().search(FakeSession(), TENANT, "قميص", entity_types=["product"])
    )
    assert hits == []


# --- Latency budget ------------------------------------------------------------------


def test_ranking_latency_p50_p95_on_synthetic_catalogue():
    kinds = ["قميص", "بنطلون", "فستان", "جاكيت", "بلوزة", "تيشيرت"]
    mats = ["قطن", "كتان", "جينز", "صوف", "شيفون"]
    cols = ["أبيض", "أسود", "بيج", "أزرق", "أحمر", "أخضر"]
    candidates = [
        cand(
            f"{kinds[i % 6]} {mats[i % 5]} {cols[i % 6]} موديل {i}",
            sku=f"SKU-{i}",
            material=mats[i % 5],
            options={"color": cols[i % 6], "size": "M"},
            price=300 + i % 700,
            stock=5,
            description="خامة مريحة للبس اليومي",
            trgm=0.4,
            fts=0.1,
        )
        for i in range(2000)
    ]
    config = RankingConfig(max_candidates=2000)
    queries = ["قميص كتان أبيض", "بناطيل جينز", "فستان أحمر", "جاكيت صوف"] * 10
    durations = []
    for query in queries:
        start = time.perf_counter()
        result = rank(query, candidates, config=config)
        durations.append((time.perf_counter() - start) * 1000)
        assert result.hits, query
    durations.sort()
    p50 = statistics.median(durations)
    p95 = durations[int(0.95 * len(durations)) - 1]
    print(f"\nBM25 rank 2000 candidates: p50={p50:.1f}ms p95={p95:.1f}ms")
    assert p95 < 250, f"p95 {p95:.1f}ms over budget"
