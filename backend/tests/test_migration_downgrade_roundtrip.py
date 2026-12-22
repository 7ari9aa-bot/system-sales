"""Data-M3 (round 5): automated upgrade → downgrade → upgrade for
fe2026120315, fe2026120316 and fe2026120317.

Each test gets its own scratch database (created/dropped as the postgres
superuser from DATABASE_URL_ADMIN) and drives the real alembic CLI in a
subprocess — the same binary path CI uses — because env.py reads its URL
from get_settings(), which is cached per process and cannot be repointed
in-process. The tests skip loudly when DATABASE_URL_ADMIN is absent:
a skipped migration test proves nothing, and the report must say so.

- 0315: a seeded conflicting-roles fixture (one user owner of store A,
  staff of store B, both stores sharing one workspace) upgrades to
  exactly one grant, owner; the downgrade guard refuses while a
  workspace-only member exists and succeeds once their grant is gone;
  re-upgrade restores the owner grant. This is also the Data-H1
  fresh-DB verification.
- 0316: all 30 tenant FKs + the 4 export columns exist after upgrade,
  are gone after downgrade to 0315, and come back cleanly on re-upgrade.
- 0316 production divergence: the upgrade must skip the three tables
  production never had (customer_accounts, customer_ledger,
  source_of_truth_policies) instead of crashing the deploy — the other
  27 FKs + the 4 export columns still land, and the downgrade tolerates
  the missing tables too.
- 0317: the two helper functions exist at head, the guarded delete
  refuses an active tenant, downgrade to 0316 drops the helpers and
  restores the 0314 function body, re-upgrade restores the guard.
- 0515: all three window indexes exist after upgrade to head, are gone
  after downgrade to 0514, and come back cleanly on re-upgrade.
- 0515 production divergence: the upgrade must skip the three tables
  production keeps in schema ``apparel``, not ``public``
  (order_payments, pos_receipts, refunds) instead of crashing the
  deploy — no index is created for a missing table, and the downgrade
  must tolerate the missing indexes too.
- 0529: with the six production tables moved to schema ``apparel``
  (the three 0316 FK tables + the three 0515 index tables), the
  upgrade to head lands all 30 FKs + all 3 indexes, re-qualifies the
  guarded function to ``apparel.customer_ledger`` /
  ``apparel.inventory_movements`` (still refusing an active tenant,
  still deleting an offboarding tenant's rows), and the downgrade to
  0526 drops exactly the apparel FKs/indexes and restores the 0317
  function body; re-upgrade brings it all back.
- 0519: every ``public_leads`` row moves into ``contact_leads`` as
  ``kind='contact_sales'`` (country_code -> country, the rest mapped
  column-for-column) and the table is dropped; downgrade recreates the
  empty table and re-upgrade moves nothing.
- 0520: a live starter tenant provisioned under the old promise (retail
  inclusions + retail installations only) gains the ``ai.business_intelligence``
  inclusion AND the active installation row on upgrade; downgrade to 0519
  removes both; re-upgrade restores both. A deliberately deactivated
  installation row is never reopened.
- 0521: the cashier role is seeded for existing databases (owner /
  manager / staff were planted by provision long ago, cashier never was,
  so the default-role invite died with "unknown role: cashier"): the
  role row lands with the provision seed's name/description and holds
  exactly staff's live grants — never ``pos:override``; downgrade drops
  the grants and the row, staff untouched; re-upgrade is a no-op.
- 0527: the DROP COLUMN dies on production because the production-only
  ``platform.v_subscriptions`` view (owner-console, no repo migration
  owns it) selects ``subscriptions.cancel_at_period_end`` — fresh
  databases never had the view, so the roundtrip passed there while the
  deploy crash-looped. The upgrade drops the view, drops the column,
  and recreates the view without the flag; the downgrade restores the
  column and the original view; on a fresh database no view is created
  at any point.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from migrations.versions.fe2026120316_offboarding_export_and_tenant_fks import (
    _TENANT_FKS as FK_TABLES,
)

BACKEND = Path(__file__).resolve().parent.parent

EXPORT_COLUMNS = (
    "data_export_path",
    "data_exported_at",
    "data_export_waived",
    "data_export_waived_at",
)

#: The three tables fe2026120316 lists that production never had: their
#: creating migrations (fe2026112005 for customer_accounts /
#: customer_ledger, f9b0c1d2e3f4 for source_of_truth_policies) were added
#: behind production's version, so alembic considers them applied.
MISSING_ON_PRODUCTION = (
    "customer_accounts",
    "customer_ledger",
    "source_of_truth_policies",
)

#: The three tables fe2026120515 indexes that production keeps in schema
#: ``apparel``, not ``public`` (read-only census of Supabase ``sales``,
#: 2026-12-06) — alembic's connection resolves the bare names to
#: ``public`` and the unguarded CREATE INDEX died there.
MISSING_ON_PRODUCTION_0515 = (
    "order_payments",
    "pos_receipts",
    "refunds",
)

#: The three window indexes fe2026120515 creates (name, table), stated
#: independently of the migration so the test does not parrot the code
#: under test — the unfixed migration has no _PERF_INDEXES to import,
#: and the failing-first run must import on unfixed code.
PERF_INDEXES_0515: tuple[tuple[str, str], ...] = (
    ("ix_order_payments_tenant_status_paid", "order_payments"),
    ("ix_pos_receipts_tenant_kind_issued", "pos_receipts"),
    ("ix_refunds_tenant_status_processed", "refunds"),
)

#: The six tables production keeps in schema ``apparel`` (read-only
#: census of Supabase ``sales``, 2026-12-06): the three 0316 FK tables
#: whose FKs never landed, and the three 0515 index tables whose
#: indexes never landed. fe2026120529 reconciles all six, and fixes the
#: guarded function that references two of them as ``public.``.
APPAREL_TABLES_0529: tuple[str, ...] = (
    "customer_accounts",
    "customer_ledger",
    "source_of_truth_policies",
    "order_payments",
    "pos_receipts",
    "refunds",
)

#: Seven of the 30 FK tables are V12 governance tables that
#: fe2026122201 drops at head, so a database upgraded all the way to
#: head carries 30 - 7 = 23 of the declared tenant FKs. The 0316/0529
#: assertions below that upgrade to a named revision (not head) still
#: pin the full 30; only the head assertions use this count.
V12_DROPPED_FK_TABLES = (
    "authority_leases",
    "autonomy_budgets",
    "budget_reservations",
    "capability_grants",
    "chart_of_accounts",
    "financial_entries",
    "financial_transactions",
)
HEAD_FK_COUNT = len(FK_TABLES) - len(V12_DROPPED_FK_TABLES)

#: The platform (owner-console) view as it stands on production
#: (read-only census of Supabase ``sales``, 2026-12-07): it selects
#: ``subscriptions.cancel_at_period_end``, so the DROP COLUMN in
#: fe2026120527 dies on production with DependentObjectsStillExistError.
#: No repo migration owns this view — grep finds no reference to it
#: anywhere in the repo — so fresh databases never had it and the
#: roundtrip passed there while the deploy crash-looped.
VIEW_COLUMNS_WITH_FLAG: tuple[str, ...] = (
    "id",
    "plan_id",
    "tenant_id",
    "status",
    "current_period_start",
    "current_period_end",
    "cancel_at_period_end",
    "created_at",
)

#: The same view without the dropped flag: what fe2026120527 must
#: recreate, stated independently of the migration so the test does
#: not parrot the code under test.
VIEW_COLUMNS_0527: tuple[str, ...] = tuple(
    c for c in VIEW_COLUMNS_WITH_FLAG if c != "cancel_at_period_end"
)

#: The production view's CREATE statement, from the same census.
VIEW_SQL_WITH_FLAG = (
    "CREATE VIEW platform.v_subscriptions AS\n"
    "    SELECT id,\n"
    "    plan_id,\n"
    "    tenant_id,\n"
    "    status,\n"
    "    current_period_start,\n"
    "    current_period_end,\n"
    "    cancel_at_period_end,\n"
    "    created_at\n"
    "   FROM subscriptions"
)


def _alembic_bin() -> str:
    found = shutil.which("alembic")
    if found:
        return found
    fallback = (
        Path.home() / "workspace/goals/fihrist-system-testing/hidden_files/work/bevenv/bin/alembic"
    )
    if fallback.exists():
        return str(fallback)
    pytest.skip("no alembic binary on PATH — migration round-trips need one")


@pytest.fixture
def admin_url() -> str:
    url = os.environ.get("DATABASE_URL_ADMIN")
    if not url:
        pytest.skip(
            "DATABASE_URL_ADMIN is not set — migration round-trips need a "
            "postgres superuser URL (see the fix report)"
        )
    return url


@pytest.fixture
async def scratch_db(admin_url):
    """A fresh, empty database on the local Postgres, dropped afterwards."""
    base = make_url(admin_url)
    name = f"sales_m3_{uuid.uuid4().hex[:8]}"
    root_url = base.set(database="postgres").render_as_string(hide_password=False)
    engine = create_async_engine(
        root_url, connect_args={"statement_cache_size": 0}, isolation_level="AUTOCOMMIT"
    )
    async with engine.connect() as conn:
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        engine = create_async_engine(
            root_url,
            connect_args={"statement_cache_size": 0},
            isolation_level="AUTOCOMMIT",
        )
        async with engine.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await engine.dispose()


def _alembic(url: str, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATABASE_URL_ADMIN"] = url
    env["ENVIRONMENT"] = "local"
    return subprocess.run(
        [_alembic_bin(), *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


def _alembic_ok(url: str, *args: str) -> str:
    result = _alembic(url, *args)
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    return result.stdout + result.stderr


async def _seed_conflicting_roles(url: str) -> dict:
    """At 0314: workspace W owns stores A + B; user U is owner of A and
    staff of B; user V holds a workspace-only grant (no tenant_users row
    for any store W owns). Returns the seeded ids."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    ids = {
        "workspace": uuid.uuid4(),
        "tenant_a": uuid.uuid4(),
        "tenant_b": uuid.uuid4(),
        "user_u": uuid.uuid4(),
        "user_v": uuid.uuid4(),
        "role_owner": uuid.uuid4(),
        "role_manager": uuid.uuid4(),
        "role_staff": uuid.uuid4(),
    }
    t1 = datetime.now(UTC) - timedelta(days=2)
    t2 = datetime.now(UTC) - timedelta(days=1)
    try:
        async with engine.begin() as conn:
            for role_id, code in (
                (ids["role_owner"], "owner"),
                (ids["role_manager"], "manager"),
                (ids["role_staff"], "staff"),
            ):
                await conn.execute(
                    text("INSERT INTO roles (id, code, name) VALUES (:id, :code, :code)"),
                    {"id": role_id, "code": code},
                )
            for user_id, email in (
                (ids["user_u"], f"u-{uuid.uuid4().hex[:8]}@test.local"),
                (ids["user_v"], f"v-{uuid.uuid4().hex[:8]}@test.local"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO users (id, email, password_hash, full_name)"
                        " VALUES (:id, :email, 'x', 'Seed')"
                    ),
                    {"id": user_id, "email": email},
                )
            await conn.execute(
                text("INSERT INTO workspaces (id, name, slug) VALUES (:id, 'W', :slug)"),
                {"id": ids["workspace"], "slug": f"w-{uuid.uuid4().hex[:8]}"},
            )
            for tenant_id, slug in (
                (ids["tenant_a"], f"a-{uuid.uuid4().hex[:8]}"),
                (ids["tenant_b"], f"b-{uuid.uuid4().hex[:8]}"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO tenants (id, slug, name, workspace_id)"
                        " VALUES (:id, :slug, :slug, :wid)"
                    ),
                    {"id": tenant_id, "slug": slug, "wid": ids["workspace"]},
                )
            # U: owner of A (earlier), staff of B (later) — the conflict.
            await conn.execute(
                text(
                    "INSERT INTO tenant_users (tenant_id, user_id, role_id, created_at)"
                    " VALUES (:tid, :uid, :rid, :at)"
                ),
                {"tid": ids["tenant_a"], "uid": ids["user_u"], "rid": ids["role_owner"], "at": t1},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenant_users (tenant_id, user_id, role_id, created_at)"
                    " VALUES (:tid, :uid, :rid, :at)"
                ),
                {"tid": ids["tenant_b"], "uid": ids["user_u"], "rid": ids["role_staff"], "at": t2},
            )
            # V: a workspace-only member — the downgrade guard's tripwire.
            await conn.execute(
                text(
                    "INSERT INTO workspace_memberships"
                    " (workspace_id, user_id, tenant_id, role_id, is_default)"
                    " VALUES (:wid, :uid, NULL, :rid, false)"
                ),
                {"wid": ids["workspace"], "uid": ids["user_v"], "rid": ids["role_staff"]},
            )
    finally:
        await engine.dispose()
    return ids


