"""Two-schema reconciliation: the search_path the migration connection uses.

Production keeps commerce tables in schema ``apparel``, owner-console /
admin objects in schema ``platform``, and identity/platform tables in
schema ``public`` (read-only census of Supabase ``sales``, 2026-12-06).
Every ORM model is bare-named (no ``__table_args__`` schema anywhere), so
the application resolves tables through its connection's ``search_path``.

The application's path is ``apparel, platform, public`` — set twice over:
``ALTER DATABASE postgres SET search_path`` (``pg_settings.source =
'database'``) and ``ALTER ROLE sales_app SET search_path`` (same value).
The migration connection runs as the ``postgres`` role, whose own setting
is ``"$user", public, extensions`` — so it resolved bare names to
``public`` while the app resolved them to ``apparel``. That is the whole
mismatch: ``fe2026120515`` died with ``UndefinedTableError`` on
``order_payments`` and ``fe2026120316`` died the same way on
``public.customer_accounts`` (the Dec 6 deploy crash loops). The
skip-guards added to those two migrations are deploy band-aids; the real
fix is to make the migration connection resolve tables the way the
application does.

``MIGRATION_SEARCH_PATH`` is therefore the application's path, verbatim,
and ``apply_migration_search_path`` sets it on the migration connection
before Alembic configures its context (SQLAlchemy 2+: the ``SET`` must be
committed first — see the Alembic cookbook's schema-level multi-tenancy
recipe). The version table is pinned separately to ``public`` (see
``VERSION_TABLE_SCHEMA``) so the version lookup never floats with the path:
a fresh database would otherwise create ``alembic_version`` in ``apparel``,
splitting version state from the ``public`` table production already has.

This module has no side effects on import so tests can import it directly.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

#: The application's search_path: ``apparel, platform, public`` on
#: production (census 2026-12-06), plus ``extensions`` last since
#: fe2026120802 — pgvector lives in ``extensions`` on Supabase, and without
#: it the ``vector`` type and ``<=>`` operator do not resolve for the app
#: role (the Oct-19 telegram silence; provision.py's comment has the
#: history). ``apparel`` first: it is the current schema, where bare
#: CREATE TABLE lands. ``platform`` second (owner-console/admin objects,
#: mostly views), ``public`` third (identity/platform tables),
#: ``extensions`` last so it can never shadow an application table, and
#: silently skipped where it does not exist (fresh databases). Keep this
#: in step with the application's connection — if the app's path ever
#: changes, this value changes with it.
MIGRATION_SEARCH_PATH = "apparel, platform, public, extensions"

#: Where the version table lives, always. Production's ``alembic_version``
#: is in ``public``; pinning it here keeps every fresh database consistent
#: with production instead of creating a second version table in whichever
#: schema happens to be first in the path.
VERSION_TABLE_SCHEMA = "public"


def apply_migration_search_path(connection: Connection) -> None:
    """Set the migration connection's search_path to the application's.

    Must run before ``context.configure()``; the change is committed first
    (SQLAlchemy 2+ runs the migration inside a transaction, and an
    uncommitted session setting would not reliably survive the configure
    step). Uses ``set_config`` rather than ``SET`` so the value travels as
    a bind parameter — ``SET`` is a utility statement and rejects ``$1``
    placeholders (the same reason ``app.core.db.bind_tenant`` uses
    ``set_config``). Idempotent and safe on a fresh database: Postgres
    silently skips schemas in the path that do not exist yet, so on a
    fresh database bare CREATEs still land in ``public`` exactly as before.
    """
    connection.execute(
        text("SELECT set_config('search_path', :path, false)"),
        {"path": MIGRATION_SEARCH_PATH},
    )
    connection.commit()
