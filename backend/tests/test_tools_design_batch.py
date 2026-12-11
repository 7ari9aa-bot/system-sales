"""Tools-design batch: strict schemas, deduped parallel reads, cached registry.

Research: assistant-tools-design-20261211-1547 — strict schema with
additionalProperties:false, batch/dedupe identical reads, bounded parallel
fan-out, cache static definitions, never cache decision-critical numbers.
"""

from __future__ import annotations

import asyncio
import time
import uuid

import pytest
from pydantic import ValidationError

from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.providers import ToolCallRequest
from app.modules.ai.runtime import AgentRunner
from app.modules.ai.tools import TOOLS, tool_to_openai_schema

SI_TOOLS = sorted(name for name in TOOLS if name.startswith("si_"))


def test_every_assistant_tool_schema_is_strict() -> None:
    assert len(SI_TOOLS) >= 17
    for name in SI_TOOLS:
        schema = tool_to_openai_schema(TOOLS[name])["function"]["parameters"]
        assert schema.get("additionalProperties") is False, name


def test_assistant_tool_rejects_undeclared_argument() -> None:
    spec = TOOLS["si_inventory"]
    with pytest.raises(ValidationError):
        spec.args_schema(view="stock", tenant_id=str(uuid.uuid4()))


def test_money_metrics_cached() -> None:
    first = si_tools._money_metrics()
    assert first is si_tools._money_metrics()
    assert first  # registry has money metrics


async def test_identical_calls_in_round_execute_once() -> None:
    runtime = AgentRunner.__new__(AgentRunner)
    calls = 0

    async def fake_round(session, tenant_id, **kwargs):
        nonlocal calls
        calls += len(kwargs["requests"])
        await asyncio.sleep(0.05)
        return [{"status": "ok", "result": {"n": i}} for i, _ in enumerate(kwargs["requests"])]

    # Patch the inner execution by monkeypatching prepare/run/record is heavy;
    # instead verify dedupe mapping through the real method with stubbed
    # prepare+run+record.
    async def fake_prepare(session, tenant_id, **kwargs):
        return {"immediate": None, "spec": None, "status": "ok", "request": kwargs["request"]}

    async def fake_run(session, tenant_id, **kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"status": "ok", "result": {"name": kwargs["prepared"]["request"].name}}

    async def fake_record(session, tenant_id, **kwargs):
        return kwargs["outcome"]

    runtime._prepare_tool_call = fake_prepare  # type: ignore[method-assign]
    runtime._run_prepared_tool_call = fake_run  # type: ignore[method-assign]
    runtime._record_tool_call = fake_record  # type: ignore[method-assign]

    requests = [
        ToolCallRequest(id="1", name="si_inventory", arguments={"view": "stock", "query": "قميص"}),
        ToolCallRequest(id="2", name="si_inventory", arguments={"query": "قميص", "view": "stock"}),
        ToolCallRequest(id="3", name="si_inventory", arguments={"view": "health"}),
    ]
    started = time.perf_counter()
    outcomes = await runtime._execute_tool_round(
        type("S", (), {"bind": None})(),
        uuid.uuid4(),
        run=None,
        agent=None,
        agent_tools=[],
        requests=requests,
        parallel=False,
    )
    elapsed = time.perf_counter() - started
    assert calls == 2  # duplicate executed once, not twice
    assert len(outcomes) == 3
    assert outcomes[0] == outcomes[1]
    assert elapsed < 0.2
