"""Tenant offboarding delete — the path that actually removes a tenant.

A plain DELETE FROM tenants fails: intra-apparel FKs are ON DELETE RESTRICT,
the ledger trigger forbids DELETE, and published agent versions are
immutable. These tests drive the real service (and the lifecycle transition
that calls it) against the test database, on a tenant built by the real
registration path so it carries the seeded defaults a production tenant has.

DB-backed: they skip silently without DATABASE_URL_APP_ADMIN.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import asyncpg
import pytest
import sqlalchemy as sa
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import SessionRevokedError
from app.modules.identity.models import Location, Tenant, TenantUser, Workspace, WorkspaceMembership
from app.modules.identity.service import AuthService, TenantLifecycleService
from app.modules.identity.services import offboarding
from app.modules.identity.services._common import _hash_token
from app.modules.identity.services.offboarding import delete_tenant, verify_no_orphans

#: Tables that live in the ``apparel`` schema on production (read-only
#: Supabase census, 2026-12-06): the commerce tables. Every other manifest
#: table lives in ``public``. The two-schema fixture below moves exactly
#: these; on a fresh database they all start in ``public``.
APPAREL_TABLES: tuple[str, ...] = (
    "addresses",
    "brands",
    "categories",
    "customer_accounts",
    "customer_events",
    "customer_identities",
    "customer_ledger",
    "customers",
    "deposit_policies",
    "goods_receipt_lines",
    "goods_receipts",
    "identity_merge_candidates",
    "identity_merge_events",
    "inventory_balances",
    "inventory_channel_allocations",
    "inventory_cost_layers",
    "inventory_inspection_results",
    "inventory_landed_cost_lines",
    "inventory_landed_costs",
    "inventory_location_balances",
    "inventory_location_movements",
    "inventory_lots",
    "inventory_movements",
    "inventory_policies",
    "inventory_quality_inspections",
    "inventory_reconciliation_findings",
    "inventory_reservations",
    "inventory_serials",
    "inventory_transfer_lines",
    "inventory_transfer_receipt_lines",
    "inventory_transfer_receipts",
    "inventory_transfer_shipment_lines",
    "inventory_transfer_shipments",
    "inventory_transfers",
    "notes",
    "order_items",
    "order_payments",
    "order_status_history",
    "orders",
    "pos_cash_movements",
    "pos_daily_sales",
    "pos_held_carts",
    "pos_profile_users",
    "pos_profiles",
    "pos_receipts",
    "pos_registers",
    "pos_return_lines",
    "pos_session_floats",
    "pos_session_handovers",
    "pos_session_reconciliations",
    "pos_sessions",
    "product_bundle_lines",
    "product_bundles",
    "product_identifiers",
    "product_images",
    "product_option_values",
    "product_options",
    "product_prices",
    "product_variant_option_values",
    "product_variants",
    "products",
    "purchase_order_lines",
    "purchase_orders",
    "refunds",
    "reorder_suggestions",
    "segments",
    "shipments",
    "shop_colours",
    "shop_size_sets",
    "sku_counters",
    "source_of_truth_policies",
    "stocktake_assignments",
    "stocktake_lines",
    "stocktakes",
    "supplier_payments",
    "supplier_return_lines",
    "supplier_returns",
    "suppliers",
    "tags",
    "variant_cost_history",
    "variant_costs",
    "variant_stock_settings",
    "variant_tracking_policies",
    "warehouse_locations",
    "warehouses",
)

#: Dedicated scratch database for the two-schema tests (same cluster as the
#: suite's database). The layout fixture below owns its schema; the
#: per-test session only ever writes rows, rolled back like conftest's db.
_TWO_SCHEMA_DB = "sales_twoschema_offboard"


def _two_schema_url(base_url: str) -> str:
    """The same server/role as ``base_url``, pointed at the two-schema DB."""
    return make_url(base_url).set(database=_TWO_SCHEMA_DB).render_as_string(hide_password=False)


async def _ensure_scratch_db(admin_url: str) -> None:
    """Create + migrate + provision the scratch DB when it is absent.

    Nothing else creates it: CI provisions only the suite database, so
    connecting straight to the scratch name died at setup (Postgres
    reports a missing database as a password failure) and REQUIRE_DB
    turned the fixture's skip into an error. Building it here keeps
    the two-schema tests real everywhere the suite database exists.
    Idempotent: an already-migrated scratch DB is left as it is.
    """
    root_url = make_url(admin_url).set(database="postgres").render_as_string(hide_password=False)
    engine = create_async_engine(
        root_url, connect_args={"statement_cache_size": 0}, isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as conn:
            exists = (
                await conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": _TWO_SCHEMA_DB}
                )
            ).scalar_one_or_none()
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{_TWO_SCHEMA_DB}"'))
    finally:
        await engine.dispose()

    scratch_url = _two_schema_url(admin_url)
    engine = create_async_engine(scratch_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            migrated = (
                await conn.execute(text("SELECT to_regclass('public.tenants')"))
            ).scalar_one()
    finally:
        await engine.dispose()
    if migrated:
        return

    env = dict(os.environ)
    env["DATABASE_URL_ADMIN"] = scratch_url
    env["ENVIRONMENT"] = "local"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=pathlib.Path(__file__).resolve().parent.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(f"scratch DB migration failed:\n{result.stdout}\n{result.stderr}")

    # Seed + RLS/grants exactly as provision.py does for the suite DB,
    # minus the app-role password rotation and the .env rewrite (the
    # role is cluster-wide and already provisioned).
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
    import provision as _provision  # noqa: PLC0415

    dsn = scratch_url.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn, timeout=20)
    try:
        await _provision.seed(conn)
        _schemas, table_schema = await _provision._live_layout(conn)
        for stmt in _provision._rls_statements(table_schema):
            await conn.execute(stmt)
    finally:
        await conn.close()


@pytest.fixture
async def _two_schema_layout():
    """Build the production layout on the dedicated scratch DB (as admin).

    Moves the commerce tables to ``apparel`` and points the guarded
    function at them — the function patch stands in for migration 0529,
    which owns the function; it is a no-op once 0529 lands. Idempotent:
    tables already in apparel are left alone, and an already-patched
    function is left alone. Runs as the admin role because the app role
    owns neither the tables nor the function and cannot move or replace
    them; the test sessions themselves still run as sales_app (RLS on).
    """
    settings = get_settings()
    admin_url = os.environ.get("DATABASE_URL_ADMIN") or settings.database_url_admin
    if not admin_url:
        pytest.skip("no admin database URL configured (DATABASE_URL_ADMIN)")
    await _ensure_scratch_db(admin_url)
    engine = create_async_engine(
        _two_schema_url(admin_url), connect_args={"statement_cache_size": 0}
    )
    try:
        async with engine.connect() as conn:
            await conn.execute(text("CREATE SCHEMA IF NOT EXISTS apparel"))
            # Production layout includes the privilege, not just the
            # tables: the app resolves apparel tables as sales_app, which
            # needs USAGE on the schema for bare (and qualified) names
            # to resolve at all. Without it every apparel reference
            # fails with UndefinedTableError — the scratch layout
            # without this grant is not the production layout.
            await conn.execute(text("GRANT USAGE ON SCHEMA apparel TO sales_app"))
            rows = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' "
                        "AND table_name = ANY(:names)"
                    ),
                    {"names": list(APPAREL_TABLES)},
                )
            ).all()
            for (table,) in rows:
                await conn.execute(text(f"ALTER TABLE public.{table} SET SCHEMA apparel"))
            # 0529/0803 stand-in: the guarded function body names the
            # guarded tables with the schema they lived in when the
            # migration ran (public on a fresh database), which no longer
            # exists once the tables move. Rewrite every guarded apparel
            # reference to apparel.* (production's migration resolves the
            # live schema itself; this fixture moves tables afterwards).
            await conn.execute(
                text(
                    """
                    DO $$
                    DECLARE
                      def text;
                      tbl text;
                    BEGIN
                      SELECT pg_get_functiondef(
                          'public.offboarding_delete_guarded_rows(uuid)'::regprocedure)
                        INTO def;
                      FOREACH tbl IN ARRAY ARRAY[
                        'customer_ledger', 'inventory_movements',
                        'order_status_history', 'purchase_order_lines',
                        'stocktake_lines', 'stocktakes', 'supplier_payments',
                        'supplier_return_lines', 'variant_cost_history',
                        'variant_stock_settings'
                      ] LOOP
                        def := replace(def, 'public.' || tbl,
                                       'apparel.' || tbl);
                      END LOOP;
                      EXECUTE def;
                    END
                    $$;
                    """
                )
            )
            # information_schema only lists tables the app role can touch;
            # grants made while the tables lived in public do not all
            # follow the move, so re-grant in the production layout.
            await conn.execute(
                text("GRANT ALL ON ALL TABLES IN SCHEMA apparel, public TO sales_app")
            )
            await conn.execute(
                text("GRANT ALL ON ALL SEQUENCES IN SCHEMA apparel, public TO sales_app")
            )
            await conn.commit()
        # Self-check: every census table is in apparel now.
        async with engine.connect() as conn:
            moved = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema = 'apparel' "
                        "AND table_name = ANY(:names)"
                    ),
                    {"names": list(APPAREL_TABLES)},
                )
            ).scalar_one()
            assert moved == len(APPAREL_TABLES), (
                f"two-schema layout incomplete: {moved}/{len(APPAREL_TABLES)} tables in apparel"
            )
    # asyncpg connect errors arrive unwrapped, not as DBAPIError.
    except (sa.exc.DBAPIError, asyncpg.PostgresError, OSError) as exc:
        pytest.skip(f"two-schema scratch DB not available: {exc}")
    finally:
        await engine.dispose()
    yield


@pytest.fixture
async def two_schema_db(_two_schema_layout) -> AsyncIterator[AsyncSession]:
    """sales_app session on the two-schema scratch DB, per-test rollback.

    Same shape as conftest's ``db`` (transaction rolled back at the end),
    but against sales_twoschema_offboard, with the app's production
    search_path (``apparel, platform, public``) so bare names resolve the
    way they do on production.
    """
    settings = get_settings()
    app_url = settings.database_url_app_admin or settings.database_url_app
    if not app_url:
        pytest.skip("no app database URL configured (DATABASE_URL_APP_ADMIN)")
    engine = create_async_engine(
        _two_schema_url(app_url),
        pool_pre_ping=True,
        connect_args={
            "statement_cache_size": 0,
            "server_settings": {"search_path": "apparel, platform, public"},
        },
    )
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            factory = async_sessionmaker(
                bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
            async with factory() as session:
                yield session
            await trans.rollback()
    finally:
        await engine.dispose()


async def _register(db: AsyncSession, slug_prefix: str = "offboard"):
    email = f"{slug_prefix}-{uuid.uuid4().hex[:8]}@test.local"
    user, tenant = await AuthService.register(
        db,
        tenant_name=f"{slug_prefix} Tenant",
        tenant_slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
        email=email,
        password="Offboard-Test-99",
        full_name="Offboard Owner",
    )
    return user, tenant


async def _seed_commerce(db: AsyncSession, tenant_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Minimal real commerce rows for one tenant, via raw SQL.

    Parents first (the FKs are RESTRICT/CASCADE, so every row needs its
    parent to exist): a warehouse + register + POS session + customer +
    order, a product + variant, a supplier, a chart account + financial
    transaction — then one row in each guarded table and one
    self-referencing pair in each of the three self-loop tables.
    """
    tag = uuid.uuid4().hex[:8]
    warehouse_id = uuid.uuid4()
    register_id = uuid.uuid4()
    session_id = uuid.uuid4()
    customer_id = uuid.uuid4()
    order_id = uuid.uuid4()
    product_id = uuid.uuid4()
    variant_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    account_id = uuid.uuid4()
    transaction_id = uuid.uuid4()
    charge_id = uuid.uuid4()
    reversal_id = uuid.uuid4()
    return_receipt_id = uuid.uuid4()
    exchange_receipt_id = uuid.uuid4()
    payment_id = uuid.uuid4()
    payment_reversal_id = uuid.uuid4()
    tid = tenant_id

    await db.execute(
        text(
            "INSERT INTO warehouses (id, tenant_id, name, code) VALUES (:id, :tid, 'Main', :code)"
        ),
        {"id": warehouse_id, "tid": tid, "code": f"WH-{tag}"},
    )
    await db.execute(
        text(
            "INSERT INTO pos_registers (id, tenant_id, name, code, warehouse_id)"
            " VALUES (:id, :tid, 'Till 1', :code, :wid)"
        ),
        {"id": register_id, "tid": tid, "code": f"REG-{tag}", "wid": warehouse_id},
    )
    await db.execute(
        text(
            "INSERT INTO pos_sessions (id, tenant_id, opening_float, register_id)"
            " VALUES (:id, :tid, 0, :rid)"
        ),
        {"id": session_id, "tid": tid, "rid": register_id},
    )
    await db.execute(
        text("INSERT INTO customers (id, tenant_id, name) VALUES (:id, :tid, 'Test Customer')"),
        {"id": customer_id, "tid": tid},
    )
    await db.execute(
        text(
            "INSERT INTO orders (id, tenant_id, customer_id, number) VALUES (:id, :tid, :cid, :num)"
        ),
        {"id": order_id, "tid": tid, "cid": customer_id, "num": f"ORD-{tag}"},
    )
    await db.execute(
        text(
            "INSERT INTO products (id, tenant_id, slug, title)"
            " VALUES (:id, :tid, :slug, 'Test Shirt')"
        ),
        {"id": product_id, "tid": tid, "slug": f"shirt-{tag}"},
    )
    await db.execute(
        text(
            "INSERT INTO product_variants (id, tenant_id, product_id, price)"
            " VALUES (:id, :tid, :pid, 100)"
        ),
        {"id": variant_id, "tid": tid, "pid": product_id},
    )
    await db.execute(
        text("INSERT INTO suppliers (id, tenant_id, name) VALUES (:id, :tid, 'Test Supplier')"),
        {"id": supplier_id, "tid": tid},
    )
    await db.execute(
        text(
            "INSERT INTO chart_of_accounts (account_id, tenant_id, code, name, account_type)"
            " VALUES (:id, :tid, :code, 'Cash', 'ASSET')"
        ),
        {"id": account_id, "tid": tid, "code": f"1000-{tag}"},
    )
    await db.execute(
        text(
            "INSERT INTO financial_transactions (transaction_id, tenant_id, reference_type)"
            " VALUES (:id, :tid, 'test')"
        ),
        {"id": transaction_id, "tid": tid},
    )

    # Guarded tables (only the SECURITY DEFINER function can remove these).
    await db.execute(
        text(
            "INSERT INTO customer_ledger"
            " (id, tenant_id, customer_id, entry_type, amount, balance_after)"
            " VALUES (:id, :tid, :cid, 'charge', 100, 100)"
        ),
        {"id": charge_id, "tid": tid, "cid": customer_id},
    )
    await db.execute(
        text(
            "INSERT INTO customer_ledger"
            " (id, tenant_id, customer_id, entry_type, amount, balance_after,"
            "  reverses_entry_id)"
            " VALUES (:id, :tid, :cid, 'reversal', -100, 0, :rev)"
        ),
        {"id": reversal_id, "tid": tid, "cid": customer_id, "rev": charge_id},
    )
    await db.execute(
        text(
            "INSERT INTO inventory_movements"
            " (id, tenant_id, variant_id, warehouse_id, direction, quantity,"
            "  reason, balance_after)"
            " VALUES (:id, :tid, :vid, :wid, 'in', 5, 'purchase', 5)"
        ),
        {"id": uuid.uuid4(), "tid": tid, "vid": variant_id, "wid": warehouse_id},
    )
    await db.execute(
        text(
            "INSERT INTO financial_entries"
            " (entry_id, tenant_id, transaction_id, account_id, entry_type, amount)"
            " VALUES (:id, :tid, :tx, :acc, 'DEBIT', 100)"
        ),
        {"id": uuid.uuid4(), "tid": tid, "tx": transaction_id, "acc": account_id},
    )
    await db.execute(
        text(
            "INSERT INTO effect_ledger (tenant_id, idempotency_key, operation)"
            " VALUES (:tid, :key, 'test.effect')"
        ),
        {"tid": tid, "key": f"eff-{tag}"},
    )
    await db.execute(
        text("INSERT INTO security_events (id, tenant_id, event_type) VALUES (:id, :tid, 'test')"),
        {"id": uuid.uuid4(), "tid": tid},
    )
    await db.execute(
        text("INSERT INTO setting_migration_log (tenant_id, migration_id) VALUES (:tid, :mid)"),
        {"tid": tid, "mid": f"test-migration-{tag}"},
    )

    # Self-referencing pairs: an exchange receipt naming its return receipt,
    # and a payment reversal naming the payment it cancels.
    await db.execute(
        text(
            "INSERT INTO pos_receipts (id, tenant_id, order_id, session_id, number, kind)"
            " VALUES (:id, :tid, :oid, :sid, :num, 'return')"
        ),
        {
            "id": return_receipt_id,
            "tid": tid,
            "oid": order_id,
            "sid": session_id,
            "num": f"R-{tag}",
        },
    )
    await db.execute(
        text(
            "INSERT INTO pos_receipts"
            " (id, tenant_id, order_id, session_id, number, kind, exchange_return_receipt_id)"
            " VALUES (:id, :tid, :oid, :sid, :num, 'sale', :ret)"
        ),
        {
            "id": exchange_receipt_id,
            "tid": tid,
            "oid": order_id,
            "sid": session_id,
            "num": f"S-{tag}",
            "ret": return_receipt_id,
        },
    )
    await db.execute(
        text(
            "INSERT INTO supplier_payments"
            " (id, tenant_id, supplier_id, amount, method, paid_on)"
            " VALUES (:id, :tid, :sid, 50, 'cash', :today)"
        ),
        {"id": payment_id, "tid": tid, "sid": supplier_id, "today": date.today()},
    )
    await db.execute(
        text(
            "INSERT INTO supplier_payments"
            " (id, tenant_id, supplier_id, amount, method, paid_on, reverses_payment_id)"
            " VALUES (:id, :tid, :sid, 50, 'cash', :today, :rev)"
        ),
        {
            "id": payment_reversal_id,
            "tid": tid,
            "sid": supplier_id,
            "today": date.today(),
            "rev": payment_id,
        },
    )
    await db.flush()
    return {
        "charge_id": charge_id,
        "reversal_id": reversal_id,
        "return_receipt_id": return_receipt_id,
        "exchange_receipt_id": exchange_receipt_id,
        "payment_id": payment_id,
        "payment_reversal_id": payment_reversal_id,
    }


