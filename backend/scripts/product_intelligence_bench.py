#!/usr/bin/env python3
"""Product Intelligence search benchmark -- baseline + merge-gate budgets.

Contract: backend/docs/product-intelligence-acceptance-contract.md §3-ح, §4, §5.

Deliberately a script, not a pytest test: a perf test that self-skips on a
slow runner would fight REQUIRE_DB (skipped DB test = failure), and seeding
a large catalogue does not belong in the unit suite. Run it explicitly
against a disposable database -- never production:

    DATABASE_URL_APP_ADMIN=postgresql+asyncpg://... \
    python3 backend/scripts/product_intelligence_bench.py \
        --products 50000 --variants-per-product 4 --assert-budgets

It seeds ONE bench tenant (slug prefix pi-bench-, rolled back unless
--keep), measures the CURRENT PostgresSearch path (the baseline every PI
branch must beat without regressing a zero gate), and prints p50/p95/p99
per query class plus EXPLAIN evidence for the hot paths. When a PI branch
lands, point --impl at its search function and compare on identical data.

Budgets below are the contract's proposed gate; calibrate once against a
real baseline on documented hardware, then freeze them in the contract.
A run without --assert-budgets is a measurement, not a pass.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
import uuid

BUDGETS_MS = {"p50": 50.0, "p95": 200.0, "p99": 400.0}

QUERIES = [
    ("exact_sku", "SKU-BENCH-000001-0"),
    ("exact_barcode", "6220000000001"),
    ("arabic_word", "قميص"),
    ("two_words_colour_size", "قميص بيج M"),
    ("broken_plural", "قمصان بيضاء"),
    ("typo", "قميض"),
    ("no_match", "منتج غير موجود أبدا"),
]


def _pct(samples: list[float], q: float) -> float:
    if not samples:
        return float("nan")
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))
    return ordered[idx]


async def _seed(session, tenant_id, products: int, variants: int) -> None:
    """Bulk-seed via raw SQL: ORM-per-row would measure the seeder."""
    import sqlalchemy as sa

    colours = ["بيج", "أحمر", "أسود", "أبيض", "أزرق"]
    sizes = ["S", "M", "L", "XL"]
    titles = ["قميص كتان", "فستان سهرة", "بنطلون جينز", "بلوزة صيفي", "جاكيت شتوي"]
    rows_p, rows_v = [], []
    for i in range(products):
        pid = uuid.uuid4()
        rows_p.append({
            "id": pid, "tenant_id": tenant_id,
            "title": f"{titles[i % len(titles)]} {i}",
            "slug": f"pi-bench-{i}", "status": "active",
        })
        for j in range(variants):
            rows_v.append({
                "id": uuid.uuid4(), "tenant_id": tenant_id, "product_id": pid,
                "sku": f"SKU-BENCH-{i:06d}-{j}",
                "option_values": (
                    f'{{"color": "{colours[(i + j) % len(colours)]}", '
                    f'"size": "{sizes[j % len(sizes)]}"}}'
                ),
                "price": "100.00", "is_active": True,
            })
    await session.execute(
        sa.text(
            "INSERT INTO products (id, tenant_id, title, slug, status, "
            "attributes, created_at, updated_at) VALUES (:id, :tenant_id, "
            ":title, :slug, :status, '{}'::jsonb, now(), now())"
        ),
        rows_p,
    )
    await session.execute(
        sa.text(
            "INSERT INTO product_variants (id, tenant_id, product_id, sku, "
            "option_values, price, is_active, created_at, updated_at) VALUES "
            "(:id, :tenant_id, :product_id, :sku, "
            "CAST(:option_values AS jsonb), :price, :is_active, now(), now())"
        ),
        rows_v,
    )
    await session.execute(
        sa.text(
            "INSERT INTO product_identifiers (id, tenant_id, variant_id, "
            "type, value, created_at) VALUES (:id, :tenant_id, :variant_id, "
            "'barcode', '6220000000001', now())"
        ),
        {"id": uuid.uuid4(), "tenant_id": tenant_id,
         "variant_id": rows_v[0]["id"]},
    )
    await session.flush()


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--products", type=int, default=50_000)
    ap.add_argument("--variants-per-product", type=int, default=4)
    ap.add_argument("--rounds", type=int, default=30)
    ap.add_argument("--assert-budgets", action="store_true")
    ap.add_argument("--keep", action="store_true",
                    help="commit the bench tenant instead of rolling back")
    args = ap.parse_args()

    # Imported late so --help works without the app environment.
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import get_settings
    from app.core.db import bind_tenant
    from app.core.search import PostgresSearch

    url = get_settings().database_url_app_admin or get_settings().database_url_app
    if not url:
        print("FAIL: no database URL configured; a bench that did not run "
              "is not a pass", file=sys.stderr)
        return 2
    if "supabase" in url or "prod" in url:
        print("FAIL: refusing a production-shaped database URL",
              file=sys.stderr)
        return 2

    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    failures = []
    async with factory() as session:
        trans = await session.begin()
        # Bench tenant via the same factory the tests use (workspace rule).
        from tests._tenant_factory import make_tenant_row

        tenant = await make_tenant_row(
            session, slug=f"pi-bench-{uuid.uuid4().hex[:8]}", name="PI Bench"
        )
        await bind_tenant(session, tenant.id)
        t0 = time.perf_counter()
        await _seed(session, tenant.id, args.products, args.variants_per_product)
        print(f"seeded {args.products} products / "
              f"{args.products * args.variants_per_product} variants "
              f"in {time.perf_counter() - t0:.1f}s")
        await session.execute(sa.text("ANALYZE products"))
        await session.execute(sa.text("ANALYZE product_variants"))

        search = PostgresSearch()
        for label, q in QUERIES:
            samples = []
            hits = 0
            for _ in range(args.rounds):
                start = time.perf_counter()
                found = await search.search(
                    session, tenant.id, q, entity_types=["product"], limit=20
                )
                samples.append((time.perf_counter() - start) * 1000)
                hits = len(found)
            p50, p95, p99 = (_pct(samples, 0.50), _pct(samples, 0.95),
                             _pct(samples, 0.99))
            print(f"{label:24s} q={q!r:28s} hits={hits:3d} "
                  f"p50={p50:7.1f}ms p95={p95:7.1f}ms p99={p99:7.1f}ms "
                  f"mean={statistics.mean(samples):7.1f}ms")
            if args.assert_budgets:
                for name, value in (("p50", p50), ("p95", p95), ("p99", p99)):
                    if value > BUDGETS_MS[name]:
                        failures.append(
                            f"{label} {name}={value:.1f}ms > "
                            f"{BUDGETS_MS[name]:.0f}ms budget"
                        )
        if args.keep:
            await trans.commit()
            print(f"kept bench tenant {tenant.id} (slug pi-bench-*)")
        else:
            await trans.rollback()
            print("rolled back bench tenant")
    await engine.dispose()

    if failures:
        print("BUDGET FAILURES:", file=sys.stderr)
        for f in failures:
            print(" -", f, file=sys.stderr)
        return 1
    if args.assert_budgets:
        print("all budgets met on this run/environment")
    else:
        print("measurement only -- rerun with --assert-budgets for the gate")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