async def _grants_for(url: str, workspace_id, user_id) -> list:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT m.role_id, r.code FROM workspace_memberships m "
                        "JOIN roles r ON r.id = m.role_id "
                        "WHERE m.workspace_id = :wid AND m.user_id = :uid"
                    ),
                    {"wid": workspace_id, "uid": user_id},
                )
            ).all()
            return [(row[0], row[1]) for row in rows]
    finally:
        await engine.dispose()


_ACTION_CODE = {
    "RESTRICT": "r",
    "CASCADE": "c",
    "SET NULL": "n",
    "SET DEFAULT": "d",
    "NO ACTION": "a",
}


async def _fk_count(url: str) -> int:
    """How many of the 30 declared tenant FKs exist with the action the
    migration declares for that table (9 RESTRICT, 21 CASCADE — the
    list is not all-RESTRICT, and the test pins the action per table)."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            count = 0
            for table, action in FK_TABLES:
                row = (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM pg_constraint c "
                            "JOIN pg_class t ON t.oid = c.conrelid "
                            "JOIN pg_attribute a ON a.attrelid = t.oid "
                            "  AND a.attnum = ANY(c.conkey) "
                            "WHERE t.relname = :table AND a.attname = 'tenant_id' "
                            # confdeltype is pg's internal "char": a bound
                            # text parameter has no = operator against it,
                            # so cast it (a literal 'r' coerces, a
                            # parameter does not).
                            "  AND c.contype = 'f' AND c.confdeltype::text = :code"
                        ),
                        {"table": table, "code": _ACTION_CODE[action]},
                    )
                ).scalar_one()
                count += row
            return count
    finally:
        await engine.dispose()


async def _export_columns_present(url: str) -> set[str]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'tenants' "
                        "  AND column_name = ANY(:cols)"
                    ),
                    {"cols": list(EXPORT_COLUMNS)},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _tables_exist(url: str, tables) -> set[str]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
                    ),
                    {"tables": list(tables)},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _indexes_exist(url: str, names) -> set[str]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = 'public' AND indexname = ANY(:names)"
                    ),
                    {"names": list(names)},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _indexes_exist_any_schema(url: str, names) -> set[str]:
    """Like _indexes_exist, but across schemas: after the 0529
    simulation moves the index tables to ``apparel``, their indexes
    live there too, and the public-only check would miss them."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT indexname FROM pg_indexes WHERE indexname = ANY(:names)"),
                    {"names": list(names)},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _function_exists(url: str, name: str) -> bool:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            return bool(
                (
                    await conn.execute(
                        text(
                            "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                            "WHERE n.nspname = 'public' AND p.proname = :name"
                        ),
                        {"name": name},
                    )
                ).scalar_one_or_none()
            )
    finally:
        await engine.dispose()