async def _insert_refresh_token(
    db: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID, raw: str
) -> None:
    """A live (unrevoked, unexpired) refresh token, as _issue_pair writes it."""
    await db.execute(
        text(
            "INSERT INTO refresh_tokens (id, user_id, token_hash, tenant_id, expires_at)"
            " VALUES (:id, :uid, :h, :tid, :exp)"
        ),
        {
            "id": uuid.uuid4(),
            "uid": user_id,
            "h": _hash_token(raw),
            "tid": tenant_id,
            "exp": datetime.now(UTC) + timedelta(days=30),
        },
    )
    await db.flush()


async def test_deleted_transition_removes_tenant_and_all_its_data(db: AsyncSession) -> None:
    """offboarding → deleted removes the tenant row, its workspace, its
    memberships, its branch and its seeded defaults — and leaves no row
    anywhere pointing at it (verify_no_orphans is empty).

    Round 4 (§5): the transition is gated — the retention window must have
    elapsed and the export must exist (or be waived). The test moves the
    clock past the window and waives the export explicitly, so what is
    exercised here is the delete mechanics, not the gate (the gate has its
    own file: test_offboarding_retention_export.py)."""
    user, tenant = await _register(db)
    tenant_id = tenant.id

    await TenantLifecycleService.transition(db, tenant_id, "offboarding", reason="closing shop")
    # Bound first (the tenants UPDATE policy only lets a bound tenant mutate
    # itself), and set through the ORM instance — a raw SQL UPDATE would
    # leave the session's identity-mapped tenant stale, and transition()
    # reads the gate off that instance.
    await bind_tenant(db, tenant_id)
    tenant = await TenantLifecycleService.get(db, tenant_id)
    tenant.deletion_scheduled_at = datetime.now(UTC) - timedelta(days=1)
    await db.flush()
    deleted = await TenantLifecycleService.transition(
        db,
        tenant_id,
        "deleted",
        reason="retention window over",
        waive_export=True,
        # Sec-L4 (round 5): "deleted" is a platform-only target.
        actor_is_platform_admin=True,
    )
    assert deleted.lifecycle_state == "deleted"

    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none() is None
    assert (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_id))
    ).scalars().all() == []
    assert (
        await db.execute(
            select(WorkspaceMembership).where(WorkspaceMembership.tenant_id == tenant_id)
        )
    ).scalars().all() == []
    assert (
        await db.execute(select(Location).where(Location.tenant_id == tenant_id))
    ).scalars().all() == []
    assert (
        await db.execute(select(TenantUser).where(TenantUser.tenant_id == tenant_id))
    ).scalars().all() == []
    # The person is global: the offboarding deletes the tenant, not the user.
    assert (await db.get(type(user), user.id)) is not None
    assert await verify_no_orphans(db, tenant_id) == {}


