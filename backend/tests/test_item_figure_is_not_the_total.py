"""رقم صنف واحد ما يتقالش كإجمالي المحل.

القياس الحي (تدقيق الأرقام، 2026-12-02): الرد قال «0 قطعة» وبعده «كل صنف عليه 40 قطعة»
والأرضية 200 قطعة (196 متاح). الـ40 موجود في الحقائق — رصيد صنف واحد — فبوابة الأرقام
قبلته لأنها بتتأكد إن الرقم **موجود** مش إنه **صح**.

الحقائق نفسها شايلة الفرق: الرقم اللي على صنف واحد ليه `filters` فيها sku/title،
والإجمالي المقاس `filters` فاضية. الحارس بيبني المجموعتين من الحقائق، وبيرفض أي جملة
فيها كلمة إجمالي (إجمالي/كل صنف/مجموع/الكلي/total) ورقم بيخص صنفًا واحدًا — وسايب
الإجمالي المقاس يعدي.
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.response import (
    stock_scope_totals,
    stock_total_contradiction,
    allowed_numbers_from_facts,
    item_figure_stated_as_total,
    item_only_numbers,
    validate_answer,
)

EVIDENCE = {
    "facts": [
        {"id": "stock_total_available", "value": "200", "filters": {}},
        {"id": "stock_total_on_hand", "value": "196", "filters": {}},
        {"id": "stock_available", "value": "40", "filters": {"sku": "TS-1", "title": "تيشيرت"}},
        {"id": "stock_available", "value": "39", "filters": {"sku": "CAP-1", "title": "كاب"}},
    ]
}


def test_an_item_figure_is_not_the_total():
    item_only = item_only_numbers(EVIDENCE)
    assert item_only == {"40", "39"}, "أرقام الأصناف بس هي اللي المفروض تتحجز"


def test_a_measured_total_is_never_flagged():
    item_only = item_only_numbers(EVIDENCE)
    assert item_figure_stated_as_total("إجمالي المخزون 200 قطعة والمتاح 196.", item_only) == []


def test_the_production_lie_is_caught():
    """«كل صنف عليه 40» والإجمالي المقاس 200 — دي الجملة اللي عدّت قبل كده."""
    item_only = item_only_numbers(EVIDENCE)
    problems = item_figure_stated_as_total("مفيش أصناف قربت تخلص: كل صنف عليه 40 قطعة.", item_only)
    assert problems == ["one item's figure stated as the shop total: 40"]


def test_the_same_figure_is_fine_without_a_total_claim():
    """«تيشيرت فيه 40» معلومة صح: الرقم بيخص صنفه وبيقول كده."""
    item_only = item_only_numbers(EVIDENCE)
    assert item_figure_stated_as_total("تيشيرت TS-1 فيه 40 قطعة متاحة.", item_only) == []


def test_the_gate_refuses_it_end_to_end():
    allowed = allowed_numbers_from_facts(EVIDENCE)
    problems = validate_answer(
        "كل صنف عليه 40 قطعة، والإجمالي 200.",
        allowed,
        [],
        item_only=item_only_numbers(EVIDENCE),
    )
    assert "one item's figure stated as the shop total: 40" in problems


def test_the_gate_still_passes_a_true_total():
    allowed = allowed_numbers_from_facts(EVIDENCE)
    problems = validate_answer(
        "إجمالي المخزون 200 قطعة، المتاح 196.",
        allowed,
        [],
        item_only=item_only_numbers(EVIDENCE),
    )
    assert problems == []


def test_facts_without_filters_scope_nothing():
    """كل الحقائق إجماليات: مفيش مجموعة صنف، فالحارس ما بيمسكش حاجة (صفر إيجابية كاذبة)."""
    only_totals = {"facts": [{"id": "x", "value": "40", "filters": {}}]}
    assert item_only_numbers(only_totals) == set()
    assert item_figure_stated_as_total("إجمالي 40", item_only_numbers(only_totals)) == []


def test_every_rewrite_is_checked_with_the_same_scope():
    """إعادة الكتابة مسودة زي أي مسودة، ولازم تعدي على نفس الحارس.

    القياس الحي (ba9470a3): المسودة الأولى «كل صنف منه 40 قطعة» اترفضت، وإعادة الكتابة
    كررتها لأن نداء التحقق جوه coverage.py مكانش بيبعت نطاق الصنف — فالرفض كلّف نداء
    موديل زيادة ورد برقم صنف كإجمالي. الحارس ده بيقرا المصدر ويثبت إن النداءين (إعادة
    الكتابة وتغطية الفجوات) بيمرّروا النطاق.
    """
    import inspect

    from app.modules.ai.agents.sales_intelligence import coverage

    source = inspect.getsource(coverage)
    calls = source.count("item_only=item_only_numbers(evidence)")
    assert calls == 2, f"expected both validate_answer calls to pass the scope, found {calls}"


# ---------------------------------------------------------------------------
# A claimed TOTAL must match a measured total (F-10)
# ---------------------------------------------------------------------------

STOCK_EVIDENCE = {
    "facts": [
        {"id": "stock_tracked_variants", "value": "5", "filters": {}},
        {"id": "stock_total_on_hand", "value": "200", "filters": {}},
        {"id": "stock_total_available", "value": "195", "filters": {}},
        {"id": "delivered_revenue", "value": "0", "filters": {}},
        *[
            {"id": "stock_available", "value": "40", "filters": {"sku": f"S{i}", "title": "صنف"}}
            for i in range(5)
        ],
    ]
}


def test_the_live_contradiction_is_refused():
    """الرد الحقيقي: «عدد القطع الإجمالي وقيمتها ظاهرين 0» والأرضية 200/195."""
    totals = stock_scope_totals(STOCK_EVIDENCE)
    assert totals == {"200", "195"}
    problems = stock_total_contradiction(
        "بس عدد القطع الإجمالي وقيمتها ظاهرين 0، يعني الكميات مش مدخلة.", totals
    )
    assert problems, "إجمالي مخالف للأرضية لازم يترفض"
    assert "0" in problems[0]


def test_the_measured_total_passes():
    totals = stock_scope_totals(STOCK_EVIDENCE)
    assert stock_total_contradiction("عندك إجمالي 200 قطعة في المخزون.", totals) == []
    assert stock_total_contradiction("المتاح للبيع 195 قطعة.", totals) == []


def test_a_true_per_item_sentence_is_not_a_total_claim():
    totals = stock_scope_totals(STOCK_EVIDENCE)
    assert stock_total_contradiction("عندك 5 أصناف، كل صنف منه 40 قطعة.", totals) == []


def test_without_a_stock_read_the_guard_stays_silent():
    assert stock_scope_totals({"facts": [{"id": "delivered_revenue", "value": "0"}]}) == set()
    assert stock_total_contradiction("إجمالي المبيعات 0 جنيه", set()) == []


def test_the_gate_reports_the_contradiction_through_validate_answer():
    problems = validate_answer(
        "بس عدد القطع الإجمالي وقيمتها ظاهرين 0.",
        {"0", "200", "195", "5", "40"},
        [],
        stock_totals=stock_scope_totals(STOCK_EVIDENCE),
    )
    assert any("stock total" in p for p in problems), problems


def test_the_fact_shape_on_production_is_read():
    """الحقائق بتحمل المقياس في "metric" والـid برقم عشوائي — الحارس لازم يقرا الشكل الحقيقي."""
    live_shape = {
        "facts": [
            {
                "id": "stock_total_on_hand_a286e947",
                "metric": "stock_total_on_hand",
                "value": "200",
                "filters": {},
            },
            {
                "id": "stock_total_available_ff784c88",
                "metric": "stock_total_available",
                "value": "195",
                "filters": {},
            },
        ]
    }
    assert stock_scope_totals(live_shape) == {"200", "195"}
    assert stock_total_contradiction("الإجمالي المسجّل عندك في المخزون 0 قطعة.", {"200", "195"})


def test_every_rewrite_is_checked_for_a_stock_total_too():
    import inspect

    from app.modules.ai.agents.sales_intelligence import coverage

    source = inspect.getsource(coverage)
    assert source.count("stock_totals=stock_scope_totals(evidence)") == 2
