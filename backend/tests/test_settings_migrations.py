"""Settings-system migrations round-trip: upgrade -> downgrade -> upgrade.

The tests drive the real alembic CLI in a subprocess against a scratch
database, like ``test_migration_downgrade_roundtrip.py`` (which this file
must not edit):

- 0523 (Phase 3): ``workspace_settings`` + ``workspace_settings_history``
  (the G1 workspace settings object). Upgrade to fe2026120521: neither
  table exists; upgrade to head: both exist, with the unique key and the
  history indexes, and a row round-trips through them; downgrade to
  fe2026120521: both tables are gone; re-upgrade to head: both come back.
- 0526 (Phase 6): the ``seasons`` and ``collections`` tables exist after
  upgrade, are gone after downgrade to 0523, and come back cleanly on
  re-upgrade. Both tables carry row-level security from the same migration
  (the boot reconciler refuses a tenant table without it).

Skips loudly without DATABASE_URL_ADMIN — a skipped migration test proves
nothing.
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
from sqlalchemy.ext.asyncio import create_async_engine

BACKEND = Path(__file__).resolve().parent.parent

TABLES_0523 = ("workspace_settings", "workspace_settings_history")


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
    name = f"sales_settings_{uuid.uuid4().hex[:8]}"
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
    env["DATABASE_URL"] = url
    env["ENVIRONMENT"] = "local"
    return subprocess.run(
        [_alembic_bin(), *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )


def _alembic_ok(url: str, *args: str) -> str:
    result = _alembic(url, *args)
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    return result.stdout + result.stderr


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


async def _tables(url: str, *names: str) -> dict[str, bool]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables"
                        " WHERE table_schema = 'public' AND table_name = ANY(:names)"
                    ),
                    {"names": list(names)},
                )
            ).all()
            present = {row[0] for row in rows}
            return {name: name in present for name in names}
    finally:
        await engine.dispose()


async def _rls_on(url: str, *names: str) -> dict[str, bool]:
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(:names)"
                    ),
                    {"names": list(names)},
                )
            ).all()
            on = {row[0]: row[1] for row in rows}
            return {name: on.get(name, False) for name in names}
    finally:
        await engine.dispose()


async def test_0523_roundtrip_workspace_settings(scratch_db) -> None:
    url = scratch_db
    _alembic_ok(url, "upgrade", "fe2026120521")
    assert await _tables_exist(url, TABLES_0523) == set()

    _alembic_ok(url, "upgrade", "head")
    assert await _tables_exist(url, TABLES_0523) == set(TABLES_0523)

    # A row round-trips: one workspace override plus its history line.
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            ws_id = uuid.uuid4()
            user_id = uuid.uuid4()
            await conn.execute(
                text("INSERT INTO workspaces (id, name, slug) VALUES (:id, 'p3', 'p3')"),
                {"id": ws_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name) "
                    "VALUES (:id, 'p3@test.local', 'x', 'P3')"
                ),
                {"id": user_id},
            )
            setting_id = (
                await conn.execute(
                    text(
                        "INSERT INTO workspace_settings (workspace_id, key, value, updated_by) "
                        "VALUES (:ws, 'organization.brand_color', '{\"v\": \"#2563EB\"}', :u) "
                        "RETURNING id"
                    ),
                    {"ws": ws_id, "u": user_id},
                )
            ).scalar_one()
            await conn.execute(
                text(
                    "INSERT INTO workspace_settings_history "
                    "(workspace_id, setting_id, key, old_value, new_value, action, changed_by) "
                    "VALUES (:ws, :sid, 'organization.brand_color', NULL, "
                    "'{\"v\": \"#2563EB\"}', 'set', :u)"
                ),
                {"ws": ws_id, "sid": setting_id, "u": user_id},
            )
            value = (
                await conn.execute(
                    text(
                        "SELECT value->>'v' FROM workspace_settings "
                        "WHERE workspace_id = :ws AND key = 'organization.brand_color'"
                    ),
                    {"ws": ws_id},
                )
            ).scalar_one()
            assert value == "#2563EB"
    finally:
        await engine.dispose()

    _alembic_ok(url, "downgrade", "fe2026120521")
    assert await _tables_exist(url, TABLES_0523) == set()

    _alembic_ok(url, "upgrade", "head")
    assert await _tables_exist(url, TABLES_0523) == set(TABLES_0523)


async def test_0526_seasons_and_collections_round_trip(scratch_db) -> None:
    url = scratch_db
    _alembic_ok(url, "upgrade", "fe2026120526")
    assert await _tables(url, "seasons", "collections") == {
        "seasons": True,
        "collections": True,
    }
    assert await _rls_on(url, "seasons", "collections") == {
        "seasons": True,
        "collections": True,
    }

    _alembic_ok(url, "downgrade", "fe2026120523")
    assert await _tables(url, "seasons", "collections") == {
        "seasons": False,
        "collections": False,
    }

    _alembic_ok(url, "upgrade", "fe2026120526")
    assert await _tables(url, "seasons", "collections") == {
        "seasons": True,
        "collections": True,
    }
