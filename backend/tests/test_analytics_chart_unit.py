"""Chart point-unit honesty: the unit on a chart describes its POINTS.

Live 2026-12-09 «ليه المبيعات نزلت؟»: bars read 450%/0%. The
period_over_period registry unit is ``pct`` (its headline is the % change)
but its chart points are current/previous net sales in money, and
``_spec`` stamped the envelope unit onto the points. Same shape hid in
size_curve (pct headline, units-sold points) and return_rate (pct
headline, returned-units points). The KPI card beside it read a bare
«2»/«رقم»: the pct headline is suppressed on a sparse base, so no
headline fact existed and card selection fell through to the generic
pool, carding the unlabelled ``period_over_period_n`` fact.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.analytics import metric_service, metric_tools, registry

SINCE = datetime(2026, 11, 10, tzinfo=UTC)
UNTIL = datetime(2026, 12, 10, tzinfo=UTC)


def _envelope(metric_id: str, **extra) -> dict:
    spec = registry.get_spec(metric_id)
    env = {
        "metric_id": metric_id,
        "name_ar": spec.name_ar,
        "unit": spec.unit,  # the REAL registry unit, never a fixture guess
        "value": None,
        "n": 2,
        "coverage": None,
        "basis_ar": registry.BASIS_AR[metric_id],
        "warnings": [],
        "period": {
            "since": SINCE.isoformat(),
            "until": UNTIL.isoformat(),
            "label_ar": "آخر 30 يوم",
        },
        "rows": [],
    }
    env.update(extra)
    return env


def test_period_comparison_points_are_money_not_percent() -> None:
    chart = metric_tools.chart_for(
        "compare_periods",
        _envelope(
            "period_over_period",
            value=None,  # pct suppressed: previous period had 0 orders
            current_net="450.00",
            previous_net="0.00",
        ),
    )
    assert chart["unit"] == "currency"
    assert [p["value"] for p in chart["points"]] == ["450.00", "0.00"]
    assert chart["headline"] is None
    assert chart["headline_unit"] == "percent"


@pytest.mark.parametrize(
    ("metric_id", "extra", "point_unit"),
    [
        (
            "net_sales_trend",
            {"rows": [{"date": "2026-12-01", "net": "450.00"}, {"date": "2026-12-02", "net": "0"}]},
            "currency",
        ),
        (
            "channel_sales",
            {
                "rows": [
                    {"channel": "pos", "net_item_revenue": "450.00", "share_pct": "100.0"},
                    {"channel": "whatsapp", "net_item_revenue": "0", "share_pct": "0"},
                ]
            },
            "currency",
        ),
        (
            "size_curve",
            {"by_size": [{"label": "M", "units_sold": 3}, {"label": "L", "units_sold": 1}]},
            "count",
        ),
        (
            "best_sellers",
            {"rows": [{"title": "هودي", "units": 3}, {"title": "بنطلون", "units": 1}]},
            "count",
        ),
        (
            "most_profitable",
            {
                "rows": [
                    {"title": "هودي", "gross_profit": "200"},
                    {"title": "بنطلون", "gross_profit": "50"},
                ]
            },
            "currency",
        ),
        (
            "gross_margin",
            {
                "rows": [
                    {"label": "هودي", "margin_pct": "40.0"},
                    {"label": "بنطلون", "margin_pct": "10.0"},
                ]
            },
            "percent",
        ),
        (
            "sell_through",
            {
                "rows": [
                    {"product_title": "هودي", "sell_through_pct": "75.0"},
                    {"product_title": "بنطلون", "sell_through_pct": "25.0"},
                ]
            },
            "percent",
        ),
        (
            "dead_stock",
            {
                "rows": [
                    {"product_title": "هودي", "value_at_cost": "900"},
                    {"product_title": "بنطلون", "value_at_cost": "300"},
                ]
            },
            "currency",
        ),
        (
            "return_rate",
            {
                "value": "19.6",
                "by_reason": [{"reason": "مقاس", "units": 2}, {"reason": "لون", "units": 1}],
            },
            "count",
        ),
        (
            "branch_performance",
            {
                "rows": [
                    {"branch_name": "الرئيسي", "sales": "450"},
                    {"branch_name": "الثاني", "sales": "0"},
                ]
            },
            "currency",
        ),
        (
            "weeks_of_supply",
            {
                "rows": [
                    {"product_title": "هودي", "weeks_of_supply": "4.0"},
                    {"product_title": "بنطلون", "weeks_of_supply": "12.0"},
                ]
            },
            "weeks",
        ),
    ],
)
def test_chart_unit_describes_the_points(metric_id, extra, point_unit) -> None:
    chart = metric_tools.chart_for("get_metric", _envelope(metric_id, **extra))
    assert chart is not None, metric_id
    assert chart["unit"] == point_unit, metric_id
    # The headline keeps its own unit, labelled, never borrowed by points.
    assert chart["headline_unit"] in {"currency", "percent", "count", "weeks", "ratio"}
    assert chart["headline_label_ar"]


def test_share_is_a_share_not_the_value() -> None:
    chart = metric_tools.chart_for(
        "get_metric",
        _envelope(
            "return_rate",
            value="19.6",
            by_reason=[{"reason": "مقاس", "units": 2}, {"reason": "لون", "units": 1}],
        ),
    )
    assert chart["unit"] == "count"
    assert chart["unit_label_ar"] == "قطعة"
    assert chart["points"][0] == {"label": "مقاس", "value": "2", "share": "66.7"}
    assert chart["headline"] == "19.6" and chart["headline_unit"] == "percent"


def test_chart_block_schema_accepts_point_units() -> None:
    from app.modules.ai.chat.schemas import ChartBlock

    chart = metric_tools.chart_for(
        "compare_periods",
        _envelope("period_over_period", current_net="450.00", previous_net="0.00"),
    )
    block = ChartBlock.model_validate(chart)
    assert block.unit == "currency" and block.headline_unit == "percent"


async def test_sparse_comparison_warns_no_trend_and_labels_orders(monkeypatch) -> None:
    """n=2 now, 0 before: facts/warnings must not support a trend claim."""
    summaries = iter(
        [
            {"net_sales": {"value": "450.00"}, "orders_count": {"value": 2}},
            {"net_sales": {"value": "0.00"}, "orders_count": {"value": 0}},
        ]
    )

    async def fake_summary(session, tenant_id, *, since, until):
        return next(summaries)

    monkeypatch.setattr(metric_service, "sales_summary", fake_summary)
    env = await metric_service.period_over_period(
        None, uuid.uuid4(), since=UNTIL - timedelta(days=30), until=UNTIL
    )
    assert env["value"] is None  # no % on a zero/sparse base
    assert env["current_orders"] == 2 and env["previous_orders"] == 0
    assert env["n"] == 2
    joined = " ".join(env["warnings"])
    assert "اتجاه" in joined and "2" in joined and "0" in joined


def test_analytics_fact_labels_are_arabic_and_specific() -> None:
    from app.modules.ai.agents.sales_intelligence.tools import _analytics_fact_label

    env = _envelope("period_over_period")
    assert _analytics_fact_label(env, "period_over_period_current_net") == "صافي مبيعات الفترة دي"
    assert _analytics_fact_label(env, "period_over_period_current_orders") == "عدد طلبات الفترة دي"
    assert _analytics_fact_label(env, "period_over_period_previous_orders") == (
        "عدد طلبات الفترة اللي قبلها"
    )
    assert _analytics_fact_label(env, "period_over_period") == env["name_ar"]


def test_suppressed_headline_cards_labelled_support_not_bare_n() -> None:
    from app.modules.ai.agents.sales_intelligence.agent import _card_facts_for
    from app.modules.ai.chat.turns import build_structured_blocks

    facts = [
        {
            "metric": "period_over_period_n",
            "value": "2",
            "unit": "count",
            "label_ar": "حجم العينة اللي اتحسب عليها الرقم",
        },
        {
            "metric": "period_over_period_current_net",
            "value": "450.00",
            "unit": "money",
            "label_ar": "صافي مبيعات الفترة دي",
            "card": True,
        },
        {
            "metric": "period_over_period_current_orders",
            "value": "2",
            "unit": "count",
            "label_ar": "عدد طلبات الفترة دي",
            "card": True,
        },
    ]
    chosen = _card_facts_for(facts, [{"capability": "analytics_compare_periods"}])
    assert [f["metric"] for f in chosen] == [
        "period_over_period_current_net",
        "period_over_period_current_orders",
    ]

    class _Result:
        answer = "المبيعات 450"
        facts = chosen
        findings = []
        show_kpi_cards = True
        card_facts = chosen
        chart_blocks = []
        currency = "EGP"
        guardrail_reason = None
        saved_evidence_id = None
        run_id = None

        class data_quality:
            class status:
                value = "COMPLETE"

    kpis = [b for b in build_structured_blocks(_Result()) if b["type"] == "kpi"]
    assert [(b["value"], b["label"]) for b in kpis] == [
        ("450.00", "صافي مبيعات الفترة دي"),
        ("2", "عدد طلبات الفترة دي"),
    ]


def test_analytics_without_headline_or_support_cards_nothing() -> None:
    from app.modules.ai.agents.sales_intelligence.agent import _card_facts_for

    facts = [{"metric": "return_rate_n", "value": "3", "unit": "count"}]
    assert _card_facts_for(facts, [{"capability": "analytics_get_metric"}]) == []
