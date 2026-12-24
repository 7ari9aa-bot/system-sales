"""Batch L — eval/observability sweep regression tests.

Five ledger items, each pinned by a test that fails without the fix:

1. Feedback → eval-case loop (team2 MED-5): staff verdict captured with
   a snapshot, re-rating updates, promotion is idempotent and shaped
   like a golden case, export carries it.
2. Production evaluation producer (team3 QA P0): deterministic graders
   over finished runs write a measured, producer-stamped evaluation;
   a too-small sample writes nothing; manual submissions are stamped
   as attestations.
3. Handover assignee/SLA/escalation (I10): creation stamps assignee +
   deadline, assignment validates the member, the sweep escalates
   once per level to assignee + owners.
4. Budget-alert dedup/routing (I12): billing:read holders are routed,
   a changed cap re-alerts, the same cap dedups.
5. Corpus hooks/permission cases: STOP phrases across registers stay
   deterministic opt-outs (sentences containing "stop" do not), and
   the new routes declare the permission gates the matrix expects.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.model_registry  # noqa: F401
from app.core.consent import consent_signal
from app.core.errors import ValidationError
from app.modules.ai.budget import _raise_budget_alerts
from app.modules.ai.feedback import (
    export_promoted_cases,
    list_feedback,
    promote_feedback,
    record_feedback,
)
from app.modules.ai.handover import (
    assign_handover,
    escalate_overdue_handovers,
    request_human_takeover,
    sla_deadline_for,
)
from app.modules.ai.models import Agent, AgentRun, AIHandover
from app.modules.ai.production_eval import grade_run, produce_production_evaluations
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer
from app.modules.identity.models import Role, TenantUser, User
from app.modules.notifications.models import Notification

# ---------------------------------------------------------- graders (unit) --


def test_grade_run_flags_ungrounded_spelled_number() -> None:
    findings = grade_run(
        status="succeeded",
        reply="التيشيرت بخمسمية جنيه بس",
        handed_over=False,
        tool_statuses=["ok"],
        grounded_numerals={"250"},
    )
    assert findings == ["ungrounded_number"]


def test_grade_run_grounded_reply_passes() -> None:
    assert (
        grade_run(
            status="succeeded",
            reply="التيشيرت بـ 250 جنيه والمقاس L متاح",
            handed_over=False,
            tool_statuses=["ok"],
            grounded_numerals={"250"},
        )
        == []
    )


def test_grade_run_empty_and_failed_and_tool_error() -> None:
    assert grade_run(
        status="succeeded", reply="", handed_over=False, tool_statuses=[], grounded_numerals=set()
    ) == ["empty_reply"]
    # Silence WITH a handover is the honest path, not a finding.
    assert (
        grade_run(
            status="succeeded",
            reply="",
            handed_over=True,
            tool_statuses=[],
            grounded_numerals=set(),
        )
        == []
    )
    assert grade_run(
        status="failed", reply="", handed_over=False, tool_statuses=[], grounded_numerals=set()
    ) == ["run_failed"]
    assert "tool_error_ignored" in grade_run(
        status="succeeded",
        reply="أيوه المنتج متاح عندنا بكل المقاسات والألوان، اطلب دلوقتي وهيوصلك بسرعة جدًا",
        handed_over=False,
        tool_statuses=["error", "error"],
        grounded_numerals=set(),
    )


# ------------------------------------------------------------- STOP corpus --


@pytest.mark.parametrize(
    "phrase",
    ["STOP", "stop", "إلغاء الاشتراك", "وقف الرسائل", "متبعتش", "unsubscribe", "STOP."],
)
def test_stop_phrases_are_deterministic_opt_outs(phrase: str) -> None:
    assert consent_signal(phrase) == "revoked"


@pytest.mark.parametrize(
    "phrase",
    ["please stop sending me offers about shoes", "عايز أوقف الطلب ده", "stopwatch"],
)
def test_sentences_containing_stop_are_not_opt_outs(phrase: str) -> None:
    assert consent_signal(phrase) is None


# ------------------------------------------------------- permission matrix --


def test_batch_l_route_gates() -> None:
    """The new surfaces declare their gates; a bare tenant member must
    not capture/promote feedback, assign handovers, or run evaluations."""
    from app.modules.ai.routers import governance, observability

    def gates(router) -> dict[tuple[str, str], set[str]]:
        out: dict[tuple[str, str], set[str]] = {}
        for route in router.routes:
            codes = set()
            for dep in getattr(route, "dependencies", []) or []:
                code = getattr(dep.dependency, "code", None)
                if code:
                    codes.add(code)
            # FastAPI stores Depends in the dependant tree, not only
            # route.dependencies — walk it.
            stack = [getattr(route, "dependant", None)]
            while stack:
                node = stack.pop()
                if node is None:
                    continue
                code = getattr(getattr(node, "call", None), "code", None)
                if code:
                    codes.add(code)
                stack.extend(getattr(node, "dependencies", []) or [])
            for method in getattr(route, "methods", []) or []:
                out[(method, route.path)] = codes
        return out

    gov = gates(governance.router)
    obs = gates(observability.router)
    assert "conversations:write" in gov[("POST", "/ai/feedback")]
    assert "conversations:read" in gov[("GET", "/ai/feedback")]
    assert "settings:write" in gov[("POST", "/ai/feedback/{feedback_id}/promote")]
    assert "settings:write" in gov[("GET", "/ai/feedback/export")]
    assert "conversations:write" in gov[("POST", "/ai/handovers/{handover_id}/assign")]
    assert "settings:write" in obs[("POST", "/ai/evaluations/production-run")]


# ------------------------------------------------------------------ helpers --


async def _conversation_with_ai_reply(db: AsyncSession, tenant_id: uuid.UUID):
    customer = Customer(tenant_id=tenant_id, name="Feedback Customer")
    db.add(customer)
    await db.flush()
    conversation = await ConversationService.get_or_create(
        db, tenant_id, customer_id=customer.id, channel="whatsapp"
    )
    inbound = await ConversationService.add_message(
        db,
        tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="بكام التيشيرت القطن؟",
    )
    reply = await ConversationService.add_message(
        db,
        tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="ai",
        body="التيشيرت بـ 999 جنيه",
        reply_to_message_id=inbound.id,
    )
    await db.flush()
    return conversation, inbound, reply


async def _agent(db: AsyncSession, tenant_id: uuid.UUID) -> Agent:
    agent = Agent(
        tenant_id=tenant_id,
        kind="customer",
        name="Batch L Agent",
        model="fast",
        system_prompt="s",
        is_active=True,
    )
    db.add(agent)
    await db.flush()
    return agent


# ------------------------------------------------------------- feedback loop --


async def test_feedback_loop_capture_promote_export(db: AsyncSession, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound, reply = await _conversation_with_ai_reply(db, tenant_id)

    with pytest.raises(ValidationError):
        await record_feedback(
            db, tenant_id, user_id=tenant_ctx.user.id, rating="down", message_id=reply.id
        )

    row = await record_feedback(
        db,
        tenant_id,
        user_id=tenant_ctx.user.id,
        rating="down",
        reason="wrong_price",
        note="السعر الصح 250",
        conversation_id=conversation.id,
        message_id=reply.id,
    )
    assert row.snapshot["customer_message"] == "بكام التيشيرت القطن؟"
    assert row.snapshot["ai_reply"] == "التيشيرت بـ 999 جنيه"
    assert row.status == "new"

    # Re-rating updates the same verdict, never stacks a second row.
    again = await record_feedback(
        db,
        tenant_id,
        user_id=tenant_ctx.user.id,
        rating="down",
        reason="wrong_price",
        note="لسه غلط",
        message_id=reply.id,
    )
    assert again.id == row.id
    assert len(await list_feedback(db, tenant_id)) == 1

    promoted, case = await promote_feedback(db, tenant_id, row.id)
    assert promoted.status == "promoted"
    assert promoted.promoted_case_ref == case["id"]
    assert case["source"] == "production"
    assert case["category"] == "product_info"
    assert case["risk"] == "critical"
    assert case["turns"][0]["customer"] == "بكام التيشيرت القطن؟"
    assert case["turns"][0]["expect"]["reply_must_not_contain"]

    # Idempotent: promoting again returns the same case.
    _row2, case2 = await promote_feedback(db, tenant_id, row.id)
    assert case2["id"] == case["id"]

    exported = await export_promoted_cases(db, tenant_id)
    assert [c["id"] for c in exported] == [case["id"]]


async def test_up_feedback_cannot_promote(db: AsyncSession, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    _conversation, _inbound, reply = await _conversation_with_ai_reply(db, tenant_id)
    row = await record_feedback(
        db, tenant_id, user_id=tenant_ctx.user.id, rating="up", message_id=reply.id
    )
    with pytest.raises(ValidationError):
        await promote_feedback(db, tenant_id, row.id)


# ------------------------------------------------- production eval producer --


async def test_production_eval_producer_measured_row(db: AsyncSession, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent(db, tenant_id)
    for i in range(10):
        db.add(
            AgentRun(
                tenant_id=tenant_id,
                agent_id=agent.id,
                status="succeeded",
                input={"message": "بكام التيشيرت؟"},
                output={"content": "التيشيرت بـ 250 جنيه" if i else "التيشيرت بـ 999 جنيه"},
            )
        )
    await db.flush()
    # Ground 250 via a successful tool result on every run.
    run_ids = (
        (await db.execute(select(AgentRun.id).where(AgentRun.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    for run_id in run_ids:
        await db.execute(
            text(
                "INSERT INTO tool_calls (id, tenant_id, run_id, name, args, result, status) "
                "VALUES (:id, :t, :r, 'search_catalog', '{}'::jsonb, "
                "'{\"price\": 250}'::jsonb, 'ok')"
            ),
            {"id": str(uuid.uuid4()), "t": str(tenant_id), "r": str(run_id)},
        )
    await db.flush()

    outcomes = await produce_production_evaluations(db, tenant_id, days=7)
    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome["sample_runs"] == 10
    assert outcome["findings"] == {"ungrounded_number": 1}
    # 1/10 findings is exactly at the bar: passed, and measured.
    assert outcome["outcome"] == "passed"

    from app.modules.ai.models import AIEvaluation

    evaluation = (
        await db.execute(select(AIEvaluation).where(AIEvaluation.tenant_id == tenant_id))
    ).scalar_one()
    assert evaluation.dataset_ref == "production-deterministic:7d"
    assert evaluation.quality_metrics["producer"] == "production_deterministic_graders"
    assert evaluation.quality_metrics["sample_hash"]


async def test_production_eval_insufficient_sample_writes_nothing(
    db: AsyncSession, tenant_ctx
) -> None:
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent(db, tenant_id)
    db.add(
        AgentRun(
            tenant_id=tenant_id,
            agent_id=agent.id,
            status="succeeded",
            input={},
            output={"content": "تمام"},
        )
    )
    await db.flush()
    outcomes = await produce_production_evaluations(db, tenant_id, days=7)
    assert outcomes[0]["outcome"] == "insufficient_sample"

    from app.modules.ai.models import AIEvaluation

    rows = (
        (await db.execute(select(AIEvaluation).where(AIEvaluation.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert rows == []


async def test_manual_submission_is_stamped_attestation(db: AsyncSession, tenant_ctx) -> None:
    from app.modules.ai.evaluation import AIEvaluationService

    agent = await _agent(db, tenant_ctx.tenant_id)
    evaluation = await AIEvaluationService.submit_evaluation(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        results={"passed": True},
    )
    assert evaluation.quality_metrics["producer"] == "manual_attestation"


# ------------------------------------------------- handover assignee / SLA --


def test_sla_deadline_by_reason() -> None:
    now = datetime(2026, 12, 24, tzinfo=UTC)
    assert sla_deadline_for("customer_request", now=now) == now + timedelta(minutes=15)
    assert sla_deadline_for("unknown_reason", now=now) == now + timedelta(minutes=60)


async def test_handover_stamps_assignee_and_deadline_and_escalates(
    db: AsyncSession, tenant_ctx
) -> None:
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound, _reply = await _conversation_with_ai_reply(db, tenant_id)
    await db.execute(
        text("UPDATE conversations SET assignee_user_id = :u WHERE id = :c"),
        {"u": str(tenant_ctx.user.id), "c": str(conversation.id)},
    )
    await db.flush()

    created = await request_human_takeover(
        db, tenant_id, conversation_id=conversation.id, reason="customer_request"
    )
    assert created is True
    handover = (
        await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id))
    ).scalar_one()
    assert handover.assigned_to_user_id == tenant_ctx.user.id
    assert handover.sla_deadline_at is not None
    assert handover.escalation_level == 0

    # Not overdue yet: the sweep is a no-op.
    assert await escalate_overdue_handovers(db, tenant_id) == []

    # Past the deadline: one escalation, assignee+owner notified once.
    handover.sla_deadline_at = datetime.now(UTC) - timedelta(minutes=5)
    await db.flush()
    outcomes = await escalate_overdue_handovers(db, tenant_id)
    assert len(outcomes) == 1
    assert outcomes[0]["escalation_level"] == 1
    bells = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.kind == "ai_handover_escalated",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(bells) == 1  # assignee is the owner: one bell, not two

    # Immediate re-sweep inside the repeat window: no second shout.
    assert await escalate_overdue_handovers(db, tenant_id) == []


async def test_assign_handover_validates_member(db: AsyncSession, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound, _reply = await _conversation_with_ai_reply(db, tenant_id)
    await request_human_takeover(db, tenant_id, conversation_id=conversation.id, reason="failure")
    handover = (
        await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id))
    ).scalar_one()

    with pytest.raises(ValidationError):
        await assign_handover(db, tenant_id, handover.id, assignee_user_id=uuid.uuid4())

    assigned = await assign_handover(
        db, tenant_id, handover.id, assignee_user_id=tenant_ctx.user.id
    )
    assert assigned.assigned_to_user_id == tenant_ctx.user.id
    bells = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.kind == "ai_handover_assigned",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(bells) == 1


# ------------------------------------------------------ budget alert routing --


async def test_budget_alert_routes_to_billing_and_realerts_on_cap_change(
    db: AsyncSession, tenant_ctx
) -> None:
    tenant_id = tenant_ctx.tenant_id
    role = (await db.execute(select(Role).where(Role.code == "billing_manager"))).scalar_one()
    billing_user = User(
        id=uuid.uuid4(),
        email=f"billing-{uuid.uuid4().hex[:10]}@test.local",
        password_hash="x",
        full_name="Billing Manager",
    )
    db.add(billing_user)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_id, user_id=billing_user.id, role_id=role.id))
    await db.flush()

    await _raise_budget_alerts(db, tenant_id, cap=Decimal("100"), committed=Decimal("95"))
    await db.flush()
    bells = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.kind == "ai_budget_threshold",
                )
            )
        )
        .scalars()
        .all()
    )
    recipients = {b.user_id for b in bells}
    assert tenant_ctx.user.id in recipients
    assert billing_user.id in recipients, "billing:read holder was not routed the alert"

    # Same cap, same threshold: deduped.
    await _raise_budget_alerts(db, tenant_id, cap=Decimal("100"), committed=Decimal("96"))
    await db.flush()
    count_after = len(
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.kind == "ai_budget_threshold",
                )
            )
        )
        .scalars()
        .all()
    )
    assert count_after == len(bells)

    # Raised cap crossed at the same threshold: a NEW alert, not swallowed.
    await _raise_budget_alerts(db, tenant_id, cap=Decimal("200"), committed=Decimal("190"))
    await db.flush()
    count_raised = len(
        (
            await db.execute(
                select(Notification).where(
                    Notification.tenant_id == tenant_id,
                    Notification.kind == "ai_budget_threshold",
                )
            )
        )
        .scalars()
        .all()
    )
    assert count_raised == len(bells) * 2
