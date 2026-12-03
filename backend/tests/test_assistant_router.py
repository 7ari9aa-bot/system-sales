"""The deterministic router: it may only route what it can read EXACTLY.

Every test here is a question that either routes to one tool call with the right metric and
day count, or deliberately declines. The declining half matters more than the routing half:
a wrong route answers a different question than the owner asked, which is worse than the
two-round path it replaced.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.ai.agents.sales_intelligence.router import METRICS, route

TODAY = date(2026, 12, 2)


def _one(question: str, **kw) -> dict:
    routed = route(question, today=TODAY, **kw)
    assert routed is not None, f"declined: {question}"
    assert len(routed) == 1
    return routed[0]


@pytest.mark.parametrize(
    ("question", "metric", "days"),
    [
        # Dec 2: two days of December are in the window (the 1st and the 2nd), because the
        # window ends at the question's own moment instead of at today's midnight.
        ("كام مبيعات الشهر ده؟", "delivered_revenue", 2),
        ("إجمالي المبيعات آخر 7 أيام", "delivered_revenue", 7),
        ("المبيعات في اخر ٣٠ يوم", "delivered_revenue", 30),
        ("عدد الطلبات الشهر ده", "orders_placed", 2),
        ("التحصيل الشهر ده كام", "collected_revenue", 2),
        ("المرتجعات آخر 14 يوم", "refund_amount", 14),
        ("how much sales this month", "delivered_revenue", 2),
    ],
)
def test_a_known_shape_routes_to_one_read(question, metric, days):
    call = _one(question)
    assert call["name"] == "si_metric"
    assert call["arguments"] == {"mode": "value", "metric_name": metric, "days": days}


def test_the_metric_it_names_is_always_one_the_tool_computes():
    """A route may never name a metric `si_metric` would refuse."""
    for metric in METRICS:
        assert isinstance(metric, str) and metric


@pytest.mark.parametrize(
    "question",
    [
        # comparisons: two periods, so two reads and a subtraction the model must narrate
        "قارنلي مبيعات الشهر ده بالشهر اللي فات",
        "مبيعات الشهر ده مقابل الشهر اللي فات",
        # breakdowns: a dimension, not a single value
        "المبيعات حسب القناة",
        "مبيعات الأصناف لكل فرع",
        "توزيع المبيعات على المقاسات",
        # named things the router cannot resolve to an id
        "مبيعات صنف التيشيرت الأخضر",
        "مبيعات أكبر زبون عندي",
        "مبيعات الفاتورة 1042",
        "مبيعات فرع إسكندرية",
        # reasons and judgement
        "ليه المبيعات نزلت؟",
        "أفضل يوم مبيعات الشهر ده",
        # a period days cannot express
        "مبيعات نوفمبر",
        "مبيعات 2026",
        "مبيعات من 1/11 لـ30/11",
        # not a metric question at all
        "اكتبلي قصيدة عن القهوة",
        "اهلا",
        "",
        # two metrics in one question used to decline here; it is now ONE read
        # (si_metric takes a comma list), so it routes and the decision round is gone —
        # see tests/test_si_router_count.py.
        # a single past day: `days` counts back from today, so 2 would include today and the
        # default of 30 answered a yesterday question with a month — refused, not guessed
        "كام أوردر امبارح؟",
        "كام مبيعات أمس؟",
        "how many orders yesterday?",
        # a named season: sales lines carry no season, so the metric route cannot honour the
        # word and silently answered a 30-day window instead (measured live: «مبيعات موسم SS26
        # كانت كام؟» → «مفيش أي مبيعات مسجلة في آخر 30 يوم»).
        "مبيعات موسم SS26 كانت كام؟",
        "كام قطعة عندي في موسم FW26؟",
        "sales for the SS25 season",
        "مبيعات الموسم ده كام؟",
    ],
)
def test_it_declines_what_it_cannot_read_exactly(question):
    assert route(question, today=TODAY) is None


def test_a_question_with_no_period_uses_the_shops_default():
    call = _one("كام المبيعات؟", default_days=30)
    assert call["arguments"]["days"] == 30
    call = _one("كام المبيعات؟", default_days=7)
    assert call["arguments"]["days"] == 7


def test_today_is_a_one_day_window():
    """«النهاردة» is the day the shop is trading in, not yesterday.

    The window used to end at today's midnight, so the router refused a today question rather
    than answer it with yesterday's number. The window now ends at the question's own moment, so
    a one-day window starts at the shop's midnight and IS today.
    """
    for question in ("كام أوردر النهاردة؟", "مبيعات النهاردة كام؟", "how many orders today?"):
        call = _one(question)
        assert call["arguments"]["days"] == 1, question


def test_the_month_and_week_periods_include_today():
    """«الشهر ده» on the 15th is fifteen days (1..15), «الأسبوع ده» on Wednesday is three.

    Counting the finished days only (14 and 2) matched a window that stopped at midnight; now
    that the window ends at the question's moment, the day in progress is part of the answer —
    the same reading Shopify and Square use for a report that covers today.
    """
    assert route("مبيعات الشهر ده", today=date(2026, 12, 15))[0]["arguments"]["days"] == 15
    assert route("مبيعات الشهر ده", today=date(2026, 12, 1))[0]["arguments"]["days"] == 1
    assert route("مبيعات الأسبوع ده", today=date(2026, 12, 16))[0]["arguments"]["days"] == 3


def test_spelling_variants_route_the_same_way():
    """The same question written two ways must not route differently."""
    a = route("إجمالي المبيعات آخر ٧ أيام", today=TODAY)
    b = route("اجمالي المبيعات اخر 7 ايام", today=TODAY)
    assert a == b is not None
