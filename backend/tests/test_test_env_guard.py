"""Test-environment contract (v2 Phase 0a/0b): guard, fake gateway, seed pack.

Pure tests run everywhere; the seed verification at the bottom is db-marked
(auto, via the db fixture) so under REQUIRE_DB=1 it must really run.
"""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load("fihrist_test_env_guard", REPO / "infra" / "test-env" / "guard.py")
fake = _load("fihrist_fake_gateway", REPO / "infra" / "test-env" / "fake_gateway.py")
seed = _load("fihrist_seed_test_pack", REPO / "backend" / "scripts" / "seed_test_pack.py")


# --- guard: production hosts refused always ---------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://sales_app:x@db.abc.supabase.co:5432/postgres",
        "postgresql+asyncpg://sales_app:x@aws-0-eu.pooler.supabase.com:6543/postgres",
        "postgresql+asyncpg://sales_app:x@p01--system-sales--x.code.run:5432/sales",
        "postgresql+asyncpg://sales_app:x@db.fihrist.world:5432/sales",
    ],
)
def test_guard_refuses_production_hosts_even_without_require_db(url):
    errors = guard.check_env({"ENVIRONMENT": "local", "DATABASE_URL_APP_ADMIN": url})
    assert errors and "production-shaped" in errors[0]


def test_guard_allows_ci_and_compose_hosts_under_require_db():
    env = {
        "ENVIRONMENT": "local",
        "REQUIRE_DB": "1",
        "DATABASE_URL_APP_ADMIN": "postgresql+asyncpg://sales_app:x@localhost:5432/sales",
        "DATABASE_URL_ADMIN": "postgresql+asyncpg://postgres:x@postgres:5432/sales",
        "REDIS_URL": "redis://redis:6379/0",
    }
    assert guard.check_env(env) == []


def test_guard_refuses_unknown_host_under_require_db():
    env = {
        "REQUIRE_DB": "1",
        "DATABASE_URL_APP_ADMIN": "postgresql+asyncpg://sales_app:x@db.example.com:5432/sales",
        "DATABASE_URL_ADMIN": "postgresql+asyncpg://postgres:x@localhost:5432/sales",
    }
    assert any("allowlist" in e for e in guard.check_env(env))


def test_require_db_without_urls_is_a_failure_not_a_skip():
    errors = guard.check_env({"REQUIRE_DB": "1"})
    assert len(errors) == 2


def test_db_skip_classification():
    assert guard.is_db_skip("no app database URL configured (DATABASE_URL_APP_ADMIN)")
    assert guard.is_db_skip("RLS is vacuous under a superuser/BYPASSRLS role")
    assert guard.is_db_skip("no Redis available")
    # Legitimate conditional skips stay skips.
    assert not guard.is_db_skip("deny-direction is covered by test_roles_without_permission")
    assert not guard.is_db_skip("anon/authenticated do not exist here (plain Postgres)")


# --- fake gateway: boundary behaviour ---------------------------------------


@pytest.fixture(scope="module")
def fake_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), fake.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _post(url: str, payload: dict, headers: dict | None = None):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read())


def test_fake_chat_and_embeddings_are_deterministic(fake_url):
    _, chat = _post(f"{fake_url}/v1/chat/completions", {"model": "fake-model", "messages": []})
    assert chat["choices"][0]["message"]["content"] == "fake-gateway reply"
    _, a = _post(f"{fake_url}/v1/embeddings", {"input": ["قميص"], "dimensions": 8})
    _, b = _post(f"{fake_url}/v1/embeddings", {"input": ["قميص"], "dimensions": 8})
    assert a["data"][0]["embedding"] == b["data"][0]["embedding"]
    assert len(a["data"][0]["embedding"]) == 8


def test_fake_scenarios_and_sink(fake_url):
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(f"{fake_url}/v1/chat/completions", {}, {"x-fake-scenario": "error-429"})
    assert exc.value.code == 429
    _post(f"{fake_url}/sink/email/reset", {})
    _post(f"{fake_url}/sink/email", {"to": "owner-a@example.com"})
    with urllib.request.urlopen(f"{fake_url}/sink/email", timeout=5) as resp:
        sink = json.loads(resp.read())
    assert sink["count"] == 1


# --- seed pack constants ------------------------------------------------------


def test_seed_pack_numbers_are_the_golden_shapes():
    white = sum(q for c, _s, q, _p in seed.SHIRT_A if c == "أبيض")
    beige = sum(q for c, _s, q, _p in seed.SHIRT_A if c == "بيج")
    assert (white, beige, white + beige) == (17, 18, 35)
    assert len(seed.LOW_A) == 8 and all(1 <= q <= 2 for q in seed.LOW_A)
    assert seed.SALE_A_QTY * 150 - seed.RETURN_A_QTY * 150 == 450
    assert seed.pack_checksum() == seed.pack_checksum()


def test_import_1000_generator_is_deterministic_with_5pct_broken():
    rows = seed.import_rows_1000()
    assert len(rows) == 1000 and rows == seed.import_rows_1000()
    broken = [r for r in rows if r["size"] == "" or r["price"] == "not-a-price"]
    assert 30 <= len(broken) <= 40  # plus duplicate-SKU rows = 50 total broken


# --- seed pack against a real database ---------------------------------------


async def test_seed_pack_tenants_verify_against_real_db(db):
    """Seed A/B in this test's transaction and read the numbers back.

    Uses unique slugs via the pack seeder's own service path; rollback in
    the db fixture leaves nothing behind.
    """
    import sqlalchemy as sa

    from app.modules.identity.models import Tenant

    existing = (
        await db.execute(sa.select(Tenant.slug).where(Tenant.slug == "test-pack-a"))
    ).scalar_one_or_none()
    if existing is None:
        await seed._seed_tenant(
            db,
            slug="test-pack-a",
            name="متجر الاختبار أ",
            email="owner-a@example.com",
            shirt=seed.SHIRT_A,
            low=seed.LOW_A,
            sale_qty=seed.SALE_A_QTY,
            return_qty=seed.RETURN_A_QTY,
            code="REG-TEST-A",
        )
    tenant = (await db.execute(sa.select(Tenant).where(Tenant.slug == "test-pack-a"))).scalar_one()
    got = await seed._verify(db, tenant.id)
    assert got["أبيض"] == 17 and got["بيج"] == 18
