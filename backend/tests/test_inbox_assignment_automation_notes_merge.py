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

from app.core.errors import ConflictError, NotFoundError, ValidationError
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


async def test_fold_moves_notes_and_restores_assignee_and_status(db, tenant_ctx):
    """Blocker: folding hid internal notes and lost owner/waiting state."""
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-fold@test.local")
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    survivor_conv = await _conversation(db, tid, survivor.id)
    away_conv = await _conversation(db, tid, away.id, assignee=mona.id, status="waiting_human")
    await ConversationNoteService.create_note(
        db,
        tid,
        away_conv.id,
        author_user_id=mona.id,
        body="ملاحظة داخلية مهمة",
        eligible_ids=[mona.id],
    )
    await db.flush()

    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    await db.refresh(survivor_conv)
    await db.refresh(away_conv)
    assert away_conv.status == "closed"
    # The note is visible where the conversation now lives, and the work
    # keeps its owner and waiting state.
    notes = await ConversationNoteService.list_notes(db, tid, survivor_conv.id)
    assert [n["body"] for n in notes] == ["ملاحظة داخلية مهمة"]
    assert survivor_conv.assignee_user_id == mona.id
    assert survivor_conv.status == "waiting_human"

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    await db.refresh(survivor_conv)
    await db.refresh(away_conv)
    # Original status/assignee restored — not forced back to open/unassigned.
    assert away_conv.status == "waiting_human"
    assert away_conv.assignee_user_id == mona.id
    assert away_conv.customer_id == away.id
    assert survivor_conv.assignee_user_id is None
    assert survivor_conv.status == "open"
    assert await ConversationNoteService.list_notes(db, tid, survivor_conv.id) == []
    notes = await ConversationNoteService.list_notes(db, tid, away_conv.id)
    assert [n["body"] for n in notes] == ["ملاحظة داخلية مهمة"]


async def test_merge_consolidates_credit_accounts_and_held_carts(db, tenant_ctx):
    """Blocker: accounts/ledger/held carts stayed split on the dead record."""
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService
    from app.modules.inventory.models import Warehouse
    from app.modules.orders.models import Order
    from app.modules.pos.models import PosHeldCart, PosRegister, PosSession

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="100", note="أ")
    away_account = await CustomerAccountService.open_account(
        db, tid, away.id, credit_limit="100", note="ب"
    )
    await CustomerAccountService.adjust(db, tid, survivor.id, amount="30", reason="رصيد سابق")
    order = Order(
        id=uuid.uuid4(), tenant_id=tid, customer_id=away.id, number=f"M-{uuid.uuid4().hex[:8]}"
    )
    db.add(order)
    await db.flush()
    await CustomerAccountService.charge(db, tid, away.id, sale_total="70", order_id=order.id)
    warehouse = Warehouse(tenant_id=tid, name="رئيسي", code=f"W{uuid.uuid4().hex[:4]}")
    db.add(warehouse)
    await db.flush()
    register = PosRegister(
        tenant_id=tid, name="كاشير", code=f"R{uuid.uuid4().hex[:4]}", warehouse_id=warehouse.id
    )
    db.add(register)
    await db.flush()
    pos_session = PosSession(tenant_id=tid, register_id=register.id, opening_float=Decimal("0"))
    db.add(pos_session)
    await db.flush()
    cart = PosHeldCart(
        tenant_id=tid, session_id=pos_session.id, customer_id=away.id, label="سلة", items=[]
    )
    db.add(cart)
    await db.flush()

    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    # One account, summed limit, combined balance; nothing on the dead row.
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("100.00")
    assert await CustomerAccountService.balance(db, tid, away.id) == Decimal("0.00")
    assert await CustomerAccountService.get_account(db, tid, away.id) is None
    merged_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    assert Decimal(str(merged_account.credit_limit)) == Decimal("200.00")
    # The per-invoice debt followed the order to the survivor.
    assert await CustomerAccountService.unpaid_on_order(db, tid, survivor.id, order.id) == Decimal(
        "70.00"
    )
    await db.refresh(cart)
    assert cart.customer_id == survivor.id
    await db.refresh(order)
    assert order.customer_id == survivor.id

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("30.00")
    assert await CustomerAccountService.balance(db, tid, away.id) == Decimal("70.00")
    restored = await CustomerAccountService.get_account(db, tid, away.id)
    assert restored is not None and restored.id == away_account.id
    assert Decimal(str(restored.credit_limit)) == Decimal("100.00")
    survivor_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    await db.refresh(survivor_account)
    assert Decimal(str(survivor_account.credit_limit)) == Decimal("100.00")
    await db.refresh(cart)
    assert cart.customer_id == away.id


async def test_merge_moves_away_only_account_to_survivor_and_back(db, tenant_ctx):
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    account = await CustomerAccountService.open_account(db, tid, away.id, credit_limit="200")
    await CustomerAccountService.charge(db, tid, away.id, sale_total="80")

    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    moved = await CustomerAccountService.get_account(db, tid, survivor.id)
    assert moved is not None and moved.id == account.id
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("80.00")
    assert await CustomerAccountService.balance(db, tid, away.id) == Decimal("0.00")

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    back = await CustomerAccountService.get_account(db, tid, away.id)
    assert back is not None and back.id == account.id
    assert await CustomerAccountService.get_account(db, tid, survivor.id) is None
    assert await CustomerAccountService.balance(db, tid, away.id) == Decimal("80.00")
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("0.00")


async def test_detect_candidates_advances_past_the_first_page(db, tenant_ctx):
    """Starvation: already-queued pairs must not refill every LIMIT page."""
    tid = tenant_ctx.tenant_id
    for index in range(3):
        await _customer(db, tid, name=f"عميلة {index} أ", email=f"dup{index}@example.com")
        await _customer(db, tid, name=f"عميلة {index} ب", email=f"DUP{index}@example.com")
    first = await IdentityMergeService.detect_candidates(db, tid, limit=2)
    assert first["queued"] == 2
    second = await IdentityMergeService.detect_candidates(db, tid, limit=2)
    assert second["queued"] == 1
    third = await IdentityMergeService.detect_candidates(db, tid, limit=2)
    assert third["queued"] == 0


