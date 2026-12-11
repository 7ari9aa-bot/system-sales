"""Fail-closed test-environment guard (FIHRIST v2 Phase 0a).

One canonical, stdlib-only module used by three callers so they can never
disagree about what "test database" means:

* ``backend/tests/conftest.py`` — refuses to collect/run against a
  production-shaped host, and turns DB skips into failures under
  ``REQUIRE_DB=1``.
* ``infra/docker-compose.test.yml`` — backend/workers run
  ``python /test-env/guard.py`` before anything else starts.
* ``Makefile`` / CI — ``python3 infra/test-env/guard.py`` as a preflight.

Rules (plan: v2-phase0-test-environment-batch-publish.md §2.2, §7):

1. A production-shaped host (Supabase pooler, Northflank, fihrist.world, ...)
   is refused ALWAYS, in any test run, whatever the flags say. There is no
   legitimate reason for a test process to open a session to production;
   the one time it nearly happened, only a wrong password saved the data
   (see the DATABASE_URL note in .github/workflows/ci.yml).
2. Under ``REQUIRE_DB=1`` or ``ENVIRONMENT=test`` the host must additionally
   be on the allowlist (localhost / compose service names / CI services).
   Anything else is refused, not warned about.
3. Under ``REQUIRE_DB=1`` the database URLs must be present. Missing config
   is a failure at configure time, not a thousand silent skips.

This module deliberately does NOT import the app: it must run before the
app (and its settings) can be trusted, in a bare container, with no deps.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

# Hosts a test database may live on. Compose service names (postgres, db,
# redis) and CI service containers resolve to these; everything else needs
# an explicit TEST_ENV_ALLOWED_HOSTS entry (e.g. a declared staging host).
ALLOWED_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "::1",
        "postgres",
        "db",
        "redis",
        "host.docker.internal",
    }
)
ALLOWED_SUFFIXES = (".local", ".test", ".internal")

# Substrings that mark a host as production-shaped. Refused unconditionally.
PROD_HOST_MARKERS = (
    "supabase.co",
    "supabase.com",
    "pooler.",
    "northflank",
    "code.run",
    "fihrist.world",
    "railway",
    "vercel",
    "render.com",
    "neon.tech",
    "amazonaws.com",
    "azure.com",
    "googleapis.com",
)

# Env vars that can point a test process at a database / broker.
URL_VARS = (
    "DATABASE_URL",
    "DATABASE_URL_ADMIN",
    "DATABASE_URL_APP",
    "DATABASE_URL_APP_ADMIN",
    "DATABASE_URL_POOLER",
    "REDIS_URL",
)

_TRUTHY = {"1", "true", "yes", "on"}


def require_db(env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("REQUIRE_DB", "").strip().lower() in _TRUTHY


def _allowed_hosts(env: dict[str, str]) -> frozenset[str]:
    extra = env.get("TEST_ENV_ALLOWED_HOSTS", "")
    return ALLOWED_HOSTS | {h.strip().lower() for h in extra.split(",") if h.strip()}


def host_of(url: str) -> str:
    """Hostname of a DSN, lowercased; '' when unparseable (treated as unsafe)."""
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def check_url(name: str, url: str, *, require_allowlist: bool, env: dict[str, str]) -> str | None:
    """Return an error string, or None when this URL is safe for tests."""
    host = host_of(url)
    if not host:
        return f"{name}: cannot parse a host from the configured URL — refusing"
    for marker in PROD_HOST_MARKERS:
        if marker in host:
            return (
                f"{name}: host {host!r} is production-shaped ({marker}) — "
                "tests must never connect to production; refusing to start"
            )
    if (
        require_allowlist
        and host not in _allowed_hosts(env)
        and not host.endswith(ALLOWED_SUFFIXES)
    ):
        return (
            f"{name}: host {host!r} is not on the test allowlist "
            f"{sorted(_allowed_hosts(env))} — set TEST_ENV_ALLOWED_HOSTS only "
            "for a declared non-production host"
        )
    return None


def check_env(env: dict[str, str] | None = None) -> list[str]:
    """All guard violations in ``env`` (empty list = safe to run tests)."""
    env = dict(os.environ if env is None else env)
    errors: list[str] = []
    strict = require_db(env) or env.get("ENVIRONMENT", "").strip().lower() == "test"

    for name in URL_VARS:
        url = env.get(name, "").strip()
        if url:
            err = check_url(name, url, require_allowlist=strict, env=env)
            if err:
                errors.append(err)

    if require_db(env):
        # The suite connects as sales_app (DATABASE_URL_APP_ADMIN, falling
        # back to DATABASE_URL_APP in conftest) and migration/RLS tests need
        # the admin DSN. Both missing = the exact silent-skip failure mode
        # REQUIRE_DB exists to kill, so fail here, once, loudly.
        if not (env.get("DATABASE_URL_APP_ADMIN") or env.get("DATABASE_URL_APP")):
            errors.append(
                "REQUIRE_DB=1 but neither DATABASE_URL_APP_ADMIN nor "
                "DATABASE_URL_APP is set — DB tests would skip, which is a failure"
            )
        if not env.get("DATABASE_URL_ADMIN"):
            errors.append(
                "REQUIRE_DB=1 but DATABASE_URL_ADMIN is not set — "
                "migration/RLS tests would skip, which is a failure"
            )
    return errors


# Skip reasons that mean "the database/broker/role was not really there".
# Enumerated from the suite's actual skip sites (2026-12-11 census: 77
# skip/skipif sites). Under REQUIRE_DB=1 a skip with one of these reasons is
# reported as a FAILURE: skipped DB tests are not green (agent-eval skill).
# Legitimate conditional skips ("deny-direction is covered by ...") match
# none of these and stay skips. Also deliberately NOT markers, because they
# fire in correct plain-Postgres CI: anon/authenticated roles absent, no
# default ACLs, perf round-trip baseline too slow, no pre-existing tenant.
# Those tests are db-marked though, so conftest carries a named exemption
# list for them (declared debt, not a silent hole). The primary mechanism is fixture-based
# (conftest auto-marks tests using db/tenant_ctx/admin_url and fails any
# skip of a marked test); this list catches module-level skipif and helpers
# that skip before a fixture runs.
DB_SKIP_MARKERS = (
    "no app database url",
    "no owner database url",
    "no admin database url",
    "no database url configured",
    "no database_url",
    "database_url not configured",
    "database_url_admin is not set",
    "requires database_url_admin",
    "admin dsn",
    "hierarchy tables not migrated",
    "two-schema scratch db not available",
    "no redis",
    "rls is vacuous",
    "bypasses rls",
    "superuser/bypassrls",
    "privileges are not enforced",
    "rls is not enforced",
    "row hiding",
    "migration round-trips need",
    "no alembic binary",
)


def is_db_skip(reason: str) -> bool:
    text = (reason or "").lower()
    return any(marker in text for marker in DB_SKIP_MARKERS)


def main() -> int:
    errors = check_env()
    if errors:
        for err in errors:
            print(f"test-env guard: {err}", file=sys.stderr)
        return 1
    mode = "REQUIRE_DB" if require_db() else "advisory"
    print(f"test-env guard: ok ({mode}, ENVIRONMENT={os.environ.get('ENVIRONMENT', '?')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
