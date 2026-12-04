"""F-M-101: the scheduler must CLAIM a job in a committed transaction, then run it.

Production symptom this pins: a replica that died inside a handler left its job
``queued`` (the claim was never committed) so the side effect could be repeated
by the next poll, and — worse — a job whose side effect HAD run but whose commit
was lost stayed invisible to every other replica. Nothing ever reclaimed a row
stuck in ``processing`` either: that status was only ever written inside the
transaction that ran the handler, so a crash between the handler's work and the
commit left no trace at all.

The fix is two-phase: phase 1 claims (status ``processing``, ``attempts`` + 1)
and COMMITS before any handler runs; phase 2 runs the handler in its own
transaction and commits its side effects with its terminal status; phase 0
reclaims a ``processing`` row whose ``updated_at`` is older than
``STALE_PROCESSING_AFTER``, because that claim belongs to a process that is gone.

These tests need COMMITTED rows and row locking across connections, so they run
their own engine (the way ``tests/gate/test_gate_noisy_neighbor.py`` does) and
clean up after themselves.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.core.db import bind_tenant
from app.modules.identity.models import Tenant
from app.modules.platform.models import ScheduledJob
from app.workers import scheduler_worker as sw


class _NoBus:
    """The scheduler polls the database; it never consumes a stream."""

    async def ack(self, *a, **k):  # pragma: no cover - never called
        return None


@pytest.fixture
async def engine(db_url: str):
    eng = create_async_engine(
        db_url,
        pool_size=4,
        max_overflow=0,
        pool_pre_ping=True,
        connect_args={"statement_cache_size": 0},
    )
    try:
        yield eng
    finally:
        await eng.dispose()


async def _seed(
    engine: AsyncEngine,
    *,
    job_type: str,
    count: int = 1,
    status: str = "queued",
    attempts: int = 0,
    max_attempts: int = 5,
    age: timedelta = timedelta(minutes=1),
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """One committed tenant with ``count`` committed jobs, ``age`` in the past."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        tenant = Tenant(slug=f"claim-{uuid.uuid4().hex[:10]}", name="claim")
        session.add(tenant)
        await session.flush()
        await bind_tenant(session, tenant.id)
        jobs = []
        for n in range(count):
            job = ScheduledJob(
                tenant_id=tenant.id,
                job_type=job_type,
                status=status,
                run_at=datetime.now(UTC) - age,
                updated_at=datetime.now(UTC) - age,
                payload={"n": n},
                attempts=attempts,
                max_attempts=max_attempts,
                idempotency_key=f"claim:{uuid.uuid4().hex[:12]}",
            )
            session.add(job)
            jobs.append(job)
        await session.flush()
        job_ids = [j.id for j in jobs]
    return tenant.id, job_ids


async def _cleanup(engine: AsyncEngine, tenant_id: uuid.UUID) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session, session.begin():
            await bind_tenant(session, tenant_id)
            await session.execute(
                sa.text("DELETE FROM scheduled_jobs WHERE tenant_id = :t"), {"t": tenant_id}
            )
        async with factory() as session, session.begin():
            await session.execute(
                sa.text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id}
            )
    except Exception:  # noqa: BLE001 — cleanup must never mask an assertion
        pass