async def test_sweep_resolves_eligibility_fresh_for_each_conversation(db, tenant_ctx):
    """A member who leaves mid-sweep stops receiving work immediately."""
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-fresh@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-fresh@test.local")
    await AssignmentRuleService.create_rule(
        db, tid, name="بالتناوب", member_user_ids=[mona.id, omar.id]
    )
    first = await _conversation(db, tid, (await _customer(db, tid, name="أ")).id)
    second = await _conversation(db, tid, (await _customer(db, tid, name="ب")).id)
    calls = 0

    async def eligible(channel: str):
        nonlocal calls
        calls += 1
        # Omar leaves after the first assignment.
        return [mona.id, omar.id] if calls == 1 else [mona.id]

    result = await AssignmentRuleService.sweep(db, tid, eligible_for_channel=eligible)
    assert result["assigned"] == 2
    await db.refresh(first)
    await db.refresh(second)
    assert first.assignee_user_id == mona.id
    assert second.assignee_user_id == mona.id


async def test_priority_zero_rule_applies_first(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-p0@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-p0@test.local")
    await AssignmentRuleService.create_rule(
        db, tid, name="عادية", member_user_ids=[omar.id], priority=100
    )
    await AssignmentRuleService.create_rule(
        db, tid, name="أولى", member_user_ids=[mona.id], priority=0
    )
    conversation = await _conversation(db, tid, (await _customer(db, tid)).id)
    assert (
        await AssignmentRuleService.try_assign(
            db, tid, conversation.id, eligible_ids=[mona.id, omar.id]
        )
        == mona.id
    )


async def test_axis_errors_are_fusha(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    author = await _member(db, tid, name="الكاتبة", email="author-ar@test.local")
    conversation = await _conversation(db, tid, (await _customer(db, tid)).id)
    with pytest.raises(ValidationError) as note_error:
        await ConversationNoteService.create_note(
            db, tid, conversation.id, author_user_id=author.id, body="  ", eligible_ids=[author.id]
        )
    assert "الملاحظة" in str(note_error.value)
    with pytest.raises(ValidationError) as rule_error:
        await AssignmentRuleService.create_rule(db, tid, name=" ", priority=-1)
    assert "اسم القاعدة" in str(rule_error.value)
    a = await _customer(db, tid, name="أ")
    b = await _customer(db, tid, name="ب")
    b.merged_into_customer_id = a.id
    event = IdentityMergeEvent(
        tenant_id=tid, canonical_customer_id=a.id, merged_away_customer_id=b.id, details={}
    )
    db.add(event)
    await db.flush()
    with pytest.raises(ConflictError) as undo_error:
        await IdentityMergeService.undo_merge(db, tid, merge_event_id=event.id)
    assert "التراجع" in str(undo_error.value)


# ---------------------------------------------------------------------------
# Real concurrency: separate connections, committed rows. The savepoint
# fixture above cannot express these races — the other transaction must be
# able to commit (or block) independently.
# ---------------------------------------------------------------------------


async def _committed_tenant(_engine):
    """A committed tenant + owner on its own connections; caller cleans up."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.db import bind_tenant
    from tests._tenant_factory import make_tenant_row

    factory = async_sessionmaker(_engine, expire_on_commit=False)
    tenant_id = uuid.uuid4()
    async with factory() as session:
        owner = User(
            id=uuid.uuid4(),
            email=f"conc-{tenant_id.hex[:10]}@test.local",
            password_hash="x",
            full_name="مالك الاختبار",
        )
        session.add(owner)
        await session.flush()
        await make_tenant_row(
            session,
            tenant_id=tenant_id,
            slug=f"conc-{tenant_id.hex[:10]}",
            name="متجر التزامن",
            owner_user_id=owner.id,
        )
        await bind_tenant(session, tenant_id)
        await session.commit()
    return factory, tenant_id, owner.id


async def _purge_committed_tenant(_engine, tenant_id):
    async with _engine.begin() as conn:
        await conn.execute(sa.text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)})


async def test_escalation_rechecks_reply_that_commits_after_the_scan(_engine):
    """Blocker 1: a reply landing between scan and lock stops escalation."""
    import asyncio

    from app.core.db import bind_tenant

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        now = datetime.now(UTC)
        async with factory() as session:
            await bind_tenant(session, tid)
            mona = await _member(session, tid, name="منى", email=f"mona-{tid.hex[:6]}@t.local")
            omar = await _member(session, tid, name="عمر", email=f"omar-{tid.hex[:6]}@t.local")
            await AssignmentRuleService.create_rule(
                session,
                tid,
                name="تصعيد",
                member_user_ids=[mona.id, omar.id],
                escalate_after_minutes=30,
            )
            customer = await _customer(session, tid)
            waiting = await _conversation(
                session,
                tid,
                customer.id,
                assignee=mona.id,
                last_customer_message_at=now - timedelta(hours=2),
            )
            session.add(
                Assignment(
                    tenant_id=tid,
                    conversation_id=waiting.id,
                    assigned_to_user_id=mona.id,
                    reason="rule",
                    created_at=now - timedelta(hours=2),
                )
            )
            await session.commit()
            mona_id, omar_id, waiting_id = mona.id, omar.id, waiting.id

        replied = False

        async def eligible(channel: str):
            # The sweep has scanned and found the conversation waiting;
            # before it locks the row, the owner replies on ANOTHER
            # connection and commits.
            nonlocal replied
            if not replied:
                replied = True
                async with factory() as other:
                    await bind_tenant(other, tid)
                    other.add(
                        Message(
                            tenant_id=tid,
                            conversation_id=waiting_id,
                            channel="whatsapp",
                            direction="outbound",
                            sender_type="agent",
                            sender_user_id=mona_id,
                            body="تم الرد",
                            created_at=datetime.now(UTC),
                        )
                    )
                    await other.commit()
            return [mona_id, omar_id]

        async with factory() as session:
            await bind_tenant(session, tid)
            result = await asyncio.wait_for(
                AssignmentRuleService.sweep(session, tid, eligible_for_channel=eligible, now=now),
                timeout=30,
            )
            await session.commit()
        assert replied
        assert result["escalated"] == 0
        async with factory() as session:
            await bind_tenant(session, tid)
            assignee = (
                await session.execute(
                    sa.select(Conversation.assignee_user_id).where(Conversation.id == waiting_id)
                )
            ).scalar_one()
            assert assignee == mona_id
    finally:
        await _purge_committed_tenant(_engine, tid)


async def test_merge_does_not_sweep_rows_created_after_the_snapshot(_engine):
    """A child created through a real door while the merge runs lands on
    the survivor — never swept by the merge, never stranded on the
    tombstone, and undo does not drag it back (it was created after)."""
    import asyncio

    from app.core.db import bind_tenant
    from app.modules.customers.models import Note
    from app.modules.customers.service import CustomerService

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            survivor = await _customer(session, tid, name="سارة")
            away = await _customer(session, tid, name="سارة أحمد")
            await session.commit()
            survivor_id, away_id = survivor.id, away.id

        async with factory() as merge_session:
            await bind_tenant(merge_session, tid)
            await IdentityMergeService.merge(
                merge_session,
                tid,
                canonical_customer_id=survivor_id,
                merged_away_customer_id=away_id,
            )

            # The merge transaction is still open (snapshot taken, rows
            # moved, customer rows held FOR UPDATE). A note for the away
            # customer created now, on another connection through the real
            # door, blocks on the customer row and then resolves to the
            # survivor instead of landing on the tombstone.
            async def create_note():
                async with factory() as other:
                    await bind_tenant(other, tid)
                    note = await CustomerService.add_note(other, tid, away_id, owner_id, "لاحقة")
                    await other.commit()
                    return note.id

            note_task = asyncio.create_task(create_note())
            await asyncio.sleep(0.5)
            assert not note_task.done()  # blocked on the merge, not written
            await merge_session.commit()
            note_id = await asyncio.wait_for(note_task, timeout=30)

        async with factory() as session:
            await bind_tenant(session, tid)
            owner = (
                await session.execute(sa.select(Note.customer_id).where(Note.id == note_id))
            ).scalar_one()
            assert owner == survivor_id
            events = await IdentityMergeService.list_merge_events(session, tid)
            await IdentityMergeService.undo_merge(
                session, tid, merge_event_id=uuid.UUID(events[0]["id"])
            )
            await session.commit()
        async with factory() as session:
            await bind_tenant(session, tid)
            owner = (
                await session.execute(sa.select(Note.customer_id).where(Note.id == note_id))
            ).scalar_one()
            # Created after the merge: undo leaves it where it was created.
            assert owner == survivor_id
    finally:
        await _purge_committed_tenant(_engine, tid)


async def test_concurrent_double_undo_reverses_exactly_once(_engine):
    """Two undos racing: one reverses, the other reports already-undone."""
    import asyncio

    from app.core.db import bind_tenant

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            survivor = await _customer(session, tid, name="سارة")
            away = await _customer(session, tid, name="سارة أحمد")
            away.lifetime_value = 250
            await session.flush()
            await IdentityMergeService.merge(
                session,
                tid,
                canonical_customer_id=survivor.id,
                merged_away_customer_id=away.id,
            )
            await session.commit()
            survivor_id, away_id = survivor.id, away.id
        async with factory() as session:
            await bind_tenant(session, tid)
            events = await IdentityMergeService.list_merge_events(session, tid)
            event_id = uuid.UUID(events[0]["id"])

        async def undo_once():
            async with factory() as session:
                await bind_tenant(session, tid)
                result = await IdentityMergeService.undo_merge(
                    session, tid, merge_event_id=event_id
                )
                await session.commit()
                return result

        results = await asyncio.wait_for(asyncio.gather(undo_once(), undo_once()), timeout=30)
        assert sorted(r["already_undone"] for r in results) == [False, True]
        async with factory() as session:
            await bind_tenant(session, tid)
            rows = (
                await session.execute(
                    sa.select(Customer.id, Customer.lifetime_value).where(
                        Customer.id.in_([survivor_id, away_id])
                    )
                )
            ).all()
            values = {row.id: row.lifetime_value for row in rows}
            # Subtracted once, not twice.
            assert values[survivor_id] == 0
            assert values[away_id] == 250
    finally:
        await _purge_committed_tenant(_engine, tid)


async def test_assign_reads_previous_assignee_committed_by_another_session(_engine):
    """Stale previous_assignee must not ring the bell for a no-op reassign."""
    from app.core.db import bind_tenant

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            omar = await _member(session, tid, name="عمر", email=f"omar-{tid.hex[:6]}@t.local")
            customer = await _customer(session, tid)
            conversation = await _conversation(session, tid, customer.id)
            await session.commit()
            omar_id, conversation_id = omar.id, conversation.id

        async with factory() as stale_session:
            await bind_tenant(stale_session, tid)
            # Load (and hold) the unassigned copy in this session.
            loaded = (
                await stale_session.execute(
                    sa.select(Conversation).where(Conversation.id == conversation_id)
                )
            ).scalar_one()
            assert loaded.assignee_user_id is None
            # Another session assigns to Omar and commits.
            async with factory() as other:
                await bind_tenant(other, tid)
                await ConversationService.assign(
                    other,
                    tid,
                    conversation_id,
                    assigned_to_user_id=omar_id,
                    assigned_by_user_id=owner_id,
                )
                await other.commit()
            # Re-assigning Omar from the stale session is a no-op for the
            # bell: previous assignee IS Omar, read under the lock.
            await ConversationService.assign(
                stale_session,
                tid,
                conversation_id,
                assigned_to_user_id=omar_id,
                assigned_by_user_id=owner_id,
            )
            await stale_session.commit()

        async with factory() as session:
            await bind_tenant(session, tid)
            events = (
                await session.execute(
                    sa.text(
                        "SELECT count(*) FROM outbox_events "
                        "WHERE payload->>'conversation_id' = :t "
                        "AND payload->>'event_type' = 'conversation.assigned'"
                    ),
                    {"t": str(conversation_id)},
                )
            ).scalar_one()
            assert events == 1
    finally:
        await _purge_committed_tenant(_engine, tid)


# ---------------------------------------------------------------------------
# Re-review blockers: undo must restore pre-merge credit exactly, edited
# terms survive undo, creation doors resolve during a merge, long account
# notes merge without truncation.
# ---------------------------------------------------------------------------


async def test_undo_immediate_moved_account_does_not_double_limit(db, tenant_ctx):
    """Blocker 1: survivor held a balance with NO account before the merge.

    Those pre-merge entries are not adoption of the moved account, so an
    immediate undo moves the very row back — limit 1000 once, not twice.
    """
    from decimal import Decimal

    from app.modules.customer_accounts.models import CustomerLedgerEntry
    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    db.add(
        CustomerLedgerEntry(
            tenant_id=tid,
            customer_id=survivor.id,
            entry_type="adjustment",
            amount=Decimal("30.00"),
            balance_after=Decimal("30.00"),
            reason="رصيد سابق بلا حساب",
        )
    )
    account = await CustomerAccountService.open_account(db, tid, away.id, credit_limit="1000")
    await db.flush()

    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    moved = await CustomerAccountService.get_account(db, tid, survivor.id)
    assert moved is not None and moved.id == account.id

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    assert await CustomerAccountService.get_account(db, tid, survivor.id) is None
    back = await CustomerAccountService.get_account(db, tid, away.id)
    assert back is not None and back.id == account.id
    assert Decimal(str(back.credit_limit)) == Decimal("1000.00")
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("30.00")


async def test_undo_keeps_terms_edited_after_merge(db, tenant_ctx):
    """Blocker 2: a limit raised after the merge is the merchant's newer
    decision — undo neither moves nor deletes that account, and the
    restored customer gets its original terms back beside it."""
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="1000", note="أصلية")
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    # The merchant raises the survivor's limit after the merge.
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="2000")

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    survivor_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    assert survivor_account is not None
    assert Decimal(str(survivor_account.credit_limit)) == Decimal("2000.00")
    away_account = await CustomerAccountService.get_account(db, tid, away.id)
    assert away_account is not None
    assert Decimal(str(away_account.credit_limit)) == Decimal("1000.00")
    assert away_account.note == "أصلية"


async def test_undo_keeps_edited_terms_when_both_accounts_existed(db, tenant_ctx):
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="100")
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="100")
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    merged = await CustomerAccountService.get_account(db, tid, survivor.id)
    assert Decimal(str(merged.credit_limit)) == Decimal("200.00")
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="500")

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    survivor_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    await db.refresh(survivor_account)
    assert Decimal(str(survivor_account.credit_limit)) == Decimal("500.00")
    away_account = await CustomerAccountService.get_account(db, tid, away.id)
    assert away_account is not None
    assert Decimal(str(away_account.credit_limit)) == Decimal("100.00")


async def test_merge_joins_two_long_account_notes(db, tenant_ctx):
    """Blocker 4: two 255-char notes join without truncation or failure."""
    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    note_a = "أ" * 255
    note_b = "ب" * 255
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="100", note=note_a)
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="100", note=note_b)

    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    merged = await CustomerAccountService.get_account(db, tid, survivor.id)
    await db.refresh(merged)
    assert note_a in merged.note and note_b in merged.note
    assert len(merged.note) > 255

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    survivor_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    await db.refresh(survivor_account)
    assert survivor_account.note == note_a
    away_account = await CustomerAccountService.get_account(db, tid, away.id)
    assert away_account is not None and away_account.note == note_b


async def test_merge_with_credit_requires_pos_override(db, tenant_ctx):
    from app.core.errors import PermissionDeniedError
    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="100")
    with pytest.raises(PermissionDeniedError):
        await IdentityMergeService.merge(
            db,
            tid,
            canonical_customer_id=survivor.id,
            merged_away_customer_id=away.id,
            permission_codes={"customers:write"},
        )
    # No-credit merge needs no override; credit merge with it proceeds.
    plain_a = await _customer(db, tid, name="منى")
    plain_b = await _customer(db, tid, name="منى سامي")
    await IdentityMergeService.merge(
        db,
        tid,
        canonical_customer_id=plain_a.id,
        merged_away_customer_id=plain_b.id,
        permission_codes={"customers:write"},
    )
    await IdentityMergeService.merge(
        db,
        tid,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"customers:write", "pos:override"},
    )


async def test_fold_carry_records_assignment_and_bell_and_undo_keeps_new_unread(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-carry@test.local")
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    survivor_conv = await _conversation(db, tid, survivor.id)
    away_conv = await _conversation(db, tid, away.id, assignee=mona.id)
    away_conv.unread_count = 3
    await db.flush()

    await IdentityMergeService.merge(
        db,
        tid,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        performed_by_user_id=tenant_ctx.user.id,
    )
    await db.refresh(survivor_conv)
    assert survivor_conv.assignee_user_id == mona.id
    assert survivor_conv.unread_count == 3
    history = await AssignmentRuleService.assignment_history(db, tid, survivor_conv.id)
    assert history and history[0].reason == "merge"
    assert history[0].assigned_to_user_id == mona.id
    bells = (
        await db.execute(
            sa.text(
                "SELECT count(*) FROM outbox_events "
                "WHERE payload->>'event_type' = 'conversation.assigned' "
                "AND payload->>'conversation_id' = :cid"
            ),
            {"cid": str(survivor_conv.id)},
        )
    ).scalar_one()
    assert bells == 1

    # Staff read everything, then two new customer messages arrive.
    await ConversationService.mark_read(db, tid, survivor_conv.id)
    for body in ("رسالة جديدة أولى", "رسالة جديدة ثانية"):
        await ConversationService.add_message(
            db,
            tid,
            conversation_id=survivor_conv.id,
            direction="inbound",
            sender_type="customer",
            body=body,
        )
    await db.refresh(survivor_conv)
    assert survivor_conv.unread_count == 2

    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    await db.refresh(survivor_conv)
    await db.refresh(away_conv)
    # Undo must not hide the two post-merge arrivals.
    assert survivor_conv.unread_count == 2
    assert away_conv.unread_count == 3
    assert away_conv.assignee_user_id == mona.id


async def test_sweep_stops_escalating_when_rule_disabled_mid_rows(db, tenant_ctx):
    from app.modules.conversations.models import AssignmentRule

    tid = tenant_ctx.tenant_id
    mona = await _member(db, tid, name="منى", email="mona-stop@test.local")
    omar = await _member(db, tid, name="عمر", email="omar-stop@test.local")
    rule = await AssignmentRuleService.create_rule(
        db,
        tid,
        name="تصعيد يتوقف",
        member_user_ids=[mona.id, omar.id],
        escalate_after_minutes=30,
    )
    now = datetime.now(UTC)
    waiting_ids = []
    for name in ("أ", "ب"):
        customer = await _customer(db, tid, name=name)
        conversation = await _conversation(
            db,
            tid,
            customer.id,
            assignee=mona.id,
            last_customer_message_at=now - timedelta(hours=2),
        )
        db.add(
            Assignment(
                tenant_id=tid,
                conversation_id=conversation.id,
                assigned_to_user_id=mona.id,
                reason="rule",
                created_at=now - timedelta(hours=2),
            )
        )
        waiting_ids.append(conversation.id)
    await db.flush()

    calls = 0

    async def eligible(channel: str):
        nonlocal calls
        calls += 1
        if calls == 1:
            # The merchant disables the rule while its rows escalate.
            row = (
                await db.execute(sa.select(AssignmentRule).where(AssignmentRule.id == rule.id))
            ).scalar_one()
            row.enabled = False
            await db.flush()
        return [mona.id, omar.id]

    result = await AssignmentRuleService.sweep(db, tid, eligible_for_channel=eligible, now=now)
    assert result["escalated"] == 1


async def test_open_account_and_charge_during_merge_resolve_to_survivor(_engine):
    """Blocker 3 (credit doors): open_account racing a merge is refused in
    words after it; a charge racing it lands on the survivor's account."""
    import asyncio
    from decimal import Decimal

    from app.core.db import bind_tenant
    from app.modules.customer_accounts.service import CustomerAccountService

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            survivor = await _customer(session, tid, name="سارة")
            away = await _customer(session, tid, name="سارة أحمد")
            await CustomerAccountService.open_account(session, tid, away.id, credit_limit="1000")
            await session.commit()
            survivor_id, away_id = survivor.id, away.id

        async with factory() as merge_session:
            await bind_tenant(merge_session, tid)
            await IdentityMergeService.merge(
                merge_session,
                tid,
                canonical_customer_id=survivor_id,
                merged_away_customer_id=away_id,
            )

            async def charge_away():
                async with factory() as other:
                    await bind_tenant(other, tid)
                    entry = await CustomerAccountService.charge(
                        other, tid, away_id, sale_total="70"
                    )
                    await other.commit()
                    return entry.customer_id

            charge_task = asyncio.create_task(charge_away())
            await asyncio.sleep(0.5)
            assert not charge_task.done()
            await merge_session.commit()
            charged_customer = await asyncio.wait_for(charge_task, timeout=30)
        assert charged_customer == survivor_id

        async with factory() as session:
            await bind_tenant(session, tid)
            assert await CustomerAccountService.balance(session, tid, survivor_id) == Decimal(
                "70.00"
            )
            assert await CustomerAccountService.balance(session, tid, away_id) == Decimal("0.00")
            assert await CustomerAccountService.get_account(session, tid, away_id) is None
            # Opening terms on the dead record is refused, not retargeted.
            with pytest.raises(ConflictError):
                await CustomerAccountService.open_account(session, tid, away_id, credit_limit="500")
            await session.rollback()
    finally:
        await _purge_committed_tenant(_engine, tid)


async def test_message_and_note_during_fold_land_on_survivor_conversation(_engine):
    """Blocker 3 (conversation doors): a reply/note racing the fold follows
    the folded conversation's pointer to the survivor conversation."""
    import asyncio

    from app.core.db import bind_tenant

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            mona = await _member(session, tid, name="منى", email=f"mona-{tid.hex[:6]}@t.local")
            survivor = await _customer(session, tid, name="سارة")
            away = await _customer(session, tid, name="سارة أحمد")
            now = datetime.now(UTC)
            survivor_conv = await _conversation(
                session, tid, survivor.id, last_customer_message_at=now
            )
            away_conv = await _conversation(session, tid, away.id, last_customer_message_at=now)
            await session.commit()
            survivor_id, away_id = survivor.id, away.id
            survivor_conv_id, away_conv_id, mona_id = survivor_conv.id, away_conv.id, mona.id

        async with factory() as merge_session:
            await bind_tenant(merge_session, tid)
            await IdentityMergeService.merge(
                merge_session,
                tid,
                canonical_customer_id=survivor_id,
                merged_away_customer_id=away_id,
            )

            async def reply_and_note():
                async with factory() as other:
                    await bind_tenant(other, tid)
                    message = await ConversationService.add_message(
                        other,
                        tid,
                        conversation_id=away_conv_id,
                        direction="outbound",
                        sender_type="agent",
                        sender_user_id=mona_id,
                        body="رد أثناء الدمج",
                    )
                    note = await ConversationNoteService.create_note(
                        other,
                        tid,
                        away_conv_id,
                        author_user_id=mona_id,
                        body="ملاحظة أثناء الدمج",
                        eligible_ids=[mona_id],
                    )
                    await other.commit()
                    return message.conversation_id, note["conversation_id"]

            task = asyncio.create_task(reply_and_note())
            await asyncio.sleep(0.5)
            assert not task.done()
            await merge_session.commit()
            message_conv, note_conv = await asyncio.wait_for(task, timeout=30)
        assert message_conv == survivor_conv_id
        assert str(note_conv) == str(survivor_conv_id)

        async with factory() as session:
            await bind_tenant(session, tid)
            folded_messages = (
                await session.execute(
                    sa.select(sa.func.count()).where(Message.conversation_id == away_conv_id)
                )
            ).scalar_one()
            assert folded_messages == 0
    finally:
        await _purge_committed_tenant(_engine, tid)


# ---------------------------------------------------------------------------
# Review blockers on #426: apparel migration guard, lock-upgrade deadlocks,
# archived-thread reads, uncovered child doors, and the non-blocking
# merge/undo/sweep findings.
# ---------------------------------------------------------------------------


async def test_fe2026121903_widens_note_in_apparel_schema(admin_url):
    """Production keeps customer_accounts in ``apparel``, not ``public``:
    the migration guard must resolve the bare name through the migration
    search_path, or the widening is silently skipped there."""
    import importlib.util
    import pathlib

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy.ext.asyncio import create_async_engine

    migration_path = (
        pathlib.Path(__file__).resolve().parent.parent
        / "migrations"
        / "versions"
        / "fe2026121903_merge_account_note_conversation_redirect.py"
    )
    spec = importlib.util.spec_from_file_location("fe2026121903_under_test", migration_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    schema = f"apparel_sim_{uuid.uuid4().hex[:8]}"
    engine = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.begin() as conn:
            await conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            await conn.execute(
                sa.text(
                    f'CREATE TABLE "{schema}".customer_accounts '
                    "(id uuid PRIMARY KEY, note varchar(255))"
                )
            )
            await conn.execute(
                sa.text(f'CREATE TABLE "{schema}".conversations (id uuid PRIMARY KEY)')
            )
            # The migration connection's path shape: apparel first.
            await conn.execute(sa.text(f'SET LOCAL search_path = "{schema}", public'))

            def run(sync_conn, fn):
                context = MigrationContext.configure(sync_conn)
                with Operations.context(context):
                    fn()

            await conn.run_sync(run, module.upgrade)
            note_type = (
                await conn.execute(
                    sa.text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_schema = :s AND table_name = 'customer_accounts' "
                        "AND column_name = 'note'"
                    ),
                    {"s": schema},
                )
            ).scalar_one()
            assert note_type == "text"
            # Downgrade sees the same table and narrows it back.
            await conn.run_sync(run, module.downgrade)
            note_type = (
                await conn.execute(
                    sa.text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_schema = :s AND table_name = 'customer_accounts' "
                        "AND column_name = 'note'"
                    ),
                    {"s": schema},
                )
            ).scalar_one()
            assert note_type == "character varying"
    finally:
        async with engine.begin() as conn:
            await conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def test_concurrent_messages_and_ingest_do_not_deadlock(_engine):
    """Two messages on one conversation, and two ingests resolving one
    identity, used to deadlock on the SHARE->write lock upgrade."""
    import asyncio

    from app.core.db import bind_tenant
    from app.modules.customers.service import CustomerService

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            customer = await _customer(session, tid)
            session.add(
                CustomerIdentity(
                    tenant_id=tid,
                    customer_id=customer.id,
                    channel="whatsapp",
                    external_id="201000000001",
                )
            )
            conversation = await _conversation(session, tid, customer.id)
            await session.commit()
            customer_id, conversation_id = customer.id, conversation.id

        async def send(body: str):
            async with factory() as session:
                await bind_tenant(session, tid)
                message = await ConversationService.add_message(
                    session,
                    tid,
                    conversation_id=conversation_id,
                    direction="inbound",
                    sender_type="customer",
                    body=body,
                )
                await session.commit()
                return message.id

        async def ingest():
            async with factory() as session:
                await bind_tenant(session, tid)
                resolved = await CustomerService.get_or_create_by_identity(
                    session, tid, "whatsapp", "201000000001", name="سارة"
                )
                await session.commit()
                return resolved.id

        message_ids = await asyncio.wait_for(
            asyncio.gather(send("الأولى"), send("الثانية"), send("الثالثة")), timeout=30
        )
        assert len(set(message_ids)) == 3
        resolved = await asyncio.wait_for(asyncio.gather(ingest(), ingest()), timeout=30)
        assert resolved == [customer_id, customer_id]
        async with factory() as session:
            await bind_tenant(session, tid)
            unread = (
                await session.execute(
                    sa.select(Conversation.unread_count).where(Conversation.id == conversation_id)
                )
            ).scalar_one()
            assert unread == 3
    finally:
        await _purge_committed_tenant(_engine, tid)


async def test_archived_customer_thread_notes_and_reply_still_work(db, tenant_ctx):
    """Archiving a customer never closed their thread: listing/creating
    notes and replying behave as before, and a notes GET creates nothing."""
    tid = tenant_ctx.tenant_id
    author = await _member(db, tid, name="الكاتبة", email="arch-author@test.local")
    customer = await _customer(db, tid)
    conversation = await _conversation(
        db, tid, customer.id, status="open", last_customer_message_at=datetime.now(UTC)
    )
    customer.deleted_at = datetime.now(UTC)
    await db.flush()

    assert await ConversationNoteService.list_notes(db, tid, conversation.id) == []
    note = await ConversationNoteService.create_note(
        db, tid, conversation.id, author_user_id=author.id, body="ملاحظة", eligible_ids=[author.id]
    )
    assert note["body"] == "ملاحظة"
    listed = await ConversationNoteService.list_notes(db, tid, conversation.id)
    assert [n["body"] for n in listed] == ["ملاحظة"]
    message = await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        body="رد",
        sender_user_id=author.id,
    )
    assert message.conversation_id == conversation.id

    # A legacy closed row whose customer merged away, with no fold
    # pointer: listing its notes reads that row and mints no conversation.
    survivor = await _customer(db, tid, name="الباقية")
    away = await _customer(db, tid, name="المدمجة")
    legacy = await _conversation(db, tid, away.id, channel="telegram", status="closed")
    away.merged_into_customer_id = survivor.id
    await db.flush()
    before = (
        await db.execute(
            sa.select(sa.func.count())
            .select_from(Conversation)
            .where(Conversation.tenant_id == tid, Conversation.customer_id == survivor.id)
        )
    ).scalar_one()
    assert await ConversationNoteService.list_notes(db, tid, legacy.id) == []
    after = (
        await db.execute(
            sa.select(sa.func.count())
            .select_from(Conversation)
            .where(Conversation.tenant_id == tid, Conversation.customer_id == survivor.id)
        )
    ).scalar_one()
    assert after == before


