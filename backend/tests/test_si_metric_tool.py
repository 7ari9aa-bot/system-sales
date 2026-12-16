"""`si_sales_metrics`: the tool the model picks for "a number", "vs before", "split by",
"what is it".

It is one of seventeen domain tools split from the three mega-tools: `mode` picks which
tested computation runs, and the computation itself is untouched. These tests pin that the
adapter routes each mode to the right one and passes the right arguments, and that the old
names are gone so an agent is never offered both.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.tools import get_tool
from app.modules.analytics.compiler import UnsupportedFilter
from app.modules.customers.models import Customer
from app.modules.orders.models import Order

NOW = datetime.now(UTC)
# Stamped when the figure is computed, so two calls a millisecond apart never match on these.
# A window now ends at the question's own moment, so two calls made a microsecond apart have
# different ends. The parity check compares CONTENT: the end is a clock reading, not an answer.
# The fact payload carries that same end twice — flat as ``period_end`` and nested as
# ``period.end`` — so both spellings are clock, while ``period.start`` (the shop's midnight)
# is content and stays compared.
_CLOCK = {"data_as_of", "computed_at", "period_end"}


def _same(new, old) -> bool:
    """Equal in everything but the compute-time stamps (the originals differ on them too)."""
    if isinstance(new, dict) and isinstance(old, dict):
        return new.keys() == old.keys() and all(
            _same_period(new[k], old[k]) if k == "period" else _same(new[k], old[k])
            for k in new
            if k not in _CLOCK
        )
    if isinstance(new, list) and isinstance(old, list):
        return len(new) == len(old) and all(_same(a, b) for a, b in zip(new, old, strict=True))
    return new == old


def _same_period(new, old) -> bool:
    """A fact's nested ``period``: everything compared except its clock-reading ``end``."""
    if isinstance(new, dict) and isinstance(old, dict):
        return new.keys() == old.keys() and all(_same(new[k], old[k]) for k in new if k != "end")
    return _same(new, old)


OLD = ("si_get_metric", "si_compare_periods", "si_breakdown", "si_explain_metric")


def test_the_four_old_tools_are_replaced_by_one():
    assert "si_sales_metrics" in T.SI_TOOLS
    for name in OLD:
        assert name not in T.SI_TOOLS, f"{name} must not be offered next to si_sales_metrics"


def test_si_sales_metrics_is_registered_with_no_permission_requirement():
    T.register_si_tools()
    spec = get_tool("si_sales_metrics")
    assert spec is not None
    # The four it replaces had no requirement; the merge must not add or drop one.
    assert spec.requires is None
    assert spec.risk_level == "LOW"


def test_the_description_names_every_mode_and_when_to_use_it():
    """The model picks a mode from this text alone, so each mode needs its own use-when sentence."""
    T.register_si_tools()
    text = get_tool("si_sales_metrics").description
    for mode in ("value", "compare", "split", "explain"):
        assert f"mode={mode}" in text, f"the model is never told what mode={mode} is for"
    # explain must be fenced off from "fetch a number", the confusion it would otherwise invite
    assert "never a number" in text
    # each mode says what it MEANS and when to pick it, not just its name
    for meaning in (
        "reads the figure for the last N days",
        "against the one before it",
        "divides one metric by dimension",
        "says what a metric means",
    ):
        assert meaning in text, f"the description lost: {meaning!r}"
    assert "days" in text and "dimension" in text


def test_the_description_does_not_send_a_customer_ranking_through_split():
    """Seen live: "who is my best customer" went to split by customer, which no metric allows, and
    cost a full model round. The text must say where that question goes."""
    T.register_si_tools()
    text = get_tool("si_sales_metrics").description
    # ranking goes to the read that ranks by spend; one customer goes to the lookup
    assert "si_audience" in text
    assert "si_order_lookup" in text
    assert "best sellers" in text


async def _orders(db, tenant_id, *, n, days_ago, total, tag):
    c = Customer(tenant_id=tenant_id, name=f"c-{tag}")
    db.add(c)
    await db.flush()
    for i in range(n):
        db.add(
            Order(
                tenant_id=tenant_id,
                number=f"{tag}-{i}",
                customer_id=c.id,
                status="delivered",
                grand_total=Decimal(total),
                channel="web",
                placed_at=NOW - timedelta(days=days_ago, hours=i),
            )
        )
    await db.flush()


