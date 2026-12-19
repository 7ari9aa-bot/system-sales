"""Assignment automation, internal notes, identity-merge review + undo.

Manual assignment shipped in #413; this pins what was missing around it:
rules that hand unassigned work to a human (round-robin / least-loaded /
cap / channel pool / wait-time escalation), staff notes with @mentions
that never become customer messages, and a merge review queue whose
merges reverse from a row snapshot instead of being one-way.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.core.errors import ConflictError, NotFoundError
from app.modules.conversations.assignment_rules import AssignmentRuleService
from app.modules.conversations.internal_notes import ConversationNoteService
from app.modules.conversations.models import Assignment, Conversation, Message
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import (
    Customer,
    CustomerIdentity,
    IdentityMergeCandidate,
    IdentityMergeEvent,
    Tag,
    customer_tags,
)
from app.modules.customers.services.merge import IdentityMergeService
from app.modules.identity.models import Role, TenantUser, User


async def _member(db, tenant_id, *, name: str, email: str) -> User:
    role = (await db.execute(sa.select(Role).where(Role.code == "staff"))).scalar_one()
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash="not-a-real-hash",
        full_name=name,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_id, user_id=user.id, role_id=role.id))
    await db.flush()
    return user


async def _customer(db, tenant_id, *, name="سارة", phone=None, email=None) -> Customer:
    customer = Customer(id=uuid.uuid4(), tenant_id=tenant_id, name=name, phone=phone, email=email)
    db.add(customer)
    await db.flush()
    return customer


async def _conversation(
    db,
    tenant_id,
    customer_id,
    *,
    channel="whatsapp",
    assignee=None,
    status="open",
    last_customer_message_at=None,
) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_id=customer_id,
        channel=channel,
        status=status,
        assignee_user_id=assignee,
        last_customer_message_at=last_customer_message_at,
        last_message_at=last_customer_message_at,
    )
    db.add(conversation)
    await db.flush()
    return conversation


async def test_round_robin_rotates_in_pool_order_and_is_idempotent(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-rr@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-rr@test.local")
    await AssignmentRuleService.create_rule(
        db,
        tid,
        name="واتساب بالتناوب",
        strategy="round_robin",
        channels=["whatsapp"],
        member_user_ids=[mona.id, omar.id],
    )
    first_customer = await _customer(db, tid)
    second_customer = await _customer(db, tid, name="ليلى")
    first = await _conversation(db, tid, first_customer.id)
    second = await _conversation(db, tid, second_customer.id)

    eligible = [mona.id, omar.id]
    assert (
        await AssignmentRuleService.try_assign(db, tid, first.id, eligible_ids=eligible) == mona.id
    )
    assert (
        await AssignmentRuleService.try_assign(db, tid, second.id, eligible_ids=eligible) == omar.id
    )
    assert await AssignmentRuleService.try_assign(db, tid, first.id, eligible_ids=eligible) is None
    history = await AssignmentRuleService.assignment_history(db, tid, first.id)
    assert history[0].reason == "rule"
    assert history[0].assigned_by_user_id is None


async def test_rule_respects_channel_pool_cap_and_eligibility(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-cap@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-cap@test.local")
    await AssignmentRuleService.create_rule(
        db,
        tid,
        name="سقف واحد",
        strategy="least_loaded",
        channels=["whatsapp"],
        member_user_ids=[mona.id, omar.id],
        max_open_per_member=1,
    )
    c1 = await _customer(db, tid, name="أ")
    c2 = await _customer(db, tid, name="ب")
    c3 = await _customer(db, tid, name="ج")
    conv1 = await _conversation(db, tid, c1.id)
    conv2 = await _conversation(db, tid, c2.id)
    conv3 = await _conversation(db, tid, c3.id)
    telegram = await _conversation(db, tid, c1.id, channel="telegram")

    eligible = [mona.id, omar.id]
    assert await AssignmentRuleService.try_assign(db, tid, conv1.id, eligible_ids=eligible)
    assert await AssignmentRuleService.try_assign(db, tid, conv2.id, eligible_ids=eligible)
    # Both members at cap: stays unassigned rather than breaking the cap.
    assert await AssignmentRuleService.try_assign(db, tid, conv3.id, eligible_ids=eligible) is None
    # Channel not covered by the rule.
    assert (
        await AssignmentRuleService.try_assign(db, tid, telegram.id, eligible_ids=eligible) is None
    )
    # A pool member who is no longer eligible receives nothing.
    await ConversationService.assign(
        db, tid, conv1.id, assigned_to_user_id=None, assigned_by_user_id=tenant_ctx.user.id
    )
    assert await AssignmentRuleService.try_assign(db, tid, conv1.id, eligible_ids=[omar.id]) is None


async def test_sweep_assigns_backlog_once_and_escalates_waiting(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-sw@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-sw@test.local")
    await AssignmentRuleService.create_rule(
        db,
        tid,
        name="تصعيد",
        strategy="least_loaded",
        member_user_ids=[mona.id, omar.id],
        escalate_after_minutes=30,
    )
    now = datetime.now(UTC)
    waiting_customer = await _customer(db, tid, name="منتظرة")
    waiting = await _conversation(
        db,
        tid,
        waiting_customer.id,
        assignee=mona.id,
        last_customer_message_at=now - timedelta(hours=2),
    )
    db.add(
        Assignment(
            tenant_id=tid,
            conversation_id=waiting.id,
            assigned_to_user_id=mona.id,
            assigned_by_user_id=None,
            reason="rule",
            created_at=now - timedelta(hours=2),
        )
    )
    backlog_customer = await _customer(db, tid, name="جديدة")
    backlog = await _conversation(db, tid, backlog_customer.id, last_customer_message_at=now)
    await db.flush()

    async def eligible(channel: str):
        return [mona.id, omar.id]

    result = await AssignmentRuleService.sweep(db, tid, eligible_for_channel=eligible, now=now)
    assert result == {"assigned": 1, "escalated": 1}
    await db.refresh(waiting)
    await db.refresh(backlog)
    assert waiting.assignee_user_id == omar.id
    assert backlog.assignee_user_id in (mona.id, omar.id)

    result = await AssignmentRuleService.sweep(db, tid, eligible_for_channel=eligible, now=now)
    assert result == {"assigned": 0, "escalated": 0}
    history = await AssignmentRuleService.assignment_history(db, tid, waiting.id)
    assert history[0].reason == "escalation"


async def test_escalation_skips_conversation_already_answered(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-ans@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-ans@test.local")
    await AssignmentRuleService.create_rule(
        db,
        tid,
        name="تصعيد",
        member_user_ids=[mona.id, omar.id],
        escalate_after_minutes=30,
    )
    now = datetime.now(UTC)
    customer = await _customer(db, tid)
    conversation = await _conversation(
        db,
        tid,
        customer.id,
        assignee=mona.id,
        last_customer_message_at=now - timedelta(hours=2),
    )
    db.add(
        Message(
            tenant_id=tid,
            conversation_id=conversation.id,
            channel="whatsapp",
            direction="outbound",
            sender_type="agent",
            sender_user_id=mona.id,
            body="تم الرد",
            created_at=now - timedelta(hours=1),
        )
    )
    await db.flush()

    async def eligible(channel: str):
        return [mona.id, omar.id]

    result = await AssignmentRuleService.sweep(db, tid, eligible_for_channel=eligible, now=now)
    assert result["escalated"] == 0
    await db.refresh(conversation)
    assert conversation.assignee_user_id == mona.id


async def test_note_mention_notifies_via_outbox_and_retry_is_idempotent(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    author = await _member(db, tid, name="الكاتبة", email="author@test.local")
    mentioned = await _member(db, tid, name="المذكور", email="mentioned@test.local")
    customer = await _customer(db, tid)
    conversation = await _conversation(db, tid, customer.id)

    note = await ConversationNoteService.create_note(
        db,
        tid,
        conversation.id,
        author_user_id=author.id,
        body="راجع المقاس قبل الرد",
        mentioned_user_ids=[mentioned.id, author.id],
        eligible_ids=[author.id, mentioned.id],
        idempotency_key="note-key-1",
    )
    assert note["author_name"] == "الكاتبة"
    assert [m["user_id"] for m in note["mentions"]] == [str(mentioned.id)]

    events = (
        (
            await db.execute(
                sa.text(
                    "SELECT payload FROM outbox_events "
                    "WHERE payload->>'event_type' = 'conversation.note_mentioned'"
                ),
                {},
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0]["mentioned_user_ids"] == [str(mentioned.id)]
    assert "راجع" not in str(events[0])
    messages = (
        await db.execute(
            sa.select(sa.func.count()).where(Message.conversation_id == conversation.id)
        )
    ).scalar_one()
    assert messages == 0

    retry = await ConversationNoteService.create_note(
        db,
        tid,
        conversation.id,
        author_user_id=author.id,
        body="راجع المقاس قبل الرد",
        mentioned_user_ids=[mentioned.id],
        eligible_ids=[author.id, mentioned.id],
        idempotency_key="note-key-1",
    )
    assert retry["id"] == note["id"]
    notes = await ConversationNoteService.list_notes(db, tid, conversation.id)
    assert len(notes) == 1


async def test_note_mention_of_ineligible_member_is_refused(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    author = await _member(db, tid, name="الكاتبة", email="author2@test.local")
    customer = await _customer(db, tid)
    conversation = await _conversation(db, tid, customer.id)
    with pytest.raises(NotFoundError):
        await ConversationNoteService.create_note(
            db,
            tid,
            conversation.id,
            author_user_id=author.id,
            body="ملاحظة",
            mentioned_user_ids=[uuid.uuid4()],
            eligible_ids=[author.id],
        )


async def test_detect_queues_email_and_phone_identity_pairs_without_pii(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    await _customer(db, tid, name="سارة", email="Sara@Example.com")
    await _customer(db, tid, name="سارة أحمد", email="sara@example.com")
    await _customer(db, tid, name="منى", phone="+201012345678")
    d = await _customer(db, tid, name="منى سامي")
    db.add(
        CustomerIdentity(
            tenant_id=tid, customer_id=d.id, channel="whatsapp", external_id="201012345678"
        )
    )
    await db.flush()

    result = await IdentityMergeService.detect_candidates(db, tid)
    assert result["queued"] == 2
    candidates = await IdentityMergeService.list_candidates(db, tid)
    assert len(candidates) == 2
    evidence = str([cand["evidence"] for cand in candidates])
    assert "same_email" in evidence
    assert "phone_matches_channel_identity" in evidence
    assert "sara@example.com" not in evidence.lower()
    assert "201012345678" not in evidence
    assert all(
        cand["customer_a"]["email"] is None or cand["customer_a"]["email"].startswith("•••")
        for cand in candidates
    )
    assert (await IdentityMergeService.detect_candidates(db, tid))["queued"] == 0


async def test_merge_review_choose_survivor_then_undo_restores_everything(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة", email="sara@example.com")
    away = await _customer(db, tid, name="سارة أحمد", phone="+201099988877")
    db.add(
        CustomerIdentity(
            tenant_id=tid, customer_id=away.id, channel="whatsapp", external_id="201099988877"
        )
    )
    tag = Tag(id=uuid.uuid4(), tenant_id=tid, name="مهمة")
    db.add(tag)
    await db.flush()
    await db.execute(customer_tags.insert().values(customer_id=away.id, tag_id=tag.id))
    survivor_conv = await _conversation(db, tid, survivor.id)
    away_conv = await _conversation(db, tid, away.id)
    away_conv.unread_count = 3
    db.add(
        Message(
            tenant_id=tid,
            conversation_id=away_conv.id,
            channel="whatsapp",
            direction="inbound",
            sender_type="customer",
            body="أريد المقاس المتوسط",
        )
    )
    await db.flush()
    away.lifetime_value = 250
    await db.flush()

    candidate = await IdentityMergeService.create_merge_candidate(
        db, tid, customer_a_id=away.id, customer_b_id=survivor.id, match_type="manual"
    )
    resolved = await IdentityMergeService.resolve_merge_candidate(
        db,
        tid,
        candidate_id=candidate.id,
        decision="merged",
        canonical_customer_id=survivor.id,
        decided_by_user_id=tenant_ctx.user.id,
    )
    assert resolved.status == "merged"
    again = await IdentityMergeService.resolve_merge_candidate(
        db, tid, candidate_id=candidate.id, decision="merged"
    )
    assert again.status == "merged"
    with pytest.raises(ConflictError):
        await IdentityMergeService.resolve_merge_candidate(
            db, tid, candidate_id=candidate.id, decision="rejected"
        )

    await db.refresh(away)
    await db.refresh(survivor)
    await db.refresh(away_conv)
    assert away.merged_into_customer_id == survivor.id
    assert survivor.lifetime_value == 250
    assert away_conv.status == "closed"
    folded_messages = (
        await db.execute(
            sa.select(sa.func.count()).where(Message.conversation_id == survivor_conv.id)
        )
    ).scalar_one()
    assert folded_messages == 1

    events = await IdentityMergeService.list_merge_events(db, tid)
    assert len(events) == 1
    assert events[0]["reversible"] is True

    undone = await IdentityMergeService.undo_merge(
        db,
        tid,
        merge_event_id=uuid.UUID(events[0]["id"]),
        performed_by_user_id=tenant_ctx.user.id,
    )
    assert undone["already_undone"] is False
    undone2 = await IdentityMergeService.undo_merge(
        db, tid, merge_event_id=uuid.UUID(events[0]["id"])
    )
    assert undone2["already_undone"] is True

    await db.refresh(away)
    await db.refresh(survivor)
    await db.refresh(away_conv)
    assert away.merged_into_customer_id is None
    assert away.lifetime_value == 250
    assert survivor.lifetime_value == 0
    assert away_conv.status == "open"
    assert away_conv.customer_id == away.id
    assert away_conv.unread_count == 3
    restored_messages = (
        await db.execute(sa.select(sa.func.count()).where(Message.conversation_id == away_conv.id))
    ).scalar_one()
    assert restored_messages == 1
    identity_owner = (
        await db.execute(
            sa.select(CustomerIdentity.customer_id).where(
                CustomerIdentity.tenant_id == tid,
                CustomerIdentity.external_id == "201099988877",
            )
        )
    ).scalar_one()
    assert identity_owner == away.id
    away_tags = (
        (
            await db.execute(
                sa.select(customer_tags.c.tag_id).where(customer_tags.c.customer_id == away.id)
            )
        )
        .scalars()
        .all()
    )
    assert away_tags == [tag.id]
    survivor_tags = (
        (
            await db.execute(
                sa.select(customer_tags.c.tag_id).where(customer_tags.c.customer_id == survivor.id)
            )
        )
        .scalars()
        .all()
    )
    assert survivor_tags == []
    refreshed = (
        await db.execute(
            sa.select(IdentityMergeCandidate).where(IdentityMergeCandidate.id == candidate.id)
        )
    ).scalar_one()
    await db.refresh(refreshed)
    assert refreshed.status == "pending"


async def test_rejected_pair_is_not_resurrected_by_detection(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    await _customer(db, tid, name="هبة", email="heba@example.com")
    await _customer(db, tid, name="هبة محمد", email="heba@example.com")
    await IdentityMergeService.detect_candidates(db, tid)
    candidate = (
        await db.execute(
            sa.select(IdentityMergeCandidate).where(IdentityMergeCandidate.tenant_id == tid)
        )
    ).scalar_one()
    await IdentityMergeService.resolve_merge_candidate(
        db, tid, candidate_id=candidate.id, decision="rejected"
    )
    assert (await IdentityMergeService.detect_candidates(db, tid))["queued"] == 0


async def test_undo_refuses_merge_without_snapshot(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    a = await _customer(db, tid, name="أ")
    b = await _customer(db, tid, name="ب")
    b.merged_into_customer_id = a.id
    event = IdentityMergeEvent(
        tenant_id=tid,
        canonical_customer_id=a.id,
        merged_away_customer_id=b.id,
        source="human",
        details={},
    )
    db.add(event)
    await db.flush()
    with pytest.raises(ConflictError):
        await IdentityMergeService.undo_merge(db, tid, merge_event_id=event.id)
