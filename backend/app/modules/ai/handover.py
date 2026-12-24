"""AI → human handover (spec §37/§150) — the one shape every withhold path owes.

A run that cannot answer the customer must not leave the conversation in AI
limbo. Every path that withholds a reply — a guardrail verdict, a closed
messaging window, a spent budget, a run limit, an approval a human refused, a
missing agent, a plan without AI — owes the same three writes:

1. the ``ai_handovers`` row a human works from,
2. the conversation status that stops the NEXT inbound from re-triggering the
   agent on a conversation nobody is answering,
3. the outbox event the dashboard and the SLA clocks hear about.

One implementation, so a fourth path cannot forget one of the three.

The write is IDEMPOTENT: one conversation never holds two open handovers. A
redelivered event, a second message before a human claims the first, or two
withhold paths firing in one turn all converge on the same row. The database
enforces the same rule (partial unique index ``uq_handovers_open_conversation``),
so the guarantee does not rest on this check alone — a concurrent pair is
refused by Postgres, not by a race in the application.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Statuses that mean "a human still owes this conversation an answer".
OPEN_HANDOVER_STATUSES = ("pending", "claimed")

# First-human-reply SLA by reason (team3 I10): a customer who explicitly
# asked for a person is waiting NOW; a budget/policy stop is urgent but
# nobody is mid-sentence. Minutes from creation to ``sla_deadline_at``.
HANDOVER_SLA_MINUTES = {
    "customer_request": 15,
    "guardrail": 30,
    "failure": 30,
    "low_confidence": 30,
    "approval": 60,
    "budget": 60,
    "policy": 120,
    "messaging_window_closed": 240,
}
DEFAULT_HANDOVER_SLA_MINUTES = 60
# An overdue open handover re-escalates at most this often; each level
# notifies assignee + owners once (dedup key carries the level).
ESCALATION_REPEAT_MINUTES = 60


def _notification_service():
    """The notifications service, imported at call scope — ONE import
    shared by every handover writer (module-boundary ratchet)."""
    from app.modules.notifications.service import NotificationService

    return NotificationService


def sla_deadline_for(reason: str, *, now: datetime | None = None) -> datetime:
    minutes = HANDOVER_SLA_MINUTES.get(reason, DEFAULT_HANDOVER_SLA_MINUTES)
    return (now or datetime.now(UTC)) + timedelta(minutes=minutes)


async def build_handover_packet(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    conversation,
    reason: str,
    note: str | None,
    run_id: uuid.UUID | None,
) -> dict:
    """The structured packet a human picks the conversation up from.

    Deterministic assembly from records (team2 MED-3): why the AI
    stepped aside, the customer's last inbound messages verbatim
    (bounded), the last AI reply if any, and the tools the run tried
    with their outcomes. No model narration — a summary the model
    wrote about its own failure is not evidence. Reads by SQL so ai
    does not import conversations' models."""
    rows = (
        (
            await session.execute(
                text(
                    "SELECT direction, sender_type, body, created_at FROM messages "
                    "WHERE tenant_id = :t AND conversation_id = :c "
                    "ORDER BY created_at DESC LIMIT 12"
                ),
                {"t": str(tenant_id), "c": str(conversation.id)},
            )
        )
        .mappings()
        .all()
    )
    inbound = [
        {
            "body": (r["body"] or "")[:1000],
            "at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for r in rows
        if r["direction"] == "inbound"
    ][:3]
    last_ai = next(
        ((r["body"] or "")[:1000] for r in rows if r["sender_type"] == "ai" and r["body"]),
        None,
    )
    tools: list[dict] = []
    run_status = None
    if run_id is not None:
        tools = [
            {"name": r["name"], "status": r["status"], "error": (r["error"] or "")[:300] or None}
            for r in (
                await session.execute(
                    text(
                        "SELECT name, status, error FROM tool_calls "
                        "WHERE tenant_id = :t AND run_id = :r ORDER BY created_at LIMIT 20"
                    ),
                    {"t": str(tenant_id), "r": str(run_id)},
                )
            ).mappings()
        ]
        run_status = (
            await session.execute(
                text("SELECT status FROM agent_runs WHERE tenant_id = :t AND id = :r"),
                {"t": str(tenant_id), "r": str(run_id)},
            )
        ).scalar_one_or_none()
    return {
        "reason": reason,
        "note": note,
        "channel": getattr(conversation, "channel", None),
        "customer_id": str(conversation.customer_id)
        if getattr(conversation, "customer_id", None)
        else None,
        "last_inbound": list(reversed(inbound)),
        "last_customer_message": inbound[0]["body"] if inbound else None,
        "last_ai_reply": last_ai,
        "tools_tried": tools,
        "run_id": str(run_id) if run_id else None,
        "run_status": run_status,
    }


async def handover_outcome_metrics(
    session: AsyncSession, tenant_id: uuid.UUID, *, days: int = 30
) -> dict:
    """Outcome metrics over recent handovers: volume by reason/status/
    outcome, resolution rate and mean time-to-resolve. Counts only —
    a rate over zero rows is reported as None, never as 0% success."""
    from datetime import UTC, datetime, timedelta

    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    rows = (
        (
            await session.execute(
                text(
                    """
                    SELECT reason, status, outcome, COUNT(*) AS n,
                           AVG(EXTRACT(EPOCH FROM (resolved_at - created_at))) AS avg_seconds
                      FROM ai_handovers
                     WHERE tenant_id = :t AND created_at >= :since
                     GROUP BY reason, status, outcome
                    """
                ),
                {"t": str(tenant_id), "since": since},
            )
        )
        .mappings()
        .all()
    )
    total = sum(int(r["n"]) for r in rows)
    resolved = sum(int(r["n"]) for r in rows if r["status"] == "resolved")
    weighted = [
        (float(r["avg_seconds"]), int(r["n"]))
        for r in rows
        if r["avg_seconds"] is not None and r["status"] == "resolved"
    ]
    by_reason: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    for r in rows:
        by_reason[r["reason"]] = by_reason.get(r["reason"], 0) + int(r["n"])
        if r["outcome"]:
            by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + int(r["n"])
    sla_row = (
        (
            await session.execute(
                text(
                    """
                SELECT
                  COUNT(*) FILTER (
                    WHERE status IN ('pending', 'claimed')
                      AND sla_deadline_at IS NOT NULL AND sla_deadline_at < now()
                  ) AS overdue_open,
                  COUNT(*) FILTER (WHERE escalation_level > 0) AS escalated,
                  COUNT(*) FILTER (
                    WHERE status IN ('pending', 'claimed')
                      AND assigned_to_user_id IS NULL
                  ) AS unassigned_open
                  FROM ai_handovers
                 WHERE tenant_id = :t AND created_at >= :since
                """
                ),
                {"t": str(tenant_id), "since": since},
            )
        )
        .mappings()
        .first()
    )
    return {
        "days": days,
        "total": total,
        "open": total - resolved,
        "resolved": resolved,
        "overdue_open": int(sla_row["overdue_open"]) if sla_row else 0,
        "escalated": int(sla_row["escalated"]) if sla_row else 0,
        "unassigned_open": int(sla_row["unassigned_open"]) if sla_row else 0,
        "resolution_rate": (resolved / total) if total else None,
        "mean_resolution_seconds": (
            sum(s * n for s, n in weighted) / sum(n for _, n in weighted) if weighted else None
        ),
        "by_reason": by_reason,
        "by_outcome": by_outcome,
    }


async def request_human_takeover(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    conversation_id: uuid.UUID,
    reason: str,
    note: str | None = None,
    run_id: uuid.UUID | None = None,
) -> bool:
    """Record the handover. True only when this call created it.

    False means there was nothing to add: the conversation is already closed, or
    an open handover already exists for it (idempotent — the caller should not
    treat that as a failure, and no second outbox event or bell is emitted).
    """
    from app.core.events.writer import add_outbox_event
    from app.modules.ai.models import AIHandover
    from app.modules.conversations.service import ConversationService

    conversation = await ConversationService.get(session, tenant_id, conversation_id)
    if conversation.status == "closed":
        # A human already ended this conversation. Moving it to `waiting_human`
        # would put a finished thread back in the inbox and, on channels that
        # notify on status, ping a customer whose question was answered days
        # ago. The run still ends; nobody is asked to pick it up.
        #
        # This is the common case for an approval, not an exotic one: the TTL is
        # an hour and conversations are closed by hand all day.
        return False

    open_handover = (
        await session.execute(
            select(AIHandover)
            .where(
                AIHandover.tenant_id == tenant_id,
                AIHandover.conversation_id == conversation_id,
                AIHandover.status.in_(OPEN_HANDOVER_STATUSES),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if open_handover is not None:
        # Someone is already on it: no second row/event/bell. But the
        # packet must not go stale — a second, worse problem refreshes
        # what the human reads (team2 MED-3), keeping the first reason
        # and appending the new trigger to the packet history.
        packet = await build_handover_packet(
            session,
            tenant_id,
            conversation=conversation,
            reason=reason,
            note=note,
            run_id=run_id,
        )
        history = list((open_handover.packet or {}).get("repeat_triggers") or [])
        history.append({"reason": reason, "note": note, "run_id": packet["run_id"]})
        packet["repeat_triggers"] = history[-10:]
        packet["first_reason"] = open_handover.reason
        open_handover.packet = packet
        if note:
            open_handover.note = note
        await session.flush()
        return False

    packet = await build_handover_packet(
        session,
        tenant_id,
        conversation=conversation,
        reason=reason,
        note=note,
        run_id=run_id,
    )
    # Assignee/SLA (I10): the conversation's existing assignee owes the
    # reply; unassigned stays unassigned (owners are notified and can
    # assign/claim) rather than inventing an owner. The deadline is
    # stamped now so the escalation sweep and the queue read one clock.
    # Read by SQL, not off the ORM object: the caller's session may hold
    # a stale identity-map copy from before the conversation was
    # assigned, and the assignee is exactly the fact that must be fresh.
    assigned_to = (
        await session.execute(
            text("SELECT assignee_user_id FROM conversations WHERE tenant_id = :t AND id = :c"),
            {"t": str(tenant_id), "c": str(conversation_id)},
        )
    ).scalar_one_or_none()
    sla_deadline = sla_deadline_for(reason)
    session.add(
        AIHandover(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            run_id=run_id,
            reason=reason,
            status="pending",
            note=note,
            packet=packet,
            assigned_to_user_id=assigned_to,
            sla_deadline_at=sla_deadline,
        )
    )
    await ConversationService.set_status(session, tenant_id, conversation_id, "waiting_human")
    await add_outbox_event(
        session,
        aggregate_type="ai",
        aggregate_id=conversation_id,
        event_type="ai.handover.created",
        tenant_id=tenant_id,
        payload={
            "event_type": "ai.handover.created",
            "conversation_id": str(conversation_id),
            "run_id": str(run_id) if run_id else None,
            "reason": reason,
            "note": note,
            "packet": packet,
            "assigned_to_user_id": str(assigned_to) if assigned_to else None,
            "sla_deadline_at": sla_deadline.isoformat(),
        },
    )

    # The outbox event reaches the dashboard's SSE stream, but a stream only
    # helps whoever is already watching the page. The persistent notification
    # is what makes the handover visible later — the same transaction, so the
    # row, the status and the bell badge commit (or roll back) together.
    #
    # Owner lookup via SQL rather than `identity.models`: `identity` already
    # imports `ai`, and a model import here would close a NEW cycle that
    # tests/test_module_boundaries.py fails on — the same shape gateway.py's
    # budget alerts use.
    NotificationService = _notification_service()

    owner_ids = (
        (
            await session.execute(
                text(
                    "SELECT tu.user_id FROM tenant_users tu "
                    "JOIN roles r ON r.id = tu.role_id "
                    "WHERE tu.tenant_id = :tenant_id AND r.code = 'owner'"
                ),
                {"tenant_id": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )
    # Routing (I10): the assignee who owes the reply hears it directly,
    # owners keep oversight. One bell per person even when the assignee
    # is also an owner.
    recipient_ids = list(dict.fromkeys([*owner_ids, *([assigned_to] if assigned_to else [])]))
    for owner_id in recipient_ids:
        await NotificationService.create(
            session,
            tenant_id,
            owner_id,
            kind="ai_handover",
            title="Human handover needed",
            title_ar="محادثة تحتاج رداً بشرياً",
            body=(
                f"The AI handed conversation {conversation_id} to the team "
                f"(reason: {reason}). It is waiting for a human reply."
            ),
            body_ar=(
                "سلّم المساعد الذكي محادثة إلى الفريق"
                f" (السبب: {reason}). المحادثة بانتظار رد بشري — افتحها ورد الآن."
            ),
            payload={
                "conversation_id": str(conversation_id),
                "run_id": str(run_id) if run_id else None,
                "reason": reason,
                "note": note,
            },
            # One bell per conversation+reason: the withhold paths can fire
            # back-to-back on the same stuck conversation, and five identical
            # notifications hide the one that matters.
            dedup_key=f"ai_handover:{conversation_id}:{reason}",
        )
    return True


async def _member_with_permission(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, code: str
) -> bool:
    """Tenant member whose role carries ``code`` (owner always qualifies)."""
    row = (
        await session.execute(
            text(
                "SELECT r.code FROM tenant_users tu JOIN roles r ON r.id = tu.role_id "
                "WHERE tu.tenant_id = :t AND tu.user_id = :u"
            ),
            {"t": str(tenant_id), "u": str(user_id)},
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    if row == "owner":
        return True
    found = (
        await session.execute(
            text(
                "SELECT 1 FROM tenant_users tu "
                "JOIN role_permissions rp ON rp.role_id = tu.role_id "
                "JOIN permissions p ON p.id = rp.permission_id "
                "WHERE tu.tenant_id = :t AND tu.user_id = :u AND p.code = :code"
            ),
            {"t": str(tenant_id), "u": str(user_id), "code": code},
        )
    ).scalar_one_or_none()
    return found is not None


async def assign_handover(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    handover_id: uuid.UUID,
    *,
    assignee_user_id: uuid.UUID,
):
    """Name who owes the reply (I10). The assignee must be a tenant
    member who can actually work conversations — assigning to someone
    without ``conversations:write`` would strand the customer behind a
    name. Reassignment resets the escalation clock's repeat window but
    keeps the level: the wait already happened."""
    from app.core.errors import ConflictError, NotFoundError, ValidationError
    from app.modules.ai.models import AIHandover

    handover = (
        await session.execute(
            select(AIHandover)
            .where(AIHandover.tenant_id == tenant_id, AIHandover.id == handover_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if handover is None:
        raise NotFoundError("handover not found")
    if handover.status == "resolved":
        raise ConflictError("handover is already resolved")
    if not await _member_with_permission(
        session, tenant_id, assignee_user_id, "conversations:write"
    ):
        raise ValidationError("assignee must be a tenant member with conversations:write")
    handover.assigned_to_user_id = assignee_user_id
    if handover.status == "claimed" and handover.claimed_by_user_id != assignee_user_id:
        # Reassigning away from the claimer reopens the claim: two names
        # (claimer + assignee) owing one reply is how it gets answered
        # by neither.
        handover.status = "pending"
        handover.claimed_by_user_id = None
    if handover.sla_deadline_at is None:
        handover.sla_deadline_at = sla_deadline_for(handover.reason)
    await session.execute(
        text(
            "UPDATE conversations SET assignee_user_id = :uid WHERE id = :cid AND tenant_id = :tid"
        ),
        {
            "uid": str(assignee_user_id),
            "cid": str(handover.conversation_id),
            "tid": str(tenant_id),
        },
    )
    NotificationService = _notification_service()

    await NotificationService.create(
        session,
        tenant_id,
        assignee_user_id,
        kind="ai_handover_assigned",
        title="Handover assigned to you",
        title_ar="تم تعيين محادثة مسلّمة لك",
        body=(
            f"Conversation {handover.conversation_id} was assigned to you "
            f"(reason: {handover.reason}). Reply before the SLA deadline."
        ),
        body_ar="تم تعيين محادثة مسلّمة من المساعد الذكي لك — رد قبل انتهاء مهلة الرد.",
        payload={
            "conversation_id": str(handover.conversation_id),
            "handover_id": str(handover.id),
            "reason": handover.reason,
            "sla_deadline_at": handover.sla_deadline_at.isoformat()
            if handover.sla_deadline_at
            else None,
        },
        dedup_key=f"ai_handover_assigned:{handover.id}:{assignee_user_id}",
    )
    await session.flush()
    return handover


async def escalate_overdue_handovers(
    session: AsyncSession, tenant_id: uuid.UUID, *, now: datetime | None = None
) -> list[dict]:
    """One escalation pass (I10): open handovers past their SLA deadline
    escalate one level, at most once per repeat window, notifying the
    assignee + owners and emitting ``ai.handover.escalated``.

    Rows created before deadlines existed (NULL) are judged by age:
    ``created_at + SLA(reason)`` — never silently exempt.
    """
    from app.core.events.writer import add_outbox_event
    from app.modules.ai.models import AIHandover

    NotificationService = _notification_service()

    now = now or datetime.now(UTC)
    rows = list(
        (
            await session.execute(
                select(AIHandover)
                .where(
                    AIHandover.tenant_id == tenant_id,
                    AIHandover.status.in_(OPEN_HANDOVER_STATUSES),
                )
                .order_by(AIHandover.sla_deadline_at.asc().nullslast())
                .limit(500)
            )
        ).scalars()
    )
    owner_ids = (
        (
            await session.execute(
                text(
                    "SELECT tu.user_id FROM tenant_users tu "
                    "JOIN roles r ON r.id = tu.role_id "
                    "WHERE tu.tenant_id = :tenant_id AND r.code = 'owner'"
                ),
                {"tenant_id": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )
    outcomes: list[dict] = []
    for handover in rows:
        deadline = handover.sla_deadline_at or (
            handover.created_at
            + timedelta(
                minutes=HANDOVER_SLA_MINUTES.get(handover.reason, DEFAULT_HANDOVER_SLA_MINUTES)
            )
        )
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        if now <= deadline:
            continue
        last = handover.escalated_at
        if last is not None:
            if last.tzinfo is None:
                last = last.replace(tzinfo=UTC)
            if now - last < timedelta(minutes=ESCALATION_REPEAT_MINUTES):
                continue
        handover.escalation_level = (handover.escalation_level or 0) + 1
        handover.escalated_at = now
        level = handover.escalation_level
        recipients = list(
            dict.fromkeys(
                [
                    *owner_ids,
                    *([handover.assigned_to_user_id] if handover.assigned_to_user_id else []),
                ]
            )
        )
        for recipient_id in recipients:
            await NotificationService.create(
                session,
                tenant_id,
                recipient_id,
                kind="ai_handover_escalated",
                title="Handover SLA breached",
                title_ar="تجاوزت محادثة مسلّمة مهلة الرد",
                body=(
                    f"Conversation {handover.conversation_id} has waited past its "
                    f"handover SLA (reason: {handover.reason}, escalation {level})."
                ),
                body_ar=(
                    "محادثة مسلّمة من المساعد الذكي تجاوزت مهلة الرد "
                    f"(السبب: {handover.reason}). رد الآن أو أعد تعيينها."
                ),
                payload={
                    "conversation_id": str(handover.conversation_id),
                    "handover_id": str(handover.id),
                    "reason": handover.reason,
                    "escalation_level": level,
                    "assigned_to_user_id": str(handover.assigned_to_user_id)
                    if handover.assigned_to_user_id
                    else None,
                    "sla_deadline_at": deadline.isoformat(),
                },
                dedup_key=f"ai_handover_escalated:{handover.id}:{level}",
            )
        await add_outbox_event(
            session,
            aggregate_type="ai",
            aggregate_id=handover.conversation_id,
            event_type="ai.handover.escalated",
            tenant_id=tenant_id,
            payload={
                "event_type": "ai.handover.escalated",
                "handover_id": str(handover.id),
                "conversation_id": str(handover.conversation_id),
                "reason": handover.reason,
                "escalation_level": level,
                "assigned_to_user_id": str(handover.assigned_to_user_id)
                if handover.assigned_to_user_id
                else None,
            },
        )
        outcomes.append(
            {
                "handover_id": str(handover.id),
                "conversation_id": str(handover.conversation_id),
                "escalation_level": level,
            }
        )
        logger.warning(
            "ai.handover_escalated handover=%s level=%d reason=%s",
            handover.id,
            level,
            handover.reason,
        )
    await session.flush()
    return outcomes
