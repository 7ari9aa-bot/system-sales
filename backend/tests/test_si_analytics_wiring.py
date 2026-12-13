"""si_analytics wiring: governed metric tools inside the owner assistant.

Pins: the eight metric reads are views of one domain tool (18 total);
golden questions validate against the registered views and argument
schema; every result carries both periods labelled in Arabic; chart
blocks ride the same stored turn for chat and voice; grounding runs in
the answer-validation path; calculation bases match the dashboard (net
AOV, refunded/gross return rate) or carry an explicit Arabic basis
label; colour rows appear when colour data exists (Arabic axis keys).
"""

from __future__ import annotations

import inspect
import json
import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.response import validate_answer
from app.modules.analytics import metric_service, metric_tools, registry


def test_golden_questions_validate_against_registered_views() -> None:
    path = (
        pathlib.Path(__file__).parent.parent
        / "app/modules/analytics/evaluation/golden_questions.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["registry_version"] == registry.REGISTRY_VERSION
    assert len(data["questions"]) >= 100
    for item in data["questions"]:
        tool = item["expected_tool"]
        metric = item["expected_metric"]
        if tool is not None:
            assert tool in metric_tools.VIEW_NAMES, item
            # The expected call is schema-valid against the real tool args.
            args = si_tools.AnalyticsArgs(
                view=tool, metric_id=metric if tool == "get_metric" else None
            )
            assert args.view == tool
        if metric is not None:
            assert metric in registry.REGISTRY, item


def test_tool_descriptions_and_no_tenant_parameter() -> None:
    for tool in metric_tools.TOOL_DEFINITIONS:
        words = len(tool["description"].split())
        assert 80 <= words <= 180, (tool["name"], words)
        props = tool["parameters"]["properties"]
        assert "tenant_id" not in props and "tenant" not in props
    si_tools.register_si_tools()
    from app.modules.ai.tools import TOOLS

    spec = TOOLS["si_analytics"]
    assert 80 <= len(spec.description.split()) <= 180
    assert "tenant" not in spec.args_schema.model_fields
    assert len(si_tools.SI_TOOLS) == 21  # + si_marketing/si_marketing_control


def test_every_metric_carries_an_arabic_basis_label() -> None:
    assert set(registry.BASIS_AR) == set(registry.REGISTRY)
    assert all(label.strip() for label in registry.BASIS_AR.values())
    # The dashboard-defined figures say so; the rest name their own basis.
    assert "صافي المبيعات بعد خصم المرتجعات مقسوم على عدد الطلبات" in registry.BASIS_AR["aov"]
    assert "الداشبورد" in registry.BASIS_AR["return_rate"]
    assert "قبل المرتجعات" in registry.BASIS_AR["branch_performance"]
    for entry in registry.catalog():
        assert entry["basis_ar"]


def test_period_labels_name_both_windows_in_arabic() -> None:
    labels = metric_tools.period_labels(
        datetime(2026, 11, 10, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC)
    )
    assert labels["current"]["label_ar"] == "آخر 30 يوم (10 نوفمبر 2026 – 9 ديسمبر 2026)"
    assert (
        labels["comparison"]["label_ar"] == "الـ30 يوم اللي قبلهم (11 أكتوبر 2026 – 9 نوفمبر 2026)"
    )
    assert labels["current"]["days"] == labels["comparison"]["days"] == 30


def test_chart_spec_contract_shape() -> None:
    envelope = {
        "metric_id": "period_over_period",
        "name_ar": "المقارنة بالفترة اللي فاتت",
        # The REAL registry unit: the headline is the % change. This
        # fixture once said "money", which hid the live 450% bars.
        "unit": registry.REGISTRY["period_over_period"].unit,
        "current_net": "450.00",
        "previous_net": "560.00",
        "period": {
            "since": "2026-11-10T00:00:00+00:00",
            "until": "2026-12-10T00:00:00+00:00",
            "label_ar": "آخر 30 يوم",
        },
    }
    envelope["basis_ar"] = "صافي المبيعات بعد المرتجعات مقارنة بالفترة اللي قبلها"
    envelope["n"] = 2
    chart = metric_tools.chart_for("compare_periods", envelope)
    assert chart["type"] == "chart" and chart["chart_type"] == "bar"
    assert chart["unit"] == "currency" and chart["n"] == 2
    assert chart["basis_label"] == envelope["basis_ar"]
    assert chart["warnings"] == [] and chart["coverage"] is None
    assert chart["title"] and "مقارنة" in chart["subtitle"]
    assert chart["points"] == [
        {"label": "الفترة دي", "value": "450.00", "share": None},
        {"label": "الفترة اللي قبلها", "value": "560.00", "share": None},
    ]
    # No rows, no chart: a spec is earned by measured rows only.
    assert metric_tools.chart_for("list_metrics", {"metrics": []}) is None


async def test_permission_gates_refuse_before_any_read() -> None:
    with asking_with({"orders:read"}):
        with pytest.raises(ValidationError, match="finance:read"):
            await si_tools._analytics(None, uuid.uuid4(), view="compare_periods")
        with pytest.raises(ValidationError, match="finance:read"):
            await si_tools._analytics(
                None, uuid.uuid4(), view="get_metric", metric_id="gross_margin"
            )
        with pytest.raises(ValidationError, match="inventory:read"):
            await si_tools._analytics(None, uuid.uuid4(), view="dead_stock")


def test_grounding_runs_inside_answer_validation() -> None:
    payloads = [{"value": "450.00", "n": 2}]
    problems = validate_answer(
        "المبيعات 9999 على 2 طلب",
        {"450.00", "450", "2"},
        [],
        tool_payloads=payloads,
    )
    assert any("9999" in p for p in problems)
    assert (
        validate_answer(
            "المبيعات 450 على 2 طلب", {"450.00", "450", "2"}, [], tool_payloads=payloads
        )
        == []
    )


def test_chat_voice_parity_one_turn_builder() -> None:
    """Voice and chat arrive through one service and store one row shape."""
    from app.modules.ai.assistant.contracts import MODALITIES
    from app.modules.ai.assistant.service import AssistantTurnService
    from app.modules.ai.chat.turns import build_structured_blocks

    assert {"text", "live_voice"} <= set(MODALITIES)
    source = inspect.getsource(AssistantTurnService.run)
    assert "run_chat_turn" in source  # no second brain for voice

    class _Result:
        answer = "المبيعات 450"
        facts = []
        findings = []
        show_kpi_cards = True
        card_facts = []
        chart_blocks = [
            {
                "type": "chart",
                "chart_type": "bar",
                "title": "المقارنة",
                "subtitle": "آخر 30 يوم مقارنة بالـ30 يوم اللي قبلهم",
                "headline": "-19.6",
                "unit": "currency",
                "points": [{"label": "الفترة دي", "value": "450.00", "share": None}],
                "n": 2,
                "coverage": None,
                "basis_label": "صافي بعد المرتجعات",
                "warnings": [],
            }
        ]
        currency = "EGP"
        guardrail_reason = None
        saved_evidence_id = None
        run_id = None

        class data_quality:
            class status:
                value = "COMPLETE"

    blocks = build_structured_blocks(_Result())
    chart_blocks = [b for b in blocks if b["type"] == "chart"]
    assert chart_blocks and chart_blocks[0]["points"][0]["value"] == "450.00"
    assert chart_blocks[0]["basis_label"]
    # The wire schema accepts the block (closed vocabulary, chart included).
    from app.modules.ai.chat.schemas import ChartBlock

    assert ChartBlock.model_validate(chart_blocks[0]).chart_type == "bar"


async def _seed_sparse_pos_shop(db, tid: uuid.UUID) -> None:
    """The live sparse shape: gross 560, returns 110, net 450, 2 orders.

    Arabic axis keys (المقاس/اللون) exactly as the variant matrix writes
    them — the colour card must see the colour.
    """
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.models import InventoryBalance, InventoryMovement, Warehouse
    from app.modules.orders.models import Order, OrderItem
    from app.modules.pos.models import PosReceipt, PosRegister, PosReturnLine, PosSession
    from app.modules.purchasing.models import VariantCost

    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name="Sparse Buyer"
    )
    product = Product(tenant_id=tid, title="هودي", slug=f"h-{uuid.uuid4().hex[:8]}")
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        title="M أسود",
        option_values={"المقاس": "M", "اللون": "أسود"},
        price=Decimal("280"),
    )
    warehouse = Warehouse(tenant_id=tid, name="الفرع", code=f"W{uuid.uuid4().hex[:6]}")
    db.add_all([variant, warehouse])
    await db.flush()
    register = PosRegister(
        tenant_id=tid, name="كاشير 1", code=f"R{uuid.uuid4().hex[:6]}", warehouse_id=warehouse.id
    )
    db.add(register)
    await db.flush()
    session = PosSession(
        tenant_id=tid, register_id=register.id, status="CLOSED", opening_float=Decimal("0")
    )
    db.add(session)
    await db.flush()
    placed = datetime.now(UTC) - timedelta(days=1)
    orders = []
    for _ in range(2):
        order = Order(
            tenant_id=tid,
            customer_id=customer.id,
            number=f"SO-{uuid.uuid4().hex[:10].upper()}",
            status="completed",
            channel="pos",
            grand_total=Decimal("280.00"),
            placed_at=placed,
        )
        db.add(order)
        await db.flush()
        orders.append(order)
        db.add(
            OrderItem(
                tenant_id=tid,
                order_id=order.id,
                variant_id=variant.id,
                title="هودي",
                quantity=1,
                unit_price=Decimal("280"),
                total=Decimal("280.00"),
            )
        )
        db.add(
            PosReceipt(
                tenant_id=tid,
                order_id=order.id,
                session_id=session.id,
                number=f"RC-{uuid.uuid4().hex[:8]}",
                kind="sale",
                issued_at=placed,
            )
        )
        db.add(
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="out",
                quantity=1,
                reason="sale",
                reference_type="order",
                reference_id=order.id,
                balance_after=8,
                cost_value=Decimal("100.00"),
            )
        )
    return_receipt = PosReceipt(
        tenant_id=tid,
        order_id=orders[0].id,
        session_id=session.id,
        number=f"RT-{uuid.uuid4().hex[:8]}",
        kind="return",
        issued_at=placed,
    )
    db.add(return_receipt)
    await db.flush()
    db.add(
        PosReturnLine(
            tenant_id=tid,
            receipt_id=return_receipt.id,
            order_id=orders[0].id,
            variant_id=variant.id,
            quantity=1,
            unit_price=Decimal("280"),
            refund_total=Decimal("110.00"),
            reason="مقاس غلط",
        )
    )
    db.add(
        InventoryBalance(tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=8)
    )
    db.add(VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("100")))
    await db.flush()


