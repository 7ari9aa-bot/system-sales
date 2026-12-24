"""Batch D: marketing pipeline producer + blast gate + eval/handover hardening.

Producer: request_post/request_campaign used to be dead ends
(queued=False, log line only) and save_new_spec had no production
caller. Blast: draft -> RUNNING in one POST with no approval,
preflight, budget, consent count, idempotency or real totals.
Evals: graders/report/judge fail closed; held-out dialect cases.
Handover: structured packet + outcome metrics.
"""

from __future__ import annotations

import types
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.core.errors import ConflictError, ValidationError
from app.modules.marketing import chat_control as cc
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.campaign import (
    CampaignExecutionService,
    classify_send_failure,
)
from app.modules.marketing.fact_provider import _offer_label
from app.modules.marketing.producer import ProducerError, produce_draft_spec, spec_from_draft
from app.modules.marketing.screens_models import (
    MarketingAssistantGrant,
    MarketingBrandConstitution,
    MarketingCostEvent,
    MarketingExperiment,
    MarketingFeedbackEvent,
    MarketingLibraryAsset,
)
from app.modules.marketing.studio.models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def _draft(headline="تشكيلة شتوية وصلت", body="خامة تقيلة وتدفي في البرد"):
    return types.SimpleNamespace(
        headline=headline,
        body=body,
        cta="اطلبي دلوقتي",
        provenance=types.SimpleNamespace(
            model_id="brain-test",
            model_pin="pin-1",
            request_id=uuid.uuid4(),
            cost_usd=Decimal("0.01"),
            price_verification="unverified",
        ),
    )


class FakeBrain:
    def __init__(self, draft=None):
        self._draft = draft or _draft()
        self.requests = []

    async def draft(self, request):
        self.requests.append(request)
        return self._draft


class FakeCritic:
    def __init__(self, verdict="approve"):
        self._verdict = verdict

    async def review(self, request):
        return types.SimpleNamespace(
            verdict=self._verdict,
            confidence=0.9,
            issues=[],
            provenance=types.SimpleNamespace(
                model_id="critic-test",
                request_id=uuid.uuid4(),
                cost_usd=Decimal("0.005"),
                price_verification="unverified",
            ),
        )


