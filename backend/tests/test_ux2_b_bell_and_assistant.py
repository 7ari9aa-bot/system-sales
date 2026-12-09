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

from app.modules.ai.agents.sales_intelligence.response import validate_answer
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


def test_internal_metric_names_are_a_gate_problem_not_a_regex_rewrite() -> None:
    # The model rewrites its own draft in plain words; validated text is
    # never silently rewritten after the gate.
    problems = validate_answer("pos_net_sales 0", {"0"}, [])
    assert problems == ["internal identifier in answer: pos_net_sales"]


async def test_the_stock_read_can_be_asked_about_a_named_product(monkeypatch) -> None:
    """si_inventory view=stock must carry the owner's product name through."""
    from app.modules.ai.agents.sales_intelligence import tools
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    seen: dict = {}

    async def fake_stock(session, tenant_id, *, limit, stagnant_days, season, query=None):
        seen["query"] = query
        return {"status": "ok", "summary": {}, "facts": []}

    monkeypatch.setattr(tools, "_si_stock_status", fake_stock)
    with asking_with({"inventory:read"}):
        await tools._shop_read(None, uuid.uuid4(), view="stock", query="قميص اختبار UX")
    assert seen["query"] == "قميص اختبار UX"
