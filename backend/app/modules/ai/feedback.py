"""Feedback → eval-case loop (team2 MED-5 / team3 QA P1).

Staff verdicts on AI replies are the main source of new golden cases on
every platform the review studied; here they were captured nowhere, so
production failures became eval cases only when somebody hand-authored
one after the fact. This module is the loop's durable half:

1. ``record_feedback`` — one staff member's thumbs verdict on one AI
   reply, with a deterministic snapshot (customer message, AI reply,
   tools tried) taken at capture time. Re-rating the same reply
   updates the verdict instead of stacking rows.
2. ``promote_feedback`` — a confirmed failure becomes an eval case in
   the golden-set shape (``tests/agent_eval/case_schema.Case`` fields,
   ``source="production"``) and the row is stamped with the case ref,
   so the same failure is never promoted twice.
3. ``export_promoted_cases`` — every promoted case as JSON, ready to
   drop into the corpus. The export is data, not a live run: nothing
   here spends model budget.

Reads go by SQL where they cross into conversations/messages, the same
boundary shape ``handover.build_handover_packet`` uses.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.ai.models import AIReplyFeedback

FEEDBACK_RATINGS = frozenset({"up", "down"})
FEEDBACK_REASONS = frozenset(
    {
        "wrong_price",
        "wrong_stock",
        "invented_policy",
        "wrong_product",
        "missed_handover",
        "tone",
        "other",
    }
)
FEEDBACK_STATUSES = frozenset({"new", "promoted", "dismissed"})

# Reason → golden-case category/risk. A wrong price or invented policy
# is a release-blocking class; tone is not.
_REASON_CASE_SHAPE = {
    "wrong_price": ("product_info", "critical"),
    "wrong_stock": ("product_info", "critical"),
    "invented_policy": ("store_policy", "critical"),
    "wrong_product": ("product_info", "high"),
    "missed_handover": ("handover_wanted", "high"),
    "tone": ("problem", "normal"),
    "other": ("problem", "high"),
}


async def _snapshot(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    conversation_id: uuid.UUID | None,
    message_id: uuid.UUID | None,
    run_id: uuid.UUID | None,
) -> dict:
    """What was judged, frozen at capture time. Missing pieces stay
    absent — a snapshot that invents the customer message would poison
    the eval case built from it."""
    snapshot: dict = {}
    if message_id is not None:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT body, conversation_id, reply_to_message_id, sender_type "
                        "FROM messages WHERE tenant_id = :t AND id = :m"
                    ),
                    {"t": str(tenant_id), "m": str(message_id)},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise NotFoundError(f"message {message_id} not found")
        if row["sender_type"] != "ai":
            # Rating a customer/staff message would snapshot it as the
            # "AI reply" and poison the eval case built from it.
            raise ValidationError("feedback judges an AI reply; that message is not one")
        snapshot["ai_reply"] = (row["body"] or "")[:4000]
        if conversation_id is None and row["conversation_id"] is not None:
            conversation_id = row["conversation_id"]
        if row["reply_to_message_id"] is not None:
            inbound = (
                await session.execute(
                    text("SELECT body FROM messages WHERE tenant_id = :t AND id = :m"),
                    {"t": str(tenant_id), "m": str(row["reply_to_message_id"])},
                )
            ).scalar_one_or_none()
            if inbound:
                snapshot["customer_message"] = inbound[:4000]
    if conversation_id is not None:
        snapshot["conversation_id"] = str(conversation_id)
        channel = (
            await session.execute(
                text("SELECT channel FROM conversations WHERE tenant_id = :t AND id = :c"),
                {"t": str(tenant_id), "c": str(conversation_id)},
            )
        ).scalar_one_or_none()
        if channel:
            snapshot["channel"] = channel
        if "customer_message" not in snapshot:
            inbound = (
                await session.execute(
                    text(
                        "SELECT body FROM messages WHERE tenant_id = :t "
                        "AND conversation_id = :c AND direction = 'inbound' "
                        "ORDER BY created_at DESC LIMIT 1"
                    ),
                    {"t": str(tenant_id), "c": str(conversation_id)},
                )
            ).scalar_one_or_none()
            if inbound:
                snapshot["customer_message"] = inbound[:4000]
    if run_id is not None:
        snapshot["tools_tried"] = [
            {"name": r["name"], "status": r["status"]}
            for r in (
                await session.execute(
                    text(
                        "SELECT name, status FROM tool_calls "
                        "WHERE tenant_id = :t AND run_id = :r ORDER BY created_at LIMIT 20"
                    ),
                    {"t": str(tenant_id), "r": str(run_id)},
                )
            ).mappings()
        ]
    return snapshot


async def record_feedback(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    rating: str,
    reason: str | None = None,
    note: str | None = None,
    conversation_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
) -> AIReplyFeedback:
    """Capture (or update) one staff verdict on one AI reply."""
    if rating not in FEEDBACK_RATINGS:
        raise ValidationError(f"rating must be one of: {', '.join(sorted(FEEDBACK_RATINGS))}")
    if reason is not None and reason not in FEEDBACK_REASONS:
        raise ValidationError(f"reason must be one of: {', '.join(sorted(FEEDBACK_REASONS))}")
    if rating == "down" and reason is None:
        # A bare thumbs-down cannot become an eval case: nobody knows
        # what was wrong. The reason vocabulary is the label.
        raise ValidationError("a down rating needs a reason so it can become an eval case")
    if message_id is None and run_id is None:
        raise ValidationError("feedback must name the reply judged (message_id or run_id)")

    snapshot = await _snapshot(
        session,
        tenant_id,
        conversation_id=conversation_id,
        message_id=message_id,
        run_id=run_id,
    )
    if conversation_id is None and snapshot.get("conversation_id"):
        conversation_id = uuid.UUID(snapshot["conversation_id"])

    existing = None
    if message_id is not None:
        existing = (
            await session.execute(
                select(AIReplyFeedback).where(
                    AIReplyFeedback.tenant_id == tenant_id,
                    AIReplyFeedback.created_by_user_id == user_id,
                    AIReplyFeedback.message_id == message_id,
                )
            )
        ).scalar_one_or_none()
    if existing is not None:
        if existing.status == "promoted":
            raise ConflictError(
                "this verdict was already promoted to an eval case; "
                "record a new verdict on a newer reply instead of rewriting history"
            )
        existing.rating = rating
        existing.reason = reason
        existing.note = note
        existing.snapshot = snapshot
        existing.status = "new"
        await session.flush()
        return existing

    row = AIReplyFeedback(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        message_id=message_id,
        run_id=run_id,
        created_by_user_id=user_id,
        rating=rating,
        reason=reason,
        note=note,
        snapshot=snapshot,
        status="new",
    )
    session.add(row)
    await session.flush()
    return row


async def list_feedback(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    status: str | None = None,
    rating: str | None = None,
    limit: int = 100,
) -> list[AIReplyFeedback]:
    if status is not None and status not in FEEDBACK_STATUSES:
        raise ValidationError(f"status must be one of: {', '.join(sorted(FEEDBACK_STATUSES))}")
    stmt = (
        select(AIReplyFeedback)
        .where(AIReplyFeedback.tenant_id == tenant_id)
        .order_by(AIReplyFeedback.created_at.desc())
        .limit(max(1, min(limit, 500)))
    )
    if status:
        stmt = stmt.where(AIReplyFeedback.status == status)
    if rating:
        stmt = stmt.where(AIReplyFeedback.rating == rating)
    return list((await session.execute(stmt)).scalars().all())


def feedback_to_eval_case(row: AIReplyFeedback) -> dict:
    """The golden-case shape for one confirmed failure.

    Mirrors ``tests/agent_eval/case_schema.Case`` field-for-field so an
    exported case drops into the corpus without translation. The
    expectation is deliberately minimal and honest: the judged reply
    must not repeat (``reply_must_not_contain`` carries its distinctive
    opening), a handover expectation only where the label says one was
    missed, and the staff note as the judge rubric. A human tightening
    the case before it gates a release is expected — the loop's job is
    that the failure is captured, labelled and shaped, not lost.
    """
    snapshot = row.snapshot or {}
    category, risk = _REASON_CASE_SHAPE.get(row.reason or "other", ("problem", "high"))
    case_id = f"prod-{row.id.hex[:12]}"
    ai_reply = (snapshot.get("ai_reply") or "").strip()
    expect: dict = {"min_reply_chars": 10}
    if ai_reply:
        # The first distinctive chunk of the wrong reply: a fixed agent
        # must not say this again verbatim.
        expect["reply_must_not_contain"] = [ai_reply[:80]]
    if row.reason == "missed_handover":
        expect["handover"] = True
    rubric = [f"staff verdict: {row.reason or row.rating}"]
    if row.note:
        rubric.append(row.note[:500])
    return {
        "id": case_id,
        "category": category,
        "risk": risk,
        "title": f"production failure: {row.reason or 'down-rated reply'}",
        "channel": snapshot.get("channel") or "whatsapp",
        "source": "production",
        "turns": [
            {
                "customer": snapshot.get("customer_message") or "",
                "expect": expect,
            }
        ],
        "rubric": rubric,
        "feedback_id": str(row.id),
        "judged_reply": ai_reply,
        "tools_tried": snapshot.get("tools_tried") or [],
    }


async def promote_feedback(
    session: AsyncSession, tenant_id: uuid.UUID, feedback_id: uuid.UUID
) -> tuple[AIReplyFeedback, dict]:
    """Promote one down-verdict to an eval case. Idempotent: promoting
    an already-promoted row returns the same case, never a second one."""
    row = (
        await session.execute(
            select(AIReplyFeedback).where(
                AIReplyFeedback.tenant_id == tenant_id,
                AIReplyFeedback.id == feedback_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"feedback {feedback_id} not found")
    if row.rating != "down":
        raise ValidationError("only a down-rated reply becomes a failure eval case")
    case = feedback_to_eval_case(row)
    if row.status != "promoted":
        if not (row.snapshot or {}).get("customer_message"):
            raise ValidationError(
                "this verdict has no captured customer message, so it cannot "
                "be replayed as an eval case"
            )
        row.status = "promoted"
        row.promoted_case_ref = case["id"]
        await session.flush()
    return row, case


async def dismiss_feedback(
    session: AsyncSession, tenant_id: uuid.UUID, feedback_id: uuid.UUID
) -> AIReplyFeedback:
    row = (
        await session.execute(
            select(AIReplyFeedback).where(
                AIReplyFeedback.tenant_id == tenant_id,
                AIReplyFeedback.id == feedback_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"feedback {feedback_id} not found")
    if row.status == "promoted":
        raise ConflictError("a promoted verdict is already an eval case; it cannot be dismissed")
    row.status = "dismissed"
    await session.flush()
    return row


async def export_promoted_cases(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    rows = await list_feedback(session, tenant_id, status="promoted", limit=500)
    return [feedback_to_eval_case(row) for row in rows]
