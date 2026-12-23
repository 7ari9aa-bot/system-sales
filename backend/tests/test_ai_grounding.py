"""Grounding unit tests — ledger facts + numeral tracing (pure logic).

Pins the Arabic-Indic folding (the assistant replies in Arabic), the
substring-match contract, the ISO-date exclusion and its ready-label
workaround, and that failed/denied tool calls never become quotable facts.
"""

from __future__ import annotations

from app.modules.ai.agents.customer.grounding import (
    check_grounding,
    extract_numerals,
)
from app.modules.ai.agents.customer.ledger import facts_from_tool_calls


def test_arabic_indic_digits_fold_before_matching():
    assert extract_numerals("السعر ٢٥ جنيه") == ["25"]
    assert extract_numerals("٥٫٥ كيلو") == ["5.5"]
    # Folding is what makes an Arabic-Indic price traceable at all: ٥٫٥ is the
    # same number as the "5.50" a tool returned.
    assert check_grounding("٥٫٥ كيلو", ["5.50"]) is None
    # P1-10 tightened the match from substring to numeric equality, so rounding
    # DOWN to 25 is no longer grounded by a 25.50 fact. That is the point of
    # the tightening: "25" inside "25.50" used to pass as evidence.
    assert check_grounding("السعر ٢٥ جنيه", ["25.50"]) is not None
    assert check_grounding("السعر ٢٦ جنيه", ["25.50"]) is not None


def test_the_fact_side_folds_arabic_indic_too():
    """Merchant-authored content (store info, knowledge items) is full of
    Arabic-Indic digits while the model almost always writes Western ones —
    matching facts verbatim blocked every grounded reply quoting such text.
    Both sides fold with the same table; invented numerals still fail."""
    fact = "الشحن داخل القاهرة خلال ٣ أيام"
    assert check_grounding("الشحن خلال 3 أيام", [fact]) is None
    assert check_grounding("الشحن خلال ٣ أيام", [fact]) is None
    assert check_grounding("الشحن خلال 7 أيام", [fact]) is not None


def test_substring_matches_both_precisions():
    # The fact "25.50" grounds 25.5 and 25.50; the count "3" grounds "3 قطع".
    assert check_grounding("بـ 25.5 بس", ["25.50"]) is None
    assert check_grounding("3 قطع", ["3", "25.50"]) is None
    # Rounding UP to a number no tool returned is a violation.
    assert check_grounding("بـ 25.6 بس", ["25.50"]) is not None


def test_facts_come_from_ok_results_only():
    calls = [
        {
            "name": "search_catalog",
            "status": "ok",
            "args": {"query": "widget"},
            "result": {"results": [{"price": "25.50", "sku": "BW-1"}]},
        },
        {"name": "get_product_details", "status": "error", "args": {}, "result": {"error": "boom"}},
        {"name": "handover_to_human", "status": "denied", "args": {}, "result": {"error": "x"}},
    ]
    facts = facts_from_tool_calls(calls)
    assert "25.50" in facts and "BW-1" in facts
    # The failed call's error text must never become quotable "data".
    assert "boom" not in facts


def test_tool_args_never_leak_in():
    """Args are never facts for ANY tool — the result is the only source.

    The one exception the ledger used to carry (create_order quantities read
    from args) died with the order tools.
    """
    calls = [
        {
            "name": "search_catalog",
            "status": "ok",
            "args": {"query": "99", "limit": 5},
            "result": {"results": []},
        }
    ]
    facts = facts_from_tool_calls(calls)
    assert "99" not in facts
    assert "5" not in facts


def test_bools_and_nones_are_not_facts():
    calls = [
        {
            "name": "get_product_details",
            "status": "ok",
            "args": {},
            "result": {"is_active": False, "phone": None, "title": "تيشيرت"},
        }
    ]
    facts = facts_from_tool_calls(calls)
    assert "False" not in facts and "None" not in facts
    assert "تيشيرت" in facts


def test_restock_label_grounded_but_iso_date_not():
    """The ISO-date trap: ledger excludes ISO strings, so the tool must
    return a ready Arabic phrase with WESTERN digits — the reply's numeral
    matches the label verbatim (facts are not digit-folded)."""
    from datetime import date

    from app.modules.ai.agents.customer.tools import _restock_label

    label = _restock_label(date(2026, 10, 25), "confirmed")
    assert label == "مؤكد: 25 أكتوبر 2026"
    hedged = _restock_label(date(2026, 10, 25), "expected")
    assert hedged == "متوقع حوالي 25 أكتوبر 2026"

    raw_iso = [
        {
            "name": "search_catalog",
            "status": "ok",
            "args": {},
            "result": {"results": [{"restock_on": "2026-10-25"}]},
        }
    ]
    # The raw ISO string is excluded from facts: "25" is ungrounded.
    assert check_grounding("هيتجدد يوم 25 أكتوبر", facts_from_tool_calls(raw_iso)) is not None

    labelled = [
        {
            "name": "search_catalog",
            "status": "ok",
            "args": {},
            "result": {"results": [{"restock_label": label}]},
        }
    ]
    # The phrased label IS a fact, and grounds the numeral the model writes.
    assert check_grounding("هيتجدد يوم 25 أكتوبر", facts_from_tool_calls(labelled)) is None


