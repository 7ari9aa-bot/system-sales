# FIHRIST test environment (v2 Phase 0a). See infra/test-env/README.md.
COMPOSE_TEST := docker compose -f infra/docker-compose.test.yml
TEST_DB_PORT ?= 55432
TEST_REDIS_PORT ?= 56379
PY ?= .venv/bin/python  # relative to backend/

# Host-side test env: same credentials/roles as the compose stack and CI.
export ENVIRONMENT := test
export REQUIRE_DB := 1
export DATABASE_URL := postgresql+asyncpg://sales_app:test-sales-app@localhost:$(TEST_DB_PORT)/sales
export DATABASE_URL_APP := $(DATABASE_URL)
export DATABASE_URL_APP_ADMIN := $(DATABASE_URL)
export DATABASE_URL_ADMIN := postgresql+asyncpg://postgres:test-postgres@localhost:$(TEST_DB_PORT)/sales
export SALES_APP_DB_PASSWORD := test-sales-app
export REDIS_URL := redis://localhost:$(TEST_REDIS_PORT)/0

.PHONY: test-env-guard test-env-up test-env-full test-env-down test-db test-env-seed

test-env-guard:
	python3 infra/test-env/guard.py

test-env-up: test-env-guard
	$(COMPOSE_TEST) up -d --build postgres redis backend

test-env-full: test-env-guard
	$(COMPOSE_TEST) --profile full up -d --build

test-env-down:
	$(COMPOSE_TEST) --profile full down -v

# Re-seed the deterministic pack against the running test DB (idempotent).
test-env-seed: test-env-guard
	cd backend && $(PY) scripts/seed_test_pack.py

# One command: ephemeral DB+Redis, role, migrations, provision, seed, then
# the suite with REQUIRE_DB=1 (a skipped DB test FAILS). Extra pytest args:
#   make test-db ARGS="tests/test_scheduler_rls.py -q"
test-db: test-env-guard
	$(COMPOSE_TEST) up -d postgres redis
	$(COMPOSE_TEST) exec -T postgres sh -c 'until pg_isready -U postgres; do sleep 1; done'
	cd backend && $(PY) scripts/ensure_app_role.py && $(PY) -m alembic upgrade head \
		&& $(PY) scripts/provision.py && $(PY) scripts/seed_test_pack.py
	cd backend && $(PY) -m pytest -q -rs $(ARGS)