async def test_child_doors_resolve_or_refuse_tombstone(db, tenant_ctx):
    """hold_cart / consent / touchpoint / conversion / memory / event:
    none of them may write onto a merged-away or archived customer."""
    from decimal import Decimal

    from app.modules.ai.knowledge import add_memory
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.models import Warehouse
    from app.modules.marketing.service import MarketingService
    from app.modules.pos.models import PosRegister, PosSession
    from app.modules.pos.service import PosService
    from app.modules.privacy.service import ConsentService

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="الباقية")
    away = await _customer(db, tid, name="المدمجة")
    archived = await _customer(db, tid, name="المؤرشفة")
    archived.deleted_at = datetime.now(UTC)
    await db.flush()
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )

    consent = await ConsentService.grant(
        db, tid, customer_id=away.id, channel="whatsapp", purpose="marketing"
    )
    assert consent.customer_id == survivor.id
    touchpoint = await MarketingService.record_touchpoint(db, tid, customer_id=away.id)
    assert touchpoint.customer_id == survivor.id
    conversion = await MarketingService.record_conversion(db, tid, customer_id=away.id, type="lead")
    assert conversion.customer_id == survivor.id
    memory = await add_memory(
        db, tid, customer_id=away.id, conversation_id=None, kind="fact", content="يفضل الأسود"
    )
    assert memory.customer_id == survivor.id
    event = await CustomerService.record_event(db, tid, away.id, "note", {})
    assert event.customer_id == survivor.id

    warehouse = Warehouse(tenant_id=tid, name="رئيسي", code=f"W{uuid.uuid4().hex[:4]}")
    db.add(warehouse)
    await db.flush()
    register = PosRegister(
        tenant_id=tid, name="كاشير", code=f"R{uuid.uuid4().hex[:4]}", warehouse_id=warehouse.id
    )
    db.add(register)
    await db.flush()
    pos_session = PosSession(tenant_id=tid, register_id=register.id, opening_float=Decimal("0"))
    db.add(pos_session)
    await db.flush()
    held = await PosService.hold_cart(
        db,
        tid,
        pos_session.id,
        items=[{"variant_id": str(uuid.uuid4()), "quantity": 1}],
        customer_id=away.id,
    )
    assert held.customer_id == survivor.id

    # Archived and foreign ids are refused in words, on every door.
    for door in (
        lambda: ConsentService.grant(
            db, tid, customer_id=archived.id, channel="whatsapp", purpose="marketing"
        ),
        lambda: MarketingService.record_touchpoint(db, tid, customer_id=archived.id),
        lambda: MarketingService.record_conversion(db, tid, customer_id=uuid.uuid4(), type="lead"),
        lambda: add_memory(
            db, tid, customer_id=archived.id, conversation_id=None, kind="fact", content="س"
        ),
        lambda: CustomerService.record_event(db, tid, archived.id, "note", {}),
        lambda: PosService.hold_cart(
            db,
            tid,
            pos_session.id,
            items=[{"variant_id": str(uuid.uuid4()), "quantity": 1}],
            customer_id=uuid.uuid4(),
        ),
    ):
        with pytest.raises(NotFoundError):
            async with db.begin_nested():
                await door()


