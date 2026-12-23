"""Owner-assistant permission audit fixes.

Five holes, one file:

1. Direct analytics routes answered any tenant member; margin/profit rode
   along. Figure routes now declare ``analytics:read`` and margin/profit
   fields need ``finance:read``.
2. ``si_sales_analysis`` / ``si_audience`` reads checked nothing per
   focus/view (per-read table in test_si_permissions_per_read), and the
   analyses / deep-analysis paths ran as an unknown asker.
3. ``_strip_analytics_money`` was a denylist: envelope ``value`` and
   ``avg_receipt`` leaked. Allowlist now; branch/cashier money reclassified.
4. ``GET /ai/approvals`` payloads and ``GET /ai/usage/summary`` answered
   any member.
5. An agent budget cap replaced the tenant cap; a negative cap was
   unlimited. Both caps bite; negative blocks.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

import app.core.model_registry  # noqa: F401  (loads every model so FKs resolve alone)
from app.core.errors import PermissionDeniedError


def _route_codes(router, path: str, method: str = "GET") -> set[str]:
    """RBAC codes a route declares, walking its whole dependency tree."""
    for route in router.routes:
        if getattr(route, "path", None) == path and method in route.methods:
            codes: set[str] = set()
            stack = list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


# --- 1. direct analytics routes -------------------------------------------


def test_every_analytics_figure_route_declares_analytics_read():
    from app.modules.analytics.routers._deps import router

    for path in (
        "/analytics/catalog",
        "/analytics/cards",
        "/analytics/metric/{metric_id}",
        "/analytics/metrics/definitions",
        "/analytics/metrics/{metric_name}",
        "/analytics/revenue/summary",
        "/analytics/daily-series",
        "/analytics/inventory/stock-health",
        "/analytics/overview",
        "/analytics/retention",
    ):
        assert "analytics:read" in _route_codes(router, path), path


def _envelope(metric_id, **extra):
    base = {
        "metric_id": metric_id,
        "unit": "count",
        "status": "ok",
        "value": None,
        "n": 10,
        "coverage": None,
        "period": {"since": "2026-12-01T00:00:00+00:00", "until": "2026-12-31T00:00:00+00:00"},
        "freshness": {"tier": "live", "as_of": "2026-12-31T00:00:00+00:00"},
        "warnings": [],
        "rows": [],
        "registry_version": "5",
    }
    base.update(extra)
    return base


def test_margin_profit_redaction_covers_derived_cards_and_deltas():
    from app.modules.analytics import metric_service, metric_tools
    from app.modules.analytics.routers.cards import frontend_cards

    cards = {
        "net_sales": _envelope("net_sales", unit="money", value="1000", currency="EGP"),
        "orders_count": _envelope("orders_count", value=10),
        "aov": _envelope("aov", unit="money", value="100"),
        "period_over_period": _envelope("period_over_period", unit="pct", value="5.0", delta="50"),
        "net_sales_trend": _envelope("net_sales_trend", unit="money", value="1000"),
        "gross_margin": _envelope(
            "gross_margin",
            unit="pct",
            value="40.0",
            gross_profit="400",
            net_revenue="1000",
            rows=[{"label": "shirts", "units": 10, "gross_profit": "400", "margin_pct": "40.0"}],
        ),
        "most_profitable": _envelope(
            "most_profitable",
            unit="money",
            value="400",
            rows=[{"title": "shirt", "units": 10, "gross_profit": "400"}],
        ),
        "best_sellers": _envelope(
            "best_sellers",
            value=10,
            rows=[{"title": "shirt", "units": 10, "net_revenue": "1000", "gross_profit": "400"}],
        ),
        "sell_through": _envelope("sell_through", unit="pct", value="50.0"),
        "dead_stock": _envelope("dead_stock", unit="money", value="300"),
        "return_rate": _envelope("return_rate", unit="pct", value="2.0", refunded="20"),
        "channel_sales": _envelope("channel_sales", unit="money", value="1000"),
        "size_curve": _envelope("size_curve", unit="pct", value="50.0"),
    }
    previous = {
        "gross_margin": _envelope("gross_margin", unit="pct", value="35.0", gross_profit="300"),
        "orders_count": _envelope("orders_count", value=10),
    }
    metric_tools.redact_margin_profit(cards)
    metric_tools.redact_margin_profit(previous)

    # Revenue stays (analytics readers see it); margin/profit is gone
    # everywhere, including inside best-seller rows and the profit ranking.
    assert cards["net_sales"]["value"] == "1000"
    assert cards["gross_margin"]["value"] is None
    assert "gross_profit" not in cards["gross_margin"]
    assert cards["gross_margin"]["rows"] == [{"label": "shirts", "units": 10}]
    assert cards["most_profitable"]["value"] is None
    assert cards["most_profitable"]["rows"] == []
    assert "gross_profit" not in cards["best_sellers"]["rows"][0]

    deltas = metric_service.comparison_deltas(cards, previous)
    assert deltas["gross_profit"]["delta_abs"] is None

    items = {item["id"]: item for item in frontend_cards(cards)}
    assert items["gross_profit"]["value"] is None
    assert items["gross_profit"]["secondary_value"] is None
    assert items["gross_profit"]["rows"] == []
    assert items["net_sales"]["value"] == "1000"


async def test_one_metric_margin_refused_without_finance(monkeypatch):
    from app.modules.analytics.routers import cards as cards_router

    ctx = SimpleNamespace(
        session=object(), tenant_id=uuid.uuid4(), permission_codes={"analytics:read"}
    )
    with pytest.raises(PermissionDeniedError, match="finance:read"):
        await cards_router.one_metric(ctx, "gross_margin")
    with pytest.raises(PermissionDeniedError, match="finance:read"):
        await cards_router.one_metric(ctx, "most_profitable")

    async def _get_metric(session, tenant_id, metric_id, **kwargs):
        return _envelope(
            metric_id,
            value=10,
            rows=[{"title": "shirt", "units": 10, "net_revenue": "1000", "gross_profit": "400"}],
        )

    monkeypatch.setattr(cards_router.metric_service, "get_metric", _get_metric)
    envelope = await cards_router.one_metric(ctx, "best_sellers")
    assert "gross_profit" not in envelope["rows"][0]
    assert envelope["rows"][0]["net_revenue"] == "1000"


# --- 2. analyses paths carry the asker -------------------------------------


async def test_create_sales_analysis_passes_actor_permissions_and_user(monkeypatch):
    from app.modules.ai.agents.sales_intelligence import agent as si_agent
    from app.modules.ai.core import resolver
    from app.modules.ai.routers import sales as sales_router

    seen = {}

    async def _resolve(session, tenant_id, kind):
        return SimpleNamespace(id=uuid.uuid4())

    async def _ensure(session, tenant_id, agent_id):
        return None

    async def _run(session, tenant_id, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            outcome=SimpleNamespace(value="answered"),
            answer="ok",
            findings=[],
            facts=[],
            data_quality=SimpleNamespace(status=SimpleNamespace(value="ok")),
            guardrail_reason=None,
        )

    monkeypatch.setattr(resolver, "resolve_agent_by_kind", _resolve)
    monkeypatch.setattr(si_agent, "ensure_si_tools", _ensure)
    monkeypatch.setattr(si_agent, "run_sales_analysis", _run)

    user_id = uuid.uuid4()
    ctx = SimpleNamespace(
        session=object(),
        tenant_id=uuid.uuid4(),
        user=SimpleNamespace(id=user_id),
        permission_codes={"analytics:read", "finance:read"},
    )
    await sales_router.create_sales_analysis(
        ctx, sales_router.SalesAnalysisRequest(question="كام؟")
    )
    assert seen["actor_permissions"] == {"analytics:read", "finance:read"}
    assert seen["user_id"] == user_id


class _FakeSession:
    async def execute(self, *args, **kwargs):
        return SimpleNamespace(rowcount=1)


def _deep_job(actor_user_id):
    return SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        correlation_id=str(uuid.uuid4()),
        actor_user_id=actor_user_id,
    )


def _patch_deep(monkeypatch, *, permissions):
    """Wire the deep-analysis handler's collaborators; return the run capture."""
    from app.modules.ai.agents.sales_intelligence import agent as si_agent
    from app.modules.ai.core import resolver
    from app.modules.analytics import persistence
    from app.modules.billing.services.entitlements import EntitlementService
    from app.modules.identity import deps as identity_deps

    seen = {}

    async def _load(session, tenant_id, analysis_id):
        return {"question": "ليه؟"}

    async def _can(session, tenant_id, capability):
        return True

    async def _ctx(session, *, user_id, tenant_id):
        return SimpleNamespace(permission_codes=set(permissions))

    async def _resolve(session, tenant_id, kind):
        return SimpleNamespace(id=uuid.uuid4(), model="strong")

    async def _run(session, tenant_id, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            outcome=SimpleNamespace(value="answered"), answer="ok", findings=[], facts=[]
        )

    monkeypatch.setattr(persistence, "load_analysis", _load)
    monkeypatch.setattr(EntitlementService, "can", staticmethod(_can))
    monkeypatch.setattr(identity_deps, "build_tenant_context_for_user", _ctx)
    monkeypatch.setattr(resolver, "resolve_agent_by_kind", _resolve)
    monkeypatch.setattr(si_agent, "run_sales_analysis", _run)
    return seen


