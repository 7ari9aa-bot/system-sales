"""Read-only schema drift check: models vs the live catalog.

Production has drifted from the repo before, silently: migration
bb22cc33dd44 is recorded applied while its notification_preferences column
adds never landed (the Dec-7 500), legacy tables exist that no migration
creates (agent_profiles and friends), and the platform schema is owned by
no repo migration at all. None of that is visible from the code — only
from comparing the code against the catalog. This script is that
comparison, runnable against any database (fresh, staging, production)
with a read-only connection; it issues SELECTs only.

Checks, in the order they bite:

1. Model tables/columns missing from the database — the ORM will raise
   UndefinedTable/UndefinedColumn at runtime. ERROR.
2. Tenant_id tables in apparel/public missing from DELETION_MANIFEST
   (partition children of a manifest parent are covered by the parent).
   ERROR: offboarding would refuse.
3. Tenant_id tables without forced RLS or without any policy. ERROR.
4. Database columns no model maps, and tables no model knows — drift in
   the other direction. WARNING (legacy/production-only objects are
   legitimate; they should be known, not surprising).
5. sales_app search_path missing apparel/extensions. WARNING.

Usage: DATABASE_URL_ADMIN=postgresql+asyncpg://... python scripts/check_schema_drift.py
Exit code 1 when any ERROR is found, 0 otherwise (warnings still print).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402


def diff_model_vs_catalog(
    model: dict[str, set[str]], catalog: dict[str, set[str]]
) -> tuple[list[str], list[str]]:
    """(errors, warnings) comparing {table: columns} model vs catalog.

    Pure function so the comparison itself is unit-testable without a
    database. Table identity is by NAME: models are bare-named and resolve
    through search_path (apparel on production, public on a fresh build),
    so the catalog side is keyed by name across both schemas.
    """
    errors: list[str] = []
    warnings: list[str] = []
    for table, columns in sorted(model.items()):
        if table not in catalog:
            errors.append(f"model table missing from database: {table}")
            continue
        for column in sorted(columns - catalog[table]):
            errors.append(f"model column missing from database: {table}.{column}")
        for column in sorted(catalog[table] - columns):
            warnings.append(f"database column no model maps: {table}.{column}")
    for table in sorted(set(catalog) - set(model)):
        warnings.append(f"database table no model knows: {table}")
    return errors, warnings


async def _catalog(conn) -> dict[str, set[str]]:
    rows = (
        await conn.execute(
            sa.text(
                """
                SELECT c.table_name, c.column_name
                FROM information_schema.columns c
                JOIN information_schema.tables t
                  ON t.table_schema = c.table_schema
                 AND t.table_name = c.table_name
                WHERE c.table_schema IN ('apparel', 'public')
                  AND t.table_type = 'BASE TABLE'
                """
            )
        )
    ).all()
    catalog: dict[str, set[str]] = {}
    for table, column in rows:
        catalog.setdefault(table, set()).add(column)
    return catalog


async def main() -> int:
    url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get("DATABASE_URL")
    if not url:
        print("set DATABASE_URL_ADMIN (read-only is enough)", file=sys.stderr)
        return 2

    from app.core.model_registry import Base
    from app.modules.identity.services.offboarding import (
        DELETION_MANIFEST,
        partition_children,
        tenant_scoped_tables,
    )

    model = {t.name: {c.name for c in t.columns} for t in Base.metadata.tables.values()}
    engine = create_async_engine(url)
    errors: list[str] = []
    warnings: list[str] = []
    try:
        async with engine.connect() as conn:
            await conn.execute(sa.text("SET TRANSACTION READ ONLY"))
            catalog = await _catalog(conn)
            e, w = diff_model_vs_catalog(model, catalog)
            errors += e
            warnings += w

            # Manifest coverage, same rule delete_tenant enforces.
            from sqlalchemy.ext.asyncio import AsyncSession

            session = AsyncSession(bind=conn)
            census = await tenant_scoped_tables(session)
            manifest_names = {q.split(".", 1)[1] for q, _ in DELETION_MANIFEST}
            children = await partition_children(session)
            for schema, table in census:
                if table in manifest_names or children.get(table) in manifest_names:
                    continue
                errors.append(f"tenant table missing from DELETION_MANIFEST: {schema}.{table}")

            rls_rows = (
                await conn.execute(
                    sa.text(
                        """
                        SELECT n.nspname, c.relname, c.relforcerowsecurity,
                               EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid)
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.relkind = 'r'
                          AND n.nspname IN ('apparel', 'public')
                          AND EXISTS (
                              SELECT 1 FROM information_schema.columns col
                              WHERE col.table_schema = n.nspname
                                AND col.table_name = c.relname
                                AND col.column_name = 'tenant_id')
                        """
                    )
                )
            ).all()
            for schema, table, forced, has_policy in rls_rows:
                if not forced:
                    errors.append(f"tenant table without FORCE RLS: {schema}.{table}")
                if not has_policy:
                    errors.append(f"tenant table without any RLS policy: {schema}.{table}")

            config = (
                await conn.execute(
                    sa.text("SELECT rolconfig FROM pg_roles WHERE rolname = 'sales_app'")
                )
            ).scalar_one_or_none()
            path = " ".join(config or [])
            for needed in ("apparel", "extensions"):
                if needed not in path:
                    warnings.append(
                        f"sales_app search_path lacks {needed!r}: {config} "
                        "(see fe2026120801 / provision.py)"
                    )
    finally:
        await engine.dispose()

    for warning in warnings:
        print(f"WARN  {warning}")
    for error in errors:
        print(f"ERROR {error}")
    print(f"schema drift: {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