async def test_sparse_bases_match_dashboard_and_colour_rows_show(db, tenant_ctx) -> None:
    from types import SimpleNamespace

    from app.modules.analytics.routers import cards as cards_router

    tid = tenant_ctx.tenant_id
    await _seed_sparse_pos_shop(db, tid)
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC)

    summary = await metric_service.sales_summary(db, tid, since=since, until=until)
    assert summary["net_sales"]["value"] == "450.00"
    # Dashboard AOV is net/orders = 225, not gross/orders = 280.
    assert summary["aov"]["value"] == "225.00"
    assert summary["aov"]["gross_aov"] == "280.00"
    assert "مقسوم على عدد الطلبات" in summary["aov"]["basis_ar"]

    returns = await metric_service.return_analysis(db, tid, since=since, until=until)
    # Dashboard return rate is refunded/gross by value = 19.6%, not 1/2 units.
    assert returns["value"] == "19.6"
    assert returns["units_rate_pct"] == "50.0"
    assert returns["refunded"] == "110.00"

    margin = await metric_service.gross_margin(db, tid, since=since, until=until)
    # Net item revenue 450, booked cost 200: profit 250, margin 55.6%.
    assert margin["gross_profit"] == "250.00"
    assert margin["value"] == "55.6"
    assert "بعد المرتجعات" in margin["basis_ar"]

    channel = await metric_service.channel_sales(db, tid, since=since, until=until)
    assert channel["value"] == "450.00"  # net of returns, not gross 560
    assert channel["rows"][0]["channel"] == "pos"

    variant = await metric_service.variant_performance(db, tid, since=since, until=until)
    colours = {r["label"]: r for r in variant["size_curve"]["by_colour"]}
    assert "أسود" in colours, variant["size_curve"]
    assert colours["أسود"]["units_sold"] == 1  # 2 sold - 1 returned

    payload = await cards_router.analytics_cards(
        SimpleNamespace(tenant_id=tid, session=db), period="30d"
    )
    items = {item["id"]: item for item in payload["items"]}
    assert items["orders_aov"]["secondary_value"] == "225.00"
    assert items["returns"]["value"] == "19.6"
    assert items["returns"]["secondary_value"] == "110.00"
    assert items["channel_split"]["rows"][0]["value"] == "450.00"
    assert all(item["basis_ar"] and item["basis_label"] for item in payload["items"])
    colour_rows = {r["label"]: r for r in items["size_colour_mover"]["colour_rows"]}
    assert colour_rows["أسود"]["value"] == 1
    assert items["size_colour_mover"]["size_rows"][0]["label"] == "M"


