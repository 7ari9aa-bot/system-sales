"""KPI cards carry the period they measured, not just its length.

Live 2026-12-09: «بعت بكام امبارح؟» answered 560 for yesterday, but the four
cards under it were badged «النهارده». The fact knew its bounds
(``period_start``/``period_end`` in UTC plus the shop timezone); the card
block kept only the window LENGTH ("1d"), and the frontend read a one-day
window as today. A length is not a date: yesterday and today are both "1d".

The block now carries the shop-local inclusive dates the fact measured and
the shop date the measurement was taken on (the reference "today" is frozen
at answer time, so re-reading the thread tomorrow cannot relabel it).
"""

from __future__ import annotations

from types import SimpleNamespace

from app.modules.ai.chat.turns import build_structured_blocks
from app.modules.analytics.contracts import DataQuality, DataQualityStatus

# Asked on 2026-12-09 (Africa/Cairo, UTC+2) about yesterday, 2026-12-08.
# The explicit window resolves to Cairo midnights, stored as UTC instants.
YESTERDAY = {
    "period_start": "2026-12-07T22:00:00+00:00",
    "period_end": "2026-12-08T22:00:00+00:00",
    "timezone": "Africa/Cairo",
    "data_as_of": "2026-12-09T14:47:00+00:00",
    "window": "1d",
}


def _result(facts: list[dict]):
    return SimpleNamespace(
        answer="امبارح بعت بـ560.",
        facts=facts,
        findings=[],
        data_quality=DataQuality(status=DataQualityStatus.COMPLETE),
        guardrail_reason=None,
        saved_evidence_id=None,
        run_id=None,
        show_kpi_cards=True,
        currency="EGP",
    )


def _kpis(facts: list[dict]) -> list[dict]:
    return [b for b in build_structured_blocks(_result(facts)) if b["type"] == "kpi"]


def test_yesterday_card_carries_yesterdays_dates_not_todays():
    (card,) = _kpis([{"metric": "delivered_revenue", "value": "560", "unit": "money", **YESTERDAY}])
    assert card["period_start"] == "2026-12-08"
    # The exclusive Cairo-midnight end is the 9th; the last measured day is the 8th.
    assert card["period_end"] == "2026-12-08"
    assert card["period_reference_date"] == "2026-12-09"


def test_today_card_carries_todays_date():
    (card,) = _kpis(
        [
            {
                "metric": "delivered_revenue",
                "value": "560",
                "unit": "money",
                "period_start": "2026-12-08T22:00:00+00:00",  # Cairo midnight, 9 Dec
                "period_end": "2026-12-09T14:47:00+00:00",  # up to now, partial day
                "timezone": "Africa/Cairo",
                "data_as_of": "2026-12-09T14:47:00+00:00",
                "window": "1d",
            }
        ]
    )
    assert card["period_start"] == "2026-12-09"
    assert card["period_end"] == "2026-12-09"
    assert card["period_reference_date"] == "2026-12-09"


def test_last_month_card_carries_the_calendar_month_range():
    (card,) = _kpis(
        [
            {
                "metric": "delivered_revenue",
                "value": "12000",
                "unit": "money",
                "period_start": "2026-10-31T22:00:00+00:00",  # 1 Nov Cairo
                "period_end": "2026-11-30T22:00:00+00:00",  # 1 Dec Cairo, exclusive
                "timezone": "Africa/Cairo",
                "data_as_of": "2026-12-09T14:47:00+00:00",
                "window": "30d",
            }
        ]
    )
    assert card["period_start"] == "2026-11-01"
    assert card["period_end"] == "2026-11-30"
    assert card["period_reference_date"] == "2026-12-09"


def test_same_metric_yesterday_and_today_are_two_cards_not_a_contradiction():
    cards = _kpis(
        [
            {"metric": "delivered_revenue", "value": "560", "unit": "money", **YESTERDAY},
            {
                "metric": "delivered_revenue",
                "value": "300",
                "unit": "money",
                "period_start": "2026-12-08T22:00:00+00:00",
                "period_end": "2026-12-09T14:47:00+00:00",
                "timezone": "Africa/Cairo",
                "data_as_of": "2026-12-09T14:47:00+00:00",
                "window": "1d",
            },
        ]
    )
    assert [(c["value"], c["period_start"]) for c in cards] == [
        ("560", "2026-12-08"),
        ("300", "2026-12-09"),
    ]


def test_net_card_inherits_the_measured_period_of_its_components():
    """The synthesized net card copied only the window length, so it was the
    card most sure to be mislabelled. It is computed from the delivered and
    refund facts of the same read, so it carries their period."""
    from app.modules.ai.agents.sales_intelligence.agent import _card_facts_for

    facts = [
        {"metric": "delivered_revenue", "value": "560", "unit": "money", **YESTERDAY},
        {"metric": "refund_amount", "value": "110", "unit": "money", **YESTERDAY},
    ]
    chosen = _card_facts_for(facts, [{"capability": "sales_metrics"}])
    net = next(f for f in chosen if f["metric"] == "net_revenue")
    assert net["value"] == "450"
    assert net["period_start"] == YESTERDAY["period_start"]
    assert net["period_end"] == YESTERDAY["period_end"]
    assert net["timezone"] == "Africa/Cairo"
    assert net["data_as_of"] == YESTERDAY["data_as_of"]


def test_snapshot_card_carries_no_period():
    (card,) = _kpis(
        [
            {
                "metric": "stock_available",
                "value": "12",
                "unit": "count",
                "period_start": "2025-12-09T22:00:00+00:00",
                "period_end": "2026-12-09T14:47:00+00:00",
                "timezone": "Africa/Cairo",
                "data_as_of": "2026-12-09T14:47:00+00:00",
                "window": "366d",
            }
        ]
    )
    assert card["window"] == ""
    assert card["period_start"] is None
    assert card["period_end"] is None
