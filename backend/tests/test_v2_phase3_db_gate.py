"""FIHRIST v2 Phase 3 (Team C) — the DB gate Phase 2 could not run locally.

Phase 2 reported "238 passed, 66 skipped": the skipped DB tests were NOT
green. This module is the explicit gate for the six Phase 2 tenant tables
(fe2026121102 ai_plans/ai_plan_approvals/ai_execution_records +
fe2026121103 assistant_tasks/assistant_task_steps/assistant_task_events):

* census — each table exists in ``public`` with a NOT NULL ``tenant_id``,
  ENABLE+FORCE row-level security, a ``tenant_isolation`` policy whose
  USING and WITH CHECK both bind ``tenant_id`` to ``app.tenant_id``,
  SELECT/INSERT/UPDATE/DELETE grants for the runtime role ``sales_app``
  (which must not bypass RLS), and a ``delete`` entry in the offboarding
  DELETION_MANIFEST ordered child-before-parent;
* migration round-trip — on a scratch database: upgrade to fe2026121102
  (ai_* present, assistant_* absent), upgrade to fe2026121103 (all six
  present), downgrade back to fe2026121102 (assistant_* gone, ai_* kept),
  upgrade to fe2026121103 again (all six back). This is the exact
  1102 -> 1103 step production will take, plus its reverse.

Both tests use the conftest DB fixtures, so conftest auto-marks them
``db`` and REQUIRE_DB=1 (CI ``v2-db-gate`` job, ``make test-db-gate``)
turns any skip into a failure. Skipped is not green.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.modules.identity.services.offboarding import DELETION_MANIFEST

BACKEND = Path(__file__).resolve().parent.parent

#: Parent-first; the manifest must list them child-first (reverse).
PHASE2_TABLES = (
    "ai_plans",
    "ai_plan_approvals",
    "ai_execution_records",
    "assistant_tasks",
    "assistant_task_steps",
    "assistant_task_events",
)
AI_TABLES = PHASE2_TABLES[:3]
ASSISTANT_TABLES = PHASE2_TABLES[3:]


async def test_phase2_tables_rls_offboarding_census(db: AsyncSession) -> None:
    rows = (
        await db.execute(
            text(
                """
                SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                       a.attnotnull
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attribute a
                  ON a.attrelid = c.oid AND a.attname = 'tenant_id'
                 AND NOT a.attisdropped
                WHERE n.nspname = 'public' AND c.relname = ANY(:tables)
                """
            ),
            {"tables": list(PHASE2_TABLES)},
        )
    ).all()
    found = {row.relname: row for row in rows}
    assert sorted(found) == sorted(PHASE2_TABLES), (
        f"Phase 2 tables missing from public: {sorted(set(PHASE2_TABLES) - set(found))}"
    )
    for table in PHASE2_TABLES:
        row = found[table]
        assert row.attnotnull, f"{table}.tenant_id must exist and be NOT NULL"
        assert row.relrowsecurity, f"{table}: RLS not enabled"
        assert row.relforcerowsecurity, f"{table}: RLS not FORCED (owner bypasses it)"

    policies = (
        await db.execute(
            text(
                """
                SELECT tablename, qual, with_check FROM pg_policies
                WHERE schemaname = 'public' AND policyname = 'tenant_isolation'
                  AND tablename = ANY(:tables)
                """
            ),
            {"tables": list(PHASE2_TABLES)},
        )
    ).all()
    by_table = {row.tablename: row for row in policies}
    assert sorted(by_table) == sorted(PHASE2_TABLES), (
        f"tenant_isolation policy missing on: {sorted(set(PHASE2_TABLES) - set(by_table))}"
    )
    for table in PHASE2_TABLES:
        for clause in (by_table[table].qual, by_table[table].with_check):
            assert clause and "tenant_id" in clause and "app.tenant_id" in clause, (
                f"{table}: tenant_isolation must bind tenant_id to app.tenant_id, got {clause!r}"
            )

    grants = (
        await db.execute(
            text(
                """
                SELECT table_name, privilege_type
                FROM information_schema.role_table_grants
                WHERE table_schema = 'public' AND grantee = 'sales_app'
                  AND table_name = ANY(:tables)
                """
            ),
            {"tables": list(PHASE2_TABLES)},
        )
    ).all()
    granted: dict[str, set[str]] = {}
    for row in grants:
        granted.setdefault(row.table_name, set()).add(row.privilege_type)
    for table in PHASE2_TABLES:
        assert {"SELECT", "INSERT", "UPDATE", "DELETE"} <= granted.get(table, set()), (
            f"{table}: sales_app grants incomplete: {sorted(granted.get(table, set()))}"
        )

    bypass = (
        await db.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'sales_app'"))
    ).scalar_one_or_none()
    assert bypass is False, "sales_app must exist and must not bypass RLS"

    manifest = {
        qualified: (idx, handling) for idx, (qualified, handling) in enumerate(DELETION_MANIFEST)
    }
    for table in PHASE2_TABLES:
        entry = manifest.get(f"public.{table}")
        assert entry is not None, f"public.{table} missing from DELETION_MANIFEST"
        assert entry[1] == "delete", f"public.{table}: manifest handling must be 'delete'"
    # Child rows go before their parents or the FK refuses the delete.
    for parent, children in (
        ("ai_plans", ("ai_plan_approvals", "ai_execution_records")),
        ("assistant_tasks", ("assistant_task_steps", "assistant_task_events")),
    ):
        for child in children:
            assert manifest[f"public.{child}"][0] < manifest[f"public.{parent}"][0], (
                f"manifest order: {child} must be deleted before {parent}"
            )


def _alembic_bin() -> str:
    found = shutil.which("alembic")
    if found:
        return found
    # Reason text is a DB_SKIP_MARKERS entry: under REQUIRE_DB=1 this skip
    # is rewritten as a failure by conftest, never a silent green.
    pytest.skip("no alembic binary on PATH — migration round-trips need one")


def _alembic(url: str, *args: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL_ADMIN"] = url
    env["DATABASE_URL"] = url
    env["ENVIRONMENT"] = "local"
    result = subprocess.run(
        [_alembic_bin(), *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )


async def _present_tables(url: str) -> set[str]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
                ),
                {"tables": list(PHASE2_TABLES)},
            )
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


async def test_migration_1102_to_1103_upgrade_downgrade_roundtrip(admin_url: str) -> None:
    """fe2026121102 -> fe2026121103 -> fe2026121102 -> fe2026121103, scratch DB."""
    base = make_url(admin_url)
    name = f"sales_v2gate_{uuid.uuid4().hex[:8]}"
    root_url = base.set(database="postgres").render_as_string(hide_password=False)
    scratch_url = base.set(database=name).render_as_string(hide_password=False)

    async def _ddl(sql: str) -> None:
        engine = create_async_engine(
            root_url,
            connect_args={"statement_cache_size": 0},
            isolation_level="AUTOCOMMIT",
        )
        try:
            async with engine.connect() as conn:
                await conn.execute(text(sql))
        finally:
            await engine.dispose()

    await _ddl(f'CREATE DATABASE "{name}"')
    try:
        # The sales_app role is cluster-wide and already created by
        # ensure_app_role/provision in CI and compose, so the migrations'
        # guarded GRANTs land exactly as they will in production.
        _alembic(scratch_url, "upgrade", "fe2026121102")
        assert await _present_tables(scratch_url) == set(AI_TABLES)

        _alembic(scratch_url, "upgrade", "fe2026121103")
        assert await _present_tables(scratch_url) == set(PHASE2_TABLES)

        _alembic(scratch_url, "downgrade", "fe2026121102")
        assert await _present_tables(scratch_url) == set(AI_TABLES)

        _alembic(scratch_url, "upgrade", "fe2026121103")
        assert await _present_tables(scratch_url) == set(PHASE2_TABLES)
    finally:
        await _ddl(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
