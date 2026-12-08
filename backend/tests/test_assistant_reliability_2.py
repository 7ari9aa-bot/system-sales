"""Assistant reliability round 2, 2026-12-08 ~22:58 EET (production re-ask).

After PR #199 Luna re-asked 8 questions live: 4 correct first try, but
«بعت بكام النهارده؟» showed fallback numbers under a failure notice,
«أعمل مرتجع ازاي؟» came back empty with an irrelevant returns card, and
«الخطة الاحترافية بكام؟» failed completely. Evidence cards were labelled
but inconsistent (stock answer card showed price 450/366d, not 35).

Root causes pinned here: an empty model reply was accepted as final (no
retry), routed questions run on the `fallback` alias the gateway never
fails over from, and the failure floor knew measured facts only — never
the knowledge chunk that already held the return steps / plan price.

Contract: with a provider that returns empty (or errors) the assistant
retries ONCE on a different alias, then answers deterministically from
what was measured/retrieved. All 8 exact questions answer first try.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

QUESTIONS = [
    "بعت بكام النهارده؟",
    "أعمل مرتجع ازاي؟",
    "الخطة الاحترافية بكام؟",
    "القميص الكتان فاضل منه كام؟",
    "رقم 01012345678 اشترى ايه؟",
    "إيجنت العملاء عمل ايه النهارده؟",
    "ليه واتساب مش شغال؟",
    "اشترينا من المتحدة بكام؟",
]

PERMISSIONS = {
    "analytics:read",
    "finance:read",
    "orders:read",
    "products:read",
    "customers:read",
    "purchasing:read",
    "settings:read",
    "ai:read",
    "conversations:read",
    "inventory:read",
}


def test_reply_agent_question_shape_routes():
    from app.modules.ai.agents.sales_intelligence.router import route

    assert route("إيجنت العملاء عمل ايه النهارده؟", today=date(2026, 12, 8)) == [
        {"name": "si_shop", "arguments": {"view": "reply_agent", "days": 1}}
    ]


async def _seed_shop(db, tenant_id):
    """The live shape: till today gross 560 / returns 110 / net 450, linen
    shirt 35 pcs at 450, customer 01012345678 who bought, supplier المتحدة
    with no purchases, no WhatsApp row, a customer reply agent."""
    import app.modules.conversations.models  # noqa: F401 — registers conversations FK target
    from app.modules.ai.models import Agent, AgentRun
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customers.models import Customer
    from app.modules.inventory.models import InventoryBalance, Warehouse
    from app.modules.orders.models import Order, OrderPayment, Refund
    from app.modules.pos.models import PosReceipt, PosRegister, PosReturnLine, PosSession
    from app.modules.purchasing.models import Supplier

    now = datetime.now(UTC)
    warehouse = Warehouse(tenant_id=tenant_id, name="Main", code=f"W{uuid.uuid4().hex[:4]}")
    db.add(warehouse)
    await db.flush()
    register = PosRegister(
        tenant_id=tenant_id, name="Till", code=f"R{uuid.uuid4().hex[:4]}", warehouse_id=warehouse.id
    )
    db.add(register)
    await db.flush()
    shift = PosSession(
        tenant_id=tenant_id,
        register_id=register.id,
        status="OPEN",
        opening_float=Decimal("100"),
        opened_at=now - timedelta(hours=2),
    )
    db.add(shift)
    await db.flush()
    customer = Customer(tenant_id=tenant_id, name="أحمد", phone="01012345678")
    db.add(customer)
    await db.flush()
    order = Order(
        tenant_id=tenant_id,
        number=f"O-{uuid.uuid4().hex[:8]}",
        customer_id=customer.id,
        status="confirmed",
        grand_total=Decimal("560"),
        placed_at=now - timedelta(hours=1),
    )
    db.add(order)
    await db.flush()
    db.add(
        PosReceipt(
            tenant_id=tenant_id,
            order_id=order.id,
            session_id=shift.id,
            number=f"RC-{uuid.uuid4().hex[:8]}",
            kind="sale",
            issued_at=now - timedelta(hours=1),
        )
    )
    product = Product(
        tenant_id=tenant_id,
        title="قميص كتان أبيض",
        slug=f"linen-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"LN{uuid.uuid4().hex[:6]}",
        title="أبيض",
        price=Decimal("450"),
    )
    db.add(variant)
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tenant_id, variant_id=variant.id, warehouse_id=warehouse.id, on_hand=35
        )
    )
    returned = PosReceipt(
        tenant_id=tenant_id,
        order_id=order.id,
        session_id=shift.id,
        number=f"RR-{uuid.uuid4().hex[:8]}",
        kind="return",
        issued_at=now - timedelta(minutes=30),
    )
    db.add(returned)
    await db.flush()
    db.add(
        PosReturnLine(
            tenant_id=tenant_id,
            receipt_id=returned.id,
            order_id=order.id,
            variant_id=variant.id,
            quantity=1,
            unit_price=Decimal("110"),
            refund_total=Decimal("110"),
        )
    )
    # The POS return's refund row, as the real return service writes it:
    # net_revenue (delivered - processed refunds) then measures 450.
    payment = OrderPayment(
        tenant_id=tenant_id,
        order_id=order.id,
        method="cash",
        status="captured",
        amount=Decimal("560"),
        paid_at=now - timedelta(hours=1),
    )
    db.add(payment)
    await db.flush()
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=Decimal("110"),
            status="processed",
            processed_at=now - timedelta(minutes=30),
        )
    )
    db.add(Supplier(tenant_id=tenant_id, name="المتحدة", status="active"))
    reply_agent = Agent(
        tenant_id=tenant_id, name="وكيل الرد", model="fast", kind="customer", is_active=True
    )
    db.add(reply_agent)
    await db.flush()
    for status in ("succeeded", "succeeded", "failed"):
        db.add(AgentRun(tenant_id=tenant_id, agent_id=reply_agent.id, status=status))
    await db.flush()


async def _si_agent(db, tenant_id):
    from app.modules.ai.models import Agent
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_id).set("analytics_agent.enabled", True, scope=Scope.TENANT)
    agent = Agent(
        tenant_id=tenant_id,
        name="SI Agent",
        model="strong",
        system_prompt="analyze",
        kind="sales_intelligence",
    )
    db.add(agent)
    await db.flush()
    return agent


def _empty_gateway(calls: list):
    from app.modules.ai.providers import ChatCompletionResult

    async def empty(self, session, tid, *, alias, messages, tools=None, **kwargs):
        calls.append(alias)
        return ChatCompletionResult(
            content="", tool_calls=[], tokens_in=10, tokens_out=0, raw_model="test"
        )

    return empty


async def test_all_eight_questions_answer_first_try_with_empty_provider(
    db, tenant_ctx, monkeypatch
):
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
    from app.modules.ai.gateway import AIGateway

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)

    calls: list = []
    monkeypatch.setattr(AIGateway, "chat", _empty_gateway(calls))

    answers = {}
    for question in QUESTIONS:
        before = len(calls)
        result = await run_sales_analysis(
            db,
            tenant_id,
            agent_id=agent.id,
            question=question,
            actor_permissions=set(PERMISSIONS),
        )
        answers[question] = result
        # One automatic retry on a different alias before any floor.
        assert len(calls) - before == 2, (question, calls[before:])
        assert calls[before] != calls[before + 1], (question, calls[before:])
        # A real answer, never the failure notice.
        assert "الرد رجع فاضي" not in result.answer, (question, result.answer)
        assert result.answer.strip(), question

    sales = answers["بعت بكام النهارده؟"].answer
    assert "560" in sales and "450" in sales and "النهارده" in sales, sales

    howto = answers["أعمل مرتجع ازاي؟"].answer
    assert "«المرتجع»" in howto and "فاتورة" in howto, howto
    assert answers["أعمل مرتجع ازاي؟"].show_kpi_cards is False

    plan = answers["الخطة الاحترافية بكام؟"].answer
    assert "1500" in plan and "14%" in plan, plan
    assert "ضريبة القيمة المضافة" in plan, plan

    stock = answers["القميص الكتان فاضل منه كام؟"].answer
    assert "35" in stock and "قطعة" in stock, stock

    phone = answers["رقم 01012345678 اشترى ايه؟"].answer
    assert "أحمد" in phone and "560" in phone, phone

    reply = answers["إيجنت العملاء عمل ايه النهارده؟"].answer
    assert "النهارده" in reply and "3" in reply, reply

    whatsapp = answers["ليه واتساب مش شغال؟"].answer
    assert "مش مربوط" in whatsapp, whatsapp
    assert "«الإعدادات ← القنوات والرسائل»" in whatsapp, whatsapp

    supplier = answers["اشترينا من المتحدة بكام؟"].answer
    assert "المتحدة" in supplier and "0" in supplier and "ج.م" in supplier, supplier


async def test_empty_then_good_reply_retries_on_another_alias(db, tenant_ctx, monkeypatch):
    """The retry is the first fix: a transient empty reply never reaches
    the owner when the second attempt answers."""
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.providers import ChatCompletionResult

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)

    calls: list = []

    async def flaky(self, session, tid, *, alias, messages, tools=None, **kwargs):
        calls.append(alias)
        if len(calls) == 1:
            return ChatCompletionResult(
                content="  ", tool_calls=[], tokens_in=10, tokens_out=0, raw_model="test"
            )
        return ChatCompletionResult(
            content="بعت النهارده بـ560 ج.م إجمالي، وصافي بعد المرتجعات 450 ج.م.",
            tool_calls=[],
            tokens_in=10,
            tokens_out=20,
            raw_model="test",
        )

    monkeypatch.setattr(AIGateway, "chat", flaky)
    result = await run_sales_analysis(
        db,
        tenant_id,
        agent_id=agent.id,
        question="بعت بكام النهارده؟",
        actor_permissions=set(PERMISSIONS),
    )
    assert len(calls) == 2 and calls[0] != calls[1], calls
    assert "560" in result.answer and "الرد رجع فاضي" not in result.answer


async def test_provider_error_then_good_reply_retries(db, tenant_ctx, monkeypatch):
    from app.core.errors import ExternalProviderError
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.providers import ChatCompletionResult

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)

    calls: list = []

    async def flaky(self, session, tid, *, alias, messages, tools=None, **kwargs):
        calls.append(alias)
        if len(calls) == 1:
            raise ExternalProviderError("provider unavailable")
        return ChatCompletionResult(
            content="الخطة الاحترافية بـ1500 ج.م شهرياً غير شاملة ضريبة القيمة المضافة 14%.",
            tool_calls=[],
            tokens_in=10,
            tokens_out=20,
            raw_model="test",
        )

    monkeypatch.setattr(AIGateway, "chat", flaky)
    result = await run_sales_analysis(
        db,
        tenant_id,
        agent_id=agent.id,
        question="الخطة الاحترافية بكام؟",
        actor_permissions=set(PERMISSIONS),
    )
    assert len(calls) == 2 and calls[0] != calls[1], calls
    assert "1500" in result.answer


# ── Evidence cards: only what proves the answer ──────────────────────────


def _blocks(facts, *, currency="EGP", card_facts=None, answer="إجابة"):
    from app.modules.ai.chat.turns import build_structured_blocks
    from app.modules.analytics.contracts import DataQuality, DataQualityStatus

    result = SimpleNamespace(
        answer=answer,
        facts=facts,
        card_facts=card_facts,
        currency=currency,
        findings=[],
        data_quality=DataQuality(status=DataQualityStatus.COMPLETE),
        guardrail_reason=None,
        saved_evidence_id=None,
        run_id=None,
        show_kpi_cards=True,
    )
    return [b for b in build_structured_blocks(result) if b["type"] == "kpi"]


def test_stock_card_is_the_stock_not_the_price():
    facts = [
        {"metric": "variant_price", "value": "450", "unit": "money", "window": "366d"},
        {"metric": "variant_available", "value": "35", "unit": "count", "window": "366d"},
        {"metric": "variant_sold_total", "value": "2", "unit": "count", "window": "366d"},
    ]
    kpis = _blocks(facts, card_facts=[facts[1]])
    assert [(b["metric"], b["value"], b["unit"], b["window"]) for b in kpis] == [
        ("variant_available", "35", "pieces", "")
    ]


def test_money_card_carries_currency_and_today_window():
    facts = [
        {"metric": "delivered_revenue", "value": "560", "unit": "money", "window": "1d"},
        {"metric": "net_revenue", "value": "450", "unit": "money", "window": "1d"},
    ]
    kpis = _blocks(facts)
    assert [(b["value"], b["unit"], b["window"]) for b in kpis] == [
        ("560", "EGP", "1d"),
        ("450", "EGP", "1d"),
    ]


def test_supplier_card_is_the_purchased_total_only():
    facts = [
        {"metric": "purchased_total", "value": "1200", "unit": "money", "window": "366d"},
        {"metric": "purchase_orders", "value": "3", "unit": "count", "window": "366d"},
        {"metric": "purchase_order_total", "value": "1200", "unit": "money", "window": "366d"},
    ]
    kpis = _blocks(facts, card_facts=[facts[0]])
    assert [(b["metric"], b["unit"]) for b in kpis] == [("purchased_total", "EGP")]
