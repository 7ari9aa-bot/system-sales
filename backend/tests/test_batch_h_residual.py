"""Batch H residual (ledger items 3, 5, 7, 8, 9) — regression pins.

3. Explicit human request is a deterministic floor, and a
   customer-request handover does not re-arm before a staff reply
   (visible 24h timeout aside).
5. Scope-predicate residual: expenses / cashier / analytics aggregates
   carry the workspace predicate.
7. Sensitive-image classifier failure must not send the photo on.
8. Vision E20: uncalibrated thresholds cap at MEDIUM.
9. Marketing tools are not offered while the feature is off; archived
   threads accept no new turn. (Kill-switch raw= and failover egress
   were closed by #491; TokenIndicator is pinned in the frontend tests.)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

# ---------------------------------------------------------------- item 3 --


@pytest.mark.parametrize(
    "body",
    [
        "عايز أكلم حد",
        "عاوز اتكلم مع موظف",
        "حوّلني لخدمة العملاء",
        "ممكن أكلم حد؟",
        "بدي احكي مع مسؤول",
        "وصلني بحد من الفريق",
        "مش عايز البوت ده، عايز أكلم حد",
        "I want to talk to a human",
        "transfer me to an agent please",
        "human please",
    ],
)
def test_explicit_human_request_matches(body):
    from app.modules.ai.agents.customer.human_request import explicit_human_request

    assert explicit_human_request(body) is True


@pytest.mark.parametrize(
    "body",
    [
        "مش عايز أكلم حد، عايز أعرف السعر",
        "الموظفين بييجوا امتى؟",
        "أخويا قال لي اسأل عن المقاس",
        "عايز أعرف سعر القميص",
        "فيه حد جرب المقاس ده؟",
        "",
        None,
    ],
)
def test_explicit_human_request_does_not_hijack(body):
    from app.modules.ai.agents.customer.human_request import explicit_human_request

    assert explicit_human_request(body) is False


class _CommitmentSession:
    """Fake session for _handover_commitment_active: first execute returns
    the handover, second (staff reply probe) returns nothing."""

    def __init__(self, handover):
        self._handover = handover
        self.calls = 0

    async def execute(self, *_args, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: self._handover))
        return SimpleNamespace(first=lambda: None)


async def _commitment(reason: str, *, age_hours: float):
    from app.modules.ai.hooks import _handover_commitment_active

    created = datetime.now(UTC) - timedelta(hours=age_hours)
    handover = SimpleNamespace(status="pending", reason=reason, created_at=created)
    active, _ = await _handover_commitment_active(
        _CommitmentSession(handover),
        uuid.uuid4(),
        uuid.uuid4(),
        customer_message_at=datetime.now(UTC),
    )
    return active


async def test_customer_request_handover_does_not_rearm_before_staff_reply():
    # The customer asked for a human an hour ago; nobody replied. Their
    # next message must NOT re-arm the AI they asked to leave.
    assert await _commitment("customer_request", age_hours=1) is True


async def test_customer_request_handover_rearms_after_visible_timeout():
    assert await _commitment("customer_request", age_hours=25) is False


async def test_system_handover_still_rearms_when_nobody_picked_up():
    # The Oct-18 rule is unchanged for handovers the system created.
    assert await _commitment("failure", age_hours=1) is False


# ---------------------------------------------------------------- item 8 --


def test_vision_uncalibrated_thresholds_cap_at_medium():
    from app.modules.ai.agents.customer.vision.decision import ScoredCandidate, decide
    from app.modules.ai.agents.customer.vision.schemas import Candidate, Confidence
    from app.modules.ai.agents.customer.vision.thresholds import VisionThresholds

    assert VisionThresholds.DEFAULT.calibrated is False

    def scored(score, rank):
        return ScoredCandidate(
            candidate=Candidate(
                product_id=uuid.uuid4(),
                product_title="P",
                image_id=uuid.uuid4(),
                image_url="https://cdn.test/p.png",
                retrieval_rank=rank,
            ),
            score=score,
            embedding_rank=rank,
        )

    # A textbook clear match on placeholder numbers is MEDIUM, not HIGH.
    confidence, reason = decide([scored(0.99, 1), scored(0.10, 2)], reranker_ok=True)
    assert confidence is Confidence.MEDIUM
    assert reason == "clear_match_uncalibrated_thresholds"


# ---------------------------------------------------------------- item 9 --


def test_marketing_tools_not_offered_while_off():
    from app.modules.ai.marketing_control_tool import strip_marketing_tools_when_off

    tools = [SimpleNamespace(name=n) for n in ("si_shop", "si_marketing", "si_marketing_control")]
    assert [t.name for t in strip_marketing_tools_when_off(tools, enabled=False)] == ["si_shop"]
    assert strip_marketing_tools_when_off(tools, enabled=True) == tools


async def test_archived_thread_accepts_no_new_turn():
    from app.core.errors import ConflictError
    from app.modules.ai.chat import service as chat_service

    class _Session:
        async def execute(self, *_args, **_kwargs):
            return SimpleNamespace(scalar_one_or_none=lambda: None)

    thread = SimpleNamespace(id=uuid.uuid4(), status="archived")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), role_code="owner")
    with pytest.raises(ConflictError):
        await chat_service.append_user_message(
            _Session(), ctx, thread, content="لسه موجود؟", idempotency_key=None
        )


# ---------------------------------------------------------------- item 7 --


async def test_classifier_failure_is_unclassified_not_other():
    from app.modules.ai.agents.customer.turn import _default_classify_image_kind

    class _BrokenGateway:
        async def chat(self, *_args, **_kwargs):
            raise RuntimeError("provider down")

    result = await _default_classify_image_kind(
        None, uuid.uuid4(), "https://x/y.png", gateway=_BrokenGateway(), alias="fast"
    )
    assert result is None


async def test_unclassified_photo_is_suppressed_from_the_model(db, tenant_ctx):
    """DB-backed: classifier returns None -> vision_state suppresses the
    image, so the runtime never attaches it or hands its URL to a tool."""
    from app.modules.ai.agents.customer.turn import TurnInput, run_customer_turn
    from app.modules.ai.models import Agent
    from app.modules.ai.runtime import AgentRunResult
    from app.modules.conversations.service import ConversationService
    from app.modules.customers.models import Customer

    tenant_id = tenant_ctx.tenant_id
    agent = Agent(
        tenant_id=tenant_id,
        kind="customer",
        name="Customer Agent",
        model="fast",
        system_prompt="s",
        is_active=True,
    )
    db.add(agent)
    customer = Customer(tenant_id=tenant_id, name="Photo Customer")
    db.add(customer)
    await db.flush()
    conversation = await ConversationService.get_or_create(
        db, tenant_id, customer_id=customer.id, channel="webchat"
    )
    await db.flush()
    message = await ConversationService.add_message(
        db,
        tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="دي صورة التحويل",
    )
    await db.flush()

    seen = {}

    class _Runner:
        async def run(self, session, tid, **kwargs):
            seen.update(kwargs)
            return AgentRunResult(
                content="تمام، وصلتني رسالتك.",
                run_id=None,
                tool_calls_made=[],
                guardrail_decision="allow",
                guardrail_reason=None,
            )

    async def failing_classifier(session, tid, url):
        return None

    outcome = await run_customer_turn(
        db,
        TurnInput(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            agent_id=agent.id,
            inbound_message_id=message.id,
            customer_id=customer.id,
            body="دي صورة التحويل",
            content_type="image",
            attachments=[("image/png", "photo-key")],
            image_urls={"photo-key": "https://storage.example/photo.png"},
        ),
        runner=_Runner(),  # type: ignore[arg-type]
        image_classifier=failing_classifier,
    )
    assert outcome.reply is not None
    assert seen["vision_state"]["suppress_image"] is True
    assert seen["vision_state"]["classified_kind"] == "unclassified"
    assert "مشكلة في نظامنا" in (seen["context_lines"] or "")


# ---------------------------------------------------------------- item 5 --


def test_scope_predicate_residual_sql_carries_workspace_filter():
    """Every aggregate named in the #475 residual (expenses, cashier,
    analytics aggregates) plus its sibling reads carries the always-on
    workspace predicate. Execution under a real scope is covered by the
    DB-backed SI reads in CI; this pins the fragments against removal."""
    from app.modules.ai.agents.sales_intelligence import tools

    for name in (
        "_EXPENSES_SQL",
        "_CASHIER_SALES_SQL",
        "_CASHIER_RETURNS_SQL",
        "_CASHIER_SHIFTS_SQL",
        "_CASHIER_REGISTERS_SQL",
        "_DRAWER_SESSIONS_SQL",
        "_DRAWER_METHODS_SQL",
        "_PROFIT_REVENUE_SQL",
        "_PROFIT_LINES_SQL",
        "_PROFIT_EMPTY_ORDERS_SQL",
        "_PURCHASES_SQL",
        "_OWED_SQL",
        "_SUPPLIERS_SQL",
        "_RECEIVABLES_SQL",
        "_REFUND_LINES_SQL",
        "_TOP_CUSTOMERS_FROM",
    ):
        sql = getattr(tools, name)
        assert "scope_workspace_id" in sql, f"{name} lost its workspace predicate"
        assert ".workspace_id" in sql, name
