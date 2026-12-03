"""«كام فاتورة» is a metric, not a reason to ask the model what to read.

Measured on fihrist.world (run 14459713): «مبيعات آخر 3 أيام كام فاتورة وبكام؟» spent a whole
decision round — 3.66 s and 150 output tokens — only to call ``si_metric`` with the metrics the
question already named, and the answer turn then cost another 5.61 s. The word «فاتورة» is on the
router's needs-the-model list because a NAMED invoice («فاتورة رقم ٥») is a record rather than a
count, so the count phrase is read and cut out before that guard runs.

The declining half matters as much as the routing half: a named invoice, a debt question and a
top-product question must all still go to the model.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.ai.agents.sales_intelligence.router import route

TODAY = date(2026, 12, 3)


def _only(question: str) -> dict:
    routed = route(question, today=TODAY)
    assert routed is not None, f"declined: {question}"
    assert len(routed) == 1
    return routed[0]


@pytest.mark.parametrize(
    ("question", "metric_name", "days"),
    [
        # The live question that paid the extra round: money AND the invoice count, one read.
        ("مبيعات آخر 3 أيام كام فاتورة وبكام؟", "delivered_revenue,orders_placed", 3),
        ("مبيعات آخر 7 أيام وعدد الفواتير", "delivered_revenue,orders_placed", 7),
        # The count on its own is one metric and no second word.
        ("كام فاتورة النهاردة؟", "orders_placed", 1),
        ("عدد الفواتير آخر 14 يوم", "orders_placed", 14),
        ("how many orders this month", "orders_placed", 3),
    ],
)
def test_a_count_ask_routes_with_the_metric_beside_it(
    question: str, metric_name: str, days: int
) -> None:
    call = _only(question)
    assert call["name"] == "si_metric"
    assert call["arguments"]["metric_name"] == metric_name
    assert call["arguments"]["days"] == days


@pytest.mark.parametrize(
    "question",
    [
        # A NAMED invoice is a record, not a count: the router must not answer it with a metric.
        "فاتورة رقم 5 اتباعت امتى؟",
        # No metric named, no route.
        "كام فاتورة في آخر 3 أيام؟".replace("كام فاتورة", "امتى اتعملت"),
    ],
)
def test_a_named_invoice_still_needs_the_model(question: str) -> None:
    assert route(question, today=TODAY) is None


def test_a_debt_question_is_not_hijacked_by_the_count_word() -> None:
    """«كام فاتورة» must not turn a customer-debt question into a sales read."""
    assert route("مديونية العملاء ومبيعات النهاردة كام فاتورة", today=TODAY) is None
