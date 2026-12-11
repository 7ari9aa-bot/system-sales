# Test environment (FIHRIST v2 Phase 0a/0b)

Local + CI ephemeral, zero cloud cost. Compose matches CI images exactly
(`pgvector/pgvector:pg17`, `redis:7-alpine`); the backend runs as
`sales_app` (no BYPASSRLS) so RLS is really enforced, same as production.

## Commands

```bash
make test-db          # up db+redis, role, migrations, provision, seed,
                      # then pytest with REQUIRE_DB=1 (ARGS= for a subset)
make test-env-up      # db + redis + backend (migrated, provisioned, seeded)
make test-env-full    # + workers + frontend build + fake gateway
make test-env-down    # down -v (tmpfs: state never survives anyway)
make test-env-guard   # preflight: refuse production-shaped hosts
```

Ports are non-standard on purpose (db 55432, redis 56379, api 58000,
web 55173, fake 58090; override with `TEST_*_PORT`).

## The guard (`guard.py`)

One stdlib module, three callers (conftest, compose boot, Makefile/CI):

- Production-shaped hosts (Supabase pooler, Northflank `code.run`,
  fihrist.world, …) are refused **always**, any flags.
- Under `REQUIRE_DB=1` or `ENVIRONMENT=test`, hosts must be on the allowlist
  (localhost / compose & CI service names; extend only via
  `TEST_ENV_ALLOWED_HOSTS` for a declared non-production host).
- Under `REQUIRE_DB=1`, missing DB URLs fail at configure time.

## REQUIRE_DB: skipped DB tests fail

CI and `make test-db` set `REQUIRE_DB=1`. conftest auto-marks tests using
db fixtures (`db`, `tenant_ctx`, `admin_url`, …) with the `db` marker; a
skip of a marked test — or any skip whose reason says the DB/broker/role
was not really there — is reported as a **failure**. A skipped DB test is
not green.

Named exemptions live in `backend/tests/conftest.py`
(`_REQUIRE_DB_EXEMPT`): Supabase-role tests on plain Postgres, the perf
baseline self-skip, and one ambient-tenant test. Declared debt with
reasons; burn down, never grow silently.

## Seed pack (`backend/scripts/seed_test_pack.py`)

Deterministic, synthetic, built through real services, idempotent by slug,
versioned with a printed checksum. Tenant A: أبيض 17 / بيج 18 / total 35,
exactly 8 low-stock variants, one zero-stock variant, POS gross 600 −
return 150 = net 450. Tenant B mirrors names with different numbers
(أبيض 3 / بيج 4, net 200) for isolation checks. Owners are
`@example.com`; no production data or PII, ever. The 1000-row import
fixture is generated (`import_rows_1000()`), ~5% intentionally broken.

## Fake gateway (`fake_gateway.py`, profile `full`)

External-provider boundary only: chat/embeddings shapes, programmable
failure scenarios (`x-fake-scenario: error-429|error-500|malformed|slow:N`),
forced tool call (`x-fake-tool`), and message sinks (`/sink/<name>`).
It proves wiring/policy/recovery — **not** model intelligence; that is the
scheduled eval-live gate on a real model over this synthetic data.

## Not yet (later phases)

Voice/channel simulator + eval-live scheduling (0c), load profile +
import-1000 acceptance + batch manifest (0d), optional temporary staging
(0e). No staging by default; Vercel previews stay off.