async def test_offboarding_delete_keeps_a_workspace_shared_with_another_tenant(
    db: AsyncSession,
) -> None:
    """A workspace shared with another live tenant survives the deletion of
    one of its stores — and a workspace the deleted store owned is detached
    (tenant_id NULL) instead of deleted, so the other store keeps working."""
    _user_a, tenant_a = await _register(db, "offboard-a")
    _user_b, tenant_b = await _register(db, "offboard-b")
    # Each store's workspace is only visible bound to that store (or its
    # owner/member), so bind each in turn for the lookup.
    workspace_b = (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_b.id))
    ).scalar_one()
    await bind_tenant(db, tenant_a.id)
    workspace_a = (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_a.id))
    ).scalar_one()
    # Cross-adoption (the multi-store case): A adopts B's workspace, and B
    # adopts A's workspace. The tenants UPDATE policy only lets a bound
    # tenant mutate itself, so bind each store before pointing it elsewhere.
    # (Each store already points at its own workspace: provisioning sets
    # tenants.workspace_id at register.)
    await bind_tenant(db, tenant_a.id)
    tenant_a.workspace_id = workspace_b.id
    await db.flush()
    await bind_tenant(db, tenant_b.id)
    tenant_b.workspace_id = workspace_a.id
    await db.flush()

    # The offboarding runs in the deleted store's own scope (as the
    # lifecycle transition does): the final tenant-row DELETE is RLS-bound
    # to the bound tenant, so deleting from another tenant's session would
    # silently match zero rows.
    await bind_tenant(db, tenant_a.id)
    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(
        db, tenant_a.id, "offboarding", reason="test offboarding"
    )
    await delete_tenant(db, tenant_a.id)

    # The check must run bound to the SURVIVING tenant: the session is still
    # bound to the deleted tenant A, and a workspace is only visible from
    # a tenant it owns (or a member's session) — not from a deleted one.
    await bind_tenant(db, tenant_b.id)
    surviving_b = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_b.id))
    ).scalar_one_or_none()
    # B's own workspace is untouched: it still belongs to B.
    assert surviving_b is not None
    await db.refresh(surviving_b)
    assert surviving_b.tenant_id == tenant_b.id
    # A's workspace survives for B, detached from the deleted store.
    surviving_a = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_a.id))
    ).scalar_one_or_none()
    assert surviving_a is not None
    # The detach ran inside the guarded function (raw SQL), so the ORM
    # instance is stale — refresh before reading its columns.
    await db.refresh(surviving_a)
    assert surviving_a.tenant_id is None
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant_b.id))
    ).scalar_one_or_none() is not None
    # Orphan verification must run bound to the DELETED tenant: bound to B,
    # rows that still point at A are invisible to RLS and the check would
    # pass vacuously.
    await bind_tenant(db, tenant_a.id)
    assert await verify_no_orphans(db, tenant_a.id) == {}


