"""Vision indexer sweep: the ADMIN connection's search_path (two-schema).

Root cause pinned here: production commerce tables (``products``,
``product_images``, ``product_embeddings``) live in schema ``apparel``
(fe2026120529). The app role resolves bare names through its role-level
``search_path = apparel, platform, public, extensions``, but the admin
(``postgres``) role does not carry that setting — its own path is
``"$user", public, extensions`` (migrations/search_path.py). The sweep's
cross-tenant enumeration rides the admin connection (RLS hides every row
from an unbound app-role session) and read bare ``product_images`` /
``products`` without pinning the path, so on production it died with
UndefinedTable — or would silently read a stale ``public`` copy if one
existed. The fix pins the path on the admin connection with a bound
``set_config`` before any bare-named table is touched, exactly like the
migration connection (migrations/search_path.py). No ``apparel.``
qualifiers, no ``public`` copies.

Two layers:

1. Unit (always runs): a recording fake admin engine proves the sweep
   issues the bound ``set_config('search_path', :path, false)`` FIRST,
   with the exact application path as a bind parameter, before the
   enumeration query — and that the enumeration SQL stays bare-named.
2. Real PostgreSQL two-schema (skips unless
   ``VISION_INDEXER_SEARCH_PATH_PG_DSN`` points at a THROWAWAY database
   with an admin/superuser DSN): builds the production layout in
   miniature — real tables in ``apparel``, empty decoy copies in
   ``public``, FORCE RLS with a tenant policy — and proves the
   enumeration finds exactly the tenants with unindexed sellable images,
   the pre-fix path reads the empty ``public`` decoys (the regression),
   and an app role under RLS sees only its bound tenant.
"""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app.modules.ai.agents.customer.vision import indexer
from app.modules.ai.agents.customer.vision.indexer import (
    _TENANTS_MISSING_SQL,
    ADMIN_SEARCH_PATH,
    _apply_admin_search_path,
    _enumerate_tenants_missing_embeddings,
    sweep_unindexed_product_images,
)

EXPECTED_PATH = "apparel, platform, public, extensions"


# --------------------------------------------------------------- unit -----


class _RecordingResult:
    def scalars(self):
        return self

    def all(self):
        return []


class _RecordingConn:
    def __init__(self, calls: list):
        self._calls = calls

    async def execute(self, statement, params=None):
        self._calls.append((str(statement), params))
        return _RecordingResult()


class _RecordingEngine:
    """Stands in for the throwaway admin engine the sweep builds."""

    def __init__(self):
        self.calls: list = []
        self.disposed = False
        self.url = None

    def connect(self):
        engine = self

        class _Ctx:
            async def __aenter__(self):
                return _RecordingConn(engine.calls)

            async def __aexit__(self, *exc):
                return False

        return _Ctx()

    async def dispose(self):
        self.disposed = True


def test_admin_search_path_is_the_application_path() -> None:
    assert ADMIN_SEARCH_PATH == EXPECTED_PATH


def test_enumeration_sql_stays_bare_named() -> None:
    sql = str(_TENANTS_MISSING_SQL)
    assert "FROM product_images" in sql
    assert "JOIN products" in sql
    assert "apparel." not in sql
    assert "public." not in sql


async def test_sweep_pins_bound_search_path_before_enumerating(monkeypatch) -> None:
    fake_engine = _RecordingEngine()

    def _fake_create_async_engine(url, **kwargs):
        fake_engine.url = url
        return fake_engine

    # The sweep imports create_async_engine inside the function, so patch
    # it at its source module.
    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", _fake_create_async_engine)
    monkeypatch.setattr(
        indexer,
        "get_settings",
        lambda: SimpleNamespace(
            database_url_admin="postgresql+asyncpg://admin.invalid/db",
            ai_embedding_vision_model="vision-test-model",
            ai_embedding_vision_index_batch_size=2,
            ai_embedding_vision_index_sweep_max_seconds=60.0,
        ),
    )

    # Enumeration returns no tenants, so the sweep stops there.
    assert await sweep_unindexed_product_images() == 0

    assert fake_engine.url == "postgresql+asyncpg://admin.invalid/db"
    assert fake_engine.disposed
    assert len(fake_engine.calls) == 2, fake_engine.calls

    (first_sql, first_params), (second_sql, second_params) = fake_engine.calls
    # 1st: the path pin — set_config, value as a BIND parameter (never
    # interpolated into the statement text), session-scoped.
    assert "set_config('search_path', :path, false)" in first_sql
    assert EXPECTED_PATH not in first_sql
    assert first_params == {"path": EXPECTED_PATH}
    # 2nd: only then the bare-named enumeration, still parameter-bound.
    assert "FROM product_images" in second_sql
    assert second_params["model"] == "vision-test-model"
    assert second_params["sellable"] == sorted(indexer.sellable_product_statuses())


