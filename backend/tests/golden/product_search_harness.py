"""Pure-Python characterization harness for the product-search golden set.

This is NOT production search code and implements no new search behaviour.
It mirrors, in memory, the semantics the current surfaces already have, so
the golden set can be measured without a database:

- ``matched``       global search / catalog page / stock view / till grid:
                    token-AND where a token some variant matches by
                    colour/size/SKU/barcode is variant-scoped (the rule in
                    ``app/core/search.py`` PostgresSearch,
                    ``catalog/services/products.py`` _product_filters and
                    ``pos/stock_view.py`` variant_token_condition), using the
                    real ``arabic_regex`` from ``app/core/sql.py``.
                    Active products only (global-search rule; the catalog
                    page's no-status-filter divergence is in the report).
- ``catalog_filter``  season/material/status params of GET /products/page
                    (exact label, case/space-insensitive). Unknown params
                    (price_*) are ignored exactly as the endpoint ignores
                    them today, which is what makes those cases gaps.
- ``stock_filter``  StockViewService size/color/status/warehouse filters
                    (branch scope narrows the balance, never sums branches;
                    archived excluded, draft included, as in _stock_query).
- ``scan``          exact identifier resolve (tenant + type + value).
- ``frontend_fold`` cashier ``searchText.js`` foldText/foldedIncludes mirror.

``customer_agent`` and ``si_product`` need Postgres FTS/trgm and their own
SQL; the harness records them as not-executed instead of simulating them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

GOLDEN_PATH = Path(__file__).with_name("product_search_golden.json")
SIMULATED_SURFACES = {"matched", "catalog_filter", "stock_filter", "scan", "frontend_fold"}


def _arabic_regex():
    try:
        from app.core.sql import arabic_regex

        return arabic_regex
    except Exception:  # no app package on path (bare checkout): load the file
        sql_py = Path(__file__).resolve().parents[2] / "app" / "core" / "sql.py"
        namespace: dict = {}
        exec(compile(sql_py.read_text(encoding="utf-8"), str(sql_py), "exec"), namespace)
        return namespace["arabic_regex"]


arabic_regex = _arabic_regex()


def load_golden() -> dict:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


def _matches(pattern: str, text: str | None) -> bool:
    return bool(text) and re.search(pattern, text, re.IGNORECASE) is not None


def _variant_own(variant: dict, pattern: str) -> bool:
    if _matches(pattern, variant.get("sku")):
        return True
    if any(_matches(pattern, str(v)) for v in (variant.get("option_values") or {}).values()):
        return True
    return _matches(pattern, variant.get("barcode"))


def _variant_satisfied(product: dict, variant: dict, pattern: str) -> bool:
    if _variant_own(variant, pattern):
        return True
    scoped = any(_variant_own(v, pattern) for v in product["variants"])
    title_side = (
        _matches(pattern, product["title"])
        or _matches(pattern, product.get("slug"))
        or _matches(pattern, variant.get("title"))
    )
    return title_side and not scoped


def _matched(products: list[dict], query: str | None) -> tuple[list[str], list[str]]:
    tokens = (query or "").split()
    if not tokens:
        return [], []
    patterns = [arabic_regex(t) for t in tokens]
    hit_products: list[str] = []
    hit_variants: list[str] = []
    for product in products:
        if product["status"] != "active":
            continue
        if not product["variants"]:
            if all(_matches(p, product["title"]) for p in patterns):
                hit_products.append(product["key"])
            continue
        good = [
            v
            for v in product["variants"]
            if all(_variant_satisfied(product, v, p) for p in patterns)
        ]
        if good:
            hit_products.append(product["key"])
            hit_variants.extend(v["key"] for v in good)
    return hit_products, hit_variants


def _catalog_filter(products: list[dict], case: dict) -> tuple[list[str], list[str]]:
    filters = case["filters"]
    rows = []
    for product in products:
        if filters.get("status") and product["status"] != filters["status"]:
            continue
        if filters.get("season"):
            if (product.get("season") or "").strip().lower() != filters["season"].strip().lower():
                continue
        if filters.get("material"):
            if (product.get("material") or "").strip().lower() != filters["material"].strip().lower():
                continue
        # price_min/price_max: no such parameter exists on the endpoint
        # today, so they are ignored here exactly as in production.
        rows.append(product)
    if case.get("query"):
        # Catalog q uses the same matched-variant rule, but without the
        # global search's active-only restriction.
        tokens = case["query"].split()
        patterns = [arabic_regex(t) for t in tokens]
        kept = []
        for product in rows:
            if not product["variants"]:
                if all(_matches(p, product["title"]) for p in patterns):
                    kept.append(product)
            elif any(
                all(_variant_satisfied(product, v, p) for p in patterns)
                for v in product["variants"]
            ):
                kept.append(product)
        rows = kept
    return [p["key"] for p in rows], []


def _stock_filter(products: list[dict], case: dict) -> tuple[list[str], list[str]]:
    filters = case["filters"]
    branch = filters.get("warehouse")
    tokens = (case.get("query") or "").split()
    patterns = [arabic_regex(t) for t in tokens]
    hit_products: list[str] = []
    hit_variants: list[str] = []
    for product in products:
        if product["status"] == "archived":  # _stock_query excludes archived only
            continue
        for variant in product["variants"]:
            if not variant.get("is_active", True):
                continue
            options = {str(k).lower(): str(v).strip().lower() for k, v in (variant.get("option_values") or {}).items()}
            if filters.get("color") and options.get("color") != filters["color"].strip().lower():
                continue
            if filters.get("size") and options.get("size") != filters["size"].strip().lower():
                continue
            if patterns and not all(
                _variant_satisfied(product, variant, p) for p in patterns
            ):
                continue
            stock = variant.get("stock") or {}
            on_hand = stock.get(branch, 0) if branch else sum(stock.values())
            if filters.get("status") == "out" and on_hand > 0:
                continue
            if filters.get("status") == "in" and on_hand <= 0:
                continue
            hit_variants.append(variant["key"])
            if product["key"] not in hit_products:
                hit_products.append(product["key"])
    return hit_products, hit_variants


def _scan(products: list[dict], case: dict) -> tuple[list[str], list[str]]:
    for product in products:
        for variant in product["variants"]:
            if variant.get("barcode") == case["query"]:
                return [product["key"]], [variant["key"]]
    return [], []


_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و", "چ": "ج"})
_MARKS = re.compile(r"[ً-ٰٟـ]")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _fold_text(text: str) -> str:
    folded = (text or "").translate(_DIGITS).lower()
    folded = _MARKS.sub("", folded).translate(_FOLD)
    return re.sub(r"\bbeige\b", "بيج", folded).strip()


def _frontend_fold(products: list[dict], case: dict) -> tuple[list[str], list[str]]:
    tokens = [_fold_text(t) for t in (case.get("query") or "").split()]
    hit_products, hit_variants = [], []
    for product in products:
        if product["status"] != "active":
            continue
        good = []
        for variant in product["variants"]:
            haystack = _fold_text(
                " ".join(
                    [product["title"], variant.get("sku") or ""]
                    + [str(v) for v in (variant.get("option_values") or {}).values()]
                )
            )
            if all(t in haystack for t in tokens):
                good.append(variant["key"])
        if good or (not product["variants"] and all(t in _fold_text(product["title"]) for t in tokens)):
            hit_products.append(product["key"])
            hit_variants.extend(good)
    return hit_products, hit_variants


_RUNNERS = {
    "matched": lambda products, case: _matched(products, case.get("query")),
    "catalog_filter": _catalog_filter,
    "stock_filter": _stock_filter,
    "scan": _scan,
    "frontend_fold": _frontend_fold,
}


def run_case(golden: dict, case: dict) -> dict:
    """One case against tenant A. Returns actuals + pass/gap classification."""
    products = [p for p in golden["seed"]["products"] if p["tenant"] == "a"]
    if case["surface"] not in SIMULATED_SURFACES:
        return {"id": case["id"], "executed": False, "reason": "db-only surface"}
    actual_products, actual_variants = _RUNNERS[case["surface"]](products, case)
    expected = set(case["expected_products"])
    actual = set(actual_products)
    ok = actual == expected and not (actual & set(case["forbidden_products"]))
    if case.get("expected_variants") is not None:
        ok = ok and set(actual_variants) == set(case["expected_variants"])
    return {
        "id": case["id"],
        "category": case["category"],
        "surface": case["surface"],
        "executed": True,
        "known_gap": case["known_gap"],
        "passed": ok,
        "expected_products": sorted(expected),
        "actual_products": sorted(actual),
        "expected_variants": case.get("expected_variants"),
        "actual_variants": sorted(actual_variants),
        "tp": len(actual & expected),
        "fp": len(actual - expected),
        "fn": len(expected - actual),
    }


def run_all(golden: dict | None = None) -> list[dict]:
    golden = golden or load_golden()
    return [run_case(golden, case) for case in golden["cases"]]