async def test_offboarding_delete_removes_a_published_agent_version(
    db: AsyncSession,
) -> None:
    """The guarded function is the only path past the immutability trigger:
    a published agent version — undeletable by an ordinary DELETE — is gone
    after the offboarding, and the trigger still guards other tenants: a
    second tenant's published version survives untouched."""
    _user, tenant = await _register(db)
    _user_b, tenant_b = await _register(db, "offboard-b")
    # Each insert runs bound to the tenant it names: the RLS WITH CHECK
    # refuses a row for any other tenant.
    await bind_tenant(db, tenant.id)
    await db.execute(
        text(
            """
            INSERT INTO public.agent_versions
                (id, tenant_id, agent_id, version, system_prompt, model,
                 temperature, max_output_tokens, run_limits, tool_policy,
                 status, published_at)
            VALUES (:id, :tid, :agent, 1, 'prompt', 'model', 0.7, 1000,
                    '{}'::jsonb, '{}'::jsonb, 'published', now())
            """
        ),
        {"id": uuid.uuid4(), "tid": tenant.id, "agent": uuid.uuid4()},
    )
    await bind_tenant(db, tenant_b.id)
    await db.execute(
        text(
            """
            INSERT INTO public.agent_versions
                (id, tenant_id, agent_id, version, system_prompt, model,
                 temperature, max_output_tokens, run_limits, tool_policy,
                 status, published_at)
            VALUES (:id, :tid, :agent, 1, 'prompt', 'model', 0.7, 1000,
                    '{}'::jsonb, '{}'::jsonb, 'published', now())
            """
        ),
        {"id": uuid.uuid4(), "tid": tenant_b.id, "agent": uuid.uuid4()},
    )
    await db.flush()

    # The trigger really does refuse an ordinary delete of a published row.
    await bind_tenant(db, tenant.id)
    with pytest.raises(sa.exc.SQLAlchemyError):
        async with db.begin_nested():
            await db.execute(
                text("DELETE FROM public.agent_versions WHERE tenant_id = :tid"),
                {"tid": tenant.id},
            )

    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)
    remaining = (
        await db.execute(
            text("SELECT count(*) FROM public.agent_versions WHERE tenant_id = :tid"),
            {"tid": tenant.id},
        )
    ).scalar_one()
    assert remaining == 0
    # The other tenant's published version survives — and its trigger still
    # refuses an ordinary delete. Both reads run bound to B: bound to the
    # deleted tenant A, B's rows are invisible to RLS and the check would
    # pass vacuously.
    await bind_tenant(db, tenant_b.id)
    surviving = (
        await db.execute(
            text("SELECT count(*) FROM public.agent_versions WHERE tenant_id = :tid"),
            {"tid": tenant_b.id},
        )
    ).scalar_one()
    assert surviving == 1
    with pytest.raises(sa.exc.SQLAlchemyError):
        async with db.begin_nested():
            await db.execute(
                text("DELETE FROM public.agent_versions WHERE tenant_id = :tid"),
                {"tid": tenant_b.id},
            )