def test_no_policy_number_is_pre_approved():
    """A return window is a tenant fact, not a platform constant.

    The ledger used to seed every run with ["14", "30"], so an agent could
    promise a 14-day return to a merchant who published no such policy and
    grounding would wave it through — the number was pre-approved rather than
    retrieved. It is grounded only once the tenant's own knowledge says it.
    """
    empty = [
        {"name": "search_catalog", "status": "ok", "args": {}, "result": {"results": []}},
    ]
    facts = facts_from_tool_calls(empty)
    assert "14" not in facts and "30" not in facts
    assert check_grounding("الاسترجاع خلال 14 يوم", facts) is not None

    retrieved = [
        {
            "name": "search_knowledge",
            "status": "ok",
            "args": {},
            "result": {"results": [{"content": "سياسة الاسترجاع خلال 14 يوم"}]},
        }
    ]
    assert check_grounding("الاسترجاع خلال 14 يوم", facts_from_tool_calls(retrieved)) is None


def test_thousands_separator_is_one_numeral_not_a_split():
    """«1,500 جنيه» against a 1500 fact was blocked as ungrounded "1":
    the separator split the numeral. Grouped forms (Western and
    Arabic-Indic with ٬) are the same value the tool returned; a list
    comma still separates."""
    assert extract_numerals("السعر 1,500 جنيه") == ["1500"]
    assert extract_numerals("١٬٥٠٠ جنيه") == ["1500"]
    assert extract_numerals("500, 3 قطع") == ["500", "3"]
    assert check_grounding("1,500 جنيه", ["1500"]) is None
    assert check_grounding("السعر 1,500 جنيه", ["1500.00"]) is None
    assert check_grounding("السعر ١٬٥٠٠ جنيه", ["1500.00"]) is None
    # Grouping does not invent grounding for a different value.
    assert check_grounding("السعر 1,500 جنيه", ["500.00"]) is not None


def test_price_stock_swap_is_refused_by_kind():
    """Presence is not kind: price 500.00 + stock 3 does not ground
    «متوفر 500 قطعة والسعر 3 جنيه» — each numeral exists, each is
    phrased as the other kind. The honest phrasing still passes."""
    facts = ["500.00", "3"]
    assert check_grounding("متوفر 500 قطعة والسعر 3 جنيه", facts) is not None
    assert check_grounding("متوفر 3 قطع والسعر 500 جنيه", facts) is None
    assert check_grounding("متوفر خمسمية قطعة", facts) is not None
    # Typed evidence from the ledger keys says the same, explicitly.
    from decimal import Decimal

    from app.modules.ai.agents.customer.ledger import typed_facts_from_tool_calls

    calls = [
        {
            "name": "search_catalog",
            "status": "ok",
            "args": {},
            "result": {
                "total_matches": 1,
                "results": [{"price": "500.00", "available_quantity": 3}],
            },
        }
    ]
    typed = typed_facts_from_tool_calls(calls)
    assert typed["price"] == {Decimal("500.00")}
    assert typed["stock"] == {Decimal("3")}
    assert typed["discount"] == set()
    assert check_grounding("متوفر 500 قطعة والسعر 3 جنيه", facts, typed=typed) is not None
    assert check_grounding("السعر 500 جنيه ومتوفر 3 قطع", facts, typed=typed) is None
    # A size is not a stock claim, a duration is not a price claim.
    assert check_grounding("مقاس 42 متوفر والسعر 500 جنيه", ["42", "500.00"]) is None
    assert check_grounding("الشحن خلال 3 أيام", ["3"]) is None


def test_discount_claim_cannot_borrow_the_stock_count():
    """«خصم 3%» against price/stock facts: the 3 is the stock count,
    not a discount. A real discount fact (typed, or phrased in the
    fact text) grounds it; a lone fact may be the discount itself."""
    from decimal import Decimal

    assert check_grounding("خصم 3%", ["500", "3"]) is not None
    assert check_grounding("خصم 3%", ["500.00", "3"]) is not None
    typed = {"price": {Decimal("500")}, "stock": {Decimal("3")}, "discount": set()}
    assert check_grounding("خصم 3%", ["500.00", "3"], typed=typed) is not None
    typed["discount"] = {Decimal("20")}
    assert check_grounding("خصم 20% والسعر 500 جنيه", ["500.00", "20"], typed=typed) is None
    assert check_grounding("خصم 3%", ["500.00", "20"], typed=typed) is not None
    # Discount phrased in merchant fact text is its own evidence.
    assert check_grounding("خصم 20% النهاردة", ["عرض خصم 20% على التيشيرت"]) is None
    # Single-fact discount stays legal (the «25% off» shape).
    assert check_grounding("خصم 25%", ["25"]) is None
