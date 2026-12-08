"""`si_metric`: ONE tool the model picks for "a number", "vs before", "split by", "what is it".

Four tools (`si_get_metric`, `si_compare_periods`, `si_breakdown`, `si_explain_metric`) were four
choices the model had to weigh on every question. They are one thin adapter now: `mode` picks
which tested computation runs, and the computation itself is untouched. These tests pin that the
adapter routes each mode to the right one and passes the right arguments, and that the four old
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
# Stamped when the figure is computed, so two calls a millisecond apart never match on these two.
# A window now ends at the question's own moment, so two calls made a microsecond apart have
# different ends. The parity check compares CONTENT: the end is a clock reading, not an answer.
_CLOCK = {"data_as_of", "computed_at", "period_end"}


def _same(new, old) -> bool:
    """Equal in everything but the compute-time stamps (the originals differ on them too)."""
    if isinstance(new, dict) and isinstance(old, dict):
        return new.keys() == old.keys() and all(
            _same(new[k], old[k]) for k in new if k not in _CLOCK
        )
    if isinstance(new, list) and isinstance(old, list):
        return len(new) == len(old) and all(_same(a, b) for a, b in zip(new, old, strict=True))
    return new == old


OLD = ("si_get_metric", "si_compare_periods", "si_breakdown", "si_explain_metric")


def test_the_four_old_tools_are_replaced_by_one():
    assert "si_metric" in T.SI_TOOLS
    for name in OLD:
        assert name not in T.SI_TOOLS, f"{name} must not be offered next to si_metric"


def test_si_metric_is_registered_with_no_permission_requirement():
    T.register_si_tools()
    spec = get_tool("si_metric")
    assert spec is not None
    # The four it replaces had no requirement; the merge must not add or drop one.
    assert spec.requires is None
    assert spec.risk_level == "LOW"


def test_the_description_names_every_mode_and_when_to_use_it():
    """The model picks a mode from this text alone, so each mode needs its own use-when sentence."""
    T.register_si_tools()
    text = get_tool("si_metric").description
    for mode in ("value", "compare", "split", "explain"):
        assert f"{mode} = " in text, f"the model is never told what mode={mode} is for"
    # explain must be fenced off from "fetch a number", the confusion it would otherwise invite
    assert "never to fetch a number" in text
    # each mode says what it MEANS and when to pick it, not just its name
    for meaning in (
        "one metric's number for the last N days",
        "this window against the one before",
        "one metric divided by dimension",
        "what the metric means and how it is counted",
    ):
        assert meaning in text, f"the description lost: {meaning!r}"
    assert "days" in text and "dimension" in text


def test_the_description_does_not_send_a_customer_ranking_through_split():
    """Seen live: "who is my best customer" went to split by customer, which no metric allows, and
    cost a full model round. The text must say where that question goes."""
    T.register_si_tools()
    text = get_tool("si_metric").description
    assert "cannot rank customers" in text
    # ranking goes to the read that ranks by spend; one customer goes to the lookup
    assert "si_shop view=top_customers" in text
    assert "view=customer for one" in text
    # the old wording ("who the audience is") told the owner nothing about what it fetches
    assert "who the audience is" not in text
    assert "who contacted the shop" in text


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
    new = await T._si_metric(
        db, tenant_ctx.tenant_id, mode="value", metric_name="discount_amount", days=30
    )
    old = await T._si_get_metric(db, tenant_ctx.tenant_id, metric_name="discount_amount", days=30)
    assert _same(new, old)
    # a core one is the old read PLUS its siblings, and its own facts are unchanged inside
    core = await T._si_metric(
        db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed", days=30
    )
    mine = await T._si_get_metric(db, tenant_ctx.tenant_id, metric_name="orders_placed", days=30)
    own = [f for f in core["facts"] if f["metric"] == "orders_placed"]
    assert [f["value"] for f in own] == [f["value"] for f in mine["facts"]]
    assert core["facts"], "a populated window must report at least one fact"


async def test_compare_mode_matches_the_old_compare_periods(db, tenant_ctx):
    await _orders(db, tenant_ctx.tenant_id, n=6, days_ago=5, total="200.00", tag="cur")
    await _orders(db, tenant_ctx.tenant_id, n=3, days_ago=40, total="100.00", tag="prev")
    new = await T._si_metric(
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
    new = await T._si_metric(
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
    channel = await T._si_metric(
        db, tenant_ctx.tenant_id, mode="split", metric_name="orders_placed", dimension="channel"
    )
    assert channel["dimensions"][0]["dimension"] == "channel"

    with pytest.raises(UnsupportedFilter):
        await T._si_metric(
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

    everything = await T._si_metric(
        db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed", days=30
    )
    only_wa = await T._si_metric(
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
    new = await T._si_metric(db, tenant_ctx.tenant_id, mode="explain", metric_name="orders_placed")
    old = await T._si_explain_metric(db, tenant_ctx.tenant_id, metric_name="orders_placed")
    assert _same(new, old)


async def test_an_unknown_mode_is_refused_with_the_valid_ones(db, tenant_ctx):
    with pytest.raises((ValidationError, ValueError)) as exc:
        await T._si_metric(db, tenant_ctx.tenant_id, mode="forecast", metric_name="orders_placed")
    for mode in ("value", "compare", "split", "explain"):
        assert mode in str(exc.value)


def test_args_schema_rejects_an_unknown_mode():
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
        T.SIMetricArgs(mode="forecast", metric_name="orders_placed")


def test_args_schema_defaults_are_the_old_defaults():
    a = T.SIMetricArgs(mode="value", metric_name="orders_placed")
    assert a.days == 30
    assert a.dimension == "channel"
    assert a.channel is None


def test_the_comparison_helper_still_catches_a_real_difference():
    """Without this the helper could be hiding everything (it would pass any two dicts)."""
    base = {"facts": [{"value": "4", "computed_at": "t1"}]}
    assert _same(base, {"facts": [{"value": "4", "computed_at": "t2"}]})
    assert not _same(base, {"facts": [{"value": "5", "computed_at": "t1"}]})
    assert not _same(base, {"facts": []})
    assert not _same(base, {"facts": [{"value": "4", "computed_at": "t1", "extra": 1}]})


# --- a parameter that belongs to another mode must not cost the model a round ---------------------
# Seen live: "مصاريف الشهر ده" sent mode=status with focus="expenses". The schema refused the whole
# call (focus is only drivers/seasonality/customers/fulfillment), so the model spent a full round
# (4-6 s, ~3.7k tokens) on an error and then made the call again. A parameter the chosen mode does
# not use is harmless; one the mode DOES use must still be exact.


def test_schema_accepts_a_focus_or_view_from_another_mode():
    a = T.SIMetricArgs(mode="status", focus="expenses")
    assert a.mode == "status" and a.focus == "expenses"
    b = T.SIMetricArgs(mode="value", metric_name="orders_placed", view="products")
    assert b.view == "products"


@pytest.mark.asyncio
async def test_an_unused_focus_does_not_change_what_status_returns(db, tenant_ctx):
    clean = await T._si_metric(db, tenant_ctx.tenant_id, mode="status")
    extra = await T._si_metric(db, tenant_ctx.tenant_id, mode="status", focus="expenses")
    assert _same(extra, clean)


@pytest.mark.asyncio
async def test_an_unused_view_does_not_change_what_value_returns(db, tenant_ctx):
    clean = await T._si_metric(db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed")
    extra = await T._si_metric(
        db, tenant_ctx.tenant_id, mode="value", metric_name="orders_placed", view="stock"
    )
    assert _same(extra, clean)


@pytest.mark.asyncio
async def test_why_still_refuses_a_wrong_focus_and_names_the_valid_ones(db, tenant_ctx):
    with pytest.raises(ValidationError) as exc:
        await T._si_metric(db, tenant_ctx.tenant_id, mode="why", focus="expenses")
    for focus in ("drivers", "seasonality", "customers", "fulfillment"):
        assert focus in str(exc.value)
    with pytest.raises(ValidationError):
        await T._si_metric(db, tenant_ctx.tenant_id, mode="why")


@pytest.mark.asyncio
async def test_activity_still_refuses_a_wrong_view_and_names_the_valid_ones(db, tenant_ctx):
    with pytest.raises(ValidationError) as exc:
        await T._si_metric(db, tenant_ctx.tenant_id, mode="activity", view="orders")
    for view in ("customers", "channels", "comments"):
        assert view in str(exc.value)
    with pytest.raises(ValidationError):
        await T._si_metric(db, tenant_ctx.tenant_id, mode="activity")


@pytest.mark.asyncio
@pytest.mark.parametrize("focus", ["drivers", "seasonality", "customers", "fulfillment"])
async def test_every_valid_focus_still_runs(db, tenant_ctx, focus):
    out = await T._si_metric(db, tenant_ctx.tenant_id, mode="why", focus=focus)
    assert isinstance(out, dict)


@pytest.fixture(autouse=True)
def _the_owner_asking():
    """These tests are about the numbers, not the gate: they ask as a shop owner may.

    ``si_metric`` now guards money metrics with ``finance:read`` the way ``si_finance`` does, so a
    test that reads revenue has to say who is asking. The refusal itself is pinned in
    ``tests/test_si_money_metrics_need_finance.py``.
    """
    with asking_with({"analytics:read", "finance:read", "purchasing:read"}):
        yield