async def test_offboarding_delete_anonymises_audit_logs_instead_of_deleting_them(
    db: AsyncSession,
) -> None:
    """audit_logs is legal retention (§56 — never hard-delete): its rows
    survive the offboarding with tenant_id NULL, so the trail remains
    without pointing at the deleted tenant."""
    _user, tenant = await _register(db)
    await db.execute(
        text(
            """
            INSERT INTO audit_logs
                (id, tenant_id, actor_user_id, action, resource_type,
                 resource_id, before, after, ip, user_agent, source,
                 request_id, correlation_id)
            VALUES (:id, :tid, NULL, 'test.action', 'tenant', :rid,
                    NULL, NULL, NULL, NULL, 'test', NULL, NULL)
            """
        ),
        {"id": uuid.uuid4(), "tid": tenant.id, "rid": str(tenant.id)},
    )
    await db.flush()

    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)

    # NULL-tenant audit rows are visible only to a platform-admin request
    # (the audit SELECT policy); read the surviving rows back as one.
    await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    rows = (
        await db.execute(
            text("SELECT tenant_id FROM audit_logs WHERE resource_id = :rid"),
            {"rid": str(tenant.id)},
        )
    ).all()
    # No exact count: the offboarding transition above writes its own
    # tenant.lifecycle_changed audit row, so the surviving set is the
    # seeded row PLUS the transition's row. The invariant is that every
    # surviving row is anonymised (tenant_id NULL), not how many there are.
    assert rows, "the tenant's audit rows were deleted instead of anonymised"
    assert all(row[0] is None for row in rows)