async def test_deep_analysis_reresolves_actor_permissions_at_run(monkeypatch):
    from app.workers.job_runner import _si_deep_analysis

    seen = _patch_deep(monkeypatch, permissions={"analytics:read", "customers:read"})
    actor = uuid.uuid4()
    result = await _si_deep_analysis(_FakeSession(), _deep_job(actor))
    assert result["outcome"] == "answered"
    assert seen["actor_permissions"] == {"analytics:read", "customers:read"}
    assert seen["user_id"] == actor


async def test_deep_analysis_fails_closed_when_analytics_revoked(monkeypatch):
    from app.workers.job_runner import _si_deep_analysis

    seen = _patch_deep(monkeypatch, permissions={"orders:read"})
    result = await _si_deep_analysis(_FakeSession(), _deep_job(uuid.uuid4()))
    assert result["outcome"] == "FAILED"
    assert seen == {}, "the run happened after analytics:read was revoked"


async def test_deep_analysis_without_actor_holds_nothing(monkeypatch):
    from app.workers.job_runner import _si_deep_analysis

    seen = _patch_deep(monkeypatch, permissions={"analytics:read", "finance:read"})
    result = await _si_deep_analysis(_FakeSession(), _deep_job(None))
    assert result["outcome"] == "answered"
    assert seen["actor_permissions"] == set()
    assert seen["user_id"] is None


