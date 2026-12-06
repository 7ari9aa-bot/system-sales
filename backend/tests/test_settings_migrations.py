"""Settings phase 6: upgrade -> downgrade -> upgrade for the phase-6 migration.

- 0526: the ``seasons`` and ``collections`` tables exist after upgrade, are gone
  after downgrade to 0519, and come back cleanly on re-upgrade. Both tables
  carry row-level security from the same migration (the boot reconciler refuses
  a tenant table without it).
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

BACKEND = Path(__file__).resolve().parents[1]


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
    name = f"sales_p6_{uuid.uuid4().hex[:8]}"
    root_url = str(base.set(database="postgres"))
    engine = create_async_engine(
        root_url, connect_args={"statement_cache_size": 0}, isolation_level="AUTOCOMMIT"
    )
    async with engine.connect() as conn:
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()
    try:
        yield str(base.set(database=name))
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
        timeout=900,
    )


def _alembic_ok(url: str, *args: str) -> str:
    result = _alembic(url, *args)
    assert result.returncode == 0, (
        f"alembic {' '.join(args)} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    return result.stdout + result.stderr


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

    _alembic_ok(url, "downgrade", "fe2026120519")
    assert await _tables(url, "seasons", "collections") == {
        "seasons": False,
        "collections": False,
    }

    _alembic_ok(url, "upgrade", "fe2026120526")
    assert await _tables(url, "seasons", "collections") == {
        "seasons": True,
        "collections": True,
    }