async def test_value_mode_matches_the_old_get_metric(db, tenant_ctx):
    await _orders(db, tenant_ctx.tenant_id, n=4, days_ago=3, total="50.00", tag="a")
    # a metric outside the core sales bundle is exactly the old read, nothing added
    new = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="value", metric_name="discount_amount", days=30
    )
    old = await T._si_get_metric(db, tenant_ctx.tenant_id, metric_name="discount_amount", days=30)
    assert _same(new, old)
    # a core one is the old read PLUS its siblings, and its own facts are unchanged inside
    core = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed", days=30
    )
    mine = await T._si_get_metric(db, tenant_ctx.tenant_id, metric_name="orders_placed", days=30)
    own = [f for f in core["facts"] if f["metric"] == "orders_placed"]
    assert [f["value"] for f in own] == [f["value"] for f in mine["facts"]]
    assert core["facts"], "a populated window must report at least one fact"


async def test_compare_mode_matches_the_old_compare_periods(db, tenant_ctx):
    await _orders(db, tenant_ctx.tenant_id, n=6, days_ago=5, total="200.00", tag="cur")
    await _orders(db, tenant_ctx.tenant_id, n=3, days_ago=40, total="100.00", tag="prev")
    new = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="compare", metric_name="orders_placed", days=30
    )
    old = await T._si_compare_periods(
        db, tenant_ctx.tenant_id, metric_name="orders_placed", days=30
    )
    # the orders comparison inside the bundle is the old comparison, delta included
    mine = [c for c in new["comparisons"] if c["label"].startswith("orders_placed")]
    assert [c["delta"] for c in mine] == [c["delta"] for c in old["comparisons"]]
    assert Decimal(mine[0]["delta"]) == Decimal("3")


async def test_split_mode_matches_the_old_breakdown_and_passes_the_dimension(db, tenant_ctx):
    await _orders(db, tenant_ctx.tenant_id, n=4, days_ago=3, total="50.00", tag="a")
    new = await T._metric_read(
        db,
        tenant_ctx.tenant_id,
        mode="split",
        metric_name="orders_placed",
        dimension="channel",
        days=30,
    )
    old = await T._si_breakdown(
        db, tenant_ctx.tenant_id, metric_name="orders_placed", dimension="channel", days=30
    )
    assert _same(new, old)
    assert new["dimensions"][0]["dimension"] == "channel"


async def test_split_mode_uses_the_dimension_it_was_given_not_always_channel(db, tenant_ctx):
    """A split must answer the dimension it was given, and refuse one it cannot compute.

    The row used to ask ``orders_placed`` for a governorate split and assert it came back as
    governorate. No such path exists in the compiler (a metric's splits are registered per
    ``(metric, dimension)``), so the row was red on main for a premise the product never had — and
    the risk it was guarding against is the other one: answering *channel* to a question that asked
    for something else. Both halves are asserted here.
    """
    await _orders(db, tenant_ctx.tenant_id, n=3, days_ago=3, total="50.00", tag="g")
    channel = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="split", metric_name="orders_placed", dimension="channel"
    )
    assert channel["dimensions"][0]["dimension"] == "channel"

    with pytest.raises(UnsupportedFilter):
        await T._metric_read(
            db,
            tenant_ctx.tenant_id,
            mode="split",
            metric_name="orders_placed",
            dimension="governorate",
        )


async def test_value_mode_passes_the_channel_filter_through(db, tenant_ctx):
    """Two channels, different counts: a dropped filter returns the all-channel total."""
    c = Customer(tenant_id=tenant_ctx.tenant_id, name="c-ch")
    db.add(c)
    await db.flush()
    for i, ch in enumerate(["web"] * 5 + ["whatsapp"] * 2):
        db.add(
            Order(
                tenant_id=tenant_ctx.tenant_id,
                number=f"ch-{i}",
                customer_id=c.id,
                status="delivered",
                grand_total=Decimal("10.00"),
                channel=ch,
                placed_at=NOW - timedelta(days=2, hours=i),
            )
        )
    await db.flush()

    everything = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed", days=30
    )
    only_wa = await T._metric_read(
        db,
        tenant_ctx.tenant_id,
        mode="value",
        metric_name="orders_placed",
        days=30,
        channel="whatsapp",
    )
    assert Decimal(everything["facts"][0]["value"]) == Decimal("7")
    assert Decimal(only_wa["facts"][0]["value"]) == Decimal("2"), "the channel filter was dropped"


