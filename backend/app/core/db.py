"""Async database engine, sessions, and tenant GUC binding.

Production notes:
- With a transaction-mode pooler (Supabase pgbouncer :6543) the tenant GUC must
  be set with SET LOCAL inside each transaction — bind_tenant() does exactly that.
- Migrations use the direct connection (:5432), workers/API use the pooler.

The engine is built LAZILY. It used to be created at module scope
(`engine = _create_engine()`), which made *importing* this module require a fully
valid production configuration. So `from app.core.db import bind_tenant` inside
an ops script raised "JWT_SECRET must be set in environment 'production'" — a
secret the script never used. Importing a module should not require a deploy's
worth of secrets; only USING a session should.

Access the engine through get_engine() / get_sessionmaker(), or through the
module-level `engine` / `SessionLocal` names, which resolve lazily via PEP 562
so every existing `from app.core.db import SessionLocal` keeps working.
"""

import asyncio
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

TENANT_GUC = "app.tenant_id"
# §151 — the hierarchy below the tenant. Same transaction-local mechanism;
# RLS policies on scope-aware tables read these and fail closed when unset.
WORKSPACE_GUC = "app.workspace_id"
LOCATION_GUC = "app.location_id"


class Base(DeclarativeBase):
    """Declarative base for every ORM model in all modules."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_loop: asyncio.AbstractEventLoop | None = None


def _create_engine() -> AsyncEngine:
    # statement_cache_size=0 is REQUIRED behind transaction-mode poolers
    # (Supabase Supavisor :6543, pgbouncer) — prepared statements are not
    # supported there and raise DuplicatePreparedStatementError otherwise.
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        connect_args={"statement_cache_size": 0},
    )


def get_engine() -> AsyncEngine:
    """The process-wide engine, created on first use.

    Deliberately not cached at import: settings are validated when the engine is
    built, so a misconfigured deploy still fails closed — just at first database
    access rather than at import.
    """
    global _engine, _session_factory, _engine_loop
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _engine is not None and loop is not None and _engine_loop is not loop:
        # asyncpg connections are bound to the loop that opened them.
        # A process that runs a second loop (the test suite: one loop
        # per test) must not inherit pooled connections from a closed
        # loop — pre-ping then dies with "attached to a different loop".
        # Production runs one loop for the process lifetime, so this
        # never fires there.
        _engine.sync_engine.dispose(close=False)
        _engine = None
        _session_factory = None
    if _engine is None:
        _engine = _create_engine()
        _engine_loop = loop
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Session factory bound to the lazily created engine."""
    global _session_factory
    engine = get_engine()  # resets the factory when the loop changed
    if _session_factory is None:
        _session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return _session_factory


async def dispose_engine() -> None:
    """Close the pool and forget it. Safe to call when the engine was never built.

    Tests and scripts call this to release connections; the next get_engine()
    rebuilds from the current settings.
    """
    global _engine, _session_factory, _engine_loop
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _engine_loop = None


class _SessionLocalProxy:
    """Callable stand-in for the session factory.

    ``from app.core.db import SessionLocal`` captures this object once;
    resolving the real factory per call keeps it correct when the
    engine is rebuilt for a new event loop (tests) instead of pinning
    the first loop's pool forever.
    """

    def __call__(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return get_sessionmaker()(*args, **kwargs)


_session_local_proxy = _SessionLocalProxy()


def __getattr__(name: str):
    """Resolve `engine` / `SessionLocal` on first access (PEP 562).

    `from app.core.db import SessionLocal` triggers this, so the call sites stay
    unchanged while the engine is only built when something actually needs it.
    """
    if name == "engine":
        return get_engine()
    if name == "SessionLocal":
        return _session_local_proxy
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _guc_value(value: UUID | str) -> str:
    """Validate and canonicalize an id bound into a GUC.

    Every RLS policy casts ``current_setting(...)::uuid``, so a malformed id
    that slipped through would sit quietly in the GUC until the next query
    died with a Postgres "invalid input syntax for type uuid" 500. Failing
    here — at the bind site, before any DB round-trip — keeps the failure
    attributable and fail-closed, and normalizes the string form.
    """
    return str(UUID(str(value)))


async def bind_tenant(
    session: AsyncSession,
    tenant_id: UUID | str,
    *,
    workspace_id: UUID | str | None = None,
    location_id: UUID | str | None = None,
    user_id: UUID | str | None = None,
) -> None:
    """Bind the tenant for RLS policies on the current transaction.

    set_config(..., is_local := true) is transaction-scoped exactly like
    SET LOCAL (required behind transaction-pooled connections) — but unlike
    SET LOCAL it accepts bind parameters (SET is a utility statement and
    rejects $1 placeholders). ids are validated before binding, so the values
    travel as engine bind parameters on a fixed statement — never interpolated.
    Call inside an active transaction (session.begin() / tenant_scope()).

    §151: the optional workspace/location ids bind the scope GUCs in the same
    round; omitting them leaves any previously bound scope untouched — use
    bind_scope() when the scope must be cleared as well.
    """
    # One statement, one round trip: this runs on every authenticated
    # request, and each extra set_config was a sequential DB hop before
    # any data query could start (perf round 2026-12-16). Only the GUCs
    # the caller named are set — omitting a scope id leaves any
    # previously bound scope untouched, exactly as before. The fragments
    # are fixed strings; every value still travels as a bind parameter.
    parts = ["set_config(:tenant_guc, :tenant_id, true)"]
    params: dict[str, str | None] = {"tenant_guc": TENANT_GUC, "tenant_id": _guc_value(tenant_id)}
    if workspace_id is not None:
        parts.append("set_config(:workspace_guc, :workspace_id, true)")
        params |= {"workspace_guc": WORKSPACE_GUC, "workspace_id": _guc_value(workspace_id)}
    if location_id is not None:
        parts.append("set_config(:location_guc, :location_id, true)")
        params |= {"location_guc": LOCATION_GUC, "location_id": _guc_value(location_id)}
    if user_id is not None:
        parts.append("set_config('app.user_id', :user_id, true)")
        params |= {"user_id": _guc_value(user_id)}
    await session.execute(text(f"SELECT {', '.join(parts)}"), params)


async def bind_scope(
    session: AsyncSession,
    workspace_id: UUID | str | None,
    location_id: UUID | str | None,
) -> None:
    """Set BOTH §151 scope GUCs, clearing whichever is None.

    Always both-or-null: a request that resolves no scope must never inherit a
    scope an earlier bind in the same transaction left behind. Values are
    validated the same way bind_tenant validates them.
    """
    # Both GUCs in one statement (see bind_tenant): two sequential
    # round trips here taxed every authenticated request.
    await session.execute(
        text(
            "SELECT set_config(:workspace_guc, :workspace_id, true), "
            "set_config(:location_guc, :location_id, true)"
        ),
        {
            "workspace_guc": WORKSPACE_GUC,
            "workspace_id": None if workspace_id is None else _guc_value(workspace_id),
            "location_guc": LOCATION_GUC,
            "location_id": None if location_id is None else _guc_value(location_id),
        },
    )
