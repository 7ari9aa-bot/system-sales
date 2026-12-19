"""Assignment automation: merchant rules that hand unassigned work to a human.

The engine is deliberately small and honest about its inputs. A rule names a
pool (the merchant's skill statement — no skills table exists to read), the
channels it covers, and a strategy. Eligibility is NOT the rule's to decide:
callers pass the currently-eligible member ids for the conversation's
channel (active member, ``conversations:read``, channel access — the same
pool the manual assignment menu offers), and the engine intersects. A member
who left the team therefore stops receiving work even while a stale rule
still names them.

Safety invariants:

- Only an unassigned, non-closed conversation is auto-assigned, claimed
  under the conversation row lock, so a manual assign racing the automation
  wins or loses whole — never half.
- A per-tenant advisory lock serialises sweeps and event-driven attempts,
  which is what makes round-robin a rotation instead of a stampede and the
  open-conversation cap a cap instead of a suggestion.
- When every pool member is at cap, the conversation stays unassigned.
  Breaking the merchant's own cap to look busy would be a false claim.
- Escalation moves a conversation whose customer has waited past the
  rule's threshold for a human reply to a DIFFERENT pool member, at most
  once per threshold window (the assignment history is the clock), and
  never sends anything to the customer.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.modules.conversations.models import Assignment, AssignmentRule, Conversation
from app.modules.conversations.service import ConversationService

STRATEGIES = ("round_robin", "least_loaded")
KNOWN_CHANNELS = ("whatsapp", "instagram", "messenger", "telegram", "webchat", "facebook")

EligibleResolver = Callable[[str], Awaitable[list[uuid.UUID]]]


def _validate_rule_fields(
    *,
    name: str,
    strategy: str,
    channels: list[str],
    member_user_ids: list[uuid.UUID],
    max_open_per_member: int | None,
    escalate_after_minutes: int | None,
    priority: int,
) -> None:
    if not name.strip():
        raise ValidationError("اسم القاعدة مطلوب")
    if strategy not in STRATEGIES:
        raise ValidationError("طريقة التوزيع غير معروفة")
    unknown = [c for c in channels if c not in KNOWN_CHANNELS]
    if unknown:
        raise ValidationError("إحدى القنوات المحددة غير معروفة")
    if len(set(member_user_ids)) != len(member_user_ids):
        raise ValidationError("قائمة الأعضاء تحتوي على عضو مكرر")
    if max_open_per_member is not None and max_open_per_member <= 0:
        raise ValidationError("الحد الأقصى للمحادثات المفتوحة لكل عضو يجب أن يكون أكبر من صفر")
    if escalate_after_minutes is not None and escalate_after_minutes <= 0:
        raise ValidationError("مدة الانتظار قبل التصعيد يجب أن تكون أكبر من صفر")
    if priority < 0:
        raise ValidationError("الأولوية لا يمكن أن تكون سالبة")


class AssignmentRuleService:
    @staticmethod
    async def list_rules(session: AsyncSession, tenant_id: uuid.UUID) -> list[AssignmentRule]:
        rows = await session.execute(
            select(AssignmentRule)
            .where(AssignmentRule.tenant_id == tenant_id)
            .order_by(AssignmentRule.priority, AssignmentRule.created_at, AssignmentRule.id)
            # A rule edited (or disabled) by another session mid-sweep must
            # be read as it now stands, not as this session first loaded it.
            .execution_options(populate_existing=True)
        )
        return list(rows.scalars())

    @staticmethod
    async def get_rule(
        session: AsyncSession, tenant_id: uuid.UUID, rule_id: uuid.UUID
    ) -> AssignmentRule:
        rule = (
            await session.execute(
                select(AssignmentRule)
                .where(
                    AssignmentRule.tenant_id == tenant_id,
                    AssignmentRule.id == rule_id,
                )
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if rule is None:
            raise NotFoundError("قاعدة الإسناد غير موجودة")
        return rule

    @staticmethod
    async def create_rule(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        name: str,
        strategy: str = "round_robin",
        channels: list[str] | None = None,
        member_user_ids: list[uuid.UUID] | None = None,
        max_open_per_member: int | None = None,
        escalate_after_minutes: int | None = None,
        priority: int = 100,
        enabled: bool = True,
    ) -> AssignmentRule:
        channels = list(channels or [])
        member_user_ids = list(member_user_ids or [])
        _validate_rule_fields(
            name=name,
            strategy=strategy,
            channels=channels,
            member_user_ids=member_user_ids,
            max_open_per_member=max_open_per_member,
            escalate_after_minutes=escalate_after_minutes,
            priority=priority,
        )
        rule = AssignmentRule(
            tenant_id=tenant_id,
            name=name.strip(),
            strategy=strategy,
            channels=channels,
            member_user_ids=[str(m) for m in member_user_ids],
            max_open_per_member=max_open_per_member,
            escalate_after_minutes=escalate_after_minutes,
            priority=priority,
            enabled=enabled,
        )
        session.add(rule)
        await session.flush()
        return rule

    @staticmethod
    async def update_rule(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        rule_id: uuid.UUID,
        *,
        name: str,
        strategy: str,
        channels: list[str],
        member_user_ids: list[uuid.UUID],
        max_open_per_member: int | None,
        escalate_after_minutes: int | None,
        priority: int,
        enabled: bool,
    ) -> AssignmentRule:
        _validate_rule_fields(
            name=name,
            strategy=strategy,
            channels=channels,
            member_user_ids=member_user_ids,
            max_open_per_member=max_open_per_member,
            escalate_after_minutes=escalate_after_minutes,
            priority=priority,
        )
        rule = await AssignmentRuleService.get_rule(session, tenant_id, rule_id)
        rule.name = name.strip()
        rule.strategy = strategy
        rule.channels = list(channels)
        rule.member_user_ids = [str(m) for m in member_user_ids]
        rule.max_open_per_member = max_open_per_member
        rule.escalate_after_minutes = escalate_after_minutes
        rule.priority = priority
        rule.enabled = enabled
        await session.flush()
        return rule

    @staticmethod
    async def delete_rule(session: AsyncSession, tenant_id: uuid.UUID, rule_id: uuid.UUID) -> None:
        rule = await AssignmentRuleService.get_rule(session, tenant_id, rule_id)
        await session.delete(rule)
        await session.flush()

    # ------------------------------------------------------------------
    # The engine
    # ------------------------------------------------------------------

    @staticmethod
    async def _lock_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> None:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"assignment-automation:{tenant_id}"},
        )

    @staticmethod
    def _pool(rule: AssignmentRule, eligible_ids: list[uuid.UUID]) -> list[uuid.UUID]:
        """Rule members ∩ eligible, in the merchant's stated order.

        An empty member list means "every eligible member" and keeps the
        caller's order. A named pool keeps ITS order (that order is the
        round-robin rotation), dropping anyone no longer eligible.
        """
        eligible = set(eligible_ids)
        named = [uuid.UUID(str(m)) for m in (rule.member_user_ids or [])]
        if not named:
            return list(eligible_ids)
        return [m for m in named if m in eligible]

    @staticmethod
    async def _open_loads(
        session: AsyncSession, tenant_id: uuid.UUID, member_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        if not member_ids:
            return {}
        rows = await session.execute(
            select(Conversation.assignee_user_id, func.count())
            .where(
                Conversation.tenant_id == tenant_id,
                Conversation.assignee_user_id.in_(member_ids),
                Conversation.status != "closed",
            )
            .group_by(Conversation.assignee_user_id)
        )
        loads = {member: 0 for member in member_ids}
        for assignee, count in rows:
            loads[assignee] = int(count)
        return loads

    @staticmethod
    async def _pick(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        rule: AssignmentRule,
        pool: list[uuid.UUID],
        *,
        exclude: uuid.UUID | None = None,
    ) -> uuid.UUID | None:
        candidates = [m for m in pool if m != exclude]
        if not candidates:
            return None
        loads = await AssignmentRuleService._open_loads(session, tenant_id, candidates)
        if rule.max_open_per_member is not None:
            candidates = [m for m in candidates if loads[m] < rule.max_open_per_member]
            if not candidates:
                return None
        if rule.strategy == "least_loaded":
            # Deterministic ties: pool order, so two sweeps over the same
            # state agree instead of depending on dict/hash order.
            order = {member: index for index, member in enumerate(pool)}
            return min(candidates, key=lambda m: (loads[m], order[m]))
        # round_robin: the member after the last one served, wrapping.
        if rule.last_assigned_user_id in pool:
            start = pool.index(rule.last_assigned_user_id) + 1
            rotated = pool[start:] + pool[:start]
        else:
            rotated = list(pool)
        for member in rotated:
            if member in candidates:
                return member
        return None

    @staticmethod
    async def _enabled_rules_for(
        session: AsyncSession, tenant_id: uuid.UUID, channel: str
    ) -> list[AssignmentRule]:
        rules = await AssignmentRuleService.list_rules(session, tenant_id)
        return [
            rule
            for rule in rules
            if rule.enabled and (not rule.channels or channel in rule.channels)
        ]

    @staticmethod
    async def try_assign(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        eligible_ids: list[uuid.UUID],
    ) -> uuid.UUID | None:
        """Assign one unassigned conversation by the first matching rule.

        Returns the new assignee, or None when the conversation is already
        owned/closed, no rule matches its channel, or every pool member is
        at cap. Idempotent: a second call after a successful assign sees
        the owner and does nothing.
        """
        await AssignmentRuleService._lock_tenant(session, tenant_id)
        # SKIP LOCKED: a sweep holds every conversation it has touched
        # until its transaction ends, so waiting on a row a merge holds
        # (while the merge waits on a row this sweep already holds)
        # deadlocks the two. Skipping is safe — the next sweep retries
        # whatever is still unassigned.
        conversation = (
            await session.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.id == conversation_id,
                )
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if conversation is None:
            exists = (
                await session.execute(
                    select(Conversation.id).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.id == conversation_id,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                raise NotFoundError("المحادثة غير موجودة")
            return None
        if conversation.assignee_user_id is not None or conversation.status == "closed":
            return None
        channel = conversation.channel
        for rule in await AssignmentRuleService._enabled_rules_for(session, tenant_id, channel):
            pool = AssignmentRuleService._pool(rule, eligible_ids)
            member = await AssignmentRuleService._pick(session, tenant_id, rule, pool)
            if member is None:
                continue
            assignment = await ConversationService.assign(
                session,
                tenant_id,
                conversation_id,
                assigned_to_user_id=member,
                assigned_by_user_id=None,
                reason="rule",
                rule_id=rule.id,
                skip_locked=True,
            )
            if assignment is None:
                return None
            rule.last_assigned_user_id = member
            await session.flush()
            return member
        return None

    @staticmethod
    async def sweep(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        eligible_for_channel: EligibleResolver,
        limit: int = 100,
        now: datetime | None = None,
    ) -> dict:
        """One automation pass: assign the unassigned, escalate the waiting.

        Bounded and idempotent — running it twice in a row assigns nothing
        the second time, because assigned conversations leave the unassigned
        set and an escalated conversation's fresh assignment row restarts
        its escalation clock.
        """
        now = now or datetime.now(UTC)
        await AssignmentRuleService._lock_tenant(session, tenant_id)
        assigned = 0
        escalated = 0

        unassigned = (
            (
                await session.execute(
                    select(Conversation.id, Conversation.channel)
                    .where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.assignee_user_id.is_(None),
                        Conversation.status != "closed",
                    )
                    .order_by(Conversation.last_customer_message_at.asc().nullslast())
                    .limit(limit)
                )
            )
            .tuples()
            .all()
        )
        for conversation_id, channel in unassigned:
            member = await AssignmentRuleService.try_assign(
                session,
                tenant_id,
                conversation_id,
                eligible_ids=await eligible_for_channel(channel),
            )
            if member is not None:
                assigned += 1

        rules = [
            rule
            for rule in await AssignmentRuleService.list_rules(session, tenant_id)
            if rule.enabled and rule.escalate_after_minutes
        ]
        for stale_rule in rules:
            # Re-read the rule as it stands now: it may have been edited or
            # disabled after the sweep began, and the identity-map copy
            # would keep escalating by the old terms.
            try:
                rule = await AssignmentRuleService.get_rule(session, tenant_id, stale_rule.id)
            except NotFoundError:
                continue
            if not rule.enabled or not rule.escalate_after_minutes:
                continue
            threshold = now - timedelta(minutes=rule.escalate_after_minutes)
            waiting = (
                (
                    await session.execute(
                        text(
                            "SELECT c.id, c.channel, c.assignee_user_id "
                            "FROM conversations c "
                            "WHERE c.tenant_id = :t "
                            "AND c.assignee_user_id IS NOT NULL "
                            "AND c.status IN ('open', 'waiting_human') "
                            "AND c.last_customer_message_at IS NOT NULL "
                            "AND c.last_customer_message_at < :threshold "
                            # The customer is still waiting: no human/AI reply
                            # since their last message.
                            "AND NOT EXISTS ("
                            "  SELECT 1 FROM messages m "
                            "  WHERE m.tenant_id = :t AND m.conversation_id = c.id "
                            "  AND m.direction = 'outbound' "
                            "  AND m.sender_type IN ('agent', 'ai') "
                            "  AND m.created_at > c.last_customer_message_at"
                            ") "
                            # At most one escalation per threshold window: the
                            # latest assignment must itself be older than the
                            # threshold, so a just-moved conversation is not
                            # bounced again by the next sweep.
                            "AND NOT EXISTS ("
                            "  SELECT 1 FROM assignments a "
                            "  WHERE a.tenant_id = :t AND a.conversation_id = c.id "
                            "  AND a.created_at >= :threshold"
                            ") "
                            "ORDER BY c.last_customer_message_at ASC "
                            "LIMIT :limit"
                        ),
                        {"t": tenant_id, "threshold": threshold, "limit": limit},
                    )
                )
                .mappings()
                .all()
            )
            for row in waiting:
                # A rule disabled (or re-termed) while its waiting rows
                # are being escalated stops here, not at the next sweep:
                # re-read it per row, the same freshness try_assign gets
                # by listing rules per conversation.
                try:
                    rule = await AssignmentRuleService.get_rule(session, tenant_id, rule.id)
                except NotFoundError:
                    break
                if not rule.enabled or not rule.escalate_after_minutes:
                    break
                threshold = now - timedelta(minutes=rule.escalate_after_minutes)
                channel = row["channel"]
                if rule.channels and channel not in rule.channels:
                    continue
                pool = AssignmentRuleService._pool(rule, await eligible_for_channel(channel))
                member = await AssignmentRuleService._pick(
                    session,
                    tenant_id,
                    rule,
                    pool,
                    exclude=row["assignee_user_id"],
                )
                if member is None:
                    continue
                # Re-check under the row lock: the owner may have replied or
                # been reassigned between the scan and now. The scan's two
                # NOT EXISTS conditions are re-run here, against the locked
                # row's own last-customer-message instant — a reply that
                # committed after the scan (its transaction held the
                # conversation row, so this lock waited for it) must stop
                # the escalation, and so must a fresh assignment that
                # restarted the clock.
                conversation = (
                    await session.execute(
                        select(Conversation)
                        .where(
                            Conversation.tenant_id == tenant_id,
                            Conversation.id == row["id"],
                        )
                        # SKIP LOCKED, as in try_assign: never wait on a
                        # row a merge holds while holding rows it wants.
                        .with_for_update(skip_locked=True)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if (
                    conversation is None
                    or conversation.assignee_user_id != row["assignee_user_id"]
                    or conversation.status not in ("open", "waiting_human")
                    or conversation.last_customer_message_at is None
                    or conversation.last_customer_message_at >= threshold
                ):
                    continue
                still_waiting = (
                    await session.execute(
                        text(
                            "SELECT NOT EXISTS ("
                            "  SELECT 1 FROM messages m "
                            "  WHERE m.tenant_id = :t AND m.conversation_id = :cid "
                            "  AND m.direction = 'outbound' "
                            "  AND m.sender_type IN ('agent', 'ai') "
                            "  AND m.created_at > :last_customer"
                            ") AND NOT EXISTS ("
                            "  SELECT 1 FROM assignments a "
                            "  WHERE a.tenant_id = :t AND a.conversation_id = :cid "
                            "  AND a.created_at >= :threshold"
                            ")"
                        ),
                        {
                            "t": tenant_id,
                            "cid": row["id"],
                            "last_customer": conversation.last_customer_message_at,
                            "threshold": threshold,
                        },
                    )
                ).scalar_one()
                if not still_waiting:
                    continue
                assignment = await ConversationService.assign(
                    session,
                    tenant_id,
                    row["id"],
                    assigned_to_user_id=member,
                    assigned_by_user_id=None,
                    reason="escalation",
                    rule_id=rule.id,
                    skip_locked=True,
                )
                if assignment is None:
                    continue
                rule.last_assigned_user_id = member
                await session.flush()
                escalated += 1

        return {"assigned": assigned, "escalated": escalated}

    @staticmethod
    async def assignment_history(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID, *, limit: int = 50
    ) -> list[Assignment]:
        rows = await session.execute(
            select(Assignment)
            .where(
                Assignment.tenant_id == tenant_id,
                Assignment.conversation_id == conversation_id,
            )
            .order_by(Assignment.created_at.desc())
            .limit(limit)
        )
        return list(rows.scalars())
