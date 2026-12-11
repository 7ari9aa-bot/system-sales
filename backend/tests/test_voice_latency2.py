"""Voice latency round 2 + supplier period root (2026-12-11).

Supplier: the registry default period ("30d") was injected as an
instruction, so the model passed days=30 on questions naming no
period and the all-recorded purchase reads never ran. Only a period
the shop chose may be instructed, and never for supplier records.

Latency: a speculative refresh used to discard the fresh preparation
and the delegation then awaited the whole rebuild unbounded — first
useful speech parked behind the warm's tail. Fresh value now serves
immediately (stale-while-revalidate) and a cold get waits bounded.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from app.modules.ai.agents.sales_intelligence.agent import _default_period_hint
from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT
from app.modules.ai.agents.sales_intelligence.tools import PurchasingArgs
from app.modules.voice.application.prefetch import VoicePrefetch


def test_unchosen_default_period_is_never_instructed():
    setting = SimpleNamespace(value="30d", is_default=True)
    assert _default_period_hint(setting) is None


def test_chosen_period_scopes_to_reporting_not_suppliers():
    hint = _default_period_hint(SimpleNamespace(value="7d", is_default=False))
    assert hint is not None and "7d" in hint
    assert "never applies to supplier" in hint
    assert "omit days" in hint


def test_supplier_no_period_semantics_are_stated_to_the_model():
    assert "omit days on si_purchasing" in SI_SYSTEM_PROMPT
    schema = PurchasingArgs.model_json_schema()
    assert "never assume 30" in schema["properties"]["days"]["description"]
    assert PurchasingArgs(view="purchases", query="المتحدة").days is None


async def test_refresh_never_parks_delegation_behind_rebuild():
    calls = 0

    async def prepare():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05 if calls == 1 else 0.60)
        return calls

    prefetch = VoicePrefetch(prepare)
    await prefetch.warm()
    assert await prefetch.get() == 1
    # Speech starts: refresh runs, fresh value still serves instantly.
    assert prefetch.speculate("اشترينا من المتحدة بكام") is True
    began = time.perf_counter()
    assert await prefetch.get() == 1
    assert (time.perf_counter() - began) * 1000 < 100


async def test_cold_get_waits_bounded_not_unbounded():
    async def prepare():
        await asyncio.sleep(1.0)
        return "ctx"

    prefetch = VoicePrefetch(prepare)
    prefetch.warm()
    began = time.perf_counter()
    assert await prefetch.get(wait_seconds=0.05) is None
    assert (time.perf_counter() - began) * 1000 < 400
    assert prefetch.counts["misses"] == 1


async def test_failed_refresh_keeps_fresh_value():
    calls = 0

    async def prepare():
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("boom")
        return "ctx"

    prefetch = VoicePrefetch(prepare)
    await prefetch.warm()
    assert prefetch.speculate("كام قطعة متاحة من القميص") is True
    await asyncio.sleep(0.05)
    assert await prefetch.get() == "ctx"
