"""Create the `sales_app` database role BEFORE migrations run.

Why a separate step
-------------------
CI runs `alembic upgrade head` before `scripts/provision.py` — provision seeds
tables that do not exist yet, so it cannot move first. Migration
`fe2026120311` grants EXECUTE on `record_security_event` to `sales_app`, and a
GRANT to a role that does not exist aborts the whole upgrade, so every backend
shard and the live-api job died at the same migration with:

    sqlalchemy.exc.ProgrammingError: role "sales_app" does not exist

This script runs the same `setup_app_role` provision.py runs later, against the
admin connection, so the role exists when alembic reaches that grant.
provision.py re-runs the same function afterwards and is idempotent, so the
final state is unchanged — the only difference is the role exists earlier.

Run from backend/ (CI runs it right before `alembic upgrade head`):

    ENVIRONMENT=local python scripts/ensure_app_role.py

The password comes from SALES_APP_DB_PASSWORD when set (CI sets it); otherwise
a random one is generated — provision.py sets the password again on its own
run, so a random one here is never the password anything keeps. This script
never writes `.env`: that is provision.py's job, on its own run.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg  # noqa: E402
from _bootstrap import load_settings  # noqa: E402
from provision import setup_app_role  # noqa: E402


def _admin_dsn(url: str) -> str:
    # asyncpg wants the plain postgresql:// form without the +asyncpg suffix.
    # Mirrors provision.py main(), including the Supavisor pooler rewrite.
    return url.replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql.iixxqitfopsgvaheedlg", "postgres.iixxqitfopsgvaheedlg"
    )


async def main() -> None:
    settings = load_settings(script="scripts/ensure_app_role.py")
    url = settings.database_url_admin or settings.database_url
    if not url:
        print("missing required configuration: database_url_admin")
        raise SystemExit(2)
    password = os.environ.get("SALES_APP_DB_PASSWORD") or secrets.token_urlsafe(24)
    conn = await asyncpg.connect(_admin_dsn(url), timeout=20)
    try:
        await setup_app_role(conn, password)
    finally:
        await conn.close()
    print("app role ensured: sales_app exists before migrations")


if __name__ == "__main__":
    asyncio.run(main())