async def _function_definition(url: str, name: str) -> str:
    """The live CREATE OR REPLACE text of a public function, as
    pg_get_functiondef renders it — body plus proconfig (the SET
    search_path line), so the test can pin both the qualifiers the
    body uses and the path it runs under."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            definition = await conn.scalar(
                text(
                    "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.proname = :name"
                ),
                {"name": name},
            )
            assert definition is not None, f"function public.{name} does not exist"
            return definition
    finally:
        await engine.dispose()


async def _column_exists(url: str, schema: str, table: str, column: str) -> bool:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            return bool(
                (
                    await conn.execute(
                        text(
                            "SELECT 1 FROM information_schema.columns "
                            "WHERE table_schema = :schema AND table_name = :table "
                            "  AND column_name = :column"
                        ),
                        {"schema": schema, "table": table, "column": column},
                    )
                ).scalar_one_or_none()
            )
    finally:
        await engine.dispose()


async def _view_columns(url: str, schema: str, view: str) -> set[str]:
    """Column names of a view — empty when the view does not exist, so
    the same assertion doubles as the view's absence check."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = :schema AND table_name = :view"
                    ),
                    {"schema": schema, "view": view},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _view_definition(url: str, schema: str, view: str) -> str:
    """The live view definition as pg_get_viewdef renders it."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            # to_regclass() — not a ::regclass cast — because SQLAlchemy
            # parses `:name::regclass` as a second bind parameter.
            definition = await conn.scalar(
                text("SELECT pg_get_viewdef(to_regclass(:name))"),
                {"name": f"{schema}.{view}"},
            )
            assert definition is not None, f"view {schema}.{view} does not exist"
            return definition
    finally:
        await engine.dispose()


async def _tables_exist_any_schema(url: str, tables) -> set[str]:
    """Like _tables_exist, but across schemas: the 0527 tables land in
    ``public`` on a fresh database (no ``apparel`` schema exists there)
    and in ``apparel`` on a production-like layout, and the test must
    find them in either case."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_name = ANY(:tables)"
                    ),
                    {"tables": list(tables)},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def _rls_enabled(url: str, table: str) -> bool:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            return bool(
                (
                    await conn.execute(
                        text(
                            "SELECT relrowsecurity AND relforcerowsecurity "
                            "FROM pg_class WHERE relname = :table"
                        ),
                        {"table": table},
                    )
                ).scalar_one_or_none()
            )
    finally:
        await engine.dispose()


