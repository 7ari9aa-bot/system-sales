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

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

# Statuses that mean "a human still owes this conversation an answer".
OPEN_HANDOVER_STATUSES = ("pending", "claimed")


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
    return {
        "days": days,
        "total": total,
        "open": total - resolved,
        "resolved": resolved,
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
    session.add(
        AIHandover(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            run_id=run_id,
            reason=reason,
            status="pending",
            note=note,
            packet=packet,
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
    from app.modules.notifications.service import NotificationService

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
    for owner_id in owner_ids:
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
