"""Voice streaming scenarios: a finished part reaches the model at once.

HAMED (2026-12-11): «النتيجة ترجع لحظيا... الي يخلص او الي يطلع يروح علي
طول» — and no final number before its part arrives. Each scenario measures
first-part latency against total turn latency with a fake provider/runner,
so the numbers are the mechanism's, not a live model's.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.modules.voice.application.client_delegation import (
    PARTIAL_FAILURE_NOTE,
    ClientDelegationService,
    _partial_frame,
)

SESSION = "live_stream"


class _Provider:
    def __init__(self, *, fail_commentary: bool = False) -> None:
        self.frames: list[tuple[float, str, str]] = []
        self.fail_commentary = fail_commentary
        self.began = time.perf_counter()

    async def append_thinking(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append((time.perf_counter() - self.began, "thinking", content))
        return "e"

    async def append_commentary(self, session_id, *, delegation_id, content, event_id=None):
        if self.fail_commentary and "جزء من الإجابة" in content:
            raise RuntimeError("socket gone")
        self.frames.append((time.perf_counter() - self.began, "commentary", content))
        return "e"


def _created(delegation_id="item_1"):
    return {
        "type": "session.delegation.created",
        "delegation": {"id": delegation_id, "target": "client"},
    }


def _ok(name, summary):
    return {"name": name, "status": "ok", "result": {"summary": summary}}


async def _run(provider, runner, transcript="كام؟"):
    service = ClientDelegationService(provider, runner)
    began = time.perf_counter()
    outcome = await service.on_event(SESSION, _created(), transcript=transcript)
    total = time.perf_counter() - began
    spoken = [f for f in provider.frames if f[1] == "commentary"]
    print(
        f"scenario total={total * 1000:.0f}ms "
        f"first_spoken={spoken[0][0] * 1000:.0f}ms frames={len(provider.frames)} "
        f"timing={service.last_timing}"
    )
    return service, outcome, total, spoken


async def test_fast_part_speaks_before_slow_part_finishes():
    """Parallel reads: white lands at ~20ms, beige at ~300ms, answer after."""
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        async def fast():
            await asyncio.sleep(0.02)
            await on_partial(_ok("si_inventory", {"color": "أبيض", "available": 17}))

        async def slow():
            await asyncio.sleep(0.30)
            await on_partial(_ok("si_inventory", {"color": "بيج", "available": 18}))

        await asyncio.gather(fast(), slow())
        await asyncio.sleep(0.05)
        return "الأبيض 17 والبيج 18، الإجمالي 35"

    service, outcome, total, spoken = await _run(provider, runner)
    assert outcome == "answered"
    assert total >= 0.35
    # First spoken part long before the turn ends — the whole point.
    assert spoken[0][0] < 0.15
    assert "17" in spoken[0][2] and "الرد الكامل" in spoken[0][2]  # framed: part, not whole
    assert "18" in spoken[1][2]
    # Closing frame completes without repeating.
    assert "متكررش" in spoken[-1][2] and "35" in spoken[-1][2]
    assert service.last_timing["spoken_partials"] == 2
    assert service.last_timing["first_partial_ms"] < service.last_timing["total_ms"]


async def test_single_tool_question_streams_then_completes():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await asyncio.sleep(0.02)
        await on_partial(_ok("si_sales", {"net": 450, "period": "الشهر"}))
        await asyncio.sleep(0.10)
        return "صافي مبيعات الشهر 450 جنيه"

    _, outcome, total, spoken = await _run(provider, runner)
    assert outcome == "answered" and spoken[0][0] < total / 2


async def test_no_tools_no_partials_final_only():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        return "أهلاً بيك"

    service, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "answered"
    assert [f[1] for f in provider.frames] == ["thinking", "commentary"]  # ack, then final
    assert spoken[0][2] == "أهلاً بيك"
    assert service.last_timing["partials"] == 0


async def test_tool_error_is_thinking_never_spoken_figure():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await on_partial({"name": "si_inventory", "status": "error", "result": {"x": 999}})
        return "مش لاقي المنتج ده"

    _, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "answered"
    assert all("999" not in f[2] for f in spoken)
    assert any(f[1] == "thinking" and "error" in f[2] for f in provider.frames)


async def test_awaiting_approval_is_not_spoken_as_done():
    kind, _ = _partial_frame({"name": "si_write", "status": "awaiting_approval", "result": {}})
    assert kind == "thinking"


async def test_oversized_result_waits_for_synthesis():
    provider = _Provider()
    big = {"entries": [{"name": f"منتج {i}", "qty": i} for i in range(200)]}

    async def runner(transcript, key, *, on_partial=None):
        await on_partial(_ok("si_inventory", big))
        return "عندك أصناف كتير، أهمها كذا"

    _, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "answered"
    assert len(spoken) == 1  # final only


async def test_duplicate_partial_spoken_once():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await on_partial(_ok("si_inventory", {"available": 17}))
        await on_partial(_ok("si_inventory", {"available": 17}))
        return "المتاح 17"

    service, _, _, spoken = await _run(provider, runner)
    assert service.last_timing["spoken_partials"] == 1
    assert len(spoken) == 2


async def test_partial_send_failure_never_costs_the_answer():
    """The runtime swallows carrier failures; here the sink raising must not
    be required for the final answer path to exist — simulate the runtime's
    guard by catching in the runner the way _emit does."""
    provider = _Provider(fail_commentary=True)

    async def runner(transcript, key, *, on_partial=None):
        try:
            await on_partial(_ok("si_inventory", {"available": 17}))
        except Exception:
            pass
        return "المتاح 17"

    _, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "answered"
    assert "17" in spoken[-1][2]


async def test_failure_after_partial_still_speaks_failure_note():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await on_partial(_ok("si_inventory", {"available": 17}))
        raise RuntimeError("provider down")

    _, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "failed"
    # A measured part was already spoken: the note must not claim there
    # is no reliable answer at all.
    assert spoken[-1][2] == PARTIAL_FAILURE_NOTE


async def test_empty_answer_after_partial_is_failure_note():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await on_partial(_ok("si_inventory", {"available": 17}))
        return "   "

    _, outcome, _, spoken = await _run(provider, runner)
    assert outcome == "failed" and spoken[-1][2] == PARTIAL_FAILURE_NOTE


async def test_serial_parts_arrive_in_completion_order():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        for value in (1, 2, 3):
            await asyncio.sleep(0.01)
            await on_partial(_ok("si_x", {"value": value}))
        return "خلصت"

    _, _, _, spoken = await _run(provider, runner)
    assert [f'"value": {v}' in spoken[i][2] for i, v in enumerate((1, 2, 3))] == [True] * 3


@pytest.mark.parametrize(
    "outcome",
    [
        {"name": "t", "status": "ok", "result": None},
        {"name": "t", "status": "denied", "result": {"secret": 1}},
        {"name": "t", "status": "ok", "result": {"summary": {"a": 1}}},
    ],
)
def test_partial_frame_shapes(outcome):
    frame = _partial_frame(outcome)
    assert frame is not None
    if outcome["status"] != "ok" or not outcome["result"]:
        assert frame[0] == "thinking"
    else:
        assert frame[0] == "commentary"
