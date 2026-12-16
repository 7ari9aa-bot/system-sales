"""Assistant provider root cause + no templates/regex + voice/chat parity.

HAMED, 2026-12-09: «متحطيش أي قوالب أو ريجكس في المساعد!!!! ... بالنسبة
للمزود افحصي السبب الجذري لسبب الفشل» and «الفويس والشات الاتنين منظومة
واحدة».

Root causes pinned here (evidence in the log):
1. The answer round was downgraded to the cheap ``fallback`` alias — the
   one alias the gateway never fails over from.
2. The streamed answer round dropped the reasoning controls, so a
   reasoning pass ate the output budget and came back think-only/empty.
3. No output-token floor and a 0.7 temperature default for a figures
   assistant.
4. Empty content was retried once on a DIFFERENT (weaker) alias, then a
   deterministic floor answered in the model's place.

Contract now: the model decides every read, writes every answer on the
agent's own alias (chat and voice alike), an empty/error reply retries
same-alias first then fallback, and a provider that still cannot answer
fails the turn honestly. No router, no scope regex, no floor.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

QUESTIONS = [
    "بعت بكام النهارده؟",
    "القميص الكتان فاضل منه كام؟",
    "رقم 01012345678 اشترى ايه قبل كده؟",
    "اشترينا من المتحدة للملابس بكام؟",
    "إيجنت العملاء عمل ايه النهارده؟",
    "أعمل مرتجع ازاي؟",
    "ليه واتساب مش شغال عندي؟",
    "الخطة الاحترافية بكام؟",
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

# What a competent model chooses for each question, and the answer it
# writes from the tool result / knowledge chunk it was handed. The test
# double below plays the MODEL (choosing reads is its job); production
# code contains no such mapping.
_SCRIPT = {
    "بعت بكام النهارده؟": (
        [("si_sales_metrics", {"mode": "value", "metric_name": "delivered_revenue", "days": 1})],
        "بعت النهارده بـ560 ج.م إجمالي، وصافي بعد المرتجعات 450 ج.م.",
        ("560", "450"),
    ),
    "القميص الكتان فاضل منه كام؟": (
        [("si_product_lookup", {"view": "product", "query": "القميص الكتان"})],
        "القميص الكتان فاضل منه 35 قطعة.",
        ("35",),
    ),
    "رقم 01012345678 اشترى ايه قبل كده؟": (
        [("si_customer_lookup", {"query": "01012345678"})],
        "أحمد اشترى قبل كده بـ560 ج.م.",
        ("560",),
    ),
    "اشترينا من المتحدة للملابس بكام؟": (
        [("si_purchasing", {"view": "purchases", "query": "المتحدة", "days": 366})],
        "اشترينا من المتحدة بـ0 ج.م، مفيش مشتريات مسجلة منها.",
        ("0",),
    ),
    "إيجنت العملاء عمل ايه النهارده؟": (
        [("si_reply_agent", {"days": 1})],
        "إيجنت العملاء اشتغل النهارده 3 مرات.",
        ("3",),
    ),
    "أعمل مرتجع ازاي؟": (
        [],
        "من «المرتجع» في القائمة الجانبية، اختار فاتورة البيع وحدد الأصناف المرتجعة.",
        ("المرتجع", "فاتورة"),
    ),
    "ليه واتساب مش شغال عندي؟": (
        [("si_shop_admin", {"view": "channels"})],
        "واتساب مش مربوط عندك أصلاً. اربطه من «الإعدادات ← القنوات والرسائل».",
        ("مش مربوط",),
    ),
    "الخطة الاحترافية بكام؟": (
        [],
        "الخطة الاحترافية بـ1500 ج.م شهرياً، غير شاملة ضريبة القيمة المضافة 14%.",
        ("1500", "14%"),
    ),
}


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
    # "Today" is the shop's calendar day (the EG tenant's Africa/Cairo
    # clock), not UTC's: seeded an hour ago in UTC, the sale falls on
    # yesterday's shop day in the first two hours after Cairo midnight
    # and today's metrics honestly measure zero. Compress the offsets
    # into the part of the shop day that has elapsed so the whole shape
    # — shift, sale, return — stays inside today at any wall-clock time.
    from zoneinfo import ZoneInfo

    shop_now = now.astimezone(ZoneInfo("Africa/Cairo"))
    day_start = shop_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    scale = min(1.0, (now - day_start) / timedelta(hours=2))
    opened_at = now - timedelta(hours=2) * scale
    sold_at = now - timedelta(hours=1) * scale
    returned_at = now - timedelta(minutes=30) * scale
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
        opened_at=opened_at,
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
        placed_at=sold_at,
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
            issued_at=sold_at,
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
        issued_at=returned_at,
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
        paid_at=sold_at,
    )
    db.add(payment)
    await db.flush()
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=Decimal("110"),
            status="processed",
            processed_at=returned_at,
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


class _ScriptedModel:
    """A gateway double that behaves like the model: it chooses the reads
    on the decision round and writes the answer from what came back.
    ``fail`` injects provider failures: ("empty"|"error", count) applied
    to the first ``count`` calls, or ("always_empty"|"always_error", 0).
    """

    def __init__(self, fail: tuple[str, int] | None = None):
        self.calls: list[dict] = []
        self.fail = fail

    async def __call__(self, session, tid, *, alias, messages, tools=None, **kwargs):
        from app.core.errors import ExternalProviderError
        from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest

        self.calls.append({"alias": alias, "tools": tools, "messages": messages, **kwargs})
        n = len(self.calls)
        if self.fail:
            kind, count = self.fail
            if kind == "always_empty" or (kind == "empty" and n <= count):
                return ChatCompletionResult(
                    content="",
                    tool_calls=[],
                    tokens_in=10,
                    tokens_out=0,
                    raw_model="test",
                    finish_reason="length",
                )
            if kind == "always_error" or (kind == "error" and n <= count):
                raise ExternalProviderError("provider unavailable")

        question = next(
            (q for q in QUESTIONS if any(q in str(m.get("content") or "") for m in messages)),
            None,
        )
        assert question, [m.get("content") for m in messages]
        tool_calls, answer, _ = _SCRIPT[question]
        saw_tool_result = any(m.get("role") == "tool" for m in messages)
        if tools and tool_calls and not saw_tool_result:
            return ChatCompletionResult(
                content=None,
                tool_calls=[
                    ToolCallRequest(id=f"c{i}", name=name, arguments=args)
                    for i, (name, args) in enumerate(tool_calls)
                ],
                tokens_in=10,
                tokens_out=5,
                raw_model="test",
            )
        return ChatCompletionResult(
            content=answer, tool_calls=[], tokens_in=10, tokens_out=20, raw_model="test"
        )


async def _ask(db, tenant_id, agent_id, question):
    from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis

    return await run_sales_analysis(
        db,
        tenant_id,
        agent_id=agent_id,
        question=question,
        actor_permissions=set(PERMISSIONS),
    )


def _assert_call_controls(
    model: _ScriptedModel, calls: list[dict] | None = None, *, min_max_tokens: int = 1024
):
    for call in model.calls if calls is None else calls:
        # Every round on the agent's own alias unless the retry chain had
        # to fall back; never a downgraded answer round.
        assert call["alias"] in ("strong", "fallback"), call
        assert (call.get("max_tokens") or 0) >= min_max_tokens, call
        assert call.get("temperature", 1) <= 0.3, call


async def test_all_eight_questions_model_driven_normal(db, tenant_ctx, monkeypatch):
    from app.modules.ai.gateway import AIGateway

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)
    model = _ScriptedModel()
    monkeypatch.setattr(AIGateway, "chat", model)

    for question in QUESTIONS:
        before = len(model.calls)
        result = await _ask(db, tenant_id, agent.id, question)
        _, answer, needles = _SCRIPT[question]
        assert result.answer == answer, (question, result.answer)
        for needle in needles:
            assert needle in result.answer
        calls = model.calls[before:]
        assert all(c["alias"] == "strong" for c in calls), (question, calls)
        # The decision round was offered the tools; the model chose.
        assert calls[0]["tools"], question
    _assert_call_controls(model)


@pytest.mark.parametrize("kind", ["empty", "error"])
async def test_all_eight_questions_recover_from_one_provider_failure(
    db, tenant_ctx, monkeypatch, kind
):
    """Empty-then-good and error-then-good, for every exact question: the
    retry is on the SAME alias first, and the answer is the model's."""
    from app.modules.ai.gateway import AIGateway

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)

    for question in QUESTIONS:
        model = _ScriptedModel(fail=(kind, 1))
        monkeypatch.setattr(AIGateway, "chat", model)
        result = await _ask(db, tenant_id, agent.id, question)
        assert result.answer == _SCRIPT[question][1], (kind, question, result.answer)
        assert model.calls[0]["alias"] == "strong"
        assert model.calls[1]["alias"] == "strong", (kind, question, model.calls)
        _assert_call_controls(model)


