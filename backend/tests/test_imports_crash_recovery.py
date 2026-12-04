"""A batch that dies halfway leaves nothing half-written, and the retry finishes the job.

Every other import test runs inside the fixture's rolled-back transaction, which cannot show a
crash: nothing was ever committed. This one uses real committed transactions (the way the job
runner does) on a throwaway tenant that it removes afterwards.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.core.model_registry  # noqa: F401  (loads every table so foreign keys resolve)
from app.core.db import bind_tenant
from app.modules.imports.apply import apply_batch
from app.modules.imports.fields import SHEET_PRODUCTS
from app.modules.imports.models import ImportRow, ImportSession
from app.modules.imports.verdicts import encode_values, values_of
from app.modules.platform.models import Job
from app.workers import import_runner
from app.workers.import_runner import PORTS, run_batch

_NAME = "ImportCrashTest"
_ROWS = 7


class _Crash(Exception):
    """Stands in for a worker killed in the middle of a batch."""


async def _purge(admin_url: str, tenant_id: uuid.UUID) -> None:
    engine = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            name = (
                await conn.execute(
                    sa.text("SELECT name FROM tenants WHERE id=:t"), {"t": tenant_id}
                )
            ).scalar()
            if name != _NAME:
                raise AssertionError(f"refusing to purge tenant {tenant_id}: name is {name!r}")
            await conn.execute(sa.text("SET LOCAL session_replication_role = replica"))
            for table in (
                "import_rows",
                "import_sessions",
                "product_variant_option_values",
                "product_variants",
                "product_options",
                "products",
            ):
                await conn.execute(
                    sa.text(f"DELETE FROM {table} WHERE tenant_id=:t"),  # noqa: S608
                    {"t": tenant_id},
                )
            await conn.execute(sa.text("DELETE FROM tenants WHERE id=:t"), {"t": tenant_id})
    finally:
        await engine.dispose()


@pytest.fixture
async def sessions(db_url):
    """Real committed sessions on an engine owned by THIS test.

    The app's own engine is process-wide and tied to the loop that created it, while every test
    gets a new loop (see ``app_sessions_on_test_connection`` in conftest), so reusing it across
    tests fails. Production has one loop; this is only a harness limit.
    """
    engine = create_async_engine(
        db_url, pool_pre_ping=True, connect_args={"statement_cache_size": 0}
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.fixture
async def committed_import(admin_url, sessions):
    """A tenant and a 7-row import that really exist in the database."""
    tenant_id = uuid.uuid4()
    engine = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
    async with engine.begin() as conn:
        await conn.execute(
            sa.text("INSERT INTO tenants (id, slug, name) VALUES (:i, :s, :n)"),
            {"i": tenant_id, "s": f"crash-{uuid.uuid4().hex[:8]}", "n": _NAME},
        )
    await engine.dispose()
    try:
        async with sessions() as db, db.begin():
            await bind_tenant(db, tenant_id)
            imp = ImportSession(
                tenant_id=tenant_id, kind="products", file_name="f.xlsx", status="running"
            )
            db.add(imp)
            await db.flush()
            db.add_all(
                ImportRow(
                    tenant_id=tenant_id,
                    session_id=imp.id,
                    sheet=SHEET_PRODUCTS,
                    row_number=i + 2,
                    raw={},
                    status="valid",
                    parsed={
                        "action": "create",
                        "values": encode_values({"product_ref": f"p{i}", "title": f"P{i}"}),
                    },
                )
                for i in range(_ROWS)
            )
            session_id = imp.id
        yield tenant_id, session_id
    finally:
        await _purge(admin_url, tenant_id)


async def _counts(sessions, tenant_id, session_id) -> tuple[int, int, int]:
    async with sessions() as db, db.begin():
        await bind_tenant(db, tenant_id)
        products = (await db.execute(sa.text("select count(*) from products"))).scalar_one()
        applied = (
            await db.execute(
                sa.text(
                    "select count(*) from import_rows where session_id=:s and status='applied'"
                ),
                {"s": session_id},
            )
        ).scalar_one()
        valid = (
            await db.execute(
                sa.text("select count(*) from import_rows where session_id=:s and status='valid'"),
                {"s": session_id},
            )
        ).scalar_one()
    return products, applied, valid


async def test_a_crash_midway_leaves_nothing_and_the_retry_applies_each_row_once(
    committed_import, sessions
):
    tenant_id, session_id = committed_import

    async def dies_on_the_fourth(session, tid, ref, values, action):
        result = await PORTS.upsert_product(session, tid, ref, values, action)
        if ref == "p3":
            raise _Crash  # the process is gone: nothing after this line runs, nothing is committed
        return result

    crashing = replace(PORTS, upsert_product=dies_on_the_fourth)
    with pytest.raises(_Crash):
        async with sessions() as db, db.begin():
            await bind_tenant(db, tenant_id)
            await apply_batch(db, tenant_id, session_id, crashing, values_of=values_of)

    # three rows were written before the crash: all of it rolled back, no half-batch survives
    assert await _counts(sessions, tenant_id, session_id) == (0, 0, _ROWS)

    # the runner claims the job again: same rows are still `valid`, so they are simply taken again
    async with sessions() as db, db.begin():
        await bind_tenant(db, tenant_id)
        retry = await apply_batch(db, tenant_id, session_id, PORTS, values_of=values_of)
    assert (retry.applied, retry.failed, retry.remaining) == (_ROWS, 0, 0)
    assert await _counts(sessions, tenant_id, session_id) == (_ROWS, _ROWS, 0)

    # and a second retry (the job finished but its completion was lost) writes nothing twice
    async with sessions() as db, db.begin():
        await bind_tenant(db, tenant_id)
        again = await apply_batch(db, tenant_id, session_id, PORTS, values_of=values_of)
    assert again.taken == 0
    assert await _counts(sessions, tenant_id, session_id) == (_ROWS, _ROWS, 0)


async def test_two_workers_on_the_same_session_never_take_the_same_row(committed_import, sessions):
    tenant_id, session_id = committed_import

    async with sessions() as first, first.begin():
        await bind_tenant(first, tenant_id)
        a = await apply_batch(first, tenant_id, session_id, PORTS, values_of=values_of, limit=4)
        # the first worker still holds its row locks (it has not committed yet)
        async with sessions() as second, second.begin():
            await bind_tenant(second, tenant_id)
            # without SKIP LOCKED the second worker waits for the first forever, which would hang
            # the suite; a timeout turns that into a plain failure
            b = await asyncio.wait_for(
                apply_batch(second, tenant_id, session_id, PORTS, values_of=values_of), timeout=10
            )

    assert a.taken == 4
    assert b.taken == _ROWS - 4  # skipped the four locked rows, took only the other three
    assert await _counts(sessions, tenant_id, session_id) == (_ROWS, _ROWS, 0)


async def test_the_cleanup_refuses_to_delete_a_tenant_it_did_not_create(admin_url):
    other = uuid.uuid4()
    engine = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(
                sa.text("INSERT INTO tenants (id, slug, name) VALUES (:i, :s, 'Somebody Else')"),
                {"i": other, "s": f"other-{uuid.uuid4().hex[:8]}"},
            )
        with pytest.raises(AssertionError, match="refusing to purge"):
            await _purge(admin_url, other)
        async with engine.begin() as conn:
            still_there = (
                await conn.execute(
                    sa.text("SELECT count(*) FROM tenants WHERE id=:i"), {"i": other}
                )
            ).scalar_one()
            await conn.execute(sa.text("DELETE FROM tenants WHERE id=:i"), {"i": other})
        assert still_there == 1
    finally:
        await engine.dispose()


async def test_a_zero_row_batch_under_a_twin_run_never_completes_the_session(
    committed_import, sessions
):
    """F-C-226: ``taken == 0`` is not "nothing left" — it can mean "a twin holds every row".

    The twin below takes all seven valid rows and keeps its transaction open, so the batch run
    by the second worker locks nothing (``skip_locked``) and sees seven valid rows still pending.
    Completing the session there would tell the merchant the import is done while the twin may
    still roll back, and it would drop the follow-up job that drains the rest.
    """
    tenant_id, session_id = committed_import

    async with sessions() as twin, twin.begin():
        await bind_tenant(twin, tenant_id)
        held = await apply_batch(
            twin, tenant_id, session_id, PORTS, values_of=values_of, limit=_ROWS
        )
        assert held.taken == _ROWS  # the twin owns every row, uncommitted

        async with sessions() as second, second.begin():
            await bind_tenant(second, tenant_id)
            job = Job(
                tenant_id=tenant_id,
                kind="import.run",
                status="processing",
                attempts=1,
                correlation_id=str(session_id),
            )
            second.add(job)
            await second.flush()
            result = await asyncio.wait_for(run_batch(second, job), timeout=10)

            assert result["taken"] == 0  # every row was locked by the twin
            assert result["remaining"] == _ROWS  # ... and every row is still pending
            status = (
                await second.execute(
                    sa.text("select status from import_sessions where id=:s"), {"s": session_id}
                )
            ).scalar_one()
            assert status != "completed", (
                "a 0-row batch marked the session completed while 7 rows were still pending"
            )
            assert status == "running"

    # the twin commits; the session must still be drainable and must end completed
    async with sessions() as third, third.begin():
        await bind_tenant(third, tenant_id)
        again = await asyncio.wait_for(
            apply_batch(third, tenant_id, session_id, PORTS, values_of=values_of), timeout=10
        )
        session = (
            await third.execute(
                sa.text("select status from import_sessions where id=:s"), {"s": session_id}
            )
        ).scalar_one()
    assert again.taken == 0  # the twin already applied them
    assert await _counts(sessions, tenant_id, session_id) == (_ROWS, _ROWS, 0)
    assert session == "running"  # only the runner may complete it, and it has not run again yet


async def test_a_session_that_keeps_taking_nothing_fails_loudly_instead_of_spinning(
    committed_import, sessions
):
    """The empty-batch retry is bounded: after the cap the session says failed, never completed."""
    tenant_id, session_id = committed_import
    cap = import_runner.MAX_EMPTY_BATCHES

    async with sessions() as twin, twin.begin():
        await bind_tenant(twin, tenant_id)
        await apply_batch(twin, tenant_id, session_id, PORTS, values_of=values_of, limit=_ROWS)

        async with sessions() as second, second.begin():
            await bind_tenant(second, tenant_id)
            job = Job(
                tenant_id=tenant_id,
                kind="import.run",
                status="processing",
                attempts=1,
                correlation_id=str(session_id),
            )
            second.add(job)
            await second.flush()
            for _ in range(cap):
                result = await asyncio.wait_for(run_batch(second, job), timeout=10)
                assert result["taken"] == 0

            status = (
                await second.execute(
                    sa.text("select status from import_sessions where id=:s"), {"s": session_id}
                )
            ).scalar_one()
            stats = (
                await second.execute(
                    sa.text("select stats from import_sessions where id=:s"), {"s": session_id}
                )
            ).scalar_one()
            queued = (
                await second.execute(
                    sa.text(
                        "select count(*) from jobs where kind='import.run' and status='queued'"
                    )
                )
            ).scalar_one()

    assert status == "failed"
    assert stats["empty_batches"] == cap
    assert stats["reason"]
    assert queued == cap - 1  # one follow-up per empty round below the cap, none at the cap
