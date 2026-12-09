"""Loading-root round: /analytics/cards metric fan-out.

The ~18 metric computations are independent read-only queries; awaited
serially on the request session they were the analytics page's whole
data wait. They now run concurrently on sibling sessions (bounded),
while a connection-bound session (tests seed inside one rolled-back
transaction that sibling sessions cannot see) keeps the serial path.

No database needed: metric_service is faked with sleeping stubs and
concurrency is measured, not assumed.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from types import SimpleNamespace

import pytest

from app.modules.analytics.routers import cards as cards_router

SLEEP = 0.05


class _Tracker:
    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0
        self.sessions: list[object] = []

    async def run(self, session, result):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.sessions.append(session)
        try:
            await asyncio.sleep(SLEEP)
            return result
        finally:
            self.active -= 1


def _fake_metrics(monkeypatch, tracker: _Tracker) -> None:
    ms = cards_router.metric_service

    def stub(result):
        async def _fn(session, *args, **kwargs):
            return await tracker.run(session, result)

        return _fn

    monkeypatch.setattr(ms, "sales_summary", stub({"net_sales": {"currency": "EGP", "value": "1"}}))
    monkeypatch.setattr(ms, "net_sales_trend", stub({"rows": []}))
    monkeypatch.setattr(ms, "period_over_period", stub({"value": None}))
    monkeypatch.setattr(ms, "top_products", stub({"best_sellers": {"rows": []}}))
    monkeypatch.setattr(ms, "gross_margin", stub({"rows": []}))
    monkeypatch.setattr(ms, "variant_performance", stub({"sell_through": {"rows": []}}))
    monkeypatch.setattr(ms, "dead_stock", stub({"rows": []}))
    monkeypatch.setattr(ms, "weeks_of_supply", stub({"rows": []}))
    monkeypatch.setattr(ms, "return_analysis", stub({"rows": []}))
    monkeypatch.setattr(ms, "get_metric", stub({"rows": []}))
    monkeypatch.setattr(ms, "channel_sales", stub({"rows": []}))
    monkeypatch.setattr(ms, "branch_cashier", stub({"busy_hours": {"rows": []}}))
    monkeypatch.setattr(ms, "chat_funnel", stub({"rows": []}))
    monkeypatch.setattr(ms, "recent_orders", stub([]))
    monkeypatch.setattr(ms, "rank_insights", lambda cards, previous: [])
    monkeypatch.setattr(cards_router, "frontend_cards", lambda cards: [])

    async def _tz(session, tenant_id):
        return "Africa/Cairo"

    monkeypatch.setattr(cards_router, "tenant_timezone", _tz)


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_cards_metrics_run_concurrently_on_sibling_sessions(monkeypatch) -> None:
    tracker = _Tracker()
    _fake_metrics(monkeypatch, tracker)
    bound: list[object] = []

    async def fake_bind(session, tenant_id, **kwargs):
        bound.append(session)

    monkeypatch.setattr(cards_router, "bind_tenant", fake_bind)
    monkeypatch.setattr(
        cards_router, "_sibling_session_factory", lambda session: lambda: _FakeSession()
    )
    ctx = SimpleNamespace(
        tenant_id=uuid.uuid4(), session=object(), workspace_id=None, location_id=None
    )
    started = time.perf_counter()
    payload = await cards_router.analytics_cards(ctx, period="7d")
    elapsed = time.perf_counter() - started

    # 19 jobs x 50ms serial would be ~950ms; bounded fan-out (6) is ~4 waves.
    assert elapsed < 0.6, f"cards fan-out took {elapsed:.2f}s, expected parallel"
    assert 1 < tracker.max_active <= cards_router._METRIC_CONCURRENCY
    # Every sibling session got the tenant bound (RLS) before its query.
    assert len(bound) == len(tracker.sessions) == 19
    assert payload["cards"]["net_sales"]["value"] == "1"
    assert payload["cards"]["chat_funnel"] == {"rows": []}
    assert payload["previous"]["net_sales_trend"] == {"rows": []}
    assert payload["orders"] == []


@pytest.mark.asyncio
async def test_cards_stay_serial_on_connection_bound_session(monkeypatch) -> None:
    tracker = _Tracker()
    _fake_metrics(monkeypatch, tracker)
    # No sibling factory: the session handed in is the only one used.
    monkeypatch.setattr(cards_router, "_sibling_session_factory", lambda session: None)
    request_session = object()
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), session=request_session)
    payload = await cards_router.analytics_cards(ctx, period="7d")
    assert tracker.max_active == 1
    assert set(tracker.sessions) == {request_session}
    assert payload["cards"]["net_sales"]["value"] == "1"