async def test_delete_tenant_refuses_an_unknown_tenant(db: AsyncSession) -> None:
    with pytest.raises(ValueError, match="tenant not found"):
        await delete_tenant(db, uuid.uuid4())


async def test_offboarding_delete_revokes_a_live_refresh_token(db: AsyncSession) -> None:
    """A live refresh token must not survive offboarding: the RLS purge
    policy only allows deleting DEAD tokens, and refresh() returns early
    when the token's tenant_id is NULL (after the tenant row is gone) —
    so an orphaned live token would keep minting new pairs. The delete
    revokes and removes every token of the tenant BEFORE the tenant row
    goes, and a second tenant's token is untouched."""
    user, tenant = await _register(db)
    _user_b, tenant_b = await _register(db, "offboard-b")
    await bind_tenant(db, tenant.id)
    live_raw = f"live-{uuid.uuid4().hex}"
    await _insert_refresh_token(db, tenant_id=tenant.id, user_id=user.id, raw=live_raw)
    # Prove the fixture is really live: a refresh mints a pair (and rotates
    # the token it used — so the proof uses its own throwaway token).
    proof_raw = f"proof-{uuid.uuid4().hex}"
    await _insert_refresh_token(db, tenant_id=tenant.id, user_id=user.id, raw=proof_raw)
    pair, _u, _t = await AuthService.refresh(db, refresh_token=proof_raw)
    assert pair.access_token
    await bind_tenant(db, tenant_b.id)
    other_raw = f"other-{uuid.uuid4().hex}"
    await _insert_refresh_token(db, tenant_id=tenant_b.id, user_id=_user_b.id, raw=other_raw)

    await bind_tenant(db, tenant.id)
    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)

    with pytest.raises(SessionRevokedError):
        await AuthService.refresh(db, refresh_token=live_raw)
    remaining = (
        await db.execute(
            text("SELECT count(*) FROM refresh_tokens WHERE tenant_id = :tid"),
            {"tid": tenant.id},
        )
    ).scalar_one()
    assert remaining == 0
    # The other tenant still signs in with its own token.
    await bind_tenant(db, tenant_b.id)
    pair_b, _u_b, _t_b = await AuthService.refresh(db, refresh_token=other_raw)
    assert pair_b.access_token


