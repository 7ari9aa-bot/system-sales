"""UX-pass Part 2, Worker B: the bell list and the sales assistant's basic questions.

Live (Ybsbys43, 2026-12-08): the bell badge said 4 while the list failed with an
internal English error, and the assistant took ~1 minute to answer a stock + net
question with an empty-reply floor and a raw ``pos return rate pct`` card.

The bell half is a deferred-column bug: ``list_for_user`` loads only
``_ROW_COLUMNS`` and ``NotificationOut.from_row`` then reads ``title_ar`` /
``body_ar``, which were not in that tuple. On a fresh production session that
attribute access is a lazy load of every deferred column (workspace_id and
location_id included) from inside sync code — MissingGreenlet, or
UndefinedColumn where production drifted — so the list 500s while the
aggregate-only unread count keeps working. Tests that created the row in the
same session never saw it: the identity map already held the full object.

The assistant half: a compound stock+net question could be routed to the till
read alone (the router's net route did not refuse stock phrasing without the
word «مخزون»), the stock read could not be asked about a named product at all,
and when the model came back empty/rejected the floor dropped the very facts
the tools had measured, so the owner got neither number.
"""

from __future__ import annotations

import uuid
from datetime import date

from app.modules.ai.agents.sales_intelligence.plain_words import plain_words
from app.modules.ai.agents.sales_intelligence.response import failure_floor
from app.modules.ai.agents.sales_intelligence.router import route
from app.modules.notifications.schemas import NotificationOut
from app.modules.notifications.service import _ROW_COLUMNS

# ------------------------------------------------------------------- bell --


def test_bell_list_loads_every_column_the_wire_renders() -> None:
    """Every NotificationOut field must be in the load_only projection.

    A field outside it is a deferred attribute: reading it in ``from_row``
    lazy-loads in sync code and the list dies on a fresh session.
    """
    loaded = {column.key for column in _ROW_COLUMNS}
    rendered = set(NotificationOut.model_fields)
    assert rendered <= loaded, f"deferred on the bell list: {sorted(rendered - loaded)}"


def test_bell_list_never_selects_the_scope_columns_production_may_lack() -> None:
    """The projection is also the drift guard: workspace_id/location_id are
    the columns production was already caught missing on the sibling table
    (notification_preferences), so the bell read must not name them."""
    loaded = {column.key for column in _ROW_COLUMNS}
    assert "workspace_id" not in loaded
    assert "location_id" not in loaded


# -------------------------------------------------------------- assistant --

TODAY = date(2026, 12, 8)


def test_a_stock_and_net_question_is_not_routed_to_the_till_read_alone() -> None:
    """«فاضل كام» is a stock ask even without the word «مخزون»: routing it to
    the cashier read alone makes the answer round tools=None, so the stock
    half can never be read (one decision, one read per question)."""
    question = "قميص اختبار UX فاضل منه كام قطعة؟ وصافي المبيعات بعد المرتجع كام؟"
    assert route(question, today=TODAY) is None


def test_a_stock_question_is_not_routed_to_the_sales_metric() -> None:
    assert route("مخزون القميص كام ومبيعات النهاردة كام؟", today=TODAY) is None


def test_the_floor_answers_from_measured_facts_when_the_model_is_empty() -> None:
    """The tools measured net 0 and 4 available; an empty model reply must
    still hand the owner those numbers, in plain Arabic."""
    facts = [
        {"metric": "pos_sales_total", "value": "110.00", "unit": "money", "filters": {}},
        {"metric": "pos_returns_total", "value": "110.00", "unit": "money", "filters": {}},
        {"metric": "pos_net_sales", "value": "0.00", "unit": "money", "filters": {}},
        {"metric": "pos_return_rate_pct", "value": "100.0", "unit": "pct", "filters": {}},
        {
            "metric": "stock_total_available",
            "value": "4",
            "unit": "count",
            "filters": {"title": "قميص اختبار UX"},
        },
    ]
    text = failure_floor("model_failed", [], facts=facts, currency="EGP")
    assert "صافي مبيعات الكاشير" in text
    assert "0 ج.م" in text
    assert "قميص اختبار UX" in text
    assert "4" in text
    assert "pos_" not in text
    assert "pct" not in text


def test_plain_words_names_the_till_metrics() -> None:
    text = plain_words("pos_net_sales 0 و pos_return_rate_pct 100.0")
    assert "pos_" not in text
    assert "صافي مبيعات الكاشير" in text
    assert "نسبة المرتجعات" in text


async def test_the_stock_read_can_be_asked_about_a_named_product(monkeypatch) -> None:
    """si_shop view=stock must carry the owner's product name through."""
    from app.modules.ai.agents.sales_intelligence import tools
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    seen: dict = {}

    async def fake_stock(session, tenant_id, *, limit, stagnant_days, season, query=None):
        seen["query"] = query
        return {"status": "ok", "summary": {}, "facts": []}

    monkeypatch.setattr(tools, "_si_stock_status", fake_stock)
    with asking_with({"inventory:read"}):
        await tools._si_shop(None, uuid.uuid4(), view="stock", query="قميص اختبار UX")
    assert seen["query"] == "قميص اختبار UX"
