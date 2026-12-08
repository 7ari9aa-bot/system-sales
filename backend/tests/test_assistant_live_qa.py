"""Live Q&A failures, 2026-12-08 ~22:24 EET (production, Ybsbys43).

Luna asked the assistant live and verified against the system:

1. «بعت بكام النهارده؟» failed three times («فشل الرد من جهتنا»,
   «تعذّر إكمال هذا الرد», retry a no-op) while the sales log held
   gross 560 / returns 110 / net 450.
2. Navigation labels were invented/abbreviated («الكاشير ← المبيعات»,
   «صحة الاتصال», loyalty path cut short).
3. WhatsApp troubleshooting never checked the live state (not connected).
4. Plan pricing omitted the VAT exclusion.
5. An unrequested returns card rode a how-to answer.

Each test below pins one of those, with the exact Arabic question shape
where the failure had one.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

# ── #1a: the exact question routes to today's read ───────────────────────


def test_todays_sales_question_routes_to_todays_metric():
    from app.modules.ai.agents.sales_intelligence.router import route

    routed = route("بعت بكام النهارده؟", today=date(2026, 12, 8))
    assert routed == [
        {
            "name": "si_metric",
            "arguments": {"mode": "value", "metric_name": "delivered_revenue", "days": 1},
        }
    ]


# ── #1b: provider death after the read still answers with the figures ────


async def _seed_till_today(db, tenant_id):
    """Today at the till: gross 560, returns 110, net 450 — the live shape."""
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customers.models import Customer
    from app.modules.inventory.models import Warehouse
    from app.modules.orders.models import Order
    from app.modules.pos.models import PosReceipt, PosRegister, PosReturnLine, PosSession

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
    customer = Customer(tenant_id=tenant_id, name="C", phone=f"+2010{uuid.uuid4().int % 10**8:08d}")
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
    sale = PosReceipt(
        tenant_id=tenant_id,
        order_id=order.id,
        session_id=shift.id,
        number=f"RC-{uuid.uuid4().hex[:8]}",
        kind="sale",
        issued_at=now - timedelta(hours=1),
    )
    db.add(sale)
    product = Product(
        tenant_id=tenant_id, title="P", slug=f"p-{uuid.uuid4().hex[:8]}", status="active"
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"S{uuid.uuid4().hex[:6]}",
        price=Decimal("110"),
    )
    db.add(variant)
    await db.flush()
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
    await db.flush()


async def test_provider_failure_after_the_read_answers_with_measured_figures(
    db, tenant_ctx, monkeypatch
):
    """The model call dies; the read already measured 560. The owner gets
    the figure on the failure floor, not a failed turn."""
    from app.core.errors import ExternalProviderError
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.models import Agent
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    tenant_id = tenant_ctx.tenant_id
    await SettingsService(db, tenant_id).set("analytics_agent.enabled", True, scope=Scope.TENANT)
    agent = Agent(
        tenant_id=tenant_id,
        name="SI Agent",
        model="fast",
        system_prompt="analyze",
        kind="sales_intelligence",
    )
    db.add(agent)
    await db.flush()
    await _seed_till_today(db, tenant_id)

    async def dead_gateway(self, session, tid, *, alias, messages, tools=None, **kwargs):
        raise ExternalProviderError("provider unavailable")

    monkeypatch.setattr(AIGateway, "chat", dead_gateway)

    result = await run_sales_analysis(
        db,
        tenant_id,
        agent_id=agent.id,
        question="بعت بكام النهارده؟",
        actor_permissions={"analytics:read", "finance:read", "orders:read"},
    )
    assert "560" in result.answer, result.answer
    # Reliability round 2: the measured floor is a real answer now, not a
    # failure notice with numbers under it.
    assert "الرد رجع فاضي" not in result.answer, result.answer
    assert result.guardrail_reason is None


# ── #1c: re-sending a failed turn re-runs it ─────────────────────────────


async def test_replayed_failed_turn_is_retryable_only_when_latest(db, tenant_ctx):
    from app.modules.ai.chat.service import replay_is_retryable
    from app.modules.ai.models import Agent, AIChatMessage, AIChatThread

    tenant_id = tenant_ctx.tenant_id
    agent = Agent(tenant_id=tenant_id, name="SI", model="fast", kind="sales_intelligence")
    db.add(agent)
    await db.flush()
    thread = AIChatThread(
        tenant_id=tenant_id,
        agent_id=agent.id,
        created_by_user_id=tenant_ctx.user.id,
        title="t",
        status="active",
        context={},
        summary_through_seq=0,
    )
    db.add(thread)
    await db.flush()

    def row(seq, role, status):
        return AIChatMessage(
            tenant_id=tenant_id,
            thread_id=thread.id,
            sequence_no=seq,
            role=role,
            status=status,
            content="بعت بكام النهارده؟" if role == "user" else "",
            error_code="run_failed" if status == "failed" else None,
        )

    user1, failed1 = row(1, "user", "completed"), row(2, "assistant", "failed")
    db.add_all([user1, failed1])
    await db.flush()
    assert await replay_is_retryable(db, tenant_ctx, thread, user_row=user1, reply=failed1)

    user2, done2 = row(3, "user", "completed"), row(4, "assistant", "completed")
    db.add_all([user2, done2])
    await db.flush()
    # An older failed slot must not re-answer the newer question.
    assert not await replay_is_retryable(db, tenant_ctx, thread, user_row=user1, reply=failed1)
    # A completed answer replays verbatim, never re-runs.
    assert not await replay_is_retryable(db, tenant_ctx, thread, user_row=user2, reply=done2)


# ── #2 + #4: literal labels, loyalty path, VAT ───────────────────────────

_INVENTED = [
    r"(?<!وال)الكاشير ←",
    r"الإعدادات ← القنوات(?! والرسائل)",
    r"← صحة الاتصال",
    r"الإعدادات ← المحل(?! والفروع)",
    r"الإعدادات ← الموظفين",
    r"الإعدادات ← الإيصال",
    r"الإعدادات ← المرتجعات(?! والخصومات)",
    r"الإعدادات ← الإشعارات",
    r"الإعدادات ← الخطة(?! والفوترة)",
    r"الإعدادات ← متقدم",
]


def test_knowledge_carries_only_literal_ui_labels():
    from app.modules.ai.system_knowledge import load_chunks

    for chunk in load_chunks():
        text = f"{chunk.title}|{chunk.path}|{chunk.body}"
        for pattern in _INVENTED:
            assert not re.search(pattern, text), f"{chunk.id}: {pattern}"


def test_return_and_channels_and_loyalty_paths_are_literal():
    from app.modules.ai.system_knowledge import load_chunks

    by_id = {c.id: c for c in load_chunks()}
    assert by_id["flow-return"].path == "القائمة الجانبية ← المرتجع"
    assert "«المرتجع»" in by_id["flow-return"].body
    assert by_id["settings-channels"].title == "القنوات والرسائل"
    assert by_id["fix-channel-not-working"].path == "الإعدادات ← القنوات والرسائل"
    assert by_id["notbuilt-loyalty"].path == "الإعدادات ← المرتجعات والخصومات ← نقاط الولاء"


def test_plan_prices_state_the_vat_exclusion():
    from app.modules.ai.system_knowledge import load_chunks, retrieve

    for chunk in load_chunks():
        if chunk.kind == "plan":
            assert "غير شاملة ضريبة القيمة المضافة" in chunk.body, chunk.id
            assert "14%" in chunk.body and "15%" in chunk.body, chunk.id
    # The numbers gate lets the answer state them.
    from app.modules.ai.system_knowledge import knowledge_numbers

    numbers = knowledge_numbers(retrieve("الخطة الاحترافية بكام؟"))
    assert {"14", "15"} <= numbers


def test_knowledge_context_orders_literal_quoting():
    from app.modules.ai.system_knowledge import render_context

    block, chunks = render_context("أعمل مرتجع ازاي؟")
    assert chunks
    assert "EXACTLY" in block and "never shorten" in block
    assert "القائمة الجانبية ← المرتجع" in block


# ── #3: live channel state ───────────────────────────────────────────────


def test_channel_trouble_routes_to_live_state_but_howto_does_not():
    from app.modules.ai.agents.sales_intelligence.router import route

    today = date(2026, 12, 8)
    assert route("ليه واتساب مش شغال؟", today=today) == [
        {"name": "si_shop", "arguments": {"view": "channels"}}
    ]
    assert route("واتساب مربوط؟", today=today) == [
        {"name": "si_shop", "arguments": {"view": "channels"}}
    ]
    assert route("ازاي أربط واتساب؟", today=today) is None


async def test_channels_view_reports_not_connected_then_connected(db, tenant_ctx):
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _si_shop
    from app.modules.platform.models import Integration

    tenant_id = tenant_ctx.tenant_id
    with asking_with({"settings:read"}):
        result = await _si_shop(db, tenant_id, view="channels")
    by_channel = {c["channel"]: c for c in result["summary"]["channels"]}
    assert by_channel["whatsapp"]["status"] == "not_connected"
    assert by_channel["whatsapp"]["connected"] is False
    assert len(by_channel) == 6

    db.add(
        Integration(
            tenant_id=tenant_id,
            provider="whatsapp",
            kind="channel",
            status="active",
            config={},
            credentials={},
        )
    )
    await db.flush()
    with asking_with({"settings:read"}):
        result = await _si_shop(db, tenant_id, view="channels")
    by_channel = {c["channel"]: c for c in result["summary"]["channels"]}
    assert by_channel["whatsapp"]["connected"] is True
    # Credentials/config never ride the read.
    assert "credentials" not in str(result) and "config" not in str(result["summary"])


async def test_channels_view_needs_settings_permission(db, tenant_ctx):
    from app.core.errors import ValidationError
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _si_shop

    with asking_with({"analytics:read"}), pytest.raises(ValidationError):
        await _si_shop(db, tenant_ctx.tenant_id, view="channels")


# ── #5: cards only when figures were asked ───────────────────────────────


def _result_with_facts(show_kpi_cards: bool):
    from app.modules.analytics.contracts import DataQuality, DataQualityStatus

    return SimpleNamespace(
        answer="من «المرتجع» في القائمة الجانبية.",
        facts=[
            {
                "metric": "refund_amount",
                "value": "110",
                "unit": "EGP",
                "window": "30d",
            }
        ],
        findings=[],
        data_quality=DataQuality(status=DataQualityStatus.COMPLETE),
        guardrail_reason=None,
        saved_evidence_id=None,
        run_id=None,
        show_kpi_cards=show_kpi_cards,
    )


def test_howto_answer_carries_no_kpi_card():
    from app.modules.ai.chat.turns import build_structured_blocks

    blocks = build_structured_blocks(_result_with_facts(False))
    assert [b["type"] for b in blocks] == ["text"]
    blocks = build_structured_blocks(_result_with_facts(True))
    assert "kpi" in [b["type"] for b in blocks]


# ── Additional live failures (full-access review, same evening) ──────────


def test_live_shapes_route_before_the_model():
    from app.modules.ai.agents.sales_intelligence.router import route

    today = date(2026, 12, 8)
    assert route("رقم 01012345678 اشترى ايه؟", today=today) == [
        {"name": "si_shop", "arguments": {"view": "customer", "query": "01012345678"}}
    ]
    assert route("القميص الكتان فاضل منه كام؟", today=today) == [
        {"name": "si_shop", "arguments": {"view": "product", "query": "القميص الكتان"}}
    ]
    assert route("اشترينا من المتحدة بكام؟", today=today) == [
        {
            "name": "si_finance",
            "arguments": {"report": "purchases", "query": "المتحده", "days": 366},
        }
    ]
    # One window, the question's own: today, not today-plus-a-year.
    assert route("وكيل الرد عمل ايه النهارده؟", today=today) == [
        {"name": "si_shop", "arguments": {"view": "reply_agent", "days": 1}}
    ]


async def test_arabic_fuzzy_product_search_finds_the_linen_shirt(db, tenant_ctx):
    """«القميص الكتان» vs «قميص كتان أبيض» (35 pcs): article, order, partial."""
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _si_shop
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.inventory.models import InventoryBalance, Warehouse

    tenant_id = tenant_ctx.tenant_id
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
    warehouse = Warehouse(tenant_id=tenant_id, name="Main", code=f"W{uuid.uuid4().hex[:4]}")
    db.add_all([variant, warehouse])
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tenant_id,
            variant_id=variant.id,
            warehouse_id=warehouse.id,
            on_hand=35,
            reserved=0,
        )
    )
    await db.flush()

    for query in ("القميص الكتان", "كتان قميص", "قميص كتان", "القميص"):
        with asking_with({"products:read"}):
            result = await _si_shop(db, tenant_id, view="product", query=query)
        assert result["status"] == "ok", query
        assert result["matches"][0]["title"] == "قميص كتان أبيض", query
        assert result["matches"][0]["available_total"] == 35, query


async def test_supplier_with_no_purchases_answers_explicit_zero(db, tenant_ctx):
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _si_finance
    from app.modules.purchasing.models import Supplier

    tenant_id = tenant_ctx.tenant_id
    db.add(Supplier(tenant_id=tenant_id, name="المتحدة", status="active"))
    await db.flush()
    with asking_with({"purchasing:read"}):
        result = await _si_finance(db, tenant_id, report="purchases", query="المتحدة", days=366)
    assert result["status"] == "ok"
    assert result["summary"]["purchased_total"] == "0.00"
    assert any(
        f["metric"] == "purchased_total" and Decimal(str(f["value"])) == 0 for f in result["facts"]
    )
    assert any("0.00" in note for note in result["limitations"])


def test_cards_never_contradict_or_fill_with_zero():
    from app.modules.ai.chat.turns import build_structured_blocks

    result = _result_with_facts(True)
    # Two customers named أحمد: same labels, different values.
    result.facts = [
        {"metric": "customer_total_spent", "value": "0", "unit": "money", "window": "30d"},
        {"metric": "customer_order_count", "value": "0", "unit": "count", "window": "30d"},
        {"metric": "customer_total_spent", "value": "560", "unit": "money", "window": "30d"},
        {"metric": "customer_order_count", "value": "2", "unit": "count", "window": "30d"},
    ]
    blocks = build_structured_blocks(result)
    assert [b for b in blocks if b["type"] == "kpi"] == []

    # Six zero reply-agent facts: no «رقم» filler cards.
    result.facts = [
        {"metric": f"reply_agent_{name}", "value": "0", "unit": "count", "window": "1d"}
        for name in ("runs", "failed_runs", "open_escalations")
    ]
    blocks = build_structured_blocks(result)
    assert [b for b in blocks if b["type"] == "kpi"] == []

    # A real number beside zeros keeps only the real card.
    result.facts = [
        {"metric": "reply_agent_runs", "value": "7", "unit": "count", "window": "1d"},
        {"metric": "reply_agent_failed_runs", "value": "0", "unit": "count", "window": "1d"},
    ]
    kpis = [b for b in build_structured_blocks(result) if b["type"] == "kpi"]
    assert [(b["metric"], b["value"]) for b in kpis] == [("reply_agent_runs", "7")]
