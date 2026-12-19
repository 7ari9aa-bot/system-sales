"""Direct answers stream from the tool round; preambles never speak.

Production 2026-12-19 (PR #428 live): a spoken turn's brain took
7,169 ms while the model took 3,381 ms, first audio landed at
7,403 ms, and exactly one sentence streamed — at turn end. The
spoken round cap is one tool round, a direct answer is written in
that round, and on_delta rode only the final tools-off round a
direct answer never reaches. These tests pin the gate that lets
the tool round's content stream once it is provably the answer.
"""

from __future__ import annotations

from app.modules.ai.runtime import _ToolRoundDeltaGate


def _gate():
    sent: list[str] = []

    async def on_delta(text: str) -> None:
        sent.append(text)

    return _ToolRoundDeltaGate(on_delta), sent


async def test_first_complete_sentence_releases_before_round_ends():
    gate, sent = _gate()
    await gate.delta("مبيعات النهاردة ")
    assert sent == []  # not yet provably a sentence
    await gate.delta("ألف جنيه. ")
    assert sent == ["مبيعات النهاردة ألف جنيه. "]
    await gate.delta("والباقي")
    assert sent[-1] == "والباقي"  # released: deltas pass through


async def test_tool_call_start_drops_buffered_preamble_unspoken():
    gate, sent = _gate()
    await gate.delta("لحظة واحدة")
    await gate.tool_call_started()
    await gate.delta(" أراجع الأرقام. ")
    assert sent == []


async def test_tool_call_after_release_mutes_the_rest_of_the_round():
    gate, sent = _gate()
    await gate.delta("الإجابة الأولى كاملة. ")
    assert len(sent) == 1
    await gate.tool_call_started()
    await gate.delta("نص إضافي قبل الأداة. ")
    assert len(sent) == 1


async def test_decimal_point_is_not_a_sentence_boundary():
    gate, sent = _gate()
    await gate.delta("النسبة 3.5")
    assert sent == []


async def test_long_clause_at_arabic_comma_releases():
    gate, sent = _gate()
    await gate.delta("مبيعات اليوم وصلت إلى ألف ومئتي جنيه،")
    assert sent == []  # clause not long enough yet / no tail
    await gate.delta(" وهي أعلى من أمس")
    assert len(sent) == 1


async def test_reset_lets_a_retry_write_a_fresh_round():
    gate, sent = _gate()
    await gate.delta("مسودة")
    await gate.tool_call_started()
    gate.reset()
    await gate.delta("إجابة المحاولة الثانية. ")
    assert sent == ["إجابة المحاولة الثانية. "]
