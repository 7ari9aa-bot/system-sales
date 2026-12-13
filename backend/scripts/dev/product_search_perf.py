"""Product-search perf shape at 1k/10k/50k products (dev-only).

Seeds a throwaway tenant per size (2 variants/product, one warehouse,
balances, brand/category), times the exact engine, the BM25/RRF ranker
and the unified contract, prints EXPLAIN (ANALYZE) heads for the
candidate and exact queries, then deletes the tenant. Run against a
LOCAL test database only:

    ENVIRONMENT=test DATABASE_URL_ADMIN=postgresql+asyncpg://... \
        python scripts/dev/product_search_perf.py [sizes...]

Numbers are shape evidence on this machine, not production latency:
Northflank CPU/memory and Supabase differ, and the seed distribution
(cycled titles/materials/colours) is kinder than a real catalogue.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

TITLES = ["قميص", "بنطلون", "تيشيرت", "فستان", "جاكيت", "بلوزة", "هودي", "تنورة"]
MATERIALS = ["كتان", "قطن", "جينز", "شيفون", "صوف"]
SEASONS = ["صيفي", "شتوي"]
COLORS = ["أحمر", "أزرق", "أسود", "أبيض", "بيج"]
SIZES = ["S", "M", "L", "XL"]


def _arr(values: list[str]) -> str:
    return "ARRAY[" + ",".join("'" + v + "'" for v in values) + "]"


async def _seed(session, tenant_id: uuid.UUID, workspace_id: uuid.UUID, n: int) -> uuid.UUID:
    warehouse_id = uuid.uuid4()
    brand_id, category_id = uuid.uuid4(), uuid.uuid4()
    await session.execute(
        text("INSERT INTO workspaces (id, name, slug) VALUES (:id, 'perf', :slug)"),
        {"id": workspace_id, "slug": f"perf-{workspace_id.hex[:8]}"},
    )
    await session.execute(
        text("INSERT INTO tenants (id, slug, name, workspace_id) VALUES (:id, :slug, 'perf', :ws)"),
        {"id": tenant_id, "slug": f"perf-{tenant_id.hex[:8]}", "ws": workspace_id},
    )
    await session.execute(
        text("UPDATE workspaces SET tenant_id = :t WHERE id = :ws"),
        {"t": tenant_id, "ws": workspace_id},
    )
    await session.execute(
        text("INSERT INTO brands (id, tenant_id, name) VALUES (:id, :t, 'النيل')"),
        {"id": brand_id, "t": tenant_id},
    )
    await session.execute(
        text("INSERT INTO categories (id, tenant_id, name) VALUES (:id, :t, 'قمصان')"),
        {"id": category_id, "t": tenant_id},
    )
    await session.execute(
        text("INSERT INTO warehouses (id, tenant_id, name, code) VALUES (:id, :t, 'رئيسي', :code)"),
        {"id": warehouse_id, "t": tenant_id, "code": f"P{warehouse_id.hex[:6]}"},
    )
    await session.execute(
        text(
            f"""
            INSERT INTO products (id, tenant_id, title, slug, status, material, season,
                                  attributes, brand_id, category_id)
            SELECT md5('perf-p-' || CAST(:t AS text) || '-' || g)::uuid, CAST(:t AS uuid),
                   ({_arr(TITLES)})[1 + g % {len(TITLES)}] || ' ' ||
                   ({_arr(MATERIALS)})[1 + g % {len(MATERIALS)}] || ' ' || g,
                   'perf-' || g, 'active',
                   ({_arr(MATERIALS)})[1 + g % {len(MATERIALS)}],
                   ({_arr(SEASONS)})[1 + g % {len(SEASONS)}],
                   '{{}}'::jsonb, :brand, :cat
            FROM generate_series(1, :n) g
            """
        ),
        {"t": str(tenant_id), "n": n, "brand": brand_id, "cat": category_id},
    )
    await session.execute(
        text(
            f"""
            INSERT INTO product_variants (id, tenant_id, product_id, sku, title,
                                          option_values, price, is_active)
            SELECT md5('perf-v-' || CAST(:t AS text) || '-' || g)::uuid, CAST(:t AS uuid),
                   md5('perf-p-' || CAST(:t AS text) || '-' || (1 + g % :n))::uuid,
                   'SKU-' || g, 'variant',
                   jsonb_build_object(
                       'color', ({_arr(COLORS)})[1 + (1 + g % :n) % {len(COLORS)}],
                       'size', ({_arr(SIZES)})[1 + g % {len(SIZES)}]),
                   200 + (g % 700), true
            FROM generate_series(1, :n * 2) g
            """
        ),
        {"t": str(tenant_id), "n": n},
    )
    await session.execute(
        text(
            """
            INSERT INTO inventory_balances (id, tenant_id, warehouse_id, variant_id,
                                            on_hand, reserved, quarantined)
            SELECT gen_random_uuid(), :t, :w, id, 5, 1, 0 FROM product_variants WHERE tenant_id = :t
            """
        ),
        {"t": tenant_id, "w": warehouse_id},
    )
    await session.execute(text("ANALYZE products"))
    await session.execute(text("ANALYZE product_variants"))
    await session.execute(text("ANALYZE inventory_balances"))
    await session.commit()
    return warehouse_id


async def _cleanup(session, tenant_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
    for table in (
        "inventory_balances",
        "product_identifiers",
        "product_variants",
        "products",
        "warehouses",
        "brands",
        "categories",
    ):
        await session.execute(text(f"DELETE FROM {table} WHERE tenant_id = :t"), {"t": tenant_id})
    await session.execute(
        text("UPDATE workspaces SET tenant_id = NULL WHERE id = :ws"), {"ws": workspace_id}
    )
    await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})
    await session.execute(text("DELETE FROM workspaces WHERE id = :ws"), {"ws": workspace_id})
    await session.commit()


async def _time(label: str, fn, reps: int = 7) -> None:
    samples = []
    result = None
    for _ in range(reps):
        start = time.perf_counter()
        result = await fn()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    p50 = statistics.median(samples)
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    count = len(getattr(result, "hits", result) or [])
    print(f"  {label:<38} p50 {p50:8.1f} ms  p95 {p95:8.1f} ms  hits {count}")


async def main() -> None:
    from app.core.product_search_contract import (
        Audience,
        ProductSearchRequest,
        SearchContext,
        Surface,
    )
    from app.core.product_search_ranking import (
        ProductSearchFilters,
        RankingConfig,
        candidate_sql,
        search_products_ranked,
    )
    from app.modules.catalog.services.exact_attributes import (
        ExactAttributeQuery,
        exact_attribute_search,
    )
    from app.modules.catalog.services.product_search import search_products_unified

    os.environ.setdefault("PRODUCT_SEARCH_BM25", "on")
    os.environ.setdefault("PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED", "true")
    url = os.environ.get("DATABASE_URL_ADMIN") or os.environ["DATABASE_URL"]
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    sizes = [int(a) for a in sys.argv[1:]] or [1000, 10000, 50000]
    async with factory() as session:
        for n in sizes:
            tenant_id, workspace_id = uuid.uuid4(), uuid.uuid4()
            warehouse_id = await _seed(session, tenant_id, workspace_id, n)
            print(f"== {n} products / {n * 2} variants ==")
            await _time(
                "ranked قميص كتان أحمر",
                lambda tid=tenant_id: search_products_ranked(session, tid, "قميص كتان أحمر"),
            )
            await _time(
                "ranked attribute كتان",
                lambda tid=tenant_id: search_products_ranked(session, tid, "كتان"),
            )
            await _time(
                "ranked code SKU-123",
                lambda tid=tenant_id: search_products_ranked(session, tid, "SKU-123"),
            )
            await _time(
                "exact colour/size/material/stock",
                lambda tid=tenant_id, wid=warehouse_id: exact_attribute_search(
                    session,
                    tid,
                    ExactAttributeQuery(
                        colors=("أحمر",),
                        sizes=("M",),
                        material="كتان",
                        in_stock_only=True,
                        warehouse_ids=(wid,),
                    ),
                ),
            )
            await _time(
                "exact sku pin",
                lambda tid=tenant_id: exact_attribute_search(
                    session, tid, ExactAttributeQuery(sku="SKU-123")
                ),
            )
            ctx = SearchContext(
                tenant_id=tenant_id,
                surface=Surface.GLOBAL_SEARCH,
                audience=Audience.OWNER,
                permission_codes=frozenset({"products:read", "inventory:read"}),
            )
            await _time(
                "unified exact+ranked قميص كتان",
                lambda c=ctx: search_products_unified(
                    session, c, ProductSearchRequest(query="قميص كتان")
                ),
            )
            sql, binds = candidate_sql("قميص كتان أحمر", ProductSearchFilters(), RankingConfig())
            binds["t"] = tenant_id
            await session.execute(
                text("SELECT set_config('pg_trgm.word_similarity_threshold', '0.3', true)")
            )
            rows = (await session.execute(text("EXPLAIN (ANALYZE, COSTS OFF) " + sql), binds)).all()
            print("  EXPLAIN candidate_sql (head):")
            for row in rows[:6]:
                print("   ", row[0])
            print("   ", rows[-1][0])
            await session.rollback()
            await _cleanup(session, tenant_id, workspace_id)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
