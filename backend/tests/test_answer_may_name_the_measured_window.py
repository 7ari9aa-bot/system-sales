"""The answer may state the period the tools measured; it may not invent a day count.

القياس الحي على 9edff266: «كام مبيعات النهاردة؟» اتكتب فيه «آخر 30 يوم» — نفس النافذة اللي
الأداة قاستها — وبوابة الأرقام رفضته مرتين بـfree number in answer: 30، فالمالك شاف نص
الرفض بدل الإجابة. الرقم ده قياس وقت من الأداة نفسها (tools.py:254 «window»: «30d») مش
ادّعاء بيانات، فبيتسمح بيه؛ وأي عدد تاني جنب كلمة يوم لسه مرفوض.
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.response import (
    validate_answer,
    window_days_from_evidence,
)

FACTS = {
    "facts": [
        {
            "metric": "delivered_revenue",
            "value": "0",
            "window": "30d",
            "period_start": "2026-11-02T00:00:00+00:00",
            "period_end": "2026-12-02T00:00:00+00:00",
        }
    ]
}


def test_the_measured_window_is_read_from_the_facts():
    assert window_days_from_evidence(FACTS) == {"30"}
    assert window_days_from_evidence({"nested": [{"window": "7d"}]}) == {"7"}
    assert window_days_from_evidence({}) == set()


def test_the_answer_may_name_the_window_it_measured():
    problems = validate_answer(
        "مفيش مبيعات مسجلة في آخر 30 يوم، والرقم صفر.",
        {"0"},
        [],
        window_days=window_days_from_evidence(FACTS),
    )
    assert problems == []


def test_a_day_count_the_tools_did_not_measure_is_still_rejected():
    problems = validate_answer(
        "مفيش مبيعات في آخر 45 يوم.",
        {"0"},
        [],
        window_days=window_days_from_evidence(FACTS),
    )
    assert problems == ["free number in answer: 45"]


def test_without_the_window_evidence_the_old_behaviour_stands():
    """No measured window → no allowance: the gate does not open on a guess."""
    problems = validate_answer("مفيش مبيعات في آخر 30 يوم.", {"0"}, [])
    assert problems == ["free number in answer: 30"]
