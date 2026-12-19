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
from decimal import Decimal
from types import SimpleNamespace

import pytest

# ── #1a: the exact question routes to today's read ───────────────────────


# ── #1b: provider death after the read still answers with the figures ────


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


async def test_channels_view_reports_not_connected_then_connected(db, tenant_ctx):
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _shop_read
    from app.modules.platform.models import Integration

    tenant_id = tenant_ctx.tenant_id
    with asking_with({"settings:read"}):
        result = await _shop_read(db, tenant_id, view="channels")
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
        result = await _shop_read(db, tenant_id, view="channels")
    by_channel = {c["channel"]: c for c in result["summary"]["channels"]}
    assert by_channel["whatsapp"]["connected"] is True
    # Credentials/config never ride the read.
    assert "credentials" not in str(result) and "config" not in str(result["summary"])


async def test_channels_view_needs_settings_permission(db, tenant_ctx):
    from app.core.errors import ValidationError
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _shop_read

    with asking_with({"analytics:read"}), pytest.raises(ValidationError):
        await _shop_read(db, tenant_ctx.tenant_id, view="channels")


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


async def test_arabic_fuzzy_product_search_finds_the_linen_shirt(db, tenant_ctx):
    """«القميص الكتان» vs «قميص كتان أبيض» (35 pcs): article, order, partial."""
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _shop_read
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
            result = await _shop_read(db, tenant_id, view="product", query=query)
        assert result["status"] == "ok", query
        assert result["matches"][0]["title"] == "قميص كتان أبيض", query
        assert result["matches"][0]["available_total"] == 35, query


async def test_supplier_with_no_purchases_answers_explicit_zero(db, tenant_ctx):
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _finance_read
    from app.modules.purchasing.models import Supplier

    tenant_id = tenant_ctx.tenant_id
    db.add(Supplier(tenant_id=tenant_id, name="المتحدة", status="active"))
    await db.flush()
    with asking_with({"purchasing:read"}):
        result = await _finance_read(db, tenant_id, report="purchases", query="المتحدة", days=366)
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


async def test_product_total_fact_is_not_a_variant_figure(db, tenant_ctx):
    """White M = 5, product total = 35: both measured, distinctly scoped."""
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.tools import _shop_read
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.inventory.models import InventoryBalance, Warehouse

    tenant_id = tenant_ctx.tenant_id
    product = Product(
        tenant_id=tenant_id,
        title="قميص كتان أبيض",
        slug=f"linen-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    warehouse = Warehouse(tenant_id=tenant_id, name="Main", code=f"W{uuid.uuid4().hex[:4]}")
    db.add_all([product, warehouse])
    await db.flush()
    for color, size, qty in (("أبيض", "M", 5), ("أبيض", "L", 12), ("بيج", "M", 18)):
        variant = ProductVariant(
            tenant_id=tenant_id,
            product_id=product.id,
            sku=f"LN{uuid.uuid4().hex[:6]}",
            title=f"{color} / {size}",
            price=Decimal("450"),
            option_values={"color": color, "size": size},
        )
        db.add(variant)
        await db.flush()
        db.add(
            InventoryBalance(
                tenant_id=tenant_id,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                on_hand=qty,
                reserved=0,
            )
        )
    await db.flush()

    with asking_with({"products:read"}):
        result = await _shop_read(db, tenant_id, view="product", query="قميص كتان")
    totals = [f for f in result["facts"] if f["metric"] == "product_available_total"]
    assert totals and Decimal(str(totals[0]["value"])) == 35
    assert totals[0]["filters"]["title"] == "قميص كتان أبيض"
    variant_facts = [f for f in result["facts"] if f["metric"] == "variant_available"]
    values = {Decimal(str(f["value"])) for f in variant_facts}
    assert values == {Decimal(5), Decimal(12), Decimal(18)}
    assert {f["filters"]["color"] for f in variant_facts} == {"أبيض", "بيج"}

    with asking_with({"inventory:read"}):
        stock = await _shop_read(db, tenant_id, view="stock", query="قميص كتان")
    agg = [p for p in stock["summary"]["products"] if p["title"] == "قميص كتان أبيض"]
    assert agg and agg[0]["available"] == 35 and agg[0]["variants"] == 3
    assert any(
        f["metric"] == "product_stock_available" and Decimal(str(f["value"])) == 35
        for f in stock["facts"]
    )

    # Colour totals are their own measured facts: white = 17 (5+12),
    # beige = 18 — neither a variant figure nor the product total 35.
    colour = {
        f["filters"]["color"]: Decimal(str(f["value"]))
        for f in result["facts"]
        if f["metric"] == "product_color_available_total"
    }
    assert colour == {"أبيض": Decimal(17), "بيج": Decimal(18)}
    stock_colour = {
        f["filters"]["color"]: Decimal(str(f["value"]))
        for f in stock["facts"]
        if f["metric"] == "product_color_available_total"
    }
    assert stock_colour == {"أبيض": Decimal(17), "بيج": Decimal(18)}
    # No branch policy and no stored reorder level: the shop default (2)
    # applies, so a variant at 2 is low here exactly as on the dashboard;
    # stored 0 stays quiet. Branch policies (summed) win when they exist —
    # the same per-branch truth the stock screen and alerts use.
    assert (
        "COALESCE(MAX(pol.policy_min), MAX(s.reorder_level), :default_level)"
        in __import__(
            "app.modules.ai.agents.sales_intelligence.tools", fromlist=["_STOCK_SQL"]
        )._STOCK_SQL
    )


def test_plural_product_name_resolves_and_period_label_is_one_wording():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from app.modules.ai.agents.sales_intelligence.tools import _name_matches, _period_label

    assert _name_matches("قمصان", "قميص كتان أبيض")
    assert _name_matches("فساتين", "فستان أسود")
    assert _name_matches("بناطيل", "بنطلون جينز")
    # The owner's exact live phrasing: plural + gendered colour, and the
    # beige colour that lives only in option_values.
    assert _name_matches("قمصان كتان بيضاء", "قميص كتان أبيض", "أبيض / M", "أبيض", "M")
    assert _name_matches("قمصان كتان بيج", "قميص كتان أبيض", "بيج / M", "بيج", "M")
    assert not _name_matches("أحمد", "محمد علي")
    period = SimpleNamespace(
        start=datetime(2026, 11, 30, 22, tzinfo=UTC),  # 1 Dec 00:00 Cairo
        end=datetime(2026, 12, 11, 10, tzinfo=UTC),
        timezone="Africa/Cairo",
    )
    assert _period_label(period) == "الشهر ده من 1 لحد 11 ديسمبر"


def test_low_stock_payload_groups_every_low_variant():
    import inspect

    from app.modules.ai.agents.sales_intelligence import tools

    assert "low_stock_by_product" in inspect.getsource(tools._si_stock_status)
    assert "by_product" in inspect.getsource(tools._si_inventory_health)


def test_spoken_turn_caps_reach_the_loop():
    import inspect

    from app.modules.ai.runtime import AgentRunner

    # run() accepted max_tool_rounds_override and dropped it before _loop:
    # spoken turns ran the chat two-round loop and paid an extra model call.
    assert "max_tool_rounds_override=max_tool_rounds_override" in inspect.getsource(AgentRunner.run)
    assert "max_output_tokens_override" in inspect.signature(AgentRunner.run).parameters