# ------------------------------------------------- real Postgres layout ---


def _throwaway_dsn() -> str:
    dsn = os.environ.get("VISION_INDEXER_SEARCH_PATH_PG_DSN")
    if not dsn:
        pytest.skip(
            "VISION_INDEXER_SEARCH_PATH_PG_DSN not set — needs a throwaway "
            "PostgreSQL database (admin DSN) for the two-schema layout"
        )
    return dsn


_SETUP = [
    "CREATE SCHEMA IF NOT EXISTS apparel",
    "CREATE SCHEMA IF NOT EXISTS platform",
    "CREATE SCHEMA IF NOT EXISTS extensions",
    # The real commerce tables: apparel only, as in production.
    "CREATE TABLE apparel.products (id uuid PRIMARY KEY, tenant_id uuid NOT NULL,"
    " status text NOT NULL)",
    "CREATE TABLE apparel.product_images (id uuid PRIMARY KEY, tenant_id uuid NOT NULL,"
    " product_id uuid NOT NULL, url text)",
    "CREATE TABLE apparel.product_embeddings (product_image_id uuid NOT NULL,"
    " model text NOT NULL, model_version text NOT NULL)",
    # Empty decoys in public: what the admin role's default path resolves
    # bare names to. If the sweep ever reads these, it enumerates nobody
    # and reports a healthy-looking zero — the silent half of the bug.
    "CREATE TABLE public.products (id uuid PRIMARY KEY, tenant_id uuid NOT NULL,"
    " status text NOT NULL)",
    "CREATE TABLE public.product_images (id uuid PRIMARY KEY, tenant_id uuid NOT NULL,"
    " product_id uuid NOT NULL, url text)",
    "CREATE TABLE public.product_embeddings (product_image_id uuid NOT NULL,"
    " model text NOT NULL, model_version text NOT NULL)",
    # FORCE RLS + the tenant policy shape production carries.
    "ALTER TABLE apparel.products ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE apparel.products FORCE ROW LEVEL SECURITY",
    "ALTER TABLE apparel.product_images ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE apparel.product_images FORCE ROW LEVEL SECURITY",
    "CREATE POLICY tenant_isolation ON apparel.products USING"
    " (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)",
    "CREATE POLICY tenant_isolation ON apparel.product_images USING"
    " (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)",
    # A leftover role from an interrupted run still holds its grants;
    # revoke before dropping or DROP ROLE refuses (dependent objects).
    "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles"
    " WHERE rolname = 'vision_search_path_app') THEN"
    " EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA apparel"
    " FROM vision_search_path_app';"
    " EXECUTE 'REVOKE ALL ON SCHEMA apparel FROM vision_search_path_app';"
    " EXECUTE 'DROP ROLE vision_search_path_app'; END IF; END $$",
    "CREATE ROLE vision_search_path_app NOLOGIN NOSUPERUSER NOBYPASSRLS",
    "GRANT USAGE ON SCHEMA apparel TO vision_search_path_app",
    "GRANT SELECT ON apparel.products, apparel.product_images TO vision_search_path_app",
]

_TEARDOWN = [
    "DROP TABLE IF EXISTS apparel.product_embeddings",
    "DROP TABLE IF EXISTS apparel.product_images",
    "DROP TABLE IF EXISTS apparel.products",
    "DROP TABLE IF EXISTS public.product_embeddings",
    "DROP TABLE IF EXISTS public.product_images",
    "DROP TABLE IF EXISTS public.products",
    "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles"
    " WHERE rolname = 'vision_search_path_app') THEN"
    " EXECUTE 'REVOKE ALL ON SCHEMA apparel FROM vision_search_path_app';"
    " EXECUTE 'DROP ROLE vision_search_path_app'; END IF; END $$",
]