# --- 3. allowlist redaction -------------------------------------------------


def test_strip_analytics_money_allowlist_closes_the_audit_holes():
    from app.modules.ai.agents.sales_intelligence.tools import _strip_analytics_money
    from app.modules.analytics import metric_tools

    assert metric_tools.METRIC_PERMISSIONS["branch_performance"] == "finance:read"
    assert metric_tools.METRIC_PERMISSIONS["cashier_performance"] == "finance:read"

    result = {
        "branch_performance": _envelope(
            "branch_performance",
            unit="money",
            value="9999",
            rows=[{"branch_name": "A", "receipts": 3, "sales": "9999"}],
            # a field nobody has classified yet must drop, not ship
            future_money_field="12345",
            evidence={"result": {"value": "9999"}},
        ),
        "cashier_performance": _envelope(
            "cashier_performance",
            unit="money",
            rows=[
                {
                    "cashier_name": "x",
                    "receipts": 3,
                    "shifts": 1,
                    "sales": "9999",
                    "avg_receipt": "3333",
                }
            ],
        ),
        "dead_stock": _envelope(
            "dead_stock",
            unit="money",
            value="7777",
            rows=[{"product_title": "shirt", "on_hand": 5, "value_at_cost": "7777"}],
            ageing_bands=[{"band": "90_plus", "units": 5, "value_at_cost": "7777"}],
        ),
        "best_sellers": _envelope(
            "best_sellers",
            value=10,
            rows=[{"title": "shirt", "units": 10, "net_revenue": "1000", "gross_profit": "400"}],
            chart={
                "type": "chart",
                "unit": "count",
                "headline": "10",
                "headline_unit": "count",
                "points": [{"label": "shirt", "value": "10", "share": "100.0"}],
            },
        ),
        "sell_through": _envelope("sell_through", unit="pct", value="50.0"),
        "gross_margin": _envelope(
            "gross_margin",
            unit="pct",
            value="40.0",
            gross_profit="400",
            chart={"type": "chart", "unit": "percent", "points": [{"label": "a", "value": "40"}]},
        ),
    }
    _strip_analytics_money(result)

    branch = result["branch_performance"]
    assert branch["value"] is None, "the envelope value itself leaked"
    assert branch["rows"] == [{"branch_name": "A", "receipts": 3}]
    assert "future_money_field" not in branch
    assert "evidence" not in branch

    cashier_row = result["cashier_performance"]["rows"][0]
    assert "avg_receipt" not in cashier_row and "sales" not in cashier_row
    assert cashier_row["receipts"] == 3

    dead = result["dead_stock"]
    assert dead["value"] is None
    assert dead["rows"] == [{"product_title": "shirt", "on_hand": 5}]
    assert dead["ageing_bands"] == [{"band": "90_plus", "units": 5}]

    best = result["best_sellers"]
    assert best["value"] == 10
    assert best["rows"] == [{"title": "shirt", "units": 10}]
    assert best["chart"]["points"] == [{"label": "shirt", "value": "10"}]

    assert result["sell_through"]["value"] == "50.0"
    margin = result["gross_margin"]
    assert margin["value"] is None and "gross_profit" not in margin
    assert "chart" not in margin, "a margin chart is the margin in another shape"


