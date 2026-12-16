"""The app role must exist before alembic runs (CI ordering).

The failure
-----------
CI runs `alembic upgrade head` before `scripts/provision.py` — provision seeds
tables that do not exist yet, so it cannot move first. Migration `fe2026120311`
grants EXECUTE on `record_security_event` to `sales_app`, and a GRANT to a role
that does not exist aborts the whole upgrade, so every backend shard and the
live-api job died at the same migration with `role "sales_app" does not exist`.

The fix
-------
`scripts/ensure_app_role.py` creates the role (reusing provision's
`setup_app_role`) and the CI workflow runs it right before `alembic upgrade
head` in both the backend job and the live-api job. provision.py re-runs the
same function afterwards and is idempotent, so the final state is unchanged.

The static test pins the workflow ordering — it fails on a workflow where the
role step is missing or runs after alembic. The database test runs the script
against a scratch database (created and dropped by the test itself, never the
shared test database) and proves the role is created, usable, and idempotent.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import pytest

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
SCRIPT = BACKEND / "scripts" / "ensure_app_role.py"

APP_ROLE = "sales_app"


def _job_section(text: str, job: str) -> str:
    """The YAML block of one top-level job (two-space keys under `jobs:`)."""
    start = text.index(f"\n  {job}:")
    rest = text[start + 1 :]
    nxt = re.search(r"\n  [a-z][a-z0-9_-]*:", rest)
    return rest[: nxt.start()] if nxt else rest


def test_role_step_runs_before_alembic_in_backend_and_live_api() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for job in ("backend", "live-api"):
        section = _job_section(text, job)
        role_at = section.find("ensure_app_role.py")
        alembic_at = section.find("alembic upgrade head")
        assert role_at != -1, f"{job}: no ensure_app_role step before migrations"
        assert alembic_at != -1, f"{job}: no alembic upgrade head step found"
        assert role_at < alembic_at, (
            f"{job}: ensure_app_role runs AFTER alembic upgrade head — "
            "fe2026120311's GRANT to sales_app aborts the upgrade"
        )


def _dsn_for_admin(url: str, database: str) -> str:
    """Same admin DSN, pointed at another database."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", "", ""))


def _plain_dsn(url: str) -> str:
    """asyncpg wants postgresql://, not postgresql+asyncpg://."""
    return url.replace("postgresql+asyncpg://", "postgresql://")


async def test_ensure_app_role_script_creates_the_role(admin_url: str) -> None:
    """The script, run twice against a fresh database, leaves a usable role.

    Skipped (like every other DB test) when DATABASE_URL_ADMIN is unset.
    """
    import asyncpg

    scratch = f"sales_ci_role_{uuid.uuid4().hex[:12]}"
    # Roles are CLUSTER-wide, not per-database: setup_app_role ALTERs the
    # shared sales_app password even when pointed at a scratch database.
    # Inventing a probe password here therefore rotated the real credential
    # and every later DB test in the shard died at setup with
    # InvalidPasswordError. Reuse the configured app password so the ALTER
    # is a no-op for the cluster; without one there is no safe way to run
    # this against a shared cluster.
    from app.core.config import get_settings

    settings = get_settings()
    app_url = settings.database_url_app_admin or settings.database_url_app
    password = os.environ.get("SALES_APP_DB_PASSWORD") or (
        unquote(urlsplit(app_url).password or "") if app_url else ""
    )
    if not password:
        pytest.skip("no configured sales_app password to reuse safely")
    admin = await asyncpg.connect(_plain_dsn(admin_url), timeout=20)
    try:
        await admin.execute(f'CREATE DATABASE "{scratch}"')
    finally:
        await admin.close()

    try:
        env = dict(os.environ)
        env["ENVIRONMENT"] = "local"
        env["DATABASE_URL_ADMIN"] = _dsn_for_admin(admin_url, scratch)
        env["SALES_APP_DB_PASSWORD"] = password
        for run_no in (1, 2):
            proc = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=str(BACKEND),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert proc.returncode == 0, (
                f"run {run_no}: ensure_app_role.py failed:\n{proc.stdout}\n{proc.stderr}"
            )

        parts = urlsplit(admin_url)
        host, port = parts.hostname or "127.0.0.1", parts.port or 5432
        conn = await asyncpg.connect(
            host=host,
            port=port,
            user=APP_ROLE,
            password=password,
            database=scratch,
            timeout=20,
        )
        try:
            is_super, bypasses = await conn.fetchrow(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = $1",
                APP_ROLE,
            )
            assert is_super is False, "sales_app must not be a superuser"
            assert bypasses is False, "sales_app must not bypass RLS"
            assert await conn.fetchval("SELECT 1") == 1
        finally:
            await conn.close()
    finally:
        admin = await asyncpg.connect(_plain_dsn(admin_url), timeout=20)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{scratch}"')
        finally:
            await admin.close()