async def test_note_only_edit_does_not_double_capacity(db, tenant_ctx):
    """Editing only the account note after a merge is not adoption:
    undo must not leave the summed limit AND a restored account."""
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService

    tid = tenant_ctx.tenant_id
    # Both accounts existed.
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="100", note="أ")
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="100", note="ب")
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    await CustomerAccountService.open_account(
        db, tid, survivor.id, credit_limit="200", note="ملاحظة محررة"
    )
    events = await IdentityMergeService.list_merge_events(db, tid)
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    survivor_account = await CustomerAccountService.get_account(db, tid, survivor.id)
    await db.refresh(survivor_account)
    assert Decimal(str(survivor_account.credit_limit)) == Decimal("100.00")
    assert survivor_account.note == "ملاحظة محررة"
    away_account = await CustomerAccountService.get_account(db, tid, away.id)
    assert Decimal(str(away_account.credit_limit)) == Decimal("100.00")

    # Away-only account moved to the survivor.
    survivor2 = await _customer(db, tid, name="ليلى")
    away2 = await _customer(db, tid, name="ليلى أحمد")
    await CustomerAccountService.open_account(db, tid, away2.id, credit_limit="300", note="أصلية")
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor2.id, merged_away_customer_id=away2.id
    )
    await CustomerAccountService.open_account(
        db, tid, survivor2.id, credit_limit="300", note="محررة فقط"
    )
    event_id = (
        await db.execute(
            sa.select(IdentityMergeEvent.id).where(
                IdentityMergeEvent.tenant_id == tid,
                IdentityMergeEvent.canonical_customer_id == survivor2.id,
            )
        )
    ).scalar_one()
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=event_id)
    assert await CustomerAccountService.get_account(db, tid, survivor2.id) is None
    restored = await CustomerAccountService.get_account(db, tid, away2.id)
    assert Decimal(str(restored.credit_limit)) == Decimal("300.00")