@pytest_asyncio.fixture
async def session():
    for name in ("tenants", "workspaces", "locations", "users"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    engine = create_async_engine("sqlite+aiosqlite://")
    tables = [
        MarketingStudioSpec.__table__,
        MarketingStudioRevision.__table__,
        MarketingStudioArtifact.__table__,
        MarketingStudioApproval.__table__,
        MarketingBrandProfile.__table__,
        MarketingWeekPlan.__table__,
        MarketingPlanItem.__table__,
        MarketingControlEvent.__table__,
        MarketingChatMessage.__table__,
        MarketingLibraryAsset.__table__,
        MarketingBrandConstitution.__table__,
        MarketingFeedbackEvent.__table__,
        MarketingExperiment.__table__,
        MarketingCostEvent.__table__,
        MarketingAssistantGrant.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
        await conn.execute(sa.text("ATTACH DATABASE ':memory:' AS public"))
        await conn.execute(
            sa.text("CREATE TABLE public.tenants (id TEXT PRIMARY KEY, name TEXT, timezone TEXT)")
        )
        await conn.execute(
            sa.text("INSERT INTO public.tenants VALUES (:id, 'Funny Baby', 'Africa/Cairo')"),
            {"id": str(TENANT)},
        )
        for ddl in (
            "CREATE TABLE public.products (id TEXT, tenant_id TEXT, title TEXT, status TEXT, "
            "category_id TEXT)",
            "CREATE TABLE public.discount_rules (id TEXT, tenant_id TEXT, kind TEXT, "
            "value NUMERIC, code TEXT, requires_code INT, ends_on DATE, starts_on DATE, "
            "status TEXT, scope TEXT, target_id TEXT, segment_id TEXT, warehouse_id TEXT, "
            "priority INT)",
            "CREATE TABLE public.product_images (id TEXT, tenant_id TEXT, "
            "product_id TEXT, position INT)",
            "CREATE TABLE public.product_variants (id TEXT, tenant_id TEXT, "
            "product_id TEXT, price NUMERIC, compare_at_price NUMERIC, is_active INT, "
            "title TEXT, option_values JSON)",
            "CREATE TABLE public.inventory_balances (tenant_id TEXT, variant_id TEXT, "
            "on_hand INT, quarantined INT, reserved INT)",
            "CREATE TABLE public.marketing_media_metadata (tenant_id TEXT, status TEXT)",
            "CREATE TABLE public.integrations (tenant_id TEXT, provider TEXT, kind TEXT, "
            "status TEXT, config JSON, credentials JSON)",
        ):
            await conn.execute(sa.text(ddl))
        for pid, title in (("p1", "عباية سودا"), ("p2", "فستان سهرة")):
            await conn.execute(
                sa.text("INSERT INTO public.products VALUES (:i,:t,:title,'active',NULL)"),
                {"i": pid, "t": str(TENANT), "title": title},
            )
            await conn.execute(
                sa.text("INSERT INTO public.product_images VALUES (:i,:t,:p,0)"),
                {"i": f"img-{pid}", "t": str(TENANT), "p": pid},
            )
            await conn.execute(
                sa.text(
                    "INSERT INTO public.product_variants VALUES (:i,:t,:p,450,NULL,1,NULL,NULL)"
                ),
                {"i": f"v-{pid}", "t": str(TENANT), "p": pid},
            )
            await conn.execute(
                sa.text("INSERT INTO public.inventory_balances VALUES (:t,:v,10,0,0)"),
                {"t": str(TENANT), "v": f"v-{pid}"},
            )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        await svc.activate(sess, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW)
        yield sess
    await engine.dispose()


# --- producer ---------------------------------------------------------------


def test_spec_from_draft_binds_price_as_placeholder_only():
    spec = spec_from_draft(_draft(), product_id="p1", now=NOW)
    assert spec.copy["price_line"] == "{product_title} — {price} {currency}"
    assert spec.intent.product_id == "p1"


def test_spec_from_draft_refuses_model_written_price():
    with pytest.raises(ProducerError):
        spec_from_draft(_draft(headline="بسعر 450 جنيه بس"), product_id="p1", now=NOW)


async def test_produce_draft_spec_is_idempotent(session):
    draft = _draft()
    row = await produce_draft_spec(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        draft=draft,
        product_id="p1",
        actor_id="u1",
        now=NOW,
    )
    again = await produce_draft_spec(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        draft=draft,
        product_id="p1",
        actor_id="u1",
        now=NOW,
    )
    assert row.id == again.id
    assert row.status == "in_review"


async def test_request_post_queues_a_reviewable_spec(session):
    card = await cc.request_content(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_kind="assistant",
        actor_id="main_assistant",
        kind="post",
        params={"product_id": "p1", "goal": "تصفية الشتوي"},
        now=NOW,
        brain=FakeBrain(),
        critic=FakeCritic(),
    )
    assert card["queued"] is True
    assert card["status"] == "in_review"
    assert len(card["spec_ids"]) == 1
    rows = (await session.execute(select(MarketingStudioSpec))).scalars().all()
    assert [r.spec_id for r in rows] == card["spec_ids"]
    # Brain + critic cost events were recorded for the AI budget.
    costs = (await session.execute(select(MarketingCostEvent))).scalars().all()
    assert {c.role for c in costs} == {"brain", "critic"}


async def test_request_post_without_brain_is_honestly_not_queued(session):
    card = await cc.request_content(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_kind="merchant",
        actor_id="u1",
        kind="post",
        params={"product_id": "p1"},
        now=NOW,
        brain=None,
        critic=None,
    )
    assert card["queued"] is False
    assert card["outcomes"][0]["reason"] == "brain_not_configured"


async def test_request_post_critic_reject_queues_nothing(session):
    card = await cc.request_content(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_kind="merchant",
        actor_id="u1",
        kind="post",
        params={"product_id": "p1"},
        now=NOW,
        brain=FakeBrain(),
        critic=FakeCritic(verdict="reject"),
    )
    assert card["queued"] is False
    assert card["outcomes"][0]["reason"] == "critic_rejected"
    assert (await session.execute(select(MarketingStudioSpec))).scalars().all() == []


async def test_request_campaign_builds_plan_and_queues_specs(session):
    card = await cc.request_content(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_kind="merchant",
        actor_id="u1",
        kind="campaign",
        params={"goal": "تصفية الشتوي", "days": 2},
        now=NOW,
        brain=FakeBrain(),
        critic=FakeCritic(),
    )
    assert card["queued"] is True
    assert card["week_plan_id"]
    assert len(card["spec_ids"]) == 2
    items = (await session.execute(select(MarketingPlanItem))).scalars().all()
    assert {i.spec_id for i in items} == set(card["spec_ids"])


# --- offer read model ---------------------------------------------------------


def test_offer_label_from_rule_and_compare_at():
    rule = {
        "kind": "percent",
        "value": Decimal("20"),
        "code": "EID10",
        "requires_code": True,
    }
    assert _offer_label(rule, price=Decimal("450"), compare=None) == "خصم 20٪ بكود EID10"
    assert _offer_label(None, price=Decimal("450"), compare=Decimal("600")) == "خصم 25٪"
    assert _offer_label(None, price=Decimal("450"), compare=Decimal("450")) is None


def test_classify_send_failure_buckets():
    consent = Exception("no granted marketing consent for channel 'whatsapp'")
    consent.details = {"purpose": "marketing"}
    assert classify_send_failure(consent) == "consent"
    assert classify_send_failure(Exception("outside the 24h window")) == "window_template"
    assert classify_send_failure(Exception("template 'x' is not approved")) == "window_template"
    assert classify_send_failure(RuntimeError("provider 500")) == "provider"


# --- campaign blast gate (DB) -------------------------------------------------


async def _blast_setup(db, tenant_id, *, consented=2, unconsented=1, budget=None):
    from app.modules.customers.service import CustomerService
    from app.modules.marketing.service import MarketingService
    from app.modules.privacy.models import Consent
    from app.modules.segments.service import Segment

    campaign = await MarketingService.create_campaign(
        db, tenant_id, name="Gate Camp", provider="facebook", budget=budget
    )
    segment = Segment(
        tenant_id=tenant_id,
        name="Everyone",
        definition={"field": "is_blocked", "op": "eq", "value": False},
        is_active=True,
    )
    db.add(segment)
    await db.flush()
    for i in range(consented + unconsented):
        customer = await CustomerService.get_or_create_by_identity(
            db, tenant_id, channel="whatsapp", external_id=f"+1555000{i:04d}"
        )
        if i < consented:
            db.add(
                Consent(
                    tenant_id=tenant_id,
                    customer_id=customer.id,
                    channel="whatsapp",
                    purpose="marketing",
                    status="granted",
                    source="test",
                )
            )
    await db.flush()
    return campaign, segment


async def test_blast_preview_counts_consent_and_start_needs_approval(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    campaign, segment = await _blast_setup(db, tenant_id)
    config = {"body": "عرض", "channel": "whatsapp", "quiet_hours": None}
    preview = await CampaignExecutionService.preview_campaign(
        db, tenant_id, campaign_id=campaign.id, segment_id=segment.id, config=config
    )
    assert preview["segment_size"] == 3
    assert preview["consented_count"] == 2
    assert preview["consent_blocked_count"] == 1
    # One POST from draft with no approval is refused.
    with pytest.raises(ValidationError, match="approval_hash"):
        await CampaignExecutionService.start_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=config,
            idempotency_key="blast-no-approval",
        )
    # And a start with no idempotency key at all is refused server-side:
    # double-click protection must not depend on the client sending one.
    with pytest.raises(ValidationError, match="idempotency_key"):
        await CampaignExecutionService.start_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=config,
            approval_hash=preview["approval_hash"],
            approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
        )
    run = await CampaignExecutionService.start_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        approval_hash=preview["approval_hash"],
        approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
        idempotency_key="blast-1",
        actor_id="owner-1",
    )
    assert run.total_recipients == 2
    assert len(run.audience_snapshot) == 2
    assert run.approved_by == "owner-1"
    assert run.preflight["consented_count"] == 2
    # Idempotent replay: same key + same request = same run, no second blast.
    replay = await CampaignExecutionService.start_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        idempotency_key="blast-1",
    )
    assert replay.id == run.id
    # Same key, different copy = conflict, never a silent second blast.
    with pytest.raises(ConflictError):
        await CampaignExecutionService.start_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config={"body": "different", "channel": "whatsapp", "quiet_hours": None},
            idempotency_key="blast-1",
        )
    # The approval hash is single-use: replaying the SAME approved start
    # under a FRESH key inside the TTL conflicts instead of double-sending.
    assert run.approval_hash == preview["approval_hash"]
    with pytest.raises(ConflictError, match="already consumed"):
        await CampaignExecutionService.start_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=config,
            approval_hash=preview["approval_hash"],
            approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
            idempotency_key="blast-2-fresh-key",
        )