async def test_why_sales_dropped_facts_carry_comparison_period(db, tenant_ctx, monkeypatch) -> None:
    """Scripted model: «ليه المبيعات نزلت؟» via si_analytics compare_periods.

    The facts sent to the model must name BOTH periods (the live failure
    was an answer with no comparison period), and the turn must carry
    the chart block.
    """
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.models import Agent, AgentTool
    from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    tid = tenant_ctx.tenant_id
    await _seed_sparse_pos_shop(db, tid)
    await SettingsService(db, tid).set("analytics_agent.enabled", True, scope=Scope.TENANT)
    agent = Agent(
        tenant_id=tid,
        name="SI Agent",
        model="fast",
        system_prompt="analyze",
        kind="sales_intelligence",
    )
    db.add(agent)
    await db.flush()
    db.add(AgentTool(tenant_id=tid, agent_id=agent.id, name="si_analytics"))
    await db.flush()

    calls: list[dict] = []
    results = [
        ChatCompletionResult(
            content=None,
            tool_calls=[
                ToolCallRequest(
                    id="c1",
                    name="si_analytics",
                    arguments={"view": "compare_periods", "days": 30},
                )
            ],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
        ChatCompletionResult(
            content=(
                "صافي المبيعات 450 ج.م آخر 30 يوم، مقارنة بالـ30 يوم اللي قبلهم "
                "اللي كانت 0، وده على 2 طلب."
            ),
            tool_calls=[],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
    ]

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        calls.append({"messages": messages, "tools": tools})
        return results[min(len(calls), len(results)) - 1]

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    result = await run_sales_analysis(
        db,
        tid,
        agent_id=agent.id,
        question="ليه المبيعات نزلت؟",
        actor_permissions={"finance:read", "orders:read", "inventory:read"},
    )
    assert result.outcome.value == "ANSWERED"
    # The model was offered si_analytics and read both labelled periods.
    offered = {t["function"]["name"] for t in calls[0]["tools"]}
    assert "si_analytics" in offered
    sent_to_model = json.dumps(calls[1]["messages"], ensure_ascii=False, default=str)
    assert "comparison_period" in sent_to_model and "label_ar" in sent_to_model
    tool_result = result.tool_calls_made[0]["result"]
    assert "اللي قبلهم" in tool_result["summary"]["comparison_period"]["label_ar"]
    assert "آخر 30 يوم" in tool_result["summary"]["period"]["label_ar"]
    # Facts carry both windows; the chart rides the result for the turn row.
    windows = {(f["period_start"], f["period_end"]) for f in result.facts}
    assert len(windows) >= 2
    assert result.chart_blocks and result.chart_blocks[0]["chart_type"] == "bar"
    assert result.chart_blocks[0]["basis_label"]
    assert result.chart_blocks[0]["points"][0]["value"] == "450.00"
    # The points are money even though the headline unit is the % change
    # (live 2026-12-09 the bars read 450%/0%), and the sparse base warns
    # against a trend claim in the envelope the model reads.
    assert result.chart_blocks[0]["unit"] == "currency"
    assert result.chart_blocks[0]["headline_unit"] == "percent"
    assert any("اتجاه" in w for w in result.chart_blocks[0]["warnings"])
    # Card evidence is labelled Arabic — never the bare n («2»).
    card_labels = {f["metric"]: f.get("label_ar") for f in result.card_facts or []}
    assert card_labels.get("period_over_period_current_net") == "صافي مبيعات الفترة دي"
    assert card_labels.get("period_over_period_current_orders") == "عدد طلبات الفترة دي"


async def test_voice_final_frame_carries_stored_blocks() -> None:
    from app.modules.voice.application.browser_call import _tell

    frames = []

    async def send(frame):
        frames.append(frame)

    blocks = [{"type": "chart", "chart_type": "bar", "points": []}]
    await _tell(send, "assistant", "المبيعات 450", blocks=blocks)
    assert frames == [
        {
            "type": "transcript",
            "role": "assistant",
            "status": "final",
            "text": "المبيعات 450",
            "blocks": blocks,
        }
    ]
