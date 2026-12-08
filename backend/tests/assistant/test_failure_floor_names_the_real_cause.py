"""F-04.1 — when the model cannot answer, the owner is told the real cause.

The old floor had two sentences only (an injection attempt, another shop's data). Every other
failure — the run ran out of wall clock, the draft would not ground, the reply came back empty —
fell through to `safe_response`, which either printed a findings summary that reads like a real
answer or said «محتاجين فترة أطول أو بيانات إضافية». Both blame the shop's data for a fault on
our side, and the second one is a canned line the owner has explicitly banned.

These tests read the floor directly: each technical reason must name itself, must offer the next
step, and must never carry the "we need a longer period" line.
"""

from __future__ import annotations

import pytest

from app.modules.ai.agents.sales_intelligence.response import (
    FALLBACK_IF_THE_MODEL_FAILS,
    failure_floor,
    safe_response,
)
from app.modules.analytics.contracts import Finding, Relationship

BANNED = "محتاجين فترة أطول"


def _finding(statement: str = "المبيعات المسلَّمة نزلت 1,400 ج.م عن الفترة اللي قبلها.") -> Finding:
    return Finding(
        statement=statement,
        type="DERIVED",
        relationship=Relationship.OBSERVED,
        evidence_refs=["ev-1"],
        materiality=1.0,
        confidence="HIGH",
    )


@pytest.mark.parametrize(
    "reason",
    ["wall_time_exhausted", "grounding_failed", "si_response_invalid", "unknown_agent_kind"],
)
def test_each_technical_failure_names_itself_and_never_blames_the_data(reason: str) -> None:
    text = failure_floor(reason, [])

    assert text == FALLBACK_IF_THE_MODEL_FAILS[reason]
    assert BANNED not in text
    assert "بياناتك" in text or "عندنا" in text  # it says whose fault it is
    assert len(text.split()) > 8  # a sentence the owner can act on, not a shrug


def test_an_empty_reply_with_no_reason_still_gets_a_real_sentence() -> None:
    for reason in (None, "", "something_nobody_named"):
        text = failure_floor(reason, [])

        assert text == FALLBACK_IF_THE_MODEL_FAILS["model_failed"]
        assert BANNED not in text


def test_proven_numbers_follow_the_cause_instead_of_replacing_it() -> None:
    text = failure_floor("wall_time_exhausted", [_finding()])

    cause, _, summary = text.partition("\n\n")
    assert cause == FALLBACK_IF_THE_MODEL_FAILS["wall_time_exhausted"]
    assert summary == safe_response([_finding()], {})
    assert "1,400" in summary


def test_the_held_message_reasons_keep_their_own_words() -> None:
    for reason in ("injection_risk", "cross_tenant_request"):
        assert failure_floor(reason, []) == FALLBACK_IF_THE_MODEL_FAILS[reason]


def test_the_answer_path_uses_the_floor_and_not_the_bare_summary() -> None:
    """The floor is only worth anything if the answer path calls it.

    A unit test on `failure_floor` alone cannot catch the wiring being reverted to
    `safe_response`, so this reads the two failure branches of the agent itself.
    """
    import inspect

    from app.modules.ai.agents.sales_intelligence import agent as agent_module

    source = inspect.getsource(agent_module.run_sales_analysis)
    assert source.count("facts=payloads, currency=merchant_currency") == 2
    assert "safe_response(findings" not in source