async def test_offboarding_delete_handles_self_referencing_rows(db: AsyncSession) -> None:
    """Self-referencing ON DELETE RESTRICT FKs must not block offboarding:
    a ledger reversal naming its charge, an exchange receipt naming its
    return receipt, and a payment reversal naming its payment are all gone
    after the delete — and no orphan rows remain."""
    _user, tenant = await _register(db)
    ids = await _seed_commerce(db, tenant.id)

    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)

    for table, col, value in (
        ("customer_ledger", "id", ids["charge_id"]),
        ("customer_ledger", "id", ids["reversal_id"]),
        ("pos_receipts", "id", ids["return_receipt_id"]),
        ("pos_receipts", "id", ids["exchange_receipt_id"]),
        ("supplier_payments", "id", ids["payment_id"]),
        ("supplier_payments", "id", ids["payment_reversal_id"]),
    ):
        count = (
            await db.execute(text(f"SELECT count(*) FROM {table} WHERE {col} = :v"), {"v": value})
        ).scalar_one()
        assert count == 0, f"{table} still holds {value}"
    await bind_tenant(db, tenant.id)
    assert await verify_no_orphans(db, tenant.id) == {}


async def test_offboarding_delete_removes_guarded_commerce_rows(db: AsyncSession) -> None:
    """A tenant with real commerce data leaves nothing behind: rows in every
    guarded table (customer_ledger, inventory_movements, financial_entries,
    effect_ledger, security_events, setting_migration_log — plus the
    agent_versions case above) are removed, the commerce parents go with
    them, and a second tenant's rows in the same tables survive."""
    _user, tenant = await _register(db)
    _user_b, tenant_b = await _register(db, "offboard-b")
    await bind_tenant(db, tenant.id)
    await _seed_commerce(db, tenant.id)
    await bind_tenant(db, tenant_b.id)
    await _seed_commerce(db, tenant_b.id)

    await bind_tenant(db, tenant.id)
    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)

    await bind_tenant(db, tenant.id)
    assert await verify_no_orphans(db, tenant.id) == {}
    for table in (
        "customer_ledger",
        "inventory_movements",
        "financial_entries",
        "effect_ledger",
        "security_events",
        "setting_migration_log",
        "orders",
        "pos_receipts",
        "supplier_payments",
        "customers",
        "products",
    ):
        count = (
            await db.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant.id},
            )
        ).scalar_one()
        assert count == 0, f"{table} still holds {count} rows for the deleted tenant"
    # The surviving tenant keeps its own rows in the same tables.
    await bind_tenant(db, tenant_b.id)
    for table in ("customer_ledger", "inventory_movements", "financial_entries", "orders"):
        count = (
            await db.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id = :tid"),
                {"tid": tenant_b.id},
            )
        ).scalar_one()
        assert count > 0, f"{table} lost the surviving tenant's rows"