async def test_explain_mode_matches_the_old_explain_metric(db, tenant_ctx):
    new = await T._metric_read(
        db, tenant_ctx.tenant_id, mode="explain", metric_name="orders_placed"
    )
    old = await T._si_explain_metric(db, tenant_ctx.tenant_id, metric_name="orders_placed")
    assert _same(new, old)


async def test_an_unknown_mode_is_refused_with_the_valid_ones(db, tenant_ctx):
    with pytest.raises((ValidationError, ValueError)) as exc:
        await T._metric_read(db, tenant_ctx.tenant_id, mode="forecast", metric_name="orders_placed")
    for mode in ("value", "compare", "split", "explain"):
        assert mode in str(exc.value)


def test_args_schema_rejects_an_unknown_mode():
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
        T.SalesMetricsArgs(mode="forecast", metric_name="orders_placed")


def test_args_schema_defaults_are_the_old_defaults():
    a = T.SalesMetricsArgs(mode="value", metric_name="orders_placed")
    assert a.days == 30
    assert a.dimension is None  # split defaults it to channel in the handler
    assert a.channel is None


def test_the_comparison_helper_still_catches_a_real_difference():
    """Without this the helper could be hiding everything (it would pass any two dicts)."""
    base = {"facts": [{"value": "4", "computed_at": "t1"}]}
    assert _same(base, {"facts": [{"value": "4", "computed_at": "t2"}]})
    assert not _same(base, {"facts": [{"value": "5", "computed_at": "t1"}]})
    assert not _same(base, {"facts": []})
    assert not _same(base, {"facts": [{"value": "4", "computed_at": "t1", "extra": 1}]})
    # the nested period end is the same clock reading as period_end; its start is content,
    # and an "end" anywhere else is content too — only period.end is excused
    window = {"facts": [{"period": {"start": "2026-11-17", "end": "t1"}}]}
    assert _same(window, {"facts": [{"period": {"start": "2026-11-17", "end": "t2"}}]})
    assert not _same(window, {"facts": [{"period": {"start": "2026-11-16", "end": "t1"}}]})
    assert not _same({"end": "t1"}, {"end": "t2"})


# --- a parameter that belongs to another mode is refused in the schema ---------------------------
# The mega-tool tolerated a stray focus/view because refusing cost the model's only round.
# The split tools have small schemas and the bounded loop returns the schema error as a tool
# result the model can correct, so a conditional argument is refused loudly instead of being
# silently ignored — the model learns the shape instead of believing the argument applied.


def test_schema_refuses_arguments_from_another_mode():
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
        T.SalesMetricsArgs(mode="value", metric_name="orders_placed", dimension="channel")
    with pytest.raises(Exception):  # noqa: B017
        T.SalesMetricsArgs(mode="compare", metric_name="orders_placed", channel="whatsapp")
    with pytest.raises(Exception):  # noqa: B017 - one-sided dates are never silently dropped
        T.SalesMetricsArgs(mode="value", metric_name="orders_placed", start_date="2026-11-01")
    with pytest.raises(Exception):  # noqa: B017 - metric_name is required, visibly
        T.SalesMetricsArgs(mode="value")


@pytest.mark.asyncio
async def test_why_still_refuses_a_wrong_focus_and_names_the_valid_ones(db, tenant_ctx):
    with pytest.raises(ValidationError) as exc:
        await T._si_why(db, tenant_ctx.tenant_id, focus="expenses")
    for focus in ("drivers", "seasonality", "customers", "fulfillment"):
        assert focus in str(exc.value)


@pytest.mark.asyncio
async def test_activity_still_refuses_a_wrong_view_and_names_the_valid_ones(db, tenant_ctx):
    with pytest.raises(ValidationError) as exc:
        await T._si_activity(db, tenant_ctx.tenant_id, view="orders")
    for view in ("customers", "channels", "comments"):
        assert view in str(exc.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("focus", ["drivers", "seasonality", "customers", "fulfillment"])
async def test_every_valid_focus_still_runs(db, tenant_ctx, focus):
    out = await T._si_why(db, tenant_ctx.tenant_id, focus=focus)
    assert isinstance(out, dict)


@pytest.fixture(autouse=True)
def _the_owner_asking():
    """These tests are about the numbers, not the gate: they ask as a shop owner may.

    The sales-metrics tool guards money metrics with ``finance:read``, so a
    test that reads revenue has to say who is asking. The refusal itself is pinned in
    ``tests/test_si_money_metrics_need_finance.py``.
    """
    with asking_with({"analytics:read", "finance:read", "purchasing:read"}):
        yield