async def test_two_schema_enumeration_rls_and_search_path_regression() -> None:
    engine = create_async_engine(_throwaway_dsn())
    tenants = {name: uuid.uuid4() for name in ("missing", "indexed", "draft", "blank")}
    try:
        async with engine.begin() as conn:
            existing = (
                await conn.execute(
                    sa.text(
                        "SELECT count(*) FROM pg_tables WHERE tablename IN"
                        " ('products', 'product_images', 'product_embeddings')"
                        " AND schemaname IN ('apparel', 'public')"
                    )
                )
            ).scalar_one()
            if existing:
                pytest.skip(
                    "catalog tables already exist — DSN is not a throwaway "
                    "database, refusing to build the two-schema fixture on it"
                )
            for stmt in _SETUP:
                await conn.execute(sa.text(stmt))

            async def seed(tenant: uuid.UUID, status: str, url: str | None) -> uuid.UUID:
                product_id, image_id = uuid.uuid4(), uuid.uuid4()
                await conn.execute(
                    sa.text(
                        "INSERT INTO apparel.products (id, tenant_id, status) VALUES (:id, :t, :s)"
                    ),
                    {"id": product_id, "t": tenant, "s": status},
                )
                await conn.execute(
                    sa.text(
                        "INSERT INTO apparel.product_images"
                        " (id, tenant_id, product_id, url) VALUES (:id, :t, :p, :u)"
                    ),
                    {"id": image_id, "t": tenant, "p": product_id, "u": url},
                )
                return image_id

            await seed(tenants["missing"], "active", "https://cdn.test/a.png")
            indexed_image = await seed(tenants["indexed"], "active", "https://cdn.test/b.png")
            await seed(tenants["draft"], "draft", "https://cdn.test/c.png")
            await seed(tenants["blank"], "active", "")
            await conn.execute(
                sa.text(
                    "INSERT INTO apparel.product_embeddings"
                    " (product_image_id, model, model_version) VALUES (:i, :m, :v)"
                ),
                {"i": indexed_image, "m": "vision-test-model", "v": "1"},
            )

        sellable = sorted(indexer.sellable_product_statuses())

        # Regression, pre-fix behaviour: on the admin role's own path
        # ("$user", public, extensions) the bare enumeration resolves to
        # the empty public decoys and finds NOBODY — silently.
        async with engine.connect() as conn:
            await conn.execute(
                sa.text("SELECT set_config('search_path', :p, false)"),
                {"p": '"$user", public, extensions'},
            )
            pre_fix = (
                (
                    await conn.execute(
                        _TENANTS_MISSING_SQL,
                        {
                            "sellable": sellable,
                            "model": "vision-test-model",
                            "model_version": "1",
                        },
                    )
                )
                .scalars()
                .all()
            )
            assert pre_fix == []

        # The fix: the sweep's own enumeration helper pins the path first
        # and finds exactly the tenant with an unindexed sellable image —
        # not the indexed, draft, or blank-url tenants.
        found = await _enumerate_tenants_missing_embeddings(
            engine,
            sellable=sellable,
            model="vision-test-model",
            model_version="1",
        )
        assert [uuid.UUID(str(t)) for t in found] == [tenants["missing"]]

        # The pin is real and session-scoped: after applying it the
        # connection reports the application path, bare names resolve to
        # apparel, and a FRESH connection is untouched.
        async with engine.connect() as conn:
            await _apply_admin_search_path(conn)
            current = (
                await conn.execute(sa.text("SELECT current_setting('search_path')"))
            ).scalar_one()
            assert current == EXPECTED_PATH
            resolved = (
                await conn.execute(
                    sa.text(
                        "SELECT n.nspname FROM pg_class c"
                        " JOIN pg_namespace n ON n.oid = c.relnamespace"
                        " WHERE c.oid = to_regclass('product_images')"
                    )
                )
            ).scalar_one()
            assert resolved == "apparel"
        async with engine.connect() as conn:
            fresh = (
                await conn.execute(sa.text("SELECT current_setting('search_path')"))
            ).scalar_one()
            assert fresh != EXPECTED_PATH or "apparel" not in fresh.split(",")[0]

        # Tenant isolation under FORCE RLS as the app role (no bypass):
        # unbound sees zero rows; bound to one tenant sees only that
        # tenant's image — the per-tenant half the sweep relies on.
        async with engine.connect() as conn:
            async with conn.begin():
                await _apply_admin_search_path(conn)
                await conn.execute(sa.text("SET ROLE vision_search_path_app"))
                unbound = (
                    await conn.execute(sa.text("SELECT count(*) FROM product_images"))
                ).scalar_one()
                assert unbound == 0
                await conn.execute(
                    sa.text("SELECT set_config('app.tenant_id', :t, true)"),
                    {"t": str(tenants["missing"])},
                )
                visible = (
                    (await conn.execute(sa.text("SELECT DISTINCT tenant_id FROM product_images")))
                    .scalars()
                    .all()
                )
                assert [uuid.UUID(str(t)) for t in visible] == [tenants["missing"]]
                await conn.execute(sa.text("RESET ROLE"))
    finally:
        async with engine.begin() as conn:
            for stmt in _TEARDOWN:
                await conn.execute(sa.text(stmt))
        await engine.dispose()