async def test_guarded_delete_refuses_an_active_tenant(db: AsyncSession) -> None:
    """Sec-M3 (round 5): the SECURITY DEFINER delete asserts the lifecycle
    state first — calling delete_tenant on an active tenant raises from the
    guard (the function refuses anything that is not offboarding/deleted),
    and moving the tenant to offboarding first lets the same delete go
    through."""
    _user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    with pytest.raises(sa.exc.DBAPIError, match="not offboarding or deleted"):
        async with db.begin_nested():
            await delete_tenant(db, tenant.id)
    # The tenant is untouched by the refused delete.
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id))
    ).scalar_one_or_none() is not None

    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    await delete_tenant(db, tenant.id)
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id))
    ).scalar_one_or_none() is None


async def test_guarded_function_refuses_an_active_tenant_directly(db: AsyncSession) -> None:
    """Sec-M3 (round 5): the guard lives in the function itself, so even a
    direct SELECT against it — not only the service — refuses an active
    tenant."""
    _user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    with pytest.raises(sa.exc.DBAPIError, match="not offboarding or deleted"):
        async with db.begin_nested():
            await db.execute(
                text("SELECT public.offboarding_delete_guarded_rows(:tid)"),
                {"tid": tenant.id},
            )


async def test_two_schema_census_resolves_manifest_and_orders_fk_graph(
    two_schema_db: AsyncSession,
) -> None:
    """On the two-schema DB the census sees both schemas, the manifest
    resolves each table to its live schema, and the FK graph orders
    children before parents across the schema boundary."""
    db = two_schema_db
    census = await offboarding.tenant_scoped_tables(db)
    assert ("apparel", "orders") in census
    assert ("apparel", "customer_ledger") in census
    assert ("apparel", "inventory_movements") in census
    assert ("public", "chart_of_accounts") in census
    assert ("public", "orders") not in census
    resolved = {table: schema for schema, table, _ in await offboarding.resolved_manifest(db)}
    assert resolved["orders"] == "apparel"
    assert resolved["customer_ledger"] == "apparel"
    assert resolved["chart_of_accounts"] == "public"
    # No tenant_id column: the manifest's stated schema is the fallback.
    assert resolved["outbox_events"] == "public"
    assert resolved["tenants"] == "public"
    order = await offboarding.delete_order(db)
    position = {table: idx for idx, (_schema, table) in enumerate(order)}
    assert position["product_variants"] < position["products"]
    assert position["order_items"] < position["orders"]
    assert position["orders"] < position["customers"]
    assert position["inventory_movements"] < position["product_variants"]


async def test_offboarding_delete_removes_rows_in_both_schemas(
    two_schema_db: AsyncSession,
) -> None:
    """Two-schema production layout: commerce in apparel, identity in public.

    The delete must resolve every manifest table to its live schema: the
    generic passes DELETE FROM apparel.orders (public.orders does not
    exist here), the guarded function removes the apparel ledger and
    movements, and verify_no_orphans finds nothing in either schema. A
    second tenant's rows in both schemas survive.
    """
    db = two_schema_db
    _user, tenant = await _register(db)
    _user_b, tenant_b = await _register(db, "offboard-b")
    await bind_tenant(db, tenant.id)
    await _seed_commerce(db, tenant.id)
    await bind_tenant(db, tenant_b.id)
    await _seed_commerce(db, tenant_b.id)

    await bind_tenant(db, tenant.id)
    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tenant.id, "offboarding", reason="test offboarding")
    summary = await delete_tenant(db, tenant.id)

    # Generic passes: resolved (apparel) schemas in the summary keys.
    assert summary["deleted"]["apparel.orders"] == 1
    assert summary["deleted"]["apparel.customers"] == 1
    assert summary["deleted"]["apparel.products"] == 1
    assert summary["deleted"]["apparel.product_variants"] == 1
    assert summary["deleted"]["apparel.pos_receipts"] == 2
    assert summary["deleted"]["public.chart_of_accounts"] == 1
    assert summary["deleted"]["public.financial_transactions"] == 1
    # Guarded tables are not counted in the summary (the function returns
    # no counts) — verify them by direct row counts below instead.

    await bind_tenant(db, tenant.id)
    assert await verify_no_orphans(db, tenant.id) == {}
    for table in (
        "orders",
        "products",
        "customers",
        "customer_ledger",
        "inventory_movements",
        "pos_receipts",
        "supplier_payments",
    ):
        count = (
            await db.execute(
                text(f"SELECT count(*) FROM apparel.{table} WHERE tenant_id = :tid"),
                {"tid": tenant.id},
            )
        ).scalar_one()
        assert count == 0, f"apparel.{table} still holds {count} rows for the deleted tenant"
    # The surviving tenant keeps its rows in both schemas.
    await bind_tenant(db, tenant_b.id)
    for schema, table in (
        ("apparel", "orders"),
        ("apparel", "customer_ledger"),
        ("apparel", "inventory_movements"),
        ("apparel", "supplier_payments"),
        ("public", "financial_entries"),
    ):
        count = (
            await db.execute(
                text(f"SELECT count(*) FROM {schema}.{table} WHERE tenant_id = :tid"),
                {"tid": tenant_b.id},
            )
        ).scalar_one()
        assert count > 0, f"{schema}.{table} lost the surviving tenant's rows"