@pytest.mark.timeout(900)
async def test_0315_roundtrip_owner_wins_and_guard(scratch_db) -> None:
    """Data-H1 + Data-M1: the 0315 backfill resolves a conflicting-roles
    pair owner-wins (exactly one grant), and the downgrade guard refuses
    while a workspace-only member exists, then succeeds once their grant
    is gone — and re-upgrade restores the owner grant."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120314")
    ids = await _seed_conflicting_roles(scratch_db)

    # The fixture really contains the conflict the backfill must resolve:
    # the same SELECT the migration's NOTICE block runs (its RAISE NOTICE
    # is delivered by asyncpg as a server notice, which alembic does not
    # surface on stdout/stderr — so the notice itself is not assertable
    # from the CLI output, and the grant outcome below is the proof).
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            conflicts = (
                await conn.execute(
                    text(
                        "SELECT t.workspace_id, tu.user_id,"
                        " string_agg(DISTINCT r.code, ', ' ORDER BY r.code) AS codes"
                        " FROM tenant_users tu"
                        " JOIN tenants t ON t.id = tu.tenant_id"
                        " JOIN roles r ON r.id = tu.role_id"
                        " WHERE t.workspace_id IS NOT NULL"
                        " GROUP BY t.workspace_id, tu.user_id"
                        " HAVING count(DISTINCT tu.role_id) > 1"
                    )
                )
            ).all()
            assert [(str(w), str(u)) for w, u, _ in conflicts] == [
                (str(ids["workspace"]), str(ids["user_u"]))
            ], f"expected one conflicting pair, got {conflicts}"
    finally:
        await engine.dispose()

    _alembic_ok(scratch_db, "upgrade", "fe2026120315")
    grants = await _grants_for(scratch_db, ids["workspace"], ids["user_u"])
    assert [code for _, code in grants] == ["owner"], (
        f"expected exactly one owner grant for the conflicting user, got {grants}"
    )

    # The guard refuses while the workspace-only member V exists.
    refused = _alembic(scratch_db, "downgrade", "fe2026120314")
    assert refused.returncode != 0
    assert "workspace-only" in refused.stdout + refused.stderr

    # Remove V's grant: the guard lets the downgrade through. The
    # divergent-but-legitimate pair (owner of A, staff of B) must NOT
    # trip it — the grant's role is one of the store roles.
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "DELETE FROM workspace_memberships WHERE workspace_id = :wid AND user_id = :uid"
                ),
                {"wid": ids["workspace"], "uid": ids["user_v"]},
            )
    finally:
        await engine.dispose()
    _alembic_ok(scratch_db, "downgrade", "fe2026120314")
    current = _alembic_ok(scratch_db, "current")
    assert "fe2026120314" in current

    # Re-upgrade: the owner grant is restored (ON CONFLICT DO NOTHING
    # keeps the surviving grant; the backfill re-creates it if dropped).
    _alembic_ok(scratch_db, "upgrade", "fe2026120315")
    grants = await _grants_for(scratch_db, ids["workspace"], ids["user_u"])
    assert [code for _, code in grants] == ["owner"]


@pytest.mark.timeout(900)
async def test_0316_roundtrip_fks_and_export_columns(scratch_db) -> None:
    """Data-M3: all 30 tenant FKs + the 4 export columns exist after
    upgrade to 0316, are gone after downgrade to 0315, and come back
    cleanly on re-upgrade."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120315")
    _alembic_ok(scratch_db, "upgrade", "fe2026120316")
    assert await _fk_count(scratch_db) == len(FK_TABLES) == 30
    assert await _export_columns_present(scratch_db) == set(EXPORT_COLUMNS)

    _alembic_ok(scratch_db, "downgrade", "fe2026120315")
    assert await _fk_count(scratch_db) == 0
    assert await _export_columns_present(scratch_db) == set()

    _alembic_ok(scratch_db, "upgrade", "fe2026120316")
    assert await _fk_count(scratch_db) == len(FK_TABLES) == 30
    assert await _export_columns_present(scratch_db) == set(EXPORT_COLUMNS)


@pytest.mark.timeout(900)
async def test_0316_upgrade_skips_tables_missing_on_production(scratch_db) -> None:
    """Deploy-blocker (Dec 6): fe2026120316 crashed the production deploy
    with UndefinedTableError because it ALTERs 30 tables unconditionally
    and production lacks three of them. The migration must skip tables
    that do not exist: the other 27 FKs + the 4 export columns still
    land, and the downgrade must tolerate the missing tables too."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120315")
    # The simulation premise: a fresh database at 0315 HAS all three
    # tables — their creating migrations are ancestors of 0315.
    assert await _tables_exist(scratch_db, MISSING_ON_PRODUCTION) == set(MISSING_ON_PRODUCTION), (
        "fresh DB at 0315 lacks a table the simulation needs to drop"
    )

    # Simulate production: remove the three tables it never had.
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "DROP TABLE IF EXISTS customer_accounts, customer_ledger,"
                    " source_of_truth_policies CASCADE"
                )
            )
    finally:
        await engine.dispose()
    assert await _tables_exist(scratch_db, MISSING_ON_PRODUCTION) == set()

    # The deploy step that crash-looped: upgrade head must succeed now.
    # At head the seven V12 FK tables are dropped (fe2026122201), so
    # 30 - 3 missing - 7 dropped = 20 of the declared FKs remain.
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _fk_count(scratch_db) == HEAD_FK_COUNT - len(MISSING_ON_PRODUCTION) == 20
    assert await _export_columns_present(scratch_db) == set(EXPORT_COLUMNS)

    # Downgrade tolerates the missing tables, and re-upgrade restores
    # the 20 FKs that exist at head.
    _alembic_ok(scratch_db, "downgrade", "fe2026120315")
    assert await _fk_count(scratch_db) == 0
    assert await _export_columns_present(scratch_db) == set()
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _fk_count(scratch_db) == 20
    assert await _export_columns_present(scratch_db) == set(EXPORT_COLUMNS)


@pytest.mark.timeout(900)
async def test_0317_roundtrip_guard_helpers(scratch_db) -> None:
    """Data-M3 + Sec-M3: at head the two 0317 helpers exist and the
    guarded delete refuses an active tenant; downgrade to 0316 drops
    the helpers and restores the 0314 function body; re-upgrade to head
    restores the guard."""
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _function_exists(scratch_db, "_workspace_set_member_role")
    assert await _function_exists(scratch_db, "_workspace_grant_for_invitee")
    assert await _function_exists(scratch_db, "offboarding_delete_guarded_rows")

    # The guard refuses an active tenant: seed one tenant row and call
    # the function directly (tenants default to lifecycle 'active').
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            tenant_id = uuid.uuid4()
            workspace_id = uuid.uuid4()
            await conn.execute(
                text("INSERT INTO workspaces (id, name, slug) VALUES (:id, 'G', :slug)"),
                {"id": workspace_id, "slug": f"g-{uuid.uuid4().hex[:8]}"},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenants (id, slug, name, workspace_id)"
                    " VALUES (:id, :slug, :slug, :wid)"
                ),
                {"id": tenant_id, "slug": f"g-{uuid.uuid4().hex[:8]}", "wid": workspace_id},
            )
            with pytest.raises(Exception, match="not offboarding or deleted"):
                async with conn.begin_nested():
                    await conn.execute(
                        text("SELECT public.offboarding_delete_guarded_rows(:tid)"),
                        {"tid": tenant_id},
                    )
    finally:
        await engine.dispose()

    _alembic_ok(scratch_db, "downgrade", "fe2026120316")
    assert not await _function_exists(scratch_db, "_workspace_set_member_role")
    assert not await _function_exists(scratch_db, "_workspace_grant_for_invitee")
    # The 0314 function body is restored verbatim by the downgrade.
    assert await _function_exists(scratch_db, "offboarding_delete_guarded_rows")

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _function_exists(scratch_db, "_workspace_set_member_role")
    assert await _function_exists(scratch_db, "_workspace_grant_for_invitee")


@pytest.mark.timeout(900)
async def test_0515_roundtrip_indexes_on_fresh_db(scratch_db) -> None:
    """0515 on a fresh database: all three window indexes exist after
    upgrade to head, are gone after downgrade to 0514, and come back
    cleanly on re-upgrade — the existence guard must not change the
    normal path."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120514")
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == {
        n for n, _ in PERF_INDEXES_0515
    }

    _alembic_ok(scratch_db, "downgrade", "fe2026120514")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == set()

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == {
        n for n, _ in PERF_INDEXES_0515
    }