async def test_reversal_and_settlement_then_undo_distribute_correctly(db, tenant_ctx):
    """Reversing (or settling) a transferred entry on the survivor, then
    undoing, must not resurrect the discharged part as away debt."""
    from decimal import Decimal

    from app.modules.customer_accounts.service import CustomerAccountService
    from app.modules.orders.models import Order

    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await CustomerAccountService.open_account(db, tid, survivor.id, credit_limit="1000")
    await CustomerAccountService.open_account(db, tid, away.id, credit_limit="1000")
    order = Order(
        id=uuid.uuid4(), tenant_id=tid, customer_id=away.id, number=f"R-{uuid.uuid4().hex[:8]}"
    )
    db.add(order)
    await db.flush()
    charge = await CustomerAccountService.charge(
        db, tid, away.id, sale_total="70", order_id=order.id
    )
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    # The reversal posts where the balance lives (the survivor); the
    # undo warning must count it.
    await CustomerAccountService.reverse(db, tid, charge.id, reason="أُلغي البيع")
    events = await IdentityMergeService.list_merge_events(db, tid)
    assert events[0]["post_merge_payments"] >= 1
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    assert await CustomerAccountService.balance(db, tid, survivor.id) == Decimal("0.00")
    assert await CustomerAccountService.balance(db, tid, away.id) == Decimal("0.00")

    # Partial settlement: only the unsettled remainder returns.
    survivor2 = await _customer(db, tid, name="ليلى")
    away2 = await _customer(db, tid, name="ليلى أحمد")
    await CustomerAccountService.open_account(db, tid, survivor2.id, credit_limit="1000")
    await CustomerAccountService.open_account(db, tid, away2.id, credit_limit="1000")
    order2 = Order(
        id=uuid.uuid4(), tenant_id=tid, customer_id=away2.id, number=f"S-{uuid.uuid4().hex[:8]}"
    )
    db.add(order2)
    await db.flush()
    await CustomerAccountService.charge(db, tid, away2.id, sale_total="100", order_id=order2.id)
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor2.id, merged_away_customer_id=away2.id
    )
    await CustomerAccountService.receive_payment(db, tid, survivor2.id, amount="40")
    event_id = (
        await db.execute(
            sa.select(IdentityMergeEvent.id).where(
                IdentityMergeEvent.tenant_id == tid,
                IdentityMergeEvent.canonical_customer_id == survivor2.id,
            )
        )
    ).scalar_one()
    await IdentityMergeService.undo_merge(db, tid, merge_event_id=event_id)
    assert await CustomerAccountService.balance(db, tid, survivor2.id) == Decimal("0.00")
    assert await CustomerAccountService.balance(db, tid, away2.id) == Decimal("60.00")