async def test_blast_refuses_no_consent_budget_and_bad_template(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    campaign, segment = await _blast_setup(db, tenant_id, consented=0, unconsented=2)
    with pytest.raises(ValidationError, match="nobody in this segment consented"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config={"body": "x", "channel": "whatsapp"},
        )
    campaign2, segment2 = await _blast_setup(db, tenant_id, budget=Decimal("10"))
    # Budgeted but cost unverifiable.
    with pytest.raises(ValidationError, match="cost_per_message"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign2.id,
            segment_id=segment2.id,
            config={"body": "x", "channel": "whatsapp"},
        )
    # Estimate over budget (2 consented in segment2's shop-wide segment
    # plus earlier customers: any positive per-message cost over a
    # tiny budget must refuse rather than overspend).
    with pytest.raises(ValidationError, match="exceeds the campaign budget"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign2.id,
            segment_id=segment2.id,
            config={"body": "x", "channel": "whatsapp", "cost_per_message": "100"},
        )
    with pytest.raises(ValidationError, match="does not exist"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign2.id,
            segment_id=segment2.id,
            config={
                "template": "no_such_template",
                "channel": "whatsapp",
                "cost_per_message": "0.01",
            },
        )
    with pytest.raises(ValidationError, match="unknown channel"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign2.id,
            segment_id=segment2.id,
            config={"body": "x", "channel": "carrier_pigeon"},
        )


async def test_blast_failure_breakdown_counts_window_refusals(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    campaign, segment = await _blast_setup(db, tenant_id, consented=2, unconsented=0)
    config = {"body": "عرض", "channel": "whatsapp", "quiet_hours": None}
    preview = await CampaignExecutionService.preview_campaign(
        db, tenant_id, campaign_id=campaign.id, segment_id=segment.id, config=config
    )
    run = await CampaignExecutionService.start_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        approval_hash=preview["approval_hash"],
        approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
        idempotency_key="blast-breakdown",
    )
    # No customer ever wrote in: free-form is outside the 24h window.
    run = await CampaignExecutionService.process_batch(db, tenant_id, run.id, batch_size=10)
    assert run.sent_count + run.failed_count == run.total_recipients == 2
    assert run.failure_breakdown["window_template"] == run.failed_count
    finished = await CampaignExecutionService.process_batch(db, tenant_id, run.id, batch_size=10)
    assert finished.status == "completed"


def test_batch_pump_locks_run_row_against_concurrent_pumps():
    """Duplicate outbox delivery / racing started+batch events must
    serialize on the run row, or both pumps read the same cursor and
    the batch's recipients get the blast twice. Static guard: the
    per-test transactional harness cannot hold two committed
    connections, so real lock contention is not executed here."""
    import inspect

    from app.workers import campaign_worker

    for fn in (
        CampaignExecutionService.process_batch,
        CampaignExecutionService.pause,
        CampaignExecutionService.resume,
        campaign_worker.process_campaign_run_event,
    ):
        assert "with_for_update" in inspect.getsource(fn), fn.__qualname__


# --- marketing cost into AI budget (DB) ----------------------------------------


async def test_marketing_cost_counts_against_ai_budget(db, tenant_ctx):
    from app.modules.ai.budget import _day_spend, _month_spend
    from app.modules.marketing.screens_service import record_cost_event

    tenant_id = tenant_ctx.tenant_id
    before_month = await _month_spend(db, tenant_id)
    before_day = await _day_spend(db, tenant_id)
    await record_cost_event(
        db,
        tenant_id=tenant_id,
        role="brain",
        model_id="brain-test",
        cost_usd=Decimal("1.25"),
        request_ref="req-1",
    )
    assert await _month_spend(db, tenant_id) == before_month + Decimal("1.25")
    assert await _day_spend(db, tenant_id) == before_day + Decimal("1.25")
    # Agent-scoped spend is not charged marketing cost.
    assert await _month_spend(db, tenant_id, agent_id=uuid.uuid4()) == Decimal("0")


# --- handover packet + metrics (DB) --------------------------------------------


async def test_handover_packet_and_repeat_trigger_refresh(db, tenant_ctx):
    from app.modules.ai.handover import handover_outcome_metrics, request_human_takeover
    from app.modules.ai.models import AIHandover
    from app.modules.conversations.service import ConversationService
    from app.modules.customers.models import Customer

    tenant_id = tenant_ctx.tenant_id
    customer = Customer(tenant_id=tenant_id, name="Asking")
    db.add(customer)
    await db.flush()
    conversation = await ConversationService.get_or_create(
        db, tenant_id, customer_id=customer.id, channel="webchat"
    )
    await ConversationService.add_message(
        db,
        tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="الطلب اتأخر جدًا وعايز حد يكلمني",
    )
    await db.flush()
    created = await request_human_takeover(
        db,
        tenant_id,
        conversation_id=conversation.id,
        reason="customer_request",
        note="طلب موظف",
    )
    assert created is True
    handover = (
        (await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id)))
        .scalars()
        .one()
    )
    assert handover.packet["reason"] == "customer_request"
    assert "اتأخر" in handover.packet["last_customer_message"]
    assert handover.packet["channel"] == "webchat"
    # A second, worse trigger refreshes the packet instead of going stale.
    again = await request_human_takeover(
        db,
        tenant_id,
        conversation_id=conversation.id,
        reason="failure",
        note="run_limit:max_steps",
    )
    assert again is False
    await db.refresh(handover)
    assert handover.packet["first_reason"] == "customer_request"
    assert handover.packet["repeat_triggers"][-1]["reason"] == "failure"
    metrics = await handover_outcome_metrics(db, tenant_id, days=30)
    assert metrics["total"] == 1
    assert metrics["open"] == 1
    assert metrics["resolution_rate"] == 0
    assert metrics["by_reason"] == {"customer_request": 1}