@pytest.mark.timeout(900)
async def test_0515_upgrade_skips_tables_missing_on_production(scratch_db) -> None:
    """Deploy-blocker (Dec 6): fe2026120515 crashed the production deploy
    with UndefinedTableError because it CREATEs INDEX on three tables
    unconditionally and production keeps them in schema ``apparel``, not
    ``public``. The migration must skip tables that do not exist in
    ``public``: the upgrade completes, no index is created for a missing
    table, and the downgrade must tolerate the missing indexes too."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120514")
    # The simulation premise: a fresh database at 0514 HAS all three
    # tables in public — their creating migrations are ancestors of 0514.
    assert await _tables_exist(scratch_db, MISSING_ON_PRODUCTION_0515) == set(
        MISSING_ON_PRODUCTION_0515
    ), "fresh DB at 0514 lacks a table the simulation needs to drop"

    # Simulate production: remove the three tables it does not have in public.
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("DROP TABLE IF EXISTS order_payments, pos_receipts, refunds CASCADE")
            )
    finally:
        await engine.dispose()
    assert await _tables_exist(scratch_db, MISSING_ON_PRODUCTION_0515) == set()

    # The deploy step that crash-looped: upgrade head must succeed now.
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == set()

    # Downgrade tolerates the missing indexes, and re-upgrade still succeeds.
    _alembic_ok(scratch_db, "downgrade", "fe2026120514")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == set()
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _indexes_exist(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == set()


@pytest.mark.timeout(900)
async def test_0529_reconciles_two_schema_production(scratch_db) -> None:
    """Two-schema reconciliation: production keeps seven tables in schema
    ``apparel`` (census 2026-12-06) — the three 0316 FK tables, the three
    0515 index tables, and ``inventory_movements``, which the guarded
    function references — so the public-only guards of 0316 / 0515
    skipped their FKs / indexes and the 0317 guarded function references
    two of them as ``public.``. fe2026120529 must land all 30 FKs + all
    3 indexes, re-qualify the function to the apparel tables (still
    refusing an active tenant), and downgrade to exactly the pre-0529
    state."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120526")
    # The simulation premise: a fresh database at 0526 HAS all seven
    # tables in public — their creating migrations are ancestors.
    # inventory_movements is not one of the six reconciliation targets,
    # but production keeps it in apparel too (census 2026-12-06), and
    # the guarded function references it — so it moves as well.
    assert await _tables_exist(scratch_db, (*APPAREL_TABLES_0529, "inventory_movements")) == {
        *APPAREL_TABLES_0529,
        "inventory_movements",
    }, "fresh DB at 0526 lacks a table the simulation needs to move"

    # Simulate production: move the seven tables to a new apparel schema.
    # Constraints and indexes move with their tables, so — unlike
    # production, where 0316 / 0515 never created them — the FKs and
    # indexes on the moved tables pre-exist the move here. The FK /
    # index assertions below therefore pin the end state (and the
    # downgrade / re-upgrade cycle), while the function-body assertions
    # and the offboarding call are the parts that genuinely fail
    # without 0529: the 0317 body references public.customer_ledger,
    # which no longer exists.
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE SCHEMA apparel"))
            for table in (*APPAREL_TABLES_0529, "inventory_movements"):
                await conn.execute(text(f"ALTER TABLE public.{table} SET SCHEMA apparel"))
    finally:
        await engine.dispose()
    assert await _tables_exist(scratch_db, APPAREL_TABLES_0529) == set()

    # The deploy step: upgrade head must land everything 0316 / 0515
    # skipped, and fix the guarded function.
    _alembic_ok(scratch_db, "upgrade", "head")
    # At head the seven V12 FK tables are dropped (fe2026122201):
    # 23 of the 30 declared FKs remain, all of them landed.
    assert await _fk_count(scratch_db) == HEAD_FK_COUNT == 23
    assert await _indexes_exist_any_schema(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == {
        n for n, _ in PERF_INDEXES_0515
    }
    body = await _function_definition(scratch_db, "offboarding_delete_guarded_rows")
    assert "apparel.customer_ledger" in body, (
        f"function still references public.customer_ledger:\n{body}"
    )
    assert "apparel.inventory_movements" in body, (
        f"function still references public.inventory_movements:\n{body}"
    )
    assert "public.customer_ledger" not in body
    assert "public.inventory_movements" not in body
    # pg_get_functiondef renders the proconfig with each schema quoted
    # separately: SET search_path TO 'apparel', 'platform', 'public',
    # 'pg_temp' — not the bare list the CREATE statement wrote.
    assert "SET search_path TO 'apparel', 'platform', 'public', 'pg_temp'" in body, (
        f"function search_path was not reconciled:\n{body}"
    )

    # The guard still refuses an active tenant (mirror the 0317 test),
    # and — the proof the re-qualified body actually runs — an
    # offboarding tenant's call now succeeds against the apparel
    # tables instead of dying on public.customer_ledger.
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            tenant_id = uuid.uuid4()
            workspace_id = uuid.uuid4()
            await conn.execute(
                text("INSERT INTO workspaces (id, name, slug) VALUES (:id, 'G', :slug)"),
                {"id": workspace_id, "slug": f"g-{uuid.uuid4().hex[:8]}"},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenants (id, slug, name, workspace_id)"
                    " VALUES (:id, :slug, :slug, :wid)"
                ),
                {"id": tenant_id, "slug": f"g-{uuid.uuid4().hex[:8]}", "wid": workspace_id},
            )
            with pytest.raises(Exception, match="not offboarding or deleted"):
                async with conn.begin_nested():
                    await conn.execute(
                        text("SELECT public.offboarding_delete_guarded_rows(:tid)"),
                        {"tid": tenant_id},
                    )
            await conn.execute(
                text("UPDATE tenants SET lifecycle_state = 'offboarding' WHERE id = :tid"),
                {"tid": tenant_id},
            )
            await conn.execute(
                text("SELECT public.offboarding_delete_guarded_rows(:tid)"),
                {"tid": tenant_id},
            )
    finally:
        await engine.dispose()

    # Downgrade to 0526 drops exactly what 0529 added — the apparel
    # FKs and indexes — and restores the 0317 function body verbatim.
    _alembic_ok(scratch_db, "downgrade", "fe2026120526")
    assert await _fk_count(scratch_db) == len(FK_TABLES) - 3 == 27
    assert await _indexes_exist_any_schema(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == set()
    body = await _function_definition(scratch_db, "offboarding_delete_guarded_rows")
    assert "public.customer_ledger" in body
    assert "public.inventory_movements" in body
    assert "apparel.customer_ledger" not in body
    assert "apparel.inventory_movements" not in body

    # Re-upgrade brings it all back (23 at head, as above).
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _fk_count(scratch_db) == HEAD_FK_COUNT == 23
    assert await _indexes_exist_any_schema(scratch_db, [n for n, _ in PERF_INDEXES_0515]) == {
        n for n, _ in PERF_INDEXES_0515
    }
    body = await _function_definition(scratch_db, "offboarding_delete_guarded_rows")
    assert "apparel.customer_ledger" in body
    assert "apparel.inventory_movements" in body


@pytest.mark.timeout(900)
async def test_0519_retires_public_leads_into_contact_leads(scratch_db) -> None:
    """Intake decision (Dec 5): team 7's contact_leads wins wholesale —
    fe2026120519 moves every public_leads row into contact_leads as
    kind='contact_sales' and drops the table. Downgrade recreates the
    empty table; re-upgrade moves nothing and drops it again."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120518")
    assert await _tables_exist(scratch_db, ("public_leads", "contact_leads")) == {
        "public_leads",
        "contact_leads",
    }

    # Seed two old-form rows ('new' is the only status the old service
    # ever wrote — it had no update path).
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO public_leads (id, email, topic, message, country_code, status)"
                    " VALUES (:a, 'a@shop.test', 'workflow', 'hello', 'eg', 'new'),"
                    " (:b, 'b@shop.test', 'governance', NULL, 'sa', 'new')"
                ),
                {"a": uuid.uuid4(), "b": uuid.uuid4()},
            )
    finally:
        await engine.dispose()

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _tables_exist(scratch_db, ("public_leads",)) == set()

    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            moved = (
                (
                    await conn.execute(
                        text(
                            "SELECT email, kind, topic, message, country, name, locale,"
                            " source_url, status FROM public.contact_leads"
                            " WHERE email IN ('a@shop.test', 'b@shop.test')"
                            " ORDER BY email"
                        )
                    )
                )
                .mappings()
                .all()
            )
    finally:
        await engine.dispose()
    assert len(moved) == 2
    assert moved[0]["kind"] == "contact_sales"
    assert moved[0]["topic"] == "workflow"
    assert moved[0]["message"] == "hello"
    assert moved[0]["country"] == "eg"
    assert moved[0]["status"] == "new"
    assert moved[0]["name"] is None
    assert moved[0]["locale"] is None
    assert moved[0]["source_url"] is None
    assert moved[1]["kind"] == "contact_sales"
    assert moved[1]["topic"] == "governance"
    assert moved[1]["message"] is None
    assert moved[1]["country"] == "sa"

    # Downgrade recreates the empty table without touching the moved
    # rows; re-upgrade moves nothing (the table is empty) and drops it
    # again — no duplicates.
    _alembic_ok(scratch_db, "downgrade", "fe2026120518")
    assert await _tables_exist(scratch_db, ("public_leads",)) == {"public_leads"}
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _tables_exist(scratch_db, ("public_leads",)) == set()

    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            count = await conn.scalar(
                text(
                    "SELECT count(*) FROM public.contact_leads"
                    " WHERE email IN ('a@shop.test', 'b@shop.test')"
                )
            )
    finally:
        await engine.dispose()
    assert count == 2


async def _bi_rows(scratch_db: str, tenant_id: uuid.UUID) -> tuple[bool, bool]:
    """(has BI inclusion, has BI installation) for one tenant."""
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            included = await conn.scalar(
                text(
                    "SELECT count(*) FROM plan_application_inclusions "
                    "WHERE tenant_id = :t AND application_key = 'ai.business_intelligence'"
                ),
                {"t": tenant_id},
            )
            installed = await conn.scalar(
                text(
                    "SELECT count(*) FROM workspace_app_installations "
                    "WHERE tenant_id = :t AND application_key = 'ai.business_intelligence'"
                ),
                {"t": tenant_id},
            )
        return included > 0, installed > 0
    finally:
        await engine.dispose()


async def _role_permission_codes(url: str, role_code: str) -> set[str]:
    """The permission codes one role holds (empty set: the role is absent)."""
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT p.code FROM permissions p"
                        " JOIN role_permissions rp ON rp.permission_id = p.id"
                        " JOIN roles r ON r.id = rp.role_id"
                        " WHERE r.code = :code"
                    ),
                    {"code": role_code},
                )
            ).all()
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


@pytest.mark.timeout(900)
async def test_0520_sales_assistant_reaches_live_starter_tenants(scratch_db) -> None:
    """UX pass 1, bug 2: a live starter tenant provisioned before the ladder
    change holds retail-only inclusions and installations, so the gate
    refused the sales assistant as ``not_entitled``. fe2026120520 must
    reconcile the inclusion rows AND install the application as active on
    the tenant's workspace; downgrade removes both; re-upgrade restores
    both — without reopening a workspace that deliberately deactivated it.
    """
    _alembic_ok(scratch_db, "upgrade", "fe2026120519")
    tenant_id, workspace_id = uuid.uuid4(), uuid.uuid4()
    # The plans table is seeded by provision.py, not by a migration: a scratch
    # database from alembic alone holds basic/business (fe2026111203) and no
    # starter. Seed the starter row from the same PLANS seed the app runs.
    import importlib.util  # noqa: PLC0415
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location(
        "provision", Path(__file__).resolve().parent.parent / "scripts" / "provision.py"
    )
    provision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(provision)
    starter = next(p for p in provision.PLANS if p[0] == "starter")
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO plans (id, code, name, price, currency, interval, "
                    "features, is_active) VALUES "
                    "(gen_random_uuid(), 'starter', :name, :price, 'EGP', 'month', "
                    "CAST(:features AS jsonb), true)"
                ),
                {
                    "name": starter[1],
                    "price": starter[2],
                    "features": json.dumps(starter[3]),
                },
            )
            # The pre-fix tenant: a live starter trial, retail-only rights.
            # Workspace first with a NULL tenant link (the two rows reference
            # each other, like register does), tenant second, back-link third.
            await conn.execute(
                text(
                    "INSERT INTO workspaces (id, tenant_id, name, slug, is_active, "
                    "created_at, updated_at) VALUES "
                    "(:w, NULL, 'Main', 'main', true, now(), now())"
                ),
                {"w": workspace_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenants (id, slug, name, lifecycle_state, workspace_id) "
                    "VALUES (:t, :s, 'Pre-fix shop', 'active', :w)"
                ),
                {"t": tenant_id, "s": f"prefix-{tenant_id.hex[:8]}", "w": workspace_id},
            )
            await conn.execute(
                text("UPDATE workspaces SET tenant_id = :t WHERE id = :w"),
                {"t": tenant_id, "w": workspace_id},
            )
            plan_id = await conn.scalar(text("SELECT id FROM plans WHERE code = 'starter'"))
            assert plan_id is not None, "scratch DB at 0519 has no starter plan"
            await conn.execute(
                text(
                    "INSERT INTO subscriptions (id, tenant_id, plan_id, status, "
                    "current_period_start, current_period_end) VALUES "
                    "(gen_random_uuid(), :t, :p, 'trialing', now(), now() + interval '14 days')"
                ),
                {"t": tenant_id, "p": plan_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO plan_application_inclusions "
                    "(id, tenant_id, plan_id, application_key, created_at, updated_at) "
                    "SELECT gen_random_uuid(), :t, :p, key, now(), now() FROM unnest("
                    "ARRAY['retail.core', 'retail.purchasing', 'retail.warehouse', "
                    "'retail.inventory_advanced', 'customer.engagement']) AS key"
                ),
                {"t": tenant_id, "p": plan_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO workspace_app_installations "
                    "(id, tenant_id, workspace_id, application_key, state, is_active, "
                    "installed_at) "
                    "SELECT gen_random_uuid(), :t, :w, key, 'active', true, now() "
                    "FROM unnest(ARRAY['retail.core', 'retail.purchasing', "
                    "'retail.warehouse', 'retail.inventory_advanced', "
                    "'customer.engagement']) AS key"
                ),
                {"t": tenant_id, "w": workspace_id},
            )
            # A second workspace that deliberately closed the assistant: the
            # migration must not reopen it (nor count it as a catch-up).
            closed_ws = uuid.uuid4()
            await conn.execute(
                text(
                    "INSERT INTO workspaces (id, tenant_id, name, slug, is_active, "
                    "created_at, updated_at) VALUES "
                    "(:w, :t, 'Closed branch', 'closed', true, now(), now())"
                ),
                {"w": closed_ws, "t": tenant_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO workspace_app_installations "
                    "(id, tenant_id, workspace_id, application_key, state, is_active, "
                    "installed_at) VALUES (gen_random_uuid(), :t, :w, "
                    "'ai.business_intelligence', 'inactive', false, now())"
                ),
                {"t": tenant_id, "w": closed_ws},
            )
    finally:
        await engine.dispose()
    assert await _bi_rows(scratch_db, tenant_id) == (False, True), (
        "the fixture must start with no inclusion and only the deliberately closed installation row"
    )

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _bi_rows(scratch_db, tenant_id) == (True, True)
    # The main workspace gained an ACTIVE installation; the closed one kept
    # its deliberate 'inactive' row (one row per workspace, states differ).
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            states = (
                (
                    await conn.execute(
                        text(
                            "SELECT workspace_id, state FROM workspace_app_installations "
                            "WHERE tenant_id = :t AND application_key = "
                            "'ai.business_intelligence' ORDER BY workspace_id"
                        ),
                        {"t": tenant_id},
                    )
                )
                .mappings()
                .all()
            )
    finally:
        await engine.dispose()
    assert {(str(r["workspace_id"]), r["state"]) for r in states} == {
        (str(workspace_id), "active"),
        # The closed workspace's row is untouched by the upgrade.
        (str(closed_ws), "inactive"),
    }

    _alembic_ok(scratch_db, "downgrade", "fe2026120519")
    assert await _bi_rows(scratch_db, tenant_id) == (False, True), (
        "downgrade removes the inclusion and the active installation, "
        "but never the deliberately closed row"
    )

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _bi_rows(scratch_db, tenant_id) == (True, True)


async def test_0521_seeds_cashier_role_from_staff_grants(scratch_db) -> None:
    """BUG-C at the migration layer: fe2026120521 seeds the cashier role
    for databases provision seeded long ago.

    No migration ever wrote the ``roles`` table — provision.py did — so
    the fixture plants the three old roles and a small permission set
    itself, the way production looks today: staff holds orders/customers,
    never ``pos:override``. The upgrade must land the cashier row with
    the provision seed's name/description and exactly staff's grants;
    the downgrade must drop the grants and the row while staff's grants
    survive; re-upgrade must restore the same set, no duplicates.
    """
    _alembic_ok(scratch_db, "upgrade", "fe2026120520")
    assert await _role_permission_codes(scratch_db, "cashier") == set()

    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            for code, name in (
                ("owner", "Owner"),
                ("manager", "Manager"),
                ("staff", "Staff"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO roles (id, code, name, description)"
                        " VALUES (gen_random_uuid(), :code, :name, '')"
                        " ON CONFLICT (code) DO NOTHING"
                    ),
                    {"code": code, "name": name},
                )
            for code, resource, action in (
                ("orders:read", "orders", "read"),
                ("customers:read", "customers", "read"),
                ("pos:override", "pos", "override"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO permissions (id, code, resource, action)"
                        " VALUES (gen_random_uuid(), :code, :resource, :action)"
                        " ON CONFLICT (code) DO NOTHING"
                    ),
                    {"code": code, "resource": resource, "action": action},
                )
            await conn.execute(
                text(
                    "INSERT INTO role_permissions (role_id, permission_id)"
                    " SELECT r.id, p.id FROM roles r, permissions p"
                    " WHERE r.code = 'staff' AND p.code IN ('orders:read', 'customers:read')"
                    " ON CONFLICT DO NOTHING"
                )
            )
    finally:
        await engine.dispose()

    _alembic_ok(scratch_db, "upgrade", "head")

    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT name, description FROM roles WHERE code = 'cashier'")
                    )
                )
                .mappings()
                .one_or_none()
            )
    finally:
        await engine.dispose()
    assert row is not None
    assert row["name"] == "Cashier"
    assert row["description"].startswith("Frontline: point of sale")
    assert await _role_permission_codes(scratch_db, "cashier") == {
        "orders:read",
        "customers:read",
    }

    # Downgrade drops the grants and the row; staff keeps its grants.
    _alembic_ok(scratch_db, "downgrade", "fe2026120520")
    assert await _role_permission_codes(scratch_db, "cashier") == set()
    assert await _role_permission_codes(scratch_db, "staff") == {
        "orders:read",
        "customers:read",
    }

    # Re-upgrade restores the same set — no duplicate grants (the
    # role_permissions PK would reject them, so the count pins it).
    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _role_permission_codes(scratch_db, "cashier") == {
        "orders:read",
        "customers:read",
    }


@pytest.mark.timeout(900)
async def test_0527_upgrade_drops_column_blocked_by_platform_view(scratch_db) -> None:
    """Deploy-blocker (Dec 7): fe2026120527 crashed the production deploy
    with DependentObjectsStillExistError because platform.v_subscriptions
    — a production-only owner-console view no repo migration owns —
    selects subscriptions.cancel_at_period_end. The migration must drop
    the view, drop the column, and recreate the view without the flag:
    the view survives for its readers, the dead flag goes, and the
    downgrade restores the original view with the flag."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120529")
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == set()

    # Simulate production: the owner-console view, exactly as it stands
    # on production (read-only census of Supabase `sales`, 2026-12-07).
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE SCHEMA platform"))
            await conn.execute(text(VIEW_SQL_WITH_FLAG))
    finally:
        await engine.dispose()
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set(
        VIEW_COLUMNS_WITH_FLAG
    )

    # The deploy step that crash-looped: upgrade head must succeed now.
    _alembic_ok(scratch_db, "upgrade", "head")
    # fe2026122201 (Polar) re-added the flag as a real provider column,
    # so at head it exists again; the 0527 view must still not select it.
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set(VIEW_COLUMNS_0527)
    assert "cancel_at_period_end" not in await _view_definition(
        scratch_db, "platform", "v_subscriptions"
    )
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == {
        "manager_pins",
        "size_charts",
    }
    assert await _rls_enabled(scratch_db, "manager_pins")
    assert await _rls_enabled(scratch_db, "size_charts")

    # Downgrade to 0529 drops the tables, restores the column AND the
    # original view (with the flag); re-upgrade brings it all back.
    _alembic_ok(scratch_db, "downgrade", "fe2026120529")
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set(
        VIEW_COLUMNS_WITH_FLAG
    )
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == set()
    _alembic_ok(scratch_db, "upgrade", "head")
    # fe2026122201 (Polar) re-added the flag as a real provider column,
    # so at head it exists again; the 0527 view must still not select it.
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set(VIEW_COLUMNS_0527)
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == {
        "manager_pins",
        "size_charts",
    }