async def test_undo_refuses_archived_survivor(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    survivor = await _customer(db, tid, name="سارة")
    away = await _customer(db, tid, name="سارة أحمد")
    await IdentityMergeService.merge(
        db, tid, canonical_customer_id=survivor.id, merged_away_customer_id=away.id
    )
    survivor.deleted_at = datetime.now(UTC)
    await db.flush()
    events = await IdentityMergeService.list_merge_events(db, tid)
    with pytest.raises(ConflictError) as error:
        await IdentityMergeService.undo_merge(db, tid, merge_event_id=uuid.UUID(events[0]["id"]))
    assert "مؤرشف" in str(error.value)


async def test_sweep_skips_conversation_held_by_merge(_engine):
    """Sweep × merge: the sweep must skip a merge-held conversation
    instead of deadlocking against rows it already touched."""
    import asyncio

    from app.core.db import bind_tenant

    factory, tid, owner_id = await _committed_tenant(_engine)
    try:
        async with factory() as session:
            await bind_tenant(session, tid)
            mona = await _member(session, tid, name="منى", email=f"mona-{tid.hex[:6]}@t.local")
            await AssignmentRuleService.create_rule(
                session, tid, name="الكل", member_user_ids=[mona.id]
            )
            customer = await _customer(session, tid)
            held = await _conversation(session, tid, customer.id)
            await session.commit()
            mona_id, held_id = mona.id, held.id

        async with factory() as merge_session:
            await bind_tenant(merge_session, tid)
            # A merge in flight holds the conversation row.
            await merge_session.execute(
                sa.text("SELECT id FROM conversations WHERE id = :id FOR UPDATE"),
                {"id": held_id},
            )

            async def eligible(channel: str):
                return [mona_id]

            async with factory() as session:
                await bind_tenant(session, tid)
                result = await asyncio.wait_for(
                    AssignmentRuleService.sweep(session, tid, eligible_for_channel=eligible),
                    timeout=30,
                )
                await session.commit()
            assert result["assigned"] == 0
            await merge_session.rollback()

        async with factory() as session:
            await bind_tenant(session, tid)

            async def eligible(channel: str):
                return [mona_id]

            result = await AssignmentRuleService.sweep(session, tid, eligible_for_channel=eligible)
            await session.commit()
        assert result["assigned"] == 1
    finally:
        await _purge_committed_tenant(_engine, tid)