async def test_retry_chain_falls_back_only_after_same_alias_fails(db, tenant_ctx, monkeypatch):
    from app.modules.ai.gateway import AIGateway

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)
    model = _ScriptedModel(fail=("empty", 2))
    monkeypatch.setattr(AIGateway, "chat", model)

    result = await _ask(db, tenant_id, agent.id, "بعت بكام النهارده؟")
    assert "560" in result.answer
    # Same-alias retry only (HAMED model rule): never a weaker fallback.
    assert [c["alias"] for c in model.calls[:3]] == ["strong", "strong", "strong"]


@pytest.mark.parametrize("kind", ["always_empty", "always_error"])
async def test_provider_truly_down_fails_honestly_no_template(db, tenant_ctx, monkeypatch, kind):
    from app.core.errors import ExternalProviderError
    from app.modules.ai.gateway import AIGateway

    tenant_id = tenant_ctx.tenant_id
    agent = await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)
    model = _ScriptedModel(fail=(kind, 0))
    monkeypatch.setattr(AIGateway, "chat", model)

    with pytest.raises(ExternalProviderError):
        await _ask(db, tenant_id, agent.id, "بعت بكام النهارده؟")
    assert [c["alias"] for c in model.calls] == ["strong", "strong", "strong"]


# ── Voice = chat: one brain ──────────────────────────────────────────────