@pytest.mark.timeout(900)
async def test_0527_roundtrip_on_fresh_db(scratch_db) -> None:
    """0527 on a fresh database (no platform view): the column drops,
    both tables land with RLS, the downgrade restores the column and
    drops the tables WITHOUT creating the view, and re-upgrade brings
    it all back — the view guard must not change the normal path."""
    _alembic_ok(scratch_db, "upgrade", "fe2026120529")
    _alembic_ok(scratch_db, "upgrade", "head")
    # fe2026122201 (Polar) re-added the flag as a real provider column,
    # so at head it exists again; the 0527 view must still not select it.
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == {
        "manager_pins",
        "size_charts",
    }
    assert await _rls_enabled(scratch_db, "manager_pins")
    assert await _rls_enabled(scratch_db, "size_charts")
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set()

    _alembic_ok(scratch_db, "downgrade", "fe2026120529")
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == set()
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set()

    _alembic_ok(scratch_db, "upgrade", "head")
    # fe2026122201 (Polar) re-added the flag as a real provider column,
    # so at head it exists again; the 0527 view must still not select it.
    assert await _column_exists(scratch_db, "public", "subscriptions", "cancel_at_period_end")
    assert await _tables_exist_any_schema(scratch_db, ("manager_pins", "size_charts")) == {
        "manager_pins",
        "size_charts",
    }
    assert await _view_columns(scratch_db, "platform", "v_subscriptions") == set()


