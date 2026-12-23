"""TEAM1 round 3 F: net top-products, structured return policy, marketing
locale from the org default language, and agent outcome metrics measured
from agent_runs/ai_handovers (no paid evaluation)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.organization_settings import marketing_locale
from app.modules.ai.agents.customer.grounding import check_grounding
from app.modules.ai.agents.customer.ledger import facts_from_tool_calls
from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import _si_top_products
from app.modules.ai.models import Agent, AgentRun, AIHandover
from app.modules.ai.tools import get_tool
from app.modules.conversations.models import Conversation
from app.modules.customers.models import Customer
from app.modules.orders.models import Order, OrderItem, OrderPayment, Refund
from app.modules.settings.registry import Scope
from app.modules.settings.service import SettingsService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_exchange import _customer, _register, _sellable_variant

pytestmark = pytest.mark.usefixtures("db")
NOW = datetime.now(UTC)


async def _till(db, tenant_ctx):
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    return PosService, pos_session, await _customer(db, tenant_ctx)


async def _online_order(db, tenant_ctx, customer, variant, *, status, qty, total, grand=None):
    order = Order(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        number=f"WEB-{uuid.uuid4().hex[:8]}",
        status=status,
        subtotal=Decimal(total),
        grand_total=Decimal(grand if grand is not None else total),
        placed_at=NOW,
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tenant_ctx.tenant_id,
            order_id=order.id,
            variant_id=variant.id,
            title=variant.title,
            sku=variant.sku,
            quantity=qty,
            unit_price=Decimal(total) / qty,
            total=Decimal(total),
        )
    )
    await db.flush()
    return order


def _skus(result):
    return [e["sku"] for e in result["summary"]["entries"]]


async def test_top_products_excludes_orders_that_did_not_stay_sold(db, tenant_ctx):
    _pos, _session, customer = await _till(db, tenant_ctx)
    kept = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    await _online_order(db, tenant_ctx, customer, kept, status="confirmed", qty=2, total="200.00")
    for status in ("cancelled", "draft", "returned", "refunded"):
        ghost = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
        await _online_order(db, tenant_ctx, customer, ghost, status=status, qty=9, total="900.00")

    result = await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=10)

    assert _skus(result) == [kept.sku]
    assert result["summary"]["entries"][0]["net_units"] == 2


async def test_top_products_online_revenue_is_net_of_discount_and_refund(db, tenant_ctx):
    _pos, _session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    # Lines total 200, invoice discount takes grand to 160: revenue is 160,
    # not the gross 200 the lines sum to.
    order = await _online_order(
        db, tenant_ctx, customer, variant, status="delivered", qty=2, total="200.00", grand="160.00"
    )
    payment = OrderPayment(
        tenant_id=tenant_ctx.tenant_id,
        order_id=order.id,
        method="card",
        status="captured",
        amount=Decimal("160.00"),
        paid_at=NOW,
    )
    db.add(payment)
    await db.flush()
    db.add(
        Refund(
            tenant_id=tenant_ctx.tenant_id,
            payment_id=payment.id,
            amount=Decimal("40.00"),
            status="processed",
            processed_at=NOW,
        )
    )
    await db.flush()

    entry = (await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5))["summary"][
        "entries"
    ][0]

    # 160 after discount, minus the 40 refund: a quarter of the order came
    # back, so a quarter of the product revenue goes with it.
    assert entry["revenue"] == "120.00"


async def test_top_products_ranks_by_net_units_not_gross(db, tenant_ctx):
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    returned_heavy = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    steady = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(returned_heavy.id), "quantity": 10}],
        tenders=[{"method": "cash", "amount": "1000.00"}],
    )
    await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(steady.id), "quantity": 5}],
        tenders=[{"method": "cash", "amount": "500.00"}],
    )
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(returned_heavy.id), "quantity": 9}],
        restock=True,
    )

    result = await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5)

    # Gross units would rank returned_heavy (10) first; net kept is 1 vs 5.
    assert _skus(result) == [steady.sku, returned_heavy.sku]
    net_facts = {
        f["filters"].get("sku"): f["value"]
        for f in result["facts"]
        if f["metric"] == "net_units_sold"
    }
    assert net_facts == {steady.sku: "5", returned_heavy.sku: "1"}


async def test_pos_top_products_excludes_voided_sale(db, tenant_ctx):
    from datetime import date

    from sqlalchemy import update

    PosService, pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 3}],
        tenders=[{"method": "cash", "amount": "300.00"}],
    )
    await db.execute(update(Order).where(Order.id == sold["order_id"]).values(status="cancelled"))
    await db.flush()

    rows = await PosService.top_products(
        db, tenant_ctx.tenant_id, since=date(2000, 1, 1), until=date(2100, 1, 1)
    )
    assert rows == []


async def test_structured_return_exchange_policy_facts(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    handler = get_tool("get_store_info").handler

    # Defaults are what the till enforces even before the merchant sets them,
    # and exchange 0 resolves to the return window.
    info = await handler(db, tenant_id, topic="return")
    policy = info["return_exchange_policy"]
    assert policy["return_max_days"] == 30
    assert policy["exchange_max_days"] == 30
    assert policy["return_window_is_default"] is True
    assert policy["branch_windows_may_differ"] is False
    # The raw-SQL defaults must stay the registry's defaults.
    from app.modules.settings.registry import get_definition

    assert policy["return_max_days"] == get_definition("pos.return_max_days").default
    assert policy["return_reasons"] == get_definition("pos.return_reasons").default
    assert "note" not in info  # structured facts exist; not "unpublished"
    facts = facts_from_tool_calls([{"name": "get_store_info", "status": "ok", "result": info}])
    assert check_grounding("الاسترجاع خلال 30 يوم", facts) is None
    assert check_grounding("الاسترجاع خلال 45 يوم", facts) is not None

    svc = SettingsService(db, tenant_id)
    await svc.set("pos.return_max_days", 14, scope=Scope.TENANT, user_id=tenant_ctx.user.id)
    await svc.set("pos.exchange_max_days", 21, scope=Scope.TENANT, user_id=tenant_ctx.user.id)
    info = await handler(db, tenant_id, topic="exchange")
    policy = info["return_exchange_policy"]
    assert (policy["return_max_days"], policy["exchange_max_days"]) == (14, 21)
    assert policy["return_window_is_default"] is False

    # A branch override means the shop-wide number is not a promise everywhere.
    from app.modules.identity.models import Location

    branch = Location(tenant_id=tenant_id, workspace_id=tenant_ctx.tenant.workspace_id, name="فرع")
    db.add(branch)
    await db.flush()
    await svc.set(
        "pos.return_max_days",
        7,
        scope=Scope.BRANCH,
        scope_id=branch.id,
        user_id=tenant_ctx.user.id,
    )
    info = await handler(db, tenant_id, topic="return")
    assert info["return_exchange_policy"]["branch_windows_may_differ"] is True
    assert info["return_exchange_policy"]["return_max_days"] == 14

    # Unrelated topics do not carry it.
    info = await handler(db, tenant_id, topic="shipping")
    assert "return_exchange_policy" not in info


async def test_marketing_locale_follows_org_default_language(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    assert await marketing_locale(db, tenant_id) == "ar-EG"

    svc = SettingsService(db, tenant_id)
    await svc.set(
        "organization.default_language", "en", scope=Scope.TENANT, user_id=tenant_ctx.user.id
    )
    assert await marketing_locale(db, tenant_id) == "en"

    # And the brain request the marketing chat builds carries it.
    from types import SimpleNamespace

    from app.modules.marketing import workspace_service

    seen = {}

    class FakeBrain:
        async def draft(self, request):
            seen["locale"] = request.locale
            return SimpleNamespace(
                headline="H",
                body="B",
                cta="C",
                provenance=SimpleNamespace(model_id="m", model_pin="p", request_id=uuid.uuid4()),
            )

    await workspace_service.chat(
        db,
        tenant_id=tenant_id,
        workspace_id=None,
        user_id=tenant_ctx.user.id,
        message="write a post",
        brain=FakeBrain(),
    )
    assert seen["locale"] == "en"


async def test_agent_outcome_metrics_from_runs_and_handovers(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    agent = Agent(tenant_id=t, kind="customer", name="A", is_active=True)
    db.add(agent)
    await db.flush()

    async def conversation():
        customer = Customer(tenant_id=t, name="C", phone=f"+2010{uuid.uuid4().int % 10**8:08d}")
        db.add(customer)
        await db.flush()
        conv = Conversation(tenant_id=t, customer_id=customer.id, channel="whatsapp", status="open")
        db.add(conv)
        await db.flush()
        return conv

    contained = await conversation()
    handed = await conversation()
    # Two contained runs (1s, 3s) and one handed-over run (2s), one failure.
    for conv, status, seconds in (
        (contained, "succeeded", 1),
        (contained, "succeeded", 3),
        (handed, "succeeded", 2),
        (handed, "failed", 2),
    ):
        db.add(
            AgentRun(
                tenant_id=t,
                agent_id=agent.id,
                conversation_id=conv.id,
                status=status,
                started_at=NOW,
                finished_at=NOW + timedelta(seconds=seconds),
            )
        )
    db.add(
        AIHandover(
            tenant_id=t,
            conversation_id=handed.id,
            reason="customer_request",
            status="resolved",
            resolved_at=NOW + timedelta(minutes=30),
            outcome="answered",
        )
    )
    await db.flush()

    with asking_with({"ai:read", "conversations:read", "settings:read"}):
        result = await T._si_reply_agent(db, t, days=30)
    metrics = result["summary"]["outcome_metrics"]
    assert metrics["runs_total"] == 4
    assert metrics["conversations"] == 2
    assert metrics["conversations_contained"] == 1
    assert metrics["containment_pct"] == "50.0"
    assert metrics["handover_rate_pct"] == "50.0"
    assert metrics["run_success_pct"] == "75.0"
    assert metrics["latency_runs"] == 4
    assert metrics["latency_p50_ms"] == 2000
    assert metrics["latency_p95_ms"] == 2850
    assert metrics["handovers_by_reason"] == [
        {"reason": "customer_request", "count": 1, "share_pct": "100.0"}
    ]
    assert metrics["handovers_resolved"] == 1
    assert metrics["handover_outcomes"] == {"answered": 1}
    fact_metrics = {f["metric"] for f in result["facts"]}
    assert "reply_agent_containment_pct" in fact_metrics
    assert "reply_agent_latency_p95_ms" in fact_metrics


async def test_agent_outcome_metrics_empty_window_is_null_not_zero(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    db.add(Agent(tenant_id=t, kind="customer", name="A", is_active=True))
    await db.flush()
    with asking_with({"ai:read", "conversations:read"}):
        result = await T._si_reply_agent(db, t, days=30)
    metrics = result["summary"]["outcome_metrics"]
    assert metrics["containment_pct"] is None
    assert metrics["latency_p50_ms"] is None
    assert metrics["handovers_by_reason"] == []