async def _cancel_post_turn_tasks() -> None:
    """Cancel the background title/memory tasks a finished turn scheduled.

    They run on their own session after the reply, so left alone the chat
    turn's extraction lands inside the NEXT carrier's model double and the
    parity count compares one carrier's brain against the other's brain
    plus the first carrier's post-turn work. They cannot be awaited here:
    their writes reference rows this test's transaction has not committed,
    so they would block on its locks until teardown. Cancelling is the
    isolation; the brain rounds are asserted separately below.
    """
    import asyncio

    from app.modules.ai.chat import turns

    pending = list(turns._TITLE_TASKS) + list(turns._MEMORY_TASKS)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


def _brain_calls(model: _ScriptedModel) -> list[dict]:
    """The turn's own rounds, without post-turn title/memory extraction."""
    calls = []
    for call in model.calls:
        system = str((call["messages"] or [{}])[0].get("content") or "")
        if system.startswith("You extract one durable fact") or "short title" in system:
            continue
        calls.append(call)
    return calls


async def test_voice_and_chat_reach_the_same_brain(db, tenant_ctx, monkeypatch):
    """Same question via the chat entry and the voice entry: same tools
    offered, same alias/budget, same grounded answer, same stored row
    shape. Voice is an interface, not a second system."""
    from app.modules.ai.assistant.contracts import TEXT, AssistantTurnInput
    from app.modules.ai.assistant.service import AssistantTurnService
    from app.modules.ai.chat import service as chat_service
    from app.modules.ai.gateway import AIGateway
    from app.modules.voice.application.assistant_turn import run_voice_turn
    from app.modules.voice.domain.models import VoiceSessionRow

    tenant_id = tenant_ctx.tenant_id
    await _si_agent(db, tenant_id)
    await _seed_shop(db, tenant_id)
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        permission_codes=frozenset(PERMISSIONS),
        user=tenant_ctx.user,
    )

    question = "بعت بكام النهارده؟"
    chat_model = _ScriptedModel()
    monkeypatch.setattr(AIGateway, "chat", chat_model)
    thread = await chat_service.create_thread(db, ctx, title="شات")
    await chat_service.append_user_message(db, ctx, thread, content=question, idempotency_key=None)
    await db.flush()
    chat_turn = await AssistantTurnService().run(
        db,
        ctx,
        thread,
        AssistantTurnInput(tenant_id=tenant_id, thread_id=thread.id, modality=TEXT),
    )
    await _cancel_post_turn_tasks()

    voice_model = _ScriptedModel()
    monkeypatch.setattr(AIGateway, "chat", voice_model)
    session_id = uuid.uuid4()
    db.add(
        VoiceSessionRow(
            id=session_id,
            tenant_id=tenant_id,
            principal_type="merchant_user",
            principal_id=tenant_ctx.user.id,
            persona="merchant_assistant",
            channel="web_voice",
            state="active",
            authentication_level=1,
            scopes=sorted(PERMISSIONS),
            trace_id="t-parity",
        )
    )
    await db.flush()
    voice_turn = await run_voice_turn(db, ctx, session_id=session_id, text=question)
    await _cancel_post_turn_tasks()

    assert chat_turn.content == voice_turn.content == _SCRIPT[question][1]
    assert chat_turn.status == voice_turn.status == "completed"
    # Same brain on both carriers: the decision round and the answer round
    # run the strong alias on both. Post-turn extraction/title calls are
    # cancelled above and excluded here — they are not the turn's brain.
    chat_brain = _brain_calls(chat_model)
    voice_brain = _brain_calls(voice_model)
    assert [c["alias"] for c in chat_brain] == ["strong", "strong"]
    assert [c["alias"] for c in voice_brain] == ["strong", "strong"]
    assert chat_brain[0]["tools"], "chat decision round must offer tools"
    _assert_call_controls(chat_model, chat_brain)
    assert voice_brain[0]["tools"], "voice decision round must offer tools"
    # Spoken answers cap output at 320 tokens (generation length is heard
    # as waiting); every other control matches chat.
    assert [c["max_tokens"] for c in voice_brain] == [320, 320]
    _assert_call_controls(voice_model, voice_brain, min_max_tokens=320)
    # Chat may drill down (up to four tool rounds), so its answer round
    # still offers tools; a spoken turn caps tool rounds at one, so the
    # voice answer round is text-only. That cap is the interface bound,
    # not a second brain: the decision offer below is identical.
    assert not voice_brain[1]["tools"], "voice answer round must not offer tools"

    # Same tool schemas offered to both carriers.
    def tool_names(brain):
        return sorted(
            (t.get("function") or {}).get("name") or t.get("name") for t in brain[0]["tools"]
        )

    assert tool_names(chat_brain) == tool_names(voice_brain)