# --- 4. approvals + usage ---------------------------------------------------


def test_approvals_and_usage_declare_their_gates():
    from app.modules.ai.routers.governance import router as governance_router
    from app.modules.ai.routers.observability import router as observability_router

    assert _route_codes(governance_router, "/ai/approvals") == {"ai:approve"}
    assert _route_codes(observability_router, "/ai/usage/summary") == {"billing:read"}


# --- 5. budget: both caps, negative blocks ----------------------------------


def test_resolve_caps_returns_tenant_and_agent():
    from app.modules.ai.budget import _resolve_caps

    agent_id = uuid.uuid4()
    policies = [
        SimpleNamespace(agent_id=None, hard_cap=Decimal("10"), on_exceed="block"),
        SimpleNamespace(agent_id=agent_id, hard_cap=Decimal("1000"), on_exceed="warn"),
        SimpleNamespace(agent_id=uuid.uuid4(), hard_cap=Decimal("5"), on_exceed="block"),
    ]
    caps = _resolve_caps(policies, agent_id)
    assert [(cap, scope) for cap, _oe, scope, _p in caps] == [
        (Decimal("10"), None),
        (Decimal("1000"), agent_id),
    ]
    # No tenant policy: the deployment default is the tenant ceiling, and an
    # agent policy does not replace it.
    caps = _resolve_caps(policies[1:], agent_id)
    assert len(caps) == 2 and caps[0][1] == "block" and caps[0][2] is None


async def _budget_agent(db, tenant_id):
    from app.modules.ai.models import Agent

    agent = Agent(
        tenant_id=tenant_id,
        kind="customer",
        name="Budgeted",
        model="fast",
        system_prompt="s",
        is_active=True,
    )
    db.add(agent)
    await db.flush()
    return agent


def _patch_spend(monkeypatch, *, month_by_scope):
    import app.modules.ai.budget as budget_module

    async def _month(_session, _tenant_id, *, agent_id=None):
        return month_by_scope.get(agent_id, Decimal("0"))

    async def _zero(_session, _tenant_id, *, agent_id=None):
        return Decimal("0")

    monkeypatch.setattr(budget_module, "_month_spend", _month)
    monkeypatch.setattr(budget_module, "_reserved_spend", _zero)
    monkeypatch.setattr(budget_module, "_day_spend", _zero)


async def test_a_generous_agent_cap_does_not_lift_the_tenant_cap(db, tenant_ctx, monkeypatch):
    from app.modules.ai.budget import AIBudgetExhaustedError, reserve_budget
    from app.modules.ai.models import BudgetPolicy

    tenant_id = tenant_ctx.tenant_id
    agent = await _budget_agent(db, tenant_id)
    db.add_all(
        [
            BudgetPolicy(
                tenant_id=tenant_id, period="monthly", hard_cap=Decimal("10"), on_exceed="block"
            ),
            BudgetPolicy(
                tenant_id=tenant_id,
                agent_id=agent.id,
                period="monthly",
                hard_cap=Decimal("1000"),
                on_exceed="block",
            ),
        ]
    )
    await db.flush()
    _patch_spend(monkeypatch, month_by_scope={None: Decimal("10"), agent.id: Decimal("1")})

    with pytest.raises(AIBudgetExhaustedError):
        await reserve_budget(db, tenant_id, agent_id=agent.id, estimated_cost=Decimal("0.01"))


