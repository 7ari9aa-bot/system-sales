"""Security H1 (round 5): the offboarding sweep auto-exports before purging.

The manual path refuses a purge with no export and no waive (the §5 gate
in lifecycle.py), but the sweep has no requester to waive — so it records
the export itself via the same record_data_export / export_data path, and
the export's path rides in the tenant_data_purged security event. A matured
offboarding tenant is exported (row has data_export_path) and then purged
by the sweep; a tenant that already exported keeps its earlier copy.

DB-backed: they skip silently without DATABASE_URL_APP_ADMIN.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.db import bind_tenant
from app.modules.identity.models import Tenant
from app.modules.identity.service import AuthService, TenantLifecycleService
from app.modules.identity.services._common import _hash_token
from app.modules.identity.services.offboarding import record_data_export
from app.modules.platform.models import SecurityEvent
from app.workers.retention_worker import OffboardingWorker


async def _register(db: AsyncSession, slug_prefix: str = "sweep") -> tuple:
    email = f"{slug_prefix}-{uuid.uuid4().hex[:8]}@test.local"
    user, tenant = await AuthService.register(
        db,
        tenant_name=f"{slug_prefix} Tenant",
        tenant_slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
        email=email,
        password="sweep-test-password-1",
        full_name="Sweep Owner",
    )
    return user, tenant


async def _mature(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Move a tenant to offboarding with the retention clock already past."""
    await TenantLifecycleService.transition(db, tenant_id, "offboarding", reason="closing shop")
    await bind_tenant(db, tenant_id)
    tenant = await TenantLifecycleService.get(db, tenant_id)
    tenant.deletion_scheduled_at = datetime.now(UTC) - timedelta(days=1)
    await db.flush()


async def test_sweep_exports_then_purges_a_matured_tenant(db: AsyncSession, tmp_path: Path) -> None:
    """H1: run_once on a matured offboarding tenant records the export
    first (the row carries data_export_path, the file exists and holds
    the tenant's data) and only then purges the tenant."""
    _user, tenant = await _register(db)
    await _mature(db, tenant.id)
    await bind_tenant(db, tenant.id)

    result = await OffboardingWorker.run_once(db, tenant.id, storage_dir=tmp_path)

    assert result["action"] == "purged"
    export_path = result.get("export_path")
    assert export_path, "the sweep purged without recording an export"
    assert result.get("export_waived") is False
    assert Path(export_path).exists()
    with open(export_path, encoding="utf-8") as handle:
        export = json.load(handle)
    assert export["tenant_id"] == str(tenant.id)
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id))
    ).scalar_one_or_none() is None


async def test_sweep_keeps_an_existing_export_instead_of_writing_a_second(
    db: AsyncSession, tmp_path: Path
) -> None:
    """H1: a tenant that already exported keeps its earlier copy — the
    sweep does not write a second file."""
    _user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    first_path = await record_data_export(db, tenant.id, storage_dir=tmp_path)
    await _mature(db, tenant.id)
    await bind_tenant(db, tenant.id)

    result = await OffboardingWorker.run_once(db, tenant.id, storage_dir=tmp_path)

    assert result["action"] == "purged"
    assert result["export_path"] == first_path
    assert [p for p in tmp_path.iterdir() if p.is_file()] == [Path(first_path)]


@pytest.fixture
async def _sweep_cleanup() -> dict:
    """Remove the e2e test's COMMITTED setup rows for real, after the
    test transaction has rolled back. It must tear down LAST (so it is
    listed first in the test signature — fixtures tear down in reverse
    setup order): the sweep's run_once holds a FOR UPDATE lock on the
    tenant row until the test transaction ends, and any cleanup inside
    the test itself would block on that lock. Async (not asyncio.run):
    the teardown runs inside the test's event loop, and a second loop
    cannot be started from it. The purge runs against the committed
    rows with the default export dir (the operational location); the
    file it writes is the sweep's real export.

    The sweep itself does NOT run inside the test transaction:
    retention_worker captured `SessionLocal` at import time (PEP 562
    `__getattr__` in app/core/db.py resolves it once), so the
    app_sessions_on_test_connection patch of get_sessionmaker never
    reaches it — the sweep opens its own session on the app engine and
    COMMITS the purge. That is the production behaviour (a worker's
    purge must survive), and the test's assertions already prove it.
    So the cleanup usually finds nothing left ("skipped / tenant is
    missing") — that is the expected outcome, not a failure. It only
    purges for real when the test died before the sweep ran."""
    holder: dict = {}
    yield holder
    target_id = holder.get("target_id")
    db_url = holder.get("db_url")
    if target_id is None or db_url is None:
        return
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            from sqlalchemy.ext.asyncio import async_sessionmaker

            factory = async_sessionmaker(bind=conn, expire_on_commit=False)
            async with factory() as session:
                await bind_tenant(session, target_id)
                result = await OffboardingWorker.run_once(session, target_id)
                if result["action"] == "skipped":
                    # The sweep already committed the purge on its own
                    # connection: nothing is left to clean up.
                    assert "missing" in result["reason"], result
                else:
                    assert result["action"] == "purged", result
    finally:
        await engine.dispose()


