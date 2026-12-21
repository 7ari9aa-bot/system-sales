"""Shared test fixtures.

DB-backed tests run against a REAL PostgreSQL as the `sales_app` role, with RLS
enforced, but every test executes inside a transaction that is rolled back at
the end — so tests are isolated and never leave data behind.

**The connected ROLE matters, not just the database.** `DATABASE_URL_APP_ADMIN`
must point at `sales_app`, which `scripts/provision.py` creates without
BYPASSRLS. It previously pointed at `postgres` in CI, and `postgres` has
`rolbypassrls = true` — so RLS was silently NOT enforced for the whole suite.
That is how `scheduled_jobs`, a FORCE-RLS table in production, was written to by
an unbound worker for its entire life without a single red build: the tests that
should have caught it were running as a role that ignores the policy.

If you point this at a superuser or a BYPASSRLS role, every RLS test becomes
vacuous. `test_scheduler_rls.py` asserts the role does not bypass RLS and skips
loudly if it does, so the gap is visible rather than silent.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

# Tests are not production. `environment` defaults to "production" (the secure
# direction — an unset ENVIRONMENT must not silently skip the config checks), so
# the suite declares itself local explicitly. `setdefault` so a developer can
# still point it at "staging" deliberately. Must run before `get_settings()` is
# first called, because it is lru_cached.
os.environ.setdefault("ENVIRONMENT", "local")
# Keep token primitives realistic in tests without reusing a deployment key.
os.environ.setdefault("JWT_SECRET", "pytest-only-hmac-key-longer-than-thirty-two-bytes")

# The platform delivers SECRETS_MASTER_KEY via /run/base44/app.env for the API,
# but that value may not be a valid base64 key.  In local/test the
# EnvelopeSecretStore falls back to a published dev key when the setting is
# empty, so clear the env var to trigger that fallback instead of crashing
# with SecretKeyError (the suite is hermetic — see PYTEST_DOTENV_DISABLED).
if not os.environ.get("PYTEST_ALLOW_DOTENV"):
    os.environ.pop("SECRETS_MASTER_KEY", None)

# The suite is HERMETIC: a developer's `backend/.env` must never leak into a
# test run, because tests that read settings (CORS origins, secrets envelope,
# integration verify routes) then depend on THIS machine's file, not on the
# committed contract. CI has no .env, so a green CI / red laptop split stays
# invisible until someone local runs the suite — which is exactly how the
# 413-CORS, SecretKeyError, and config-hardening failures reproduced here.
# Pointing `env_file` at a path that does not exist is the supported way to
# disable the file source without forking a second Settings class.
# Ambient storage credentials leak exactly the same way: a machine that exports
# SUPABASE_SERVICE_ROLE_KEY (or an S3 bucket name) makes Settings demand the
# whole storage trio whenever a test sets environment=production/staging, so
# test_config_hardening went red on this machine only while CI stayed green.
# Clear the trio so the tests read the committed contract, not this shell.
for _leaked_storage_var in (
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "S3_BUCKET",
):
    os.environ.pop(_leaked_storage_var, None)

if not os.environ.get("PYTEST_ALLOW_DOTENV"):
    os.environ["PYTEST_DOTENV_DISABLED"] = "1"
    import app.core.config as _config

    _config.Settings.model_config["env_file"] = None

# These imports must stay below the env_file suppression above, so the test
# settings never read a developer's backend/.env.
import pytest  # noqa: E402, I001
import sqlalchemy as sa  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# Ensure @register_event decorators in module event files run in every worker.
# With pytest-xdist, a worker that only imports app.core.events.schemas never
# imports app.modules.settings, so "settings.changed" would be missing from
# the runtime EVENT_TYPES registry — the test_every_literal_event_type_is_registered
# guard catches it, but only if the import happens before collection.
import app.modules.settings.events  # noqa: E402, F401
from app.core.config import get_settings  # noqa: E402
from app.core.db import bind_tenant  # noqa: E402
from app.core.ids import uuid7  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.modules.identity.models import Role, Tenant, TenantUser, User, Workspace  # noqa: E402


# ---------------------------------------------------------------------------
# Test-environment guard + REQUIRE_DB (v2 Phase 0a, infra/test-env/guard.py)
#
# Two failure modes this closes:
# 1. A test process pointed at a production-shaped host. Refused at
#    configure time, always — the near-miss in ci.yml (provision.py's .env
#    hardcoding the prod pooler) was stopped only by a wrong password.
# 2. DB tests silently skipping and the run reporting green. Under
#    REQUIRE_DB=1 (CI, `make test-db`) a skipped DB test is a FAILURE:
#    tests using db fixtures are auto-marked `db` at collection and any
#    skip of a marked test, or any skip whose reason says the database /
#    broker / role was not really there, is rewritten as a failure.
#    Legitimate conditional skips stay skips.
# ---------------------------------------------------------------------------
def _load_guard():
    """Load infra/test-env/guard.py by path (single canonical implementation)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "infra" / "test-env" / "guard.py"
    spec = importlib.util.spec_from_file_location("fihrist_test_env_guard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_guard = _load_guard()


# Named exemptions: db-marked tests whose skip is legitimate in a correct
# plain-Postgres test env. Each entry is declared debt with its reason;
# anything not listed here fails under REQUIRE_DB=1. Burn down, never grow
# silently — a new entry needs the same justification in review.
_REQUIRE_DB_EXEMPT = {
    # Supabase-only roles do not exist on plain Postgres (CI/compose).
    "test_anon_and_authenticated_hold_no_public_privileges": "plain Postgres, no Supabase roles",
    "test_new_public_tables_are_not_granted_to_anon": "plain Postgres, no default ACLs",
    # Perf budget self-skips when the runner's DB round-trip baseline is
    # already over the limit; the budget would measure the runner, not us.
    "test_hot_path_latency_budgets": "perf baseline over limit on this runner",
    # Needs a pre-existing tenant row; shard DBs are provisioned tenant-less.
    # Fix by seeding via tenant_ctx instead of reading an ambient tenant.
    "test_seed_tenant_defaults_reports_metric_definitions": "ambient tenant assumed",
}

_DB_FIXTURES = {"db", "tenant_ctx", "make_tenant", "admin_url", "db_url", "_engine"}


def pytest_configure(config):
    errors = _guard.check_env()
    if errors:
        raise pytest.UsageError("test-environment guard refused this run:\n" + "\n".join(errors))


def pytest_collection_modifyitems(items):
    for item in items:
        if _DB_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.db)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.failed and os.environ.get("GITHUB_ACTIONS"):
        # Surface the failure as a check annotation: the annotation is
        # readable through the API even when the job log is not, which is
        # what makes a shard flake diagnosable after the fact.
        detail = str(report.longrepr)[-3000:]
        detail = detail.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        capman = item.config.pluginmanager.get_plugin("capturemanager")
        if capman is not None:
            capman.suspend()
            try:
                print(f"::error title={item.nodeid}::{detail}", flush=True)
            finally:
                capman.resume()
        else:
            print(f"::error title={item.nodeid}::{detail}", flush=True)
    # An xfail is a declared known defect, not a silent skip: its report
    # is "skipped" with wasxfail set, and REQUIRE_DB must not rewrite it
    # into a failure (that would punish declaring the defect).
    if report.skipped and _guard.require_db() and not getattr(report, "wasxfail", None):
        reason = ""
        if isinstance(report.longrepr, tuple) and len(report.longrepr) == 3:
            reason = str(report.longrepr[2])
        exempt = any(name in item.nodeid for name in _REQUIRE_DB_EXEMPT)
        if not exempt and (item.get_closest_marker("db") is not None or _guard.is_db_skip(reason)):
            report.outcome = "failed"
            report.longrepr = (
                f"REQUIRE_DB=1: DB test skipped instead of running "
                f"({reason or 'no reason given'}). A skipped DB test is not green."
            )


