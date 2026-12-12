"""Golden-set characterization for product search (no database).

The golden file records DESIRED Egyptian-Arabic behaviour. Cases the
current implementation already satisfies must keep passing; cases marked
``known_gap`` are measured misses — this test asserts they still miss, so
fixing one forces the golden file (and the gap report) to be updated in
the same change instead of silently drifting. DB-only surfaces
(customer_agent FTS/trgm, si_product) are covered by
test_product_search_golden_db.py and are never counted as green here.
"""

from __future__ import annotations

import pytest

from tests.golden.product_search_harness import SIMULATED_SURFACES, load_golden, run_all

GOLDEN = load_golden()
RESULTS = {r["id"]: r for r in run_all(GOLDEN)}

REQUIRED_CATEGORIES = {
    "name", "arabic_fold", "synonym_color", "gendered_color", "broken_plural",
    "nisba_material", "synonym_product", "typo", "sku", "barcode", "size",
    "matched_variant", "matched_variant_mismatch", "tenant_isolation",
    "season_filter", "material_filter", "price_filter", "stock_filter",
    "branch_filter", "availability", "color_size_filter", "edge",
}


def test_golden_covers_every_required_axis():
    categories = {c["category"] for c in GOLDEN["cases"]}
    assert REQUIRED_CATEGORIES <= categories, REQUIRED_CATEGORIES - categories
    tenants = {p["tenant"] for p in GOLDEN["seed"]["products"]}
    assert tenants == {"a", "b"}, "tenant B canary seed is required"
    ids = [c["id"] for c in GOLDEN["cases"]]
    assert len(ids) == len(set(ids)), "case ids must be unique"


@pytest.mark.parametrize(
    "case", [c for c in GOLDEN["cases"] if c["surface"] in SIMULATED_SURFACES],
    ids=lambda c: c["id"],
)
def test_golden_case_characterization(case):
    result = RESULTS[case["id"]]
    assert result["executed"]
    if case["known_gap"]:
        assert not result["passed"], (
            f"{case['id']} now passes: remove known_gap and update the gap report"
        )
    else:
        assert result["passed"], result


def test_db_only_cases_are_declared_not_simulated():
    db_only = [c for c in GOLDEN["cases"] if c["surface"] not in SIMULATED_SURFACES]
    assert db_only, "customer_agent/si_product expectations must stay recorded"
    for case in db_only:
        assert not RESULTS[case["id"]]["executed"]
