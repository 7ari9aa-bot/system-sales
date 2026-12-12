#!/usr/bin/env python3
"""Baseline measurement over the product-search golden set.

Pure-Python characterization of CURRENT semantics (see
tests/golden/product_search_harness.py). This measures the in-memory mirror,
not Postgres: precision/recall/top-k describe matching behaviour, and the
latencies are harness latencies, NOT database p50/p95. DB surfaces
(customer_agent FTS/trgm, si_product) are reported as not-executed; run
tests/test_product_search_golden_db.py under REQUIRE_DB=1 for those.

Usage: python3 backend/scripts/dev/product_search_baseline.py [--json]
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

from golden.product_search_harness import load_golden, run_case  # noqa: E402


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(q * len(ordered)))
    return ordered[index]


def main() -> int:
    golden = load_golden()
    results, latencies_ms = [], []
    for case in golden["cases"]:
        start = time.perf_counter()
        for _ in range(20):
            result = run_case(golden, case)
        latencies_ms.append((time.perf_counter() - start) * 1000 / 20)
        results.append(result)
    executed = [r for r in results if r["executed"]]
    not_executed = [r for r in results if not r["executed"]]
    good = [r for r in executed if not r["known_gap"]]
    gaps = [r for r in executed if r["known_gap"]]
    tp = sum(r["tp"] for r in executed)
    fp = sum(r["fp"] for r in executed)
    fn = sum(r["fn"] for r in executed)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    # top-1: first actual product (seed order) is an expected product
    top1_cases = [r for r in executed if r["expected_products"]]
    report = {
        "base_main": golden["base_main"],
        "cases_total": len(results),
        "executed": len(executed),
        "not_executed_db_only": [r["id"] for r in not_executed],
        "known_good_passed": f"{sum(r['passed'] for r in good)}/{len(good)}",
        "known_gaps_still_failing": f"{sum(not r['passed'] for r in gaps)}/{len(gaps)}",
        "gap_case_ids": [r["id"] for r in gaps],
        "unexpected_failures": [r["id"] for r in good if not r["passed"]],
        "micro_precision_vs_desired": round(precision, 4),
        "micro_recall_vs_desired": round(recall, 4),
        "micro_f1_vs_desired": round(2 * precision * recall / (precision + recall), 4)
        if precision + recall
        else 0.0,
        "harness_latency_ms": {
            "p50": round(statistics.median(latencies_ms), 3),
            "p95": round(_pct(latencies_ms, 0.95), 3),
            "note": "in-memory mirror latency, not Postgres latency",
        },
    }
    if "--json" in sys.argv:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        for key, value in report.items():
            print(f"{key}: {value}")
    return 1 if report["unexpected_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