@pytest.fixture(scope="session")
def db_url() -> str:
    url = get_settings().database_url_app_admin or get_settings().database_url_app
    if not url:
        if _guard.require_db():
            pytest.fail("REQUIRE_DB=1 but no app database URL configured")
        pytest.skip("no app database URL configured (DATABASE_URL_APP_ADMIN)")
    return url


@pytest.fixture
def _engine(db_url: str):
    engine = create_async_engine(
        db_url,
        pool_pre_ping=True,
        connect_args={"statement_cache_size": 0},
    )
    yield engine


@pytest.fixture
async def db(_engine) -> AsyncIterator[AsyncSession]:
    """Per-test transactional session — rolled back, nothing persists."""
    try:
        async with _engine.connect() as conn:
            trans: AsyncConnection = await conn.begin()
            factory = async_sessionmaker(
                bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
            async with factory() as session:
                yield session
            await trans.rollback()
    finally:
        await _engine.dispose()


@pytest.fixture
async def app_sessions_on_test_connection(monkeypatch, db):
    """Bind the APP's own session factory to the test connection.

    Some production paths DELIBERATELY open their own short-lived session so their
    writes survive the request rollback that follows a rejection —
    `_revoke_family_on_reuse` and `record_security_event` both do, and that design
    is correct. It is also untestable by default, for two separate reasons:

    1. The app's engine is process-wide and bound to whichever event loop created
       it, while pytest-asyncio gives every test a fresh loop — so the connection
       raises RuntimeError. (In production there is one loop, so this is purely a
       harness artifact.)
    2. Even once it connects, a separate connection cannot see THIS test's
       uncommitted rows, so an UPDATE against them matches nothing.

    Binding the factory to the test connection fixes both at once: same loop, same
    transaction.

    Patched through `get_sessionmaker`, not `SessionLocal`: the latter is produced
    by `app/core/db.py`'s `__getattr__`, and restoring it by assignment would leave
    a real attribute permanently shadowing the lazy one.
    """
    conn = await db.connection()
    factory = async_sessionmaker(
        bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: factory)
    return factory


class TenantCtx:
    """A disposable tenant + owner user bound into the request context."""

    def __init__(self, session: AsyncSession, tenant: Tenant, user: User, role: Role):
        self.session = session
        self.tenant = tenant
        self.user = user
        self.role = role

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id


@pytest.fixture(scope="session")
def owner_password_hash() -> str:
    """One real bcrypt hash of the shared test password, computed once per run.

    bcrypt is slow ON PURPOSE (~220 ms). tenant_ctx used to pay that for every one
    of the ~900 tests that ask for it, which was ~80% of each test's setup time and
    roughly a quarter hour of a serial CI run. The hash is still a genuine
    hash_password() output for the same password, so login tests keep verifying
    against the real algorithm; only the redundant recomputation is gone.
    """
    return hash_password("secret-password")


@pytest.fixture
async def tenant_ctx(db: AsyncSession, owner_password_hash: str) -> AsyncIterator[TenantCtx]:
    """Create tenant + owner (owner role) and bind tenant for RLS."""
    role = (await db.execute(sa.select(Role).where(Role.code == "owner"))).scalar_one()

    # fe2026120315 — one store, exactly one workspace: the tenant is born
    # with its workspace (standalone first, back-linked right after — the
    # same order AuthService.register uses, because the two rows reference
    # each other and tenants.workspace_id is NOT NULL). The workspace is
    # flushed on its own FIRST: the two tables form an FK cycle, so one
    # flush cannot order the inserts and the tenant row would point at a
    # workspace that does not exist yet. The GUCs are bound before the
    # back-link: the workspaces UPDATE policy admits the still-tenant-less
    # row only via the owner branch, and the new tenant link only once
    # app.tenant_id is bound. The ids are assigned explicitly: column
    # defaults fire at flush, so workspace.id / user.id would still be None
    # when the other row points at them.
    user = User(
        id=uuid.uuid4(),
        email=f"owner-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=owner_password_hash,
        full_name="Test Owner",
    )
    workspace = Workspace(
        id=uuid7(),
        tenant_id=None,
        owner_user_id=user.id,
        name="Test Tenant Main Workspace",
        slug="main",
    )
    # Bind the user GUC BEFORE the workspace insert: the INSERT ... RETURNING
    # needs the row to pass the workspaces USING policy too, and the
    # tenant-less row is admitted only via the owner branch
    # (owner_user_id = app.user_id). It also lets the self-access policy on
    # tenant_users admit the owner's own membership row below.
    await db.execute(sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)})
    db.add_all([user, workspace])
    await db.flush()
    tenant = Tenant(
        slug=f"t-{uuid.uuid4().hex[:10]}", name="Test Tenant", workspace_id=workspace.id
    )
    db.add(tenant)
    await db.flush()
    # Bind the tenant GUC so the back-link below passes the workspaces
    # UPDATE policy (the new tenant link needs app.tenant_id bound).
    await bind_tenant(db, tenant.id)
    workspace.tenant_id = tenant.id
    await db.flush()
    db.add(TenantUser(tenant_id=tenant.id, user_id=user.id, role_id=role.id))
    await db.flush()

    await bind_tenant(db, tenant.id)
    ctx = TenantCtx(db, tenant, user, role)
    yield ctx
    # rollback handled by the db fixture


