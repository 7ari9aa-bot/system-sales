"""Deterministic synthetic seed pack for the test environment (Phase 0b).

    ENVIRONMENT=test python scripts/seed_test_pack.py

Two tenants with deliberately similar names (isolation tests), built ONLY
through the real services — the same rule as seed_demo.py and the agent-eval
shop builder. No production data, no PII: @example.com owners, invented
products. Numbers encode the incident shapes the golden set is built on
(plan §4.2), so an assistant answer can be checked against known truth:

  tenant A "متجر الاختبار أ": قميص اختبار — أبيض 17 (M5+L12), بيج 18, total 35
                              exactly 8 low-stock variants (available 1-2)
                              one zero-stock variant
                              POS sale 600, return 150 -> net 450, gross != net
  tenant B "متجر الاختبار ب": same product name, أبيض 3, بيج 4, net sale 200

Idempotent by tenant slug: re-running verifies and reports, never duplicates.
Refuses production environments and production-shaped hosts (guard.py).
The pack is versioned; changing numbers bumps PACK_VERSION and the checksum
printed on every run, so eval reports can name the ground they ran on.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# The guard lives with the test-env infra; in the backend image it is mounted
# at /test-env, in a checkout it is ../../infra/test-env.
for _candidate in (Path("/test-env"), Path(__file__).resolve().parents[2] / "infra" / "test-env"):
    if (_candidate / "guard.py").exists():
        sys.path.insert(0, str(_candidate))
        break

PACK_VERSION = 1

# (color, size, final_available, price) — final = after the seeded sale.
SHIRT_A = [
    ("أبيض", "M", 5, "150.00"),
    ("أبيض", "L", 12, "150.00"),
    ("بيج", "M", 18, "150.00"),
]
LOW_A = [1, 1, 2, 2, 1, 2, 1, 2]  # exactly 8 low variants (threshold default 2)
SALE_A_QTY, RETURN_A_QTY = 4, 1  # 4*150=600 gross, 1*150=150 return, net 450
SHIRT_B = [
    ("أبيض", "M", 3, "100.00"),
    ("بيج", "M", 4, "100.00"),
]
SALE_B_QTY = 2  # 2*100 = 200 net, no return

EXPECTED = {
    "a_white": 17,
    "a_beige": 18,
    "a_total": 35,
    "a_low_stock": 8,
    "a_gross": "600.00",
    "a_returns": "150.00",
    "a_net": "450.00",
    "b_white": 3,
    "b_beige": 4,
    "b_net": "200.00",
}


def pack_checksum() -> str:
    payload = json.dumps(
        {"version": PACK_VERSION, "a": SHIRT_A, "low": LOW_A, "b": SHIRT_B, "expected": EXPECTED},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def import_rows_1000() -> list[dict]:
    """Deterministic 1000-row import fixture (plan §4.2): ~5% intentionally
    broken (duplicate SKU / missing size / bad price) at fixed positions."""
    rows = []
    colors = ["أبيض", "بيج", "أسود", "أزرق"]
    sizes = ["S", "M", "L", "XL", "32", "34", "36"]
    for i in range(1000):
        row = {
            "sku": f"IMP-{i:04d}",
            "title": f"منتج استيراد {i // 10}",
            "color": colors[i % len(colors)],
            "size": sizes[i % len(sizes)],
            "price": f"{100 + (i % 50)}.00",
            "quantity": (i % 20) + 1,
        }
        if i % 20 == 19:  # every 20th row broken, rotating failure kind
            kind = (i // 20) % 3
            if kind == 0:
                row["sku"] = "IMP-0000"  # duplicate
            elif kind == 1:
                row["size"] = ""  # missing
            else:
                row["price"] = "not-a-price"
        rows.append(row)
    return rows


async def _stock_variant(session, tenant_id, warehouse_id, product_id, color, size, qty, price):
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    variant = await CatalogService.add_variant(
        session,
        tenant_id,
        product_id,
        title=f"{color} {size}",
        option_values={"color": color, "size": size},
        price=Decimal(price),
    )
    if qty:
        await InventoryService.move(
            session,
            tenant_id,
            variant.id,
            warehouse_id,
            direction="in",
            quantity=qty,
            reason="purchase",
        )
    return variant


async def _seed_tenant(session, *, slug, name, email, shirt, low, sale_qty, return_qty, code):
    """Create one pack tenant through real services; returns its id."""
    from app.core.db import bind_tenant
    from app.modules.catalog.service import CatalogService
    from app.modules.identity.service import AuthService
    from app.modules.inventory.service import InventoryService
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    _user, tenant = await AuthService.register(
        session,
        tenant_name=name,
        tenant_slug=slug,
        email=email,
        password="Test-Pack-1234",
        full_name="مالك الاختبار",
    )
    await bind_tenant(session, tenant.id)
    warehouse = await InventoryService.get_default_warehouse(session, tenant.id)

    product = await CatalogService.create_product(
        session, tenant.id, title="قميص اختبار", slug=f"{slug}-shirt"
    )
    product = await CatalogService.update_product(session, tenant.id, product.id, status="active")
    variants = {}
    for color, size, final_qty, price in shirt:
        # The beige M variant is sold from: stock final+sale so the count
        # AFTER the sale/return is the pack number (return does not restock).
        initial = final_qty + (sale_qty if (color, size) == ("بيج", "M") else 0)
        variants[(color, size)] = await _stock_variant(
            session, tenant.id, warehouse.id, product.id, color, size, initial, price
        )
    # Zero-stock variant: out-of-stock is its own band, never "low".
    await _stock_variant(session, tenant.id, warehouse.id, product.id, "أسود", "M", 0, shirt[0][3])
    for i, qty in enumerate(low):
        low_product = await CatalogService.create_product(
            session, tenant.id, title=f"منتج قليل {i + 1}", slug=f"{slug}-low-{i + 1}"
        )
        low_product = await CatalogService.update_product(
            session, tenant.id, low_product.id, status="active"
        )
        await _stock_variant(
            session, tenant.id, warehouse.id, low_product.id, "رمادي", "M", qty, "80.00"
        )

    # Record-only till (no payments layer): sale + return move stock/money
    # totals exactly like the golden net-vs-gross question needs.
    await SettingsService(session, tenant.id).set("pos.take_payments", False)
    register = await PosService.create_register(
        session, tenant.id, name="كاشير الاختبار", code=code, warehouse_id=warehouse.id
    )
    till = await PosService.open_session(session, tenant.id, register.id)
    beige = variants[("بيج", "M")]
    sold = await PosService.record_sale(
        session,
        tenant.id,
        register.id,
        items=[{"variant_id": str(beige.id), "quantity": sale_qty}],
    )
    if return_qty:
        await PosService.return_sale(
            session,
            tenant.id,
            till.id,
            order_id=sold["order_id"],
            lines=[{"variant_id": str(beige.id), "quantity": return_qty}],
            restock=False,
        )
    await session.flush()
    return tenant.id


async def _verify(session, tenant_id) -> dict:
    """Read back the pack numbers from inventory balances (source of truth)."""
    import sqlalchemy as sa

    from app.core.db import bind_tenant

    await bind_tenant(session, tenant_id)
    rows = (
        await session.execute(
            sa.text(
                """
                SELECT v.option_values->>'color' AS color,
                       COALESCE(SUM(b.on_hand - b.reserved), 0) AS available
                FROM product_variants v
                JOIN products p ON p.id = v.product_id
                LEFT JOIN inventory_balances b ON b.variant_id = v.id
                WHERE p.title = 'قميص اختبار'
                GROUP BY color
                """
            )
        )
    ).all()
    return {row.color: int(row.available) for row in rows}


async def main() -> int:
    import guard
    from _bootstrap import load_settings, session_factory

    errors = guard.check_env({**os.environ, "ENVIRONMENT": os.environ.get("ENVIRONMENT", "test")})
    settings = load_settings(script="scripts/seed_test_pack.py")
    if settings.environment == "production":
        errors.append("ENVIRONMENT=production — refusing to seed test data")
    if errors:
        for err in errors:
            print(f"seed_test_pack: {err}", file=sys.stderr)
        return 1

    import sqlalchemy as sa

    from app.modules.identity.models import Tenant

    print(f"seed pack v{PACK_VERSION} checksum={pack_checksum()}")
    async with session_factory()() as session:
        async with session.begin():
            existing = {
                t.slug: t
                for t in (
                    await session.execute(
                        sa.select(Tenant).where(Tenant.slug.in_(["test-pack-a", "test-pack-b"]))
                    )
                ).scalars()
            }
            if "test-pack-a" not in existing:
                await _seed_tenant(
                    session,
                    slug="test-pack-a",
                    name="متجر الاختبار أ",
                    email="owner-a@example.com",
                    shirt=SHIRT_A,
                    low=LOW_A,
                    sale_qty=SALE_A_QTY,
                    return_qty=RETURN_A_QTY,
                    code="REG-TEST-A",
                )
                print("tenant A seeded (white17/beige18/total35, low8, net450)")
            else:
                print("tenant A already present — verifying only")
            if "test-pack-b" not in existing:
                await _seed_tenant(
                    session,
                    slug="test-pack-b",
                    name="متجر الاختبار ب",
                    email="owner-b@example.com",
                    shirt=SHIRT_B,
                    low=[],
                    sale_qty=SALE_B_QTY,
                    return_qty=0,
                    code="REG-TEST-B",
                )
                print("tenant B seeded (white3/beige4, net200)")
            else:
                print("tenant B already present — verifying only")

    # Verify in a fresh transaction, as a reader would see it.
    async with session_factory()() as session:
        for slug, want in (
            ("test-pack-a", {"أبيض": 17, "بيج": 18}),
            ("test-pack-b", {"أبيض": 3, "بيج": 4}),
        ):
            tenant = (
                await session.execute(sa.select(Tenant).where(Tenant.slug == slug))
            ).scalar_one()
            got = await _verify(session, tenant.id)
            for color, qty in want.items():
                if got.get(color) != qty:
                    print(
                        f"seed verify FAILED {slug} {color}: want {qty}, got {got}", file=sys.stderr
                    )
                    return 1
            print(f"verified {slug}: {got}")
    print("seed pack ready")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