def test_voice_model_delegates_everything_to_the_brain():
    from app.modules.voice.application.voice_profile import VOICE_ROLE_INSTRUCTIONS

    # The voice model never answers/refuses substance itself, not even
    # out-of-scope: every question goes to the one brain.
    assert "فوّضه للعقل" in VOICE_ROLE_INSTRUCTIONS
    assert "ولا ترفضه" in VOICE_ROLE_INSTRUCTIONS
    assert "منظومة واحدة" in VOICE_ROLE_INSTRUCTIONS


# ── No templates / regex routing in the assistant path ───────────────────

_FORBIDDEN = [
    "grounded_floor",
    "failure_floor",
    "safe_response",
    "out_of_scope_reply",
    "out_of_scope_category",
    "sales_intelligence.router",
    "ai_routed_answer_alias",
    "prefetched_tool_calls",
    "prefetched_alias",
    "coverage_gaps",
    "regenerate_on_coverage",
    "measured_facts_text",
    "FALLBACK_IF_THE_MODEL_FAILS",
    "fallback_if_the_model_fails",
]

# Live assistant path. Justified non-routing regex/parsing lives in:
# core/guardrails (security screening), response number
# validation, retrieval token overlap, tool-internal name/phone matching.
_LIVE_PATH = [
    "app/modules/ai/agents/sales_intelligence/agent.py",
    "app/modules/ai/agents/sales_intelligence/coverage.py",
    "app/modules/ai/agents/sales_intelligence/response.py",
    "app/modules/ai/agents/sales_intelligence/definition.py",
    "app/modules/ai/agents/sales_intelligence/prompts.py",
    "app/modules/ai/chat/turns.py",
    "app/modules/ai/runtime.py",
    "app/modules/ai/gateway.py",
    "app/modules/ai/system_knowledge/retrieval.py",
    "app/modules/ai/assistant/service.py",
    "app/modules/voice/application/assistant_turn.py",
    "app/modules/voice/application/voice_profile.py",
    "app/modules/voice/application/client_delegation.py",
    "app/modules/voice/application/browser_call.py",
]