@pytest.fixture
def make_tenant(db: AsyncSession):
    """Factory for a tenant that satisfies the one-workspace-per-store rule.

    fe2026120315 — ``tenants.workspace_id`` is NOT NULL, so a bare
    ``Tenant(slug=...)`` can no longer be flushed. Delegates to
    ``tests._tenant_factory.make_tenant_row`` (workspace-first, back-linked,
    caller's GUCs restored), so the fixture and the per-file helpers share
    one implementation.
    """

    async def _make(*, slug: str | None = None, name: str = "Other") -> Tenant:
        from tests._tenant_factory import make_tenant_row

        return await make_tenant_row(db, slug=slug, name=name)

    return _make


@pytest.fixture
def admin_url() -> str:
    from app.core.config import get_settings

    url = get_settings().database_url_admin
    if not url:
        if _guard.require_db():
            pytest.fail("REQUIRE_DB=1 but no admin database URL configured")
        pytest.skip(
            "no owner database URL (DATABASE_URL_ADMIN): cannot clean up a committed test tenant "
            "safely"
        )
    return url


@pytest.fixture(autouse=True)
def _reset_prepare_tool_registration():
    """Undo a test's ``si_prepare_*`` registration before the next test.

    The prepare tools are dynamic by design: offered only while their
    flag is ``shadow``, deliberately absent from the static ``SI_TOOLS``
    surface, and registered lazily into the process-global tool registry
    the first time a shadow turn (or a test) asks. Registration has no
    inverse because production settings are process-cached -- flipping a
    flag is a restart, so a flag-off process simply never registers them.
    The suite simulates both modes in one process, so without this reset
    a registration leaks into every later test in the shard and the
    registry guard (registered ``si_*`` == ``SI_TOOLS``) fails or passes
    purely by shard assignment. Restore exactly the pre-test state.
    """
    from app.modules.ai.prepare_tools import PREPARE_TOOL_NAMES
    from app.modules.ai.tools import TOOLS

    before = {name: TOOLS[name] for name in PREPARE_TOOL_NAMES if name in TOOLS}
    yield
    for name in PREPARE_TOOL_NAMES:
        TOOLS.pop(name, None)
    TOOLS.update(before)


@pytest.fixture(autouse=True)
def _reset_voice_windows():
    """The voice ceilings count per process, so one test's opens must not refuse the next test's.

    The windows are module state on purpose (a call is bound to the worker that holds its audio),
    which means the suite has to clear them between tests, exactly as a fresh process would.
    """
    from app.modules.voice.application.limits import call_opens, ticket_mints

    call_opens.reset()
    ticket_mints.reset()
    yield
    call_opens.reset()
    ticket_mints.reset()