async def _read(engine: AsyncEngine, tenant_id: uuid.UUID, job_id: uuid.UUID) -> dict:
    """Read one job the way ANOTHER replica would: its own connection, committed data only."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        await bind_tenant(session, tenant_id)
        row = (
            await session.execute(
                sa.select(
                    ScheduledJob.status,
                    ScheduledJob.attempts,
                    ScheduledJob.result,
                    ScheduledJob.last_error,
                ).where(ScheduledJob.id == job_id)
            )
        ).one()
    return {
        "status": row.status,
        "attempts": row.attempts,
        "result": row.result,
        "last_error": row.last_error,
    }


async def _poll(monkeypatch, engine: AsyncEngine) -> int:
    """Drive the real ``_poll_once``; only the session factory is redirected."""
    monkeypatch.setattr(sw, "SessionLocal", async_sessionmaker(engine, expire_on_commit=False))
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    return await worker._poll_once()


async def test_the_claim_is_visible_to_other_replicas_before_the_handler_runs(
    monkeypatch, engine: AsyncEngine
) -> None:
    """Phase 1 commits ``processing``/``attempts=1``; phase 2 has not run yet.

    The handler itself opens a second connection and reads the row. With the old
    single transaction it sees the pre-claim row (``queued``, ``attempts=0``):
    the claim existed only inside the transaction that was still running, so a
    replica that crashed there left nothing for anyone to recover.
    """
    tenant_id, (job_id,) = await _seed(engine, job_type="probe.two_phase")
    seen: dict = {}

    async def slow(session, tid, payload):
        seen.update(await _read(engine, tid, job_id))
        return {"ok": True}

    monkeypatch.setitem(sw._HANDLERS, "probe.two_phase", slow)
    try:
        assert await _poll(monkeypatch, engine) >= 1
    finally:
        sw._HANDLERS.pop("probe.two_phase", None)

    assert seen["status"] == "processing", (
        f"the claim is invisible to other replicas while the handler runs: {seen}"
    )
    assert seen["attempts"] == 1
    assert seen["result"] is None  # the handler's own writes are still uncommitted

    after = await _read(engine, tenant_id, job_id)
    assert after["status"] == "completed", after
    assert after["result"] == {"ok": True}
    assert after["attempts"] == 1  # the claim is not charged twice
    await _cleanup(engine, tenant_id)


async def test_a_job_abandoned_in_processing_is_reclaimed(monkeypatch, engine: AsyncEngine) -> None:
    """A crashed replica leaves ``processing``; the next poll must run that job again."""
    tenant_id, (job_id,) = await _seed(
        engine,
        job_type="probe.reclaimed",
        status="processing",
        attempts=1,
        age=sw.STALE_PROCESSING_AFTER + timedelta(minutes=1),
    )
    ran: list[int] = []

    async def handler(session, tid, payload):
        ran.append(payload["n"])
        return {"rerun": True}

    monkeypatch.setitem(sw._HANDLERS, "probe.reclaimed", handler)
    try:
        await _poll(monkeypatch, engine)
    finally:
        sw._HANDLERS.pop("probe.reclaimed", None)

    assert ran == [0], "a stale `processing` claim was never reclaimed"
    after = await _read(engine, tenant_id, job_id)
    assert after["status"] == "completed", after
    assert after["result"] == {"rerun": True}
    assert after["attempts"] == 2  # reclaimed, then claimed again
    await _cleanup(engine, tenant_id)


async def test_a_stale_claim_out_of_attempts_fails_instead_of_looping(
    monkeypatch, engine: AsyncEngine
) -> None:
    """The reclaim is bounded: a job that already burned its attempts is failed, not rerun."""
    tenant_id, (job_id,) = await _seed(
        engine,
        job_type="probe.exhausted",
        status="processing",
        attempts=5,
        max_attempts=5,
        age=sw.STALE_PROCESSING_AFTER + timedelta(minutes=1),
    )
    ran: list[int] = []

    async def handler(session, tid, payload):
        ran.append(payload["n"])
        return {}

    monkeypatch.setitem(sw._HANDLERS, "probe.exhausted", handler)
    try:
        await _poll(monkeypatch, engine)
    finally:
        sw._HANDLERS.pop("probe.exhausted", None)

    assert ran == []
    after = await _read(engine, tenant_id, job_id)
    assert after["status"] == "failed", after
    assert after["last_error"] and "abandon" in after["last_error"].lower()
    await _cleanup(engine, tenant_id)


async def test_a_fresh_claim_is_never_stolen_from_a_live_replica(
    monkeypatch, engine: AsyncEngine
) -> None:
    """A ``processing`` row younger than the threshold belongs to a worker that is still alive."""
    tenant_id, (job_id,) = await _seed(
        engine, job_type="probe.fresh", status="processing", attempts=1, age=timedelta(seconds=30)
    )
    ran: list[int] = []

    async def handler(session, tid, payload):
        ran.append(payload["n"])
        return {}

    monkeypatch.setitem(sw._HANDLERS, "probe.fresh", handler)
    try:
        await _poll(monkeypatch, engine)
    finally:
        sw._HANDLERS.pop("probe.fresh", None)

    assert ran == []
    after = await _read(engine, tenant_id, job_id)
    assert after["status"] == "processing"
    assert after["attempts"] == 1
    await _cleanup(engine, tenant_id)
