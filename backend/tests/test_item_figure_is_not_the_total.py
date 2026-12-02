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