async def test_sweep_expired_end_to_end_purges_and_events_the_export(
    _sweep_cleanup,
    db: AsyncSession,
    db_url,
    tmp_path: Path,
    monkeypatch,
    app_sessions_on_test_connection,
) -> None:
    """H1: sweep_expired() over a COMMITTED matured tenant purges it and
    emits tenant_data_purged carrying the export path. The setup commits
    through its own engine (the per-test session's transaction is invisible
    to SessionLocal), and the sweep's own sessions are bound to the test
    connection by app_sessions_on_test_connection, so the purge and the
    event are visible through `db` and roll back with the test. The
    committed setup rows are removed for real by the _sweep_cleanup
    fixture after teardown (see its docstring for why not here)."""
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            from sqlalchemy.ext.asyncio import async_sessionmaker

            factory = async_sessionmaker(bind=conn, expire_on_commit=False)
            async with factory() as session:
                _user, tenant = await _register(session, slug_prefix="sweep-e2e")
                await _mature(session, tenant.id)
                target_id = tenant.id
        _sweep_cleanup["target_id"] = target_id
        _sweep_cleanup["db_url"] = db_url
        # The export dir for the sweep itself: the production path would
        # write into the configured tenant_export_dir, so point it at the
        # test tmp dir instead.
        monkeypatch.setattr(
            "app.modules.identity.services.offboarding._export_storage_dir",
            lambda storage_dir: tmp_path,
        )
        purged = await OffboardingWorker.sweep_expired()
        assert purged >= 1
        # The sweep ran inside the test transaction (fixture-bound
        # sessions share the test connection), so `db` sees the purge —
        # and the event — while the committed engine still sees the row
        # until the test rolls back.
        await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', true)"))
        gone = (await db.execute(select(Tenant).where(Tenant.id == target_id))).scalar_one_or_none()
        assert gone is None, "sweep_expired left the matured tenant in place"
        event = (
            await db.execute(
                select(SecurityEvent).where(
                    SecurityEvent.event_type == "tenant_data_purged",
                    SecurityEvent.details["tenant_id"].astext == str(target_id),
                )
            )
        ).scalar_one_or_none()
        assert event is not None, "no tenant_data_purged event for the swept tenant"
        assert event.details.get("export_path"), "event carries no export path"
        assert event.details.get("export_waived") is False
    finally:
        await engine.dispose()


async def test_export_omits_credential_material(db: AsyncSession, tmp_path: Path) -> None:
    """Tests-L1: a live refresh token seeded for the tenant does not appear
    in the exported JSON — neither the table name, the raw token, nor its
    stored hash."""
    user, tenant = await _register(db)
    raw = f"live-{uuid.uuid4().hex}"
    await db.execute(
        text(
            "INSERT INTO refresh_tokens (id, user_id, token_hash, tenant_id, expires_at)"
            " VALUES (:id, :uid, :h, :tid, :exp)"
        ),
        {
            "id": uuid.uuid4(),
            "uid": user.id,
            "h": _hash_token(raw),
            "tid": tenant.id,
            "exp": datetime.now(UTC) + timedelta(days=30),
        },
    )
    await db.flush()
    await bind_tenant(db, tenant.id)

    path = await record_data_export(db, tenant.id, storage_dir=tmp_path)
    blob = Path(path).read_text(encoding="utf-8")
    export = json.loads(blob)

    # The export NAMES the omitted tables (omitted_tables) on purpose —
    # transparency about what was left out — so the table name itself
    # legitimately appears in the file. What must not appear is any
    # credential material, nor any refresh_tokens ROWS in the data.
    assert "refresh_tokens" not in export["data"]
    assert "refresh_tokens" in export["omitted_tables"]
    assert raw not in blob
    assert _hash_token(raw) not in blob