@pytest.mark.timeout(900)
async def test_2201_drops_platform_views_over_capability_grants(scratch_db) -> None:
    """Deploy-blocker (2026-12-22): production's platform schema carries
    v_capability_grants + v_data_access_grants over capability_grants,
    views no repo migration owns, so fe2026122201 crash-looped the API
    deploy with DependentObjectsStillExistError. The upgrade must drop
    those views before the tables, and the downgrade must restore
    them where the platform schema exists."""
    _alembic_ok(scratch_db, "upgrade", "fe2026122101")
    engine = create_async_engine(scratch_db, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE SCHEMA platform"))
            await conn.execute(
                text(
                    "CREATE VIEW platform.v_capability_grants AS "
                    "SELECT grant_id, tenant_id, actor_type, tool_name, "
                    "max_budget, currency, status, expires_at, revoked_at, "
                    "created_at FROM public.capability_grants"
                )
            )
            await conn.execute(
                text(
                    "CREATE VIEW platform.v_data_access_grants AS "
                    "SELECT grant_id AS id, tenant_id, actor_type, tool_name, "
                    "status, created_at, expires_at, revoked_at "
                    "FROM public.capability_grants"
                )
            )
    finally:
        await engine.dispose()

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _tables_exist(scratch_db, ("capability_grants",)) == set()
    assert await _view_columns(scratch_db, "platform", "v_capability_grants") == set()
    assert await _view_columns(scratch_db, "platform", "v_data_access_grants") == set()

    _alembic_ok(scratch_db, "downgrade", "fe2026122101")
    assert await _tables_exist(scratch_db, ("capability_grants",)) == {"capability_grants"}
    assert "grant_id" in await _view_columns(scratch_db, "platform", "v_capability_grants")
    assert "id" in await _view_columns(scratch_db, "platform", "v_data_access_grants")

    _alembic_ok(scratch_db, "upgrade", "head")
    assert await _tables_exist(scratch_db, ("capability_grants",)) == set()