async def test_the_agent_cap_still_bites_under_a_generous_tenant_cap(db, tenant_ctx, monkeypatch):
    from app.modules.ai.budget import AIBudgetExhaustedError, reserve_budget
    from app.modules.ai.models import BudgetPolicy

    tenant_id = tenant_ctx.tenant_id
    agent = await _budget_agent(db, tenant_id)
    db.add_all(
        [
            BudgetPolicy(
                tenant_id=tenant_id, period="monthly", hard_cap=Decimal("1000"), on_exceed="block"
            ),
            BudgetPolicy(
                tenant_id=tenant_id,
                agent_id=agent.id,
                period="monthly",
                hard_cap=Decimal("5"),
                on_exceed="block",
            ),
        ]
    )
    await db.flush()
    _patch_spend(monkeypatch, month_by_scope={None: Decimal("6"), agent.id: Decimal("5")})

    with pytest.raises(AIBudgetExhaustedError):
        await reserve_budget(db, tenant_id, agent_id=agent.id, estimated_cost=Decimal("0.01"))


@pytest.mark.parametrize("scope", ["tenant", "agent"])
async def test_a_negative_cap_blocks_instead_of_unlimited(db, tenant_ctx, monkeypatch, scope):
    from app.modules.ai.budget import AIBudgetExhaustedError, reserve_budget
    from app.modules.ai.models import BudgetPolicy

    tenant_id = tenant_ctx.tenant_id
    agent = await _budget_agent(db, tenant_id)
    # Even on_exceed=warn: a negative cap is corrupt data, and corrupt
    # fails closed.
    db.add(
        BudgetPolicy(
            tenant_id=tenant_id,
            agent_id=agent.id if scope == "agent" else None,
            period="monthly",
            hard_cap=Decimal("-5"),
            on_exceed="warn",
        )
    )
    await db.flush()
    _patch_spend(monkeypatch, month_by_scope={})

    with pytest.raises(AIBudgetExhaustedError, match="negative"):
        await reserve_budget(db, tenant_id, agent_id=agent.id, estimated_cost=Decimal("0.01"))


async def test_zero_warn_tenant_cap_still_reserves_against_the_agent_cap(
    db, tenant_ctx, monkeypatch
):
    from app.modules.ai.budget import reserve_budget
    from app.modules.ai.models import BudgetPolicy

    tenant_id = tenant_ctx.tenant_id
    agent = await _budget_agent(db, tenant_id)
    db.add_all(
        [
            BudgetPolicy(
                tenant_id=tenant_id, period="monthly", hard_cap=Decimal("0"), on_exceed="warn"
            ),
            BudgetPolicy(
                tenant_id=tenant_id,
                agent_id=agent.id,
                period="monthly",
                hard_cap=Decimal("100"),
                on_exceed="block",
            ),
        ]
    )
    await db.flush()
    _patch_spend(monkeypatch, month_by_scope={})

    reservation_id = await reserve_budget(
        db, tenant_id, agent_id=agent.id, estimated_cost=Decimal("0.01")
    )
    assert reservation_id is not None


async def test_enforce_budget_checks_both_scopes(db, tenant_ctx, monkeypatch):
    from app.modules.ai.budget import AIBudgetExhaustedError, enforce_budget
    from app.modules.ai.models import BudgetPolicy

    tenant_id = tenant_ctx.tenant_id
    agent = await _budget_agent(db, tenant_id)
    db.add_all(
        [
            BudgetPolicy(
                tenant_id=tenant_id, period="monthly", hard_cap=Decimal("10"), on_exceed="block"
            ),
            BudgetPolicy(
                tenant_id=tenant_id,
                agent_id=agent.id,
                period="monthly",
                hard_cap=Decimal("1000"),
                on_exceed="block",
            ),
        ]
    )
    await db.flush()
    _patch_spend(monkeypatch, month_by_scope={None: Decimal("10"), agent.id: Decimal("1")})

    with pytest.raises(AIBudgetExhaustedError):
        await enforce_budget(db, tenant_id, agent_id=agent.id)
