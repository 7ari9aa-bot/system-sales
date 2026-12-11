"""Tool outcomes stream in completion order; results stay in request order."""

from __future__ import annotations

import asyncio
import time
import uuid
from types import SimpleNamespace

from app.modules.ai.runtime import AgentRunner


async def test_parallel_round_emits_fast_result_before_slow_sibling(monkeypatch):
    runner = AgentRunner.__new__(AgentRunner)
    delays = {"fast": 0.02, "slow": 0.30}

    async def prepare(session, tenant_id, *, request, **_kwargs):
        return {
            "immediate": None,
            "spec": SimpleNamespace(name=request.name, risk_level="LOW"),
            "status": "ok",
            "request": request,
        }

    async def run_prepared(session, tenant_id, *, prepared, **_kwargs):
        name = prepared["request"].name
        await asyncio.sleep(delays[name])
        return {"status": "ok", "result": {"summary": {"name": name}}}

    async def record(session, tenant_id, *, prepared, outcome, **_kwargs):
        return {"name": prepared["request"].name, **outcome}

    async def fake_bind(session, tenant_id):
        return None

    monkeypatch.setattr("app.core.db.bind_tenant", fake_bind)
    runner._prepare_tool_call = prepare
    runner._run_prepared_tool_call = run_prepared
    runner._record_tool_call = record

    emitted: list[tuple[float, str]] = []
    began = time.perf_counter()

    async def on_tool_result(outcome):
        emitted.append((time.perf_counter() - began, outcome["name"]))

    # A session bound to an engine enables the parallel path.
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine("postgresql+asyncpg://u:p@localhost/db")
    session = SimpleNamespace(bind=engine)
    requests = [
        SimpleNamespace(name="slow"),
        SimpleNamespace(name="fast"),
    ]
    # _plain_read imports tool policy helpers; names unknown to the registry
    # have no mutating verb / money action, so they read as plain LOW reads.
    outcomes = await runner._execute_tool_round(
        session,
        uuid.uuid4(),
        run=SimpleNamespace(id=uuid.uuid4()),
        agent=None,
        agent_tools=[],
        requests=requests,
        parallel=True,
        on_tool_result=on_tool_result,
    )
    total = time.perf_counter() - began
    print(
        f"parallel total={total * 1000:.0f}ms emitted={[(round(t * 1000), n) for t, n in emitted]}"
    )
    # Fast emitted first, long before the slow sibling finished...
    assert [name for _, name in emitted] == ["fast", "slow"]
    assert emitted[0][0] < 0.15 < total
    # ...while the model still reads outcomes in request order.
    assert [o["name"] for o in outcomes] == ["slow", "fast"]
    await engine.dispose()


async def test_serial_round_emits_each_outcome_and_survives_sink_failure():
    runner = AgentRunner.__new__(AgentRunner)

    async def prepare(session, tenant_id, *, request, **_kwargs):
        return {"immediate": None, "spec": None, "status": "ok", "request": request}

    async def run_prepared(session, tenant_id, *, prepared, **_kwargs):
        return {"status": "ok", "result": {"summary": {}}}

    async def record(session, tenant_id, *, prepared, outcome, **_kwargs):
        return {"name": prepared["request"].name, **outcome}

    runner._prepare_tool_call = prepare
    runner._run_prepared_tool_call = run_prepared
    runner._record_tool_call = record

    async def broken_sink(outcome):
        raise RuntimeError("voice socket gone")

    outcomes = await runner._execute_tool_round(
        SimpleNamespace(bind=None),
        uuid.uuid4(),
        run=SimpleNamespace(id=uuid.uuid4()),
        agent=None,
        agent_tools=[],
        requests=[SimpleNamespace(name="a"), SimpleNamespace(name="b")],
        parallel=False,
        on_tool_result=broken_sink,
    )
    assert [o["name"] for o in outcomes] == ["a", "b"]
