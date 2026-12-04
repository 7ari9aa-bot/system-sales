"""Idempotent synthetic seed for the Phase-5 user simulation.

Creates ONE shop ("Sim Shop") with an owner, a manager and a staff member, a
warehouse, a cash register, a POS profile, products with variants and stock,
customers, an expense category, and a live `retail.core` subscription so the
product gate is genuinely satisfied (never relaxed).

Synthetic data only. Idempotent: re-running reuses whatever already exists
(matched by slug / e-mail / code / title) and never duplicates a row or
double-counts stock.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.core.config import get_settings  # noqa: E402
from app.core.db import bind_tenant  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.modules.applications.models import PlanApplicationInclusion  # noqa: E402
from app.modules.billing.models import Plan, Subscription  # noqa: E402
from app.modules.catalog.service import CatalogService  # noqa: E402
from app.modules.customers.service import CustomerService  # noqa: E402
from app.modules.expenses.service import ExpenseService  # noqa: E402
from app.modules.identity.models import Role, Tenant, TenantUser, User  # noqa: E402
from app.modules.inventory.service import InventoryService  # noqa: E402
from app.modules.pos.profiles import PosProfileService  # noqa: E402
from app.modules.pos.service import PosService  # noqa: E402

SLUG = "sim-shop"
PASSWORD = "SimShop!2026"
USERS = [
    ("owner@simshop.co", "Sim Owner", "owner"),
    ("manager@simshop.co", "Sim Manager", "manager"),
    ("staff@simshop.co", "Sim Staff", "staff"),
]
PRODUCTS = [
    ("Sim T-Shirt", "sim-ts", [("Medium", "120.00"), ("Large", "120.00")], 40),
    ("Sim Mug", "sim-mug", [("350ml", "75.50")], 60),
    ("Sim Notebook", "sim-nb", [("A5", "45.00")], 25),
]
CUSTOMERS = [
    ("Sim Customer One", "01000000001"),
    ("Sim Customer Two", "01000000002"),
    ("Sim Customer Three", None),
]


async def _tenant(session) -> Tenant:
    tenant = (await session.execute(sa.select(Tenant).where(Tenant.slug == SLUG))).scalars().first()
    if tenant is None:
        tenant = Tenant(slug=SLUG, name="Sim Shop", currency="EGP", country_code="EG")
        session.add(tenant)
        await session.flush()
    return tenant


async def _user(session, email: str, full_name: str) -> User:
    user = (
        await session.execute(sa.select(User).where(sa.func.lower(User.email) == email))
    ).scalars().first()
    if user is None:
        user = User(
            email=email,
            password_hash=hash_password(PASSWORD),
            full_name=full_name,
            email_verified=True,
            is_active=True,
        )
        session.add(user)
        await session.flush()
    return user


async def _membership(session, tenant_id, user: User, role: Role) -> None:
    existing = (
        await session.execute(
            sa.select(TenantUser).where(
                TenantUser.tenant_id == tenant_id, TenantUser.user_id == user.id
            )
        )
    ).scalars().first()
    if existing is None:
        session.add(
            TenantUser(tenant_id=tenant_id, user_id=user.id, role_id=role.id, is_default=True)
        )
        await session.flush()


async def _subscription(admin_session, tenant_id) -> None:
    """Billing rows are written as the ADMIN role: the app role's RLS policies
    do not allow a shop to grant itself a subscription (correctly so)."""
    session = admin_session
    plan = (
        await session.execute(sa.select(Plan).where(Plan.code == "basic").limit(1))
    ).scalars().first()
    if plan is None:
        return
    live = (
        await session.execute(
            sa.select(Subscription).where(
                Subscription.tenant_id == tenant_id, Subscription.status == "active"
            )
        )
    ).scalars().first()
    if live is None:
        session.add(Subscription(tenant_id=tenant_id, plan_id=plan.id, status="active"))
    incl = (
        await session.execute(
            sa.select(PlanApplicationInclusion).where(
                PlanApplicationInclusion.tenant_id == tenant_id,
                PlanApplicationInclusion.application_key == "retail.core",
            )
        )
    ).scalars().first()
    if incl is None:
        session.add(
            PlanApplicationInclusion(
                tenant_id=tenant_id, plan_id=plan.id, application_key="retail.core"
            )
        )
    await session.flush()


async def seed() -> dict:
    settings = get_settings()
    url = settings.database_url_app_admin or settings.database_url_app
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    admin_url = settings.database_url_admin or url
    admin_engine = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
    admin_factory = async_sessionmaker(admin_engine, expire_on_commit=False)
    summary: dict = {"users": [], "products": [], "customers": [], "stocked": []}

    async with factory() as session, admin_factory() as admin:
        tenant = await _tenant(session)
        await session.commit()
        tenant_id = tenant.id
        summary["tenant_id"] = str(tenant_id)
        await bind_tenant(session, tenant_id)

        roles = {r.code: r for r in (await session.execute(sa.select(Role))).scalars().all()}
        for email, full_name, role_code in USERS:
            user = await _user(session, email, full_name)
            await _membership(session, tenant_id, user, roles[role_code])
            summary["users"].append({"email": email, "role": role_code, "id": str(user.id)})
        await session.commit()
        await bind_tenant(session, tenant_id)

        await _subscription(admin, tenant_id)
        await admin.commit()

        warehouse = await InventoryService.get_default_warehouse(session, tenant_id)
        summary["warehouse_id"] = str(warehouse.id)

        from app.modules.pos.models import PosProfile, PosRegister

        reg = (
            await session.execute(
                sa.select(PosRegister).where(
                    PosRegister.tenant_id == tenant_id, PosRegister.code == "SIM-REG-1"
                )
            )
        ).scalars().first()
        if reg is None:
            reg = await PosService.create_register(
                session, tenant_id, name="Sim Register", code="SIM-REG-1",
                warehouse_id=warehouse.id,
            )
        summary["register_id"] = str(reg.id)

        profile = (
            await session.execute(
                sa.select(PosProfile).where(
                    PosProfile.tenant_id == tenant_id, PosProfile.code == "SIM-P1"
                )
            )
        ).scalars().first()
        if profile is None:
            profile = await PosProfileService.create(
                session, tenant_id, name="Sim Cashier", code="SIM-P1",
                warehouse_id=warehouse.id, allowed_payment_methods=["cash", "card"],
            )
        summary["profile_id"] = str(profile.id)
        await session.commit()
        await bind_tenant(session, tenant_id)

        for title, slug, variants, stock in PRODUCTS:
            exists = (
                await session.execute(
                    sa.text("SELECT id FROM products WHERE tenant_id = :t AND title = :ti LIMIT 1"),
                    {"t": tenant_id, "ti": title},
                )
            ).first()
            if exists is not None:
                summary["products"].append({"title": title, "created": False})
                continue
            product = await CatalogService.create_product(session, tenant_id, title=title, slug=slug)
            await CatalogService.update_product(session, tenant_id, product.id, status="active")
            for variant_title, price in variants:
                variant = await CatalogService.add_variant(
                    session, tenant_id, product.id, title=variant_title, price=price
                )
                await InventoryService.move(
                    session, tenant_id, variant.id, warehouse.id,
                    direction="in", quantity=stock, reason="purchase",
                )
                summary["stocked"].append(
                    {"product": title, "variant": variant_title, "qty": stock, "price": price}
                )
            summary["products"].append({"title": title, "created": True})
        await session.commit()
        await bind_tenant(session, tenant_id)

        for name, phone in CUSTOMERS:
            found = (
                await session.execute(
                    sa.text("SELECT id FROM customers WHERE tenant_id = :t AND name = :n LIMIT 1"),
                    {"t": tenant_id, "n": name},
                )
            ).first()
            if found is not None:
                continue
            await CustomerService.create_from_import(
                session, tenant_id, name=name, phone=phone, source="simulation"
            )
            summary["customers"].append({"name": name})

        cats = await ExpenseService.list_categories(session, tenant_id)
        category = cats[0] if cats else await ExpenseService.create_category(
            session, tenant_id, name="Sim Supplies"
        )
        summary["expense_category_id"] = str(category.id)
        await session.commit()

    await engine.dispose()
    await admin_engine.dispose()
    summary["password"] = PASSWORD
    return summary


if __name__ == "__main__":
    print(json.dumps(asyncio.run(seed()), indent=2, ensure_ascii=False))
