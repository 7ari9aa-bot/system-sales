"""إعادة الكتابة لازم تعرف الفترة اللي اتقاست فعلًا.

القياس الحي على 386e55bd: «كام مبيعات النهاردة؟» و«كام صنف عندي في المخزون؟» رجعوا نص
الفشل «الرد اللي كتبته ما عدّاش مراجعة الأرقام»، واللوج قال السبب بالحرف
`free number in answer: 30` و`26` — النموذج كتب فترة ما اتقاستش (أداة النهاردة بترجع
1d) وهو مش عارف غير إن الرقم مرفوض، مش إن النافذة المقاسة يوم واحد.
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.coverage import (
    build_rejection_instruction,
    measured_windows,
    rewrite_output_budget,
)

EVIDENCE = {
    "facts": [
        {"id": "delivered_revenue", "value": "0", "window": "1d"},
        {"id": "orders_placed", "value": "0", "window": "1d"},
        {"id": "stock_available", "value": "40", "window": "1d", "filters": {"sku": "TS-1"}},
    ]
}


def test_the_windows_come_from_the_facts():
    assert measured_windows(EVIDENCE) == ["1d"]


def test_a_rejection_without_facts_names_no_window():
    assert measured_windows({}) == []
    assert "الفترة" not in build_rejection_instruction(["30"], ["1", "0"])


def test_the_rewrite_is_told_the_window_it_may_state():
    instruction = build_rejection_instruction(["30"], ["1", "0"], measured_windows(EVIDENCE))
    assert "30" in instruction
    assert "الفترة اللي اتقاست فعلًا: 1d" in instruction
    assert "أي رقم فترة غير كده مرفوض" in instruction


def test_every_window_is_listed_once():
    evidence = {
        "facts": [
            {"window": "1d"},
            {"window": "1d"},
            {"window": "30d"},
            {"window": None},
            {"no_window": True},
        ]
    }
    assert measured_windows(evidence) == ["1d", "30d"]


def test_the_call_site_passes_the_windows():
    """دالة صح بلا مستدعي = صفر فايدة: النداء نفسه لازم يبعت الفترة المقاسة."""
    import inspect

    from app.modules.ai.agents.sales_intelligence import coverage

    source = inspect.getsource(coverage)
    assert "measured_windows(evidence)" in source


def test_a_rewrite_survives_an_agent_with_no_output_cap():
    """قمة الـagent اختيارية؛ غيابها كان بيسقّط إعادة الكتابة كلها (TypeError) ويرجّع نص فشل."""
    assert rewrite_output_budget("جملة قصيرة", None) >= 160
    long_draft = "كلمة " * 400
    assert rewrite_output_budget(long_draft, None) == int(400 * 1.6) + 120
    assert rewrite_output_budget(long_draft, 500) == 500