def test_no_templates_or_regex_routing_in_assistant_path():
    backend = pathlib.Path(__file__).resolve().parents[1]
    assert not (backend / "app/modules/ai/agents/sales_intelligence/router.py").exists()
    assert not (backend / "app/modules/ai/chat/scope.py").exists()
    for rel in _LIVE_PATH:
        text = (backend / rel).read_text()
        for needle in _FORBIDDEN:
            # The runtime comment naming the removed alias is history, not code.
            if rel.endswith("runtime.py") and needle == "ai_routed_answer_alias":
                continue
            assert needle not in text, (rel, needle)


# ── Provider streaming root cause ────────────────────────────────────────


def _sse(lines: list[str]) -> bytes:
    return ("\n".join(lines) + "\n").encode()


async def test_stream_carries_reasoning_controls_and_recovers_refusals():
    """The streamed answer round must send reasoning effort (dropping it
    was the empty-reply root cause), and a stream_options refusal retries
    without the flag instead of failing the turn."""
    import httpx

    from app.modules.ai.providers import AIProvider

    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen_payloads.append(payload)
        if "stream_options" in payload:
            return httpx.Response(400, text="stream_options not supported")
        body = _sse(
            [
                'data: {"model":"m","choices":[{"delta":{"content":"بعت "},"finish_reason":null}]}',
                'data: {"model":"m","choices":[{"delta":{"content":"560"},'
                '"finish_reason":"stop"}],"usage":{"prompt_tokens":3,"completion_tokens":2}}',
                "data: [DONE]",
            ]
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        deltas: list[str] = []

        async def on_delta(text: str) -> None:
            deltas.append(text)

        result = await AIProvider().chat_stream(
            base_url="https://93.184.216.34/v1",
            api_key="k",
            model="m",
            messages=[{"role": "user", "content": "بعت بكام؟"}],
            max_tokens=1024,
            disable_reasoning=True,
            on_delta=on_delta,
            _client=client,
        )
    assert result.content == "بعت 560"
    assert result.finish_reason == "stop"
    assert "".join(deltas) == "بعت 560"
    assert seen_payloads[0]["reasoning"] == {"effort": "none"}
    assert "stream_options" not in seen_payloads[1]
    assert seen_payloads[1]["reasoning"] == {"effort": "none"}


def test_answer_text_keeps_answer_before_unclosed_think_and_output_text_parts():
    from app.modules.ai.providers import _answer_text

    assert _answer_text("بعت 560 <think>لسه بفكر") == "بعت 560"
    assert _answer_text("<think>تفكير بس") is None
    assert _answer_text([{"type": "output_text", "text": "تمام"}]) == "تمام"
    assert _answer_text("<think>سر</think>الرد") == "الرد"


# ── Evidence cards follow the read, not question keywords ────────────────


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