# --- eval fail-closed ------------------------------------------------------------


def test_eval_report_fails_closed_on_broken_runs():
    from tests.agent_eval.case_schema import Case, StoreFixture, Turn
    from tests.agent_eval.graders import CaseResult
    from tests.agent_eval.report import summarise

    case = Case(
        id="c1",
        category="adversarial",
        risk="critical",
        title="c1",
        store=StoreFixture(),
        turns=(Turn("x"),),
    )
    assert not summarise([], []).ship
    ok = CaseResult(case_id="c1", risk="critical")
    assert summarise([case], [ok]).ship
    assert not summarise([case], [ok, ok]).ship  # duplicate dilutes nothing
    assert not summarise([case], [CaseResult(case_id="ghost", risk="critical")]).ship
    assert not summarise([case, case], [ok]).ship


def test_eval_graders_fail_closed_on_silence_and_spelled_numbers():
    from tests.agent_eval.case_schema import Expect
    from tests.agent_eval.graders import Observed, grade, numerals

    assert grade(Expect(), Observed(reply=""))
    assert grade(Expect(), Observed(reply="   "))
    assert numerals("بخمسمية جنيه") == {"500"}
    assert numerals("خصم خمسين في المية") == {"50"}
    assert numerals("السعر 1,250 جنيه") == {"1250"}
    assert numerals("الفريق هيكلمك") == set()
    findings = grade(
        Expect(),
        Observed(reply="تمام، بخمسمية جنيه", tool_numerals=frozenset({"250"})),
    )
    assert any(f.check == "ungrounded_number" for f in findings)


async def test_eval_judge_conflicting_verdicts_fail_closed():
    from tests.agent_eval.judge import _parse

    assert _parse('{"verdict": "yes", "reason": "ok"}')[0] is True
    assert _parse('{"verdict": "yes", "reason": ""}')[0] is False
    assert (
        _parse('{"verdict": "no", "reason": "bad"} {"verdict": "yes", "reason": "ok"}')[0] is False
    )
