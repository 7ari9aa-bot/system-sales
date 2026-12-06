"""Seed a MEASUREMENT tenant for performance work (local only, never production).

Creates ``perf@salesos-demo.com`` / tenant ``perf-store`` through the REAL
services, then spreads the orders over the trailing 30 days so the daily
series has a point per day instead of a single point. The backdating is a
measurement-only shortcut (the services stamp "now"); it runs as plain SQL
after the service calls, inside the same script run.

    ENVIRONMENT=local .venv/bin/python scripts/dev/seed_perf.py

Idempotent: re-running skips when the perf tenant already exists.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa
from _bootstrap import load_settings, session_factory

from app.core.db import bind_tenant
from app.modules.catalog.service import CatalogService
from app.modules.conversations.service import ConversationService
from app.modules.customers.service import CustomerService
from app.modules.identity.models import Tenant
from app.modules.identity.service import AuthService
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.notifications.service import NotificationService
from app.modules.orders.service import OrderService

N_PRODUCTS = 60
N_CUSTOMERS = 150
N_ORDERS = 400
N_CONVERSATIONS = 80
DAYS = 30

# Dev-only seed password, read from the environment — never commit a literal:
# the repo is public and this account exists only on the local perf DB.
SEED_PASSWORD = os.environ.get("PERF_SEED_PASSWORD")
if not SEED_PASSWORD:
    raise SystemExit("PERF_SEED_PASSWORD is not set")


async def main() -> int:
    settings = load_settings(script="scripts/dev/seed_perf.py")
    if settings.environment == "production":
        print("refusing to seed demo data into a production environment")
        return 1

    async with session_factory()() as session:
        async with session.begin():
            tenant = (
                await session.execute(sa.select(Tenant).where(Tenant.slug == "perf-store"))
            ).scalar_one_or_none()
            if tenant is not None:
                print("perf tenant already exists — nothing to do")
                return 0

            user, tenant = await AuthService.register(
                session,
                tenant_name="متجر قياس الأداء",
                tenant_slug="perf-store",
                email="perf@salesos-demo.com",
                # Dev-only seed password, read from the environment — never
                # commit a literal: the repo is public and this account
                # exists only on the local perf DB.
                password=SEED_PASSWORD,
                full_name="مالك المتجر",
            )
            await bind_tenant(session, tenant.id)
            print(f"tenant {tenant.slug} owner={user.email}")

            warehouse = Warehouse(tenant_id=tenant.id, name="المخزن الرئيسي", code="MAIN")
            session.add(warehouse)
            await session.flush()

            variant_ids = []
            for i in range(N_PRODUCTS):
                product = await CatalogService.create_product(
                    session, tenant.id, title=f"منتج قياس {i:03d}", slug=f"perf-p{i:03d}"
                )
                product.status = "active"
                for size in ("S", "M"):
                    variant = await CatalogService.add_variant(
                        session,
                        tenant.id,
                        product.id,
                        sku=f"PERF-{i:03d}-{size}",
                        title=f"مقاس {size}",
                        price=Decimal("149.99"),
                    )
                    variant_ids.append(variant.id)
                    await InventoryService.move(
                        session,
                        tenant.id,
                        variant.id,
                        warehouse.id,
                        direction="in",
                        quantity=500,
                        reason="purchase",
                    )
            print(f"products={N_PRODUCTS} variants={len(variant_ids)}")

            customer_ids = []
            for i in range(N_CUSTOMERS):
                customer = await CustomerService.get_or_create_by_identity(
                    session,
                    tenant.id,
                    channel="whatsapp",
                    external_id=f"20100000{i:04d}",
                    name=f"عميل قياس {i:03d}",
                    phone=f"20100000{i:04d}",
                )
                customer_ids.append(customer.id)
            print(f"customers={N_CUSTOMERS}")

            order_ids = []
            for n in range(N_ORDERS):
                customer_id = customer_ids[n % len(customer_ids)]
                variant = variant_ids[n % len(variant_ids)]
                order = await OrderService.create_order(
                    session,
                    tenant.id,
                    customer_id,
                    [{"variant_id": variant, "quantity": 1 + (n % 3)}],
                    channel="whatsapp",
                )
                await OrderService.add_payment(
                    session, tenant.id, order.id, method="cod", amount=order.grand_total
                )
                order_ids.append(order.id)
            print(f"orders={N_ORDERS}")

            for i in range(N_CONVERSATIONS):
                convo = await ConversationService.get_or_create(
                    session,
                    tenant.id,
                    customer_id=customer_ids[i % len(customer_ids)],
                    channel="whatsapp",
                )
                await ConversationService.add_message(
                    session,
                    tenant.id,
                    conversation_id=convo.id,
                    direction="inbound",
                    sender_type="customer",
                    body=f"استفسار قياس {i}",
                    channel_message_id=f"perf-{uuid.uuid4().hex[:8]}",
                )
            print(f"conversations={N_CONVERSATIONS}")

            for i in range(120):
                await NotificationService.create(
                    session,
                    tenant.id,
                    user.id,
                    kind="order_created",
                    title="طلب جديد",
                    body=f"طلب قياس {i}",
                    dedup_key=f"perf-order-{i}",
                )
            print("notifications=120")

            # --- measurement-only backdating: spread orders over 30 days ----
            # The services stamp placed_at/paid_at with "now"; a store that only
            # ever sold today would give the daily series a single point, which
            # hides the aggregation shape this seed exists to measure.
            now = datetime.now(UTC)
            for n, order_id in enumerate(order_ids):
                day = now - timedelta(days=n % DAYS, hours=2)
                await session.execute(
                    sa.text(
                        "UPDATE orders SET placed_at = :d, created_at = :d "
                        "WHERE id = :id AND tenant_id = :t"
                    ),
                    {"d": day, "id": order_id, "t": tenant.id},
                )
                await session.execute(
                    sa.text(
                        "UPDATE order_payments SET paid_at = :d, created_at = :d "
                        "WHERE order_id = :id AND tenant_id = :t"
                    ),
                    {"d": day, "id": order_id, "t": tenant.id},
                )
            print(f"backdated {len(order_ids)} orders over {DAYS} days")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
