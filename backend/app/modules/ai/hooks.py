"""AI integration hooks for the message worker.

``maybe_auto_reply`` runs after a conversation ingest. It must never break
ingest SILENTLY: the auto-reply itself is allowed to fail loudly so the worker
runtime rolls the event back and retries (a swallowed error used to ack the
event with NO reply and NO retry — a silent customer-facing loss), while the
optional context lookups (knowledge, memories) degrade on purpose. The AI
answer is posted through ConversationService (application service, never raw
SQL) and the outbound event is staged via the outbox writer inside the same
transaction.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.storage import get_storage
from app.modules.ai.agents.customer.turn import TurnInput, run_customer_turn
from app.modules.ai.gateway import AIBudgetExhaustedError
from app.modules.conversations.policy import OutboundBlockedError
from app.modules.conversations.voice import omni_audio_format

logger = logging.getLogger(__name__)


def _settings_service():
    """One import site for the settings service (boundary ratchet)."""
    from app.modules.settings.service import SettingsService

    return SettingsService


def _conversation_models():
    """One import site for the conversations tables this file reads."""
    from app.modules.conversations import models

    return models


#: How long a customer-requested handover holds the AI off when nobody has
#: replied yet. The generic re-arm (below) exists for handovers the SYSTEM
#: created and nobody picked up; a handover the CUSTOMER asked for is
#: different — the agent jumping back in on the next message undoes the
#: one thing they explicitly requested. It holds until a staff reply (or
#: resolution), or this visible timeout, after which the agent re-arms
#: rather than leaving the customer in silence for days (Oct-18 shape).
CUSTOMER_REQUEST_HOLD_HOURS = 24

KNOWLEDGE_SNIPPETS = 3
HISTORY_MESSAGES = 10

#: Burst coalescing (team2 customer P2-12): fragments a customer sends in
#: quick succession are ONE thought ("عايز الهودي" / "مقاس لارج" / "اسود"),
#: not three paid turns with three replies. Text fragments within this
#: window of the answered message, with no outbound reply between them,
#: ride a single turn; the reply threads to the newest fragment and the
#: other fragments' events find it through the duplicate guard.
BURST_WINDOW_SECONDS = 20
MAX_BURST_FRAGMENTS = 5

#: Per-customer / per-conversation abuse caps (team2 customer P2-12, team3
#: F7): budget and fairness are tenant-level, so one spammer could burn
#: the shop's daily cap and silence real customers. These bound AI
#: replies in a rolling hour; hitting one hands the conversation to a
#: human instead of spending another model turn. Generous on purpose —
#: the episode max-turns setting is the conversational cap, this is the
#: abuse ceiling behind it (and across conversations, where the episode
#: cap cannot see).
MAX_AI_REPLIES_PER_CONVERSATION_HOUR = 20
MAX_AI_REPLIES_PER_CUSTOMER_HOUR = 40

#: Deterministic STOP acknowledgement (team2 customer P2-13): an opt-out
#: is a compliance signal, not a sales conversation — it never spends a
#: model turn that could pitch the customer who just said stop. Wording
#: promises only what the consent ledger already recorded at ingest.
_STOP_ACKS = {
    "ar": "تم إيقاف الرسائل التسويقية. لو احتجت أي حاجة، ابعتلنا في أي وقت.",
    "en": "Marketing messages stopped. Message us any time if you need anything.",
}


def agent_answers_on(agent_channels: list | None, channel: str | None) -> bool:
    """Does this agent reply on ``channel``? Pure, so it is unit-testable.

    ``None`` on the agent row means ALL channels (never configured; the page
    defaults to all and an untouched row must not mute the agent), as does an
    explicit ``"*"``. An EMPTY list is the owner unchecking every channel:
    it means NONE — it must never silently re-enable every channel.
    Channel names are matched case-insensitively; anything unrecognised on
    the agent row was refused at write time (``personality.validate_channels``),
    so a non-empty list that misses the channel is a deliberate opt-out.
    """
    if agent_channels is None:
        return True
    allowed = {str(c).strip().lower() for c in agent_channels if str(c).strip()}
    if "*" in allowed:
        return True
    if not allowed:
        return False
    return (channel or "").strip().lower() in allowed


async def resolve_tenant_dialect(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    """The dialect the customer agent answers in: the shop's ONE dialect.

    Read from the ``tenants.dialect`` column (the value the owner sets with
    ``PUT /tenants/{id}/dialect``), resolved the same way the voice and
    sales-intelligence readers resolve it — the owner's choice, else the
    currency's, else neutral. Direct SQL, not an identity import: this module
    must not import identity (the boundary ratchet), the same precedent the
    billing sweep follows for its own tenant read. A missing row or a failed
    read is neutral, never an exception the reply has to survive.
    """
    from sqlalchemy import text

    from app.modules.ai.agents.sales_intelligence.dialect import resolve

    try:
        row = (
            await session.execute(
                text("SELECT dialect, currency FROM tenants WHERE id = :t"),
                {"t": tenant_id},
            )
        ).first()
    except Exception:  # noqa: BLE001 — a dialect read must never block the reply
        return "msa"
    if row is None:
        return "msa"
    return resolve(row[0], row[1])


async def _handover_commitment_active(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    customer_message_at,
) -> tuple[bool, str | None]:
    """Is the A6 human-commitment still standing for this conversation?

    The commitment stands while an open (pending/claimed) handover exists
    with no staff OUTBOUND message sent after it — that is the state "a
    human took this and has not answered yet". Two exits dissolve it:

    * the handover was resolved (claimed + closed) — the human finished; or
    * the handover is open but a staff reply followed it — the human already
      answered inside the conversation, so the customer is being served.

    Returns (commitment_stands, handover_created_at_iso) — the timestamp is
    for the skip log.
    """

    from sqlalchemy import select

    from app.modules.ai.models import AIHandover

    handover = (
        (
            await session.execute(
                select(AIHandover)
                .where(
                    AIHandover.tenant_id == tenant_id,
                    AIHandover.conversation_id == conversation_id,
                )
                .order_by(AIHandover.created_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if handover is None:
        return False, None
    if handover.status == "resolved":
        # The human CLOSED the queue item — the commitment is finished.
        return False, handover.created_at.isoformat()
    # Open handover: it jails the conversation ONLY when a staff member
    # actually took over — an outbound staff message after the handover
    # was created. An open handover NOBODY picked up is exactly the Oct-17
    # shape: the customer must not type into silence for days. Parameter-
    # bound read on the shared metadata (conversations owns the messages
    # table; importing it here would trip the boundary ratchet).
    from app.core.db import Base

    messages = Base.metadata.tables["messages"]
    staff_reply = (
        await session.execute(
            select(messages.c.id)
            .where(
                messages.c.tenant_id == tenant_id,
                messages.c.conversation_id == conversation_id,
                messages.c.direction == "outbound",
                messages.c.sender_type == "agent",
                messages.c.created_at > handover.created_at,
                # BEFORE this customer message: a reply landing after it
                # belongs to the NEXT turn, not this one.
                messages.c.created_at < customer_message_at,
            )
            .limit(1)
        )
    ).first()
    if staff_reply is not None:
        return True, handover.created_at.isoformat()
    if handover.reason == "customer_request":
        # The customer asked for a human and none has answered: the AI
        # does not re-arm on their next message. Only the visible timeout
        # (CUSTOMER_REQUEST_HOLD_HOURS, logged at re-arm) dissolves it.
        from datetime import timedelta

        try:
            age = customer_message_at - handover.created_at
        except TypeError:  # naive/aware mix from a test double: hold, don't crash
            return True, handover.created_at.isoformat()
        if age < timedelta(hours=CUSTOMER_REQUEST_HOLD_HOURS):
            return True, handover.created_at.isoformat()
        logger.info(
            "ai.customer_request_hold_expired conversation=%s handover=%s "
            "age_hours=%.1f — re-arming after the visible timeout",
            conversation_id,
            handover.created_at.isoformat(),
            age.total_seconds() / 3600,
        )
    return False, handover.created_at.isoformat()


async def _ai_replies_in_current_episode(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
) -> int:
    """AI replies since the current episode began, for the max-turns cap.

    The cap is "exchanges without resolution", NOT a lifetime budget: the
    old count summed every AI reply the conversation had ever received, so
    a long-lived thread hit the default 5 once and the agent was muted (or
    handed over) on every later message forever, even after staff had
    served the customer and closed the matter.

    The episode boundary is the latest durable marker that a human took
    over or finished:

    * the newest outbound staff (``sender_type='agent'``) message, or
    * the newest resolved handover's ``resolved_at``.

    There is no reopen timestamp to read: a closed conversation is
    replaced by a fresh row on the next inbound (``get_or_create``), and
    ``conversations.updated_at`` moves on any write (unread counts, pins),
    so it cannot mark a reopen without resetting the cap constantly.
    Messages carry only ``created_at`` as an ordering key, so the boundary
    is a strict ``>`` on it.
    """
    from app.modules.ai.models import AIHandover

    Message = _conversation_models().Message

    last_staff_at = (
        await session.execute(
            select(func.max(Message.created_at)).where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation_id,
                Message.direction == "outbound",
                Message.sender_type == "agent",
            )
        )
    ).scalar_one()
    last_resolved_at = (
        await session.execute(
            select(func.max(AIHandover.resolved_at)).where(
                AIHandover.tenant_id == tenant_id,
                AIHandover.conversation_id == conversation_id,
                AIHandover.status == "resolved",
                AIHandover.resolved_at.is_not(None),
            )
        )
    ).scalar_one()
    boundary = max(
        (stamp for stamp in (last_staff_at, last_resolved_at) if stamp is not None),
        default=None,
    )

    conditions = [
        Message.tenant_id == tenant_id,
        Message.conversation_id == conversation_id,
        Message.direction == "outbound",
        Message.sender_type == "ai",
    ]
    if boundary is not None:
        conditions.append(Message.created_at > boundary)
    return (
        await session.execute(select(func.count()).select_from(Message).where(*conditions))
    ).scalar_one()


#: The reply sent when the agent cannot answer AND handover is disabled.
#: It promises nothing — no staff member is coming, because the shop
#: switched handover off — and it keeps the conversation usable instead of
#: answering a customer with silence.
_FALLBACK_REPLIES = {
    "ar": (
        "معلش، مش قادر أكمّل الرد على النقطة دي دلوقتي. "
        "جرّب تصيغ طلبك بشكل أبسط، أو اسألني عن منتج أو سياسة محددة وأنا أساعدك."
    ),
    "en": (
        "Sorry, I can't continue with that point right now. "
        "Try rephrasing it more simply, or ask me about a specific product "
        "or policy and I'll help."
    ),
}


async def _burst_fragments(session, tenant_id, conversation_id, anchor) -> list:
    """Unanswered text fragments around ``anchor``, chronological.

    Only inbound customer TEXT within the burst window, and only the
    contiguous run with no outbound message inside it: a fragment after
    a staff/AI reply starts a new thought and gets its own turn. The
    anchor itself is always included when it is text.
    """
    from datetime import timedelta

    if not (anchor.body and anchor.body.strip()):
        return [anchor]
    Message = _conversation_models().Message
    window = timedelta(seconds=BURST_WINDOW_SECONDS)
    rows = (
        (
            await session.execute(
                select(Message)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation_id,
                    Message.deleted_at.is_(None),
                    Message.created_at >= anchor.created_at - window,
                    Message.created_at <= anchor.created_at + window,
                )
                .order_by(Message.created_at, Message.id)
            )
        )
        .scalars()
        .all()
    )
    fragments: list = []
    for row in rows:
        if row.direction == "outbound":
            # A reply inside the window ends the burst: fragments before
            # it were already answered, fragments after a reply that
            # follows the anchor belong to the next thought.
            if row.created_at <= anchor.created_at:
                fragments = []
                continue
            break
        if (row.sender_type or "customer") != "customer":
            continue
        if not (row.body and row.body.strip()):
            continue
        fragments.append(row)
    if anchor.id not in {row.id for row in fragments}:
        return [anchor]
    # Keep the contiguous tail ending at/after the anchor, capped: the
    # newest fragments are the thought; older ones already had events.
    return fragments[-MAX_BURST_FRAGMENTS:]


async def _ai_replies_last_hour(
    session, tenant_id, *, conversation_id=None, customer_id=None
) -> int:
    """AI replies in the rolling hour, per conversation or per customer."""
    from datetime import UTC, datetime, timedelta

    models = _conversation_models()
    Message = models.Message
    conditions = [
        Message.tenant_id == tenant_id,
        Message.direction == "outbound",
        Message.sender_type == "ai",
        Message.created_at >= datetime.now(UTC) - timedelta(hours=1),
    ]
    stmt = select(func.count()).select_from(Message)
    if conversation_id is not None:
        conditions.append(Message.conversation_id == conversation_id)
    if customer_id is not None:
        Conversation = models.Conversation
        stmt = stmt.join(Conversation, Conversation.id == Message.conversation_id)
        conditions.append(Conversation.customer_id == customer_id)
    return (await session.execute(stmt.where(*conditions))).scalar_one()


async def maybe_auto_reply(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    inbound_message_id: uuid.UUID | None = None,
) -> None:
    """AI reply to a conversation's inbound message.

    `inbound_message_id` is the message the delivered event actually carried, and
    it is what gets answered. Without it the reply targets the newest inbound
    message — see `_do_auto_reply` for why that is only a fallback.

    Runs under the caller's conversation lease (the message worker already
    holds it — advisory xact locks are reentrant within one transaction).

    Failure policy: exceptions propagate to the worker runtime, which rolls
    the ProcessedEvent marker back and retries with backoff. Swallowing here
    used to ack the event with NO reply and NO retry — a silent customer-
    facing loss. ConversationBusy propagates as retryable by contract.
    """
    from app.core.lease import conversation_lease

    async with conversation_lease(session, conversation_id):
        await _do_auto_reply(
            session, tenant_id, conversation_id, inbound_message_id=inbound_message_id
        )


async def _do_auto_reply(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    inbound_message_id: uuid.UUID | None = None,
) -> None:
    """Inner auto-reply logic (called under the conversation lease)."""
    # Lazy imports: conversations owns messages; AI is an optional layer.
    from app.core.events.writer import add_outbox_event
    from app.modules.ai.core.resolver import resolve_agent_by_kind_optional
    from app.modules.ai.handover import request_human_takeover
    from app.modules.conversations.service import ConversationService

    async def handover(reason: str, note: str, run_id: uuid.UUID | None) -> bool:
        return await request_human_takeover(
            session,
            tenant_id,
            conversation_id=conversation_id,
            reason=reason,
            note=note,
            run_id=run_id,
        )

    # Answer the message the event carried — not "whatever is newest by the time
    # the worker gets here". With A and B queued and A's delivery delayed, the old
    # behaviour answered B twice (once per event) and never answered A: the
    # customer who wrote first got silence, and the other got a duplicate.
    last_inbound = None
    if inbound_message_id is not None:
        named = await ConversationService.find_message(session, tenant_id, inbound_message_id)
        # Scoped here, not in the service: an id from another conversation or an
        # outbound row is not this turn. That includes the resume event's legacy
        # shape, whose aggregate_id was an APPROVAL id — it resolves to nothing
        # and falls through, instead of answering a message that does not exist.
        if named is not None and named.conversation_id == conversation_id:
            if named.direction != "inbound":
                logger.info(
                    "auto-reply skipped conversation=%s message=%s is outbound",
                    conversation_id,
                    inbound_message_id,
                )
                return
            if (named.sender_type or "customer") != "customer":
                # A system note is not a customer turn: the 131060 "could not be delivered"
                # notice is inbound on the thread so the merchant sees it, but the message it
                # describes lives in their own app — answering it would be the AI talking to
                # itself about a message nobody sent us.
                logger.info(
                    "auto-reply skipped conversation=%s message=%s sender=%s",
                    conversation_id,
                    inbound_message_id,
                    named.sender_type,
                )
                return
            last_inbound = named

    if last_inbound is None:
        # No usable id: an approval resume (re-evaluate the current context), or
        # an event staged before the id was carried.
        history = await ConversationService.list_messages(
            session, tenant_id, conversation_id, limit=HISTORY_MESSAGES
        )
        last_inbound = next(
            (
                m
                for m in reversed(history)
                if m.direction == "inbound"
                and (m.body or m.media_url or m.content_type in ("image", "voice", "file"))
            ),
            None,
        )
    if last_inbound is None:
        return

    # Duplicate-answer guard (crash window + replay). The reply commits in its
    # own transaction and the ProcessedEvent marker in a LATER one, so a worker
    # that dies between them (or a 5-minute stale-claim reclaim) re-delivers the
    # event — and re-running the turn would send the customer the same answer
    # twice. The AI threads every reply to the inbound it answers via
    # ``reply_to_message_id``, so "already answered" is one indexed lookup.
    # The resume path (no carried id) stays unguarded on purpose: its job is to
    # add the post-approval outcome on an inbound the first turn may already
    # have acknowledged, and suppressing THAT is a silent customer-facing loss.
    if inbound_message_id is not None:
        already = await ConversationService.find_ai_reply(session, tenant_id, last_inbound.id)
        if already is not None:
            logger.info(
                "ai.duplicate_reply_skipped conversation=%s inbound=%s reply=%s",
                conversation_id,
                last_inbound.id,
                already.id,
            )
            return

    # Burst coalescing: fragments around the answered message ride ONE
    # turn. The duplicate guard above only knew the anchor; a coalesced
    # reply threads to the NEWEST fragment, so a sibling fragment's event
    # finds that reply here and does not spend a second turn.
    burst = await _burst_fragments(session, tenant_id, conversation_id, last_inbound)
    reply_anchor = burst[-1] if burst else last_inbound
    if inbound_message_id is not None and reply_anchor.id != last_inbound.id:
        already = await ConversationService.find_ai_reply(session, tenant_id, reply_anchor.id)
        if already is not None:
            logger.info(
                "ai.burst_already_answered conversation=%s inbound=%s reply=%s",
                conversation_id,
                last_inbound.id,
                already.id,
            )
            return

    # STOP: a whole-message opt-out (the same phrases the consent ledger
    # records at ingest) gets a deterministic acknowledgement and NO
    # model turn — before entitlement/agent gates, because the ack is a
    # compliance service message, not an AI reply a plan can withhold.
    # A sentence containing "stop" is not an opt-out (consent_signal
    # matches whole messages only) and flows to the agent normally.
    from app.core.consent import consent_signal

    stop_fragment = next(
        (row for row in burst if consent_signal(row.body) == "revoked"),
        None,
    )
    if stop_fragment is not None:
        if await ConversationService.find_ai_reply(session, tenant_id, reply_anchor.id):
            return  # ack already sent; a replay must not ack twice
        ack_language = "en" if (stop_fragment.body or "").strip().isascii() else "ar"
        try:
            ack = await ConversationService.add_message(
                session,
                tenant_id,
                conversation_id=conversation_id,
                direction="outbound",
                sender_type="ai",
                body=_STOP_ACKS[ack_language],
                reply_to_message_id=reply_anchor.id,
            )
        except OutboundBlockedError:
            ack = None
        if ack is not None:
            await add_outbox_event(
                session,
                aggregate_type="message",
                aggregate_id=ack.id,
                event_type="message.outbound",
                tenant_id=tenant_id,
                payload={
                    "message_id": str(ack.id),
                    "conversation_id": str(conversation_id),
                },
                aggregate_version=1,
            )
        logger.info(
            "ai.stop_ack conversation=%s inbound=%s sent=%s",
            conversation_id,
            stop_fragment.id,
            ack is not None,
        )
        return

    # §165: whether the plan includes AI is an entitlement, and it is checked in
    # ONE service rather than here. A tenant without it is not an error (never
    # raise: a raised error would retry and dead-letter the customer's message) —
    # but it is also not "nobody's problem". Without AI the conversation owes the
    # customer a human answer, so the withhold is recorded like every other one:
    # the row, the status and the event. §37's `policy` reason had no producer
    # before this; a plan that excludes AI is exactly what it names.
    from app.modules.billing.service import EntitlementService

    if not await EntitlementService.can(session, tenant_id, "CanUseAI"):
        created = await handover("policy", "plan does not include AI", None)
        logger.info(
            "auto-reply skipped: plan does not include AI conversation=%s handover_created=%s",
            conversation_id,
            created,
        )
        return

    # §settings: customer_agent.enabled is the shop's own switch — a plan that
    # includes AI but a shop that turned the agent off should NOT reply. Unlike
    # the entitlement gate, this is a preference, not a plan limitation, so the
    # conversation simply waits for a human instead of creating a handover row.
    SettingsService = _settings_service()

    agent_enabled = await SettingsService(session, tenant_id).value("customer_agent.enabled")
    if not agent_enabled:
        logger.info(
            "auto-reply skipped: customer_agent disabled conversation=%s",
            conversation_id,
        )
        return

    agent = await resolve_agent_by_kind_optional(session, tenant_id, "customer")
    if agent is None:
        # Entitled to AI, but the canonical customer agent is not provisioned:
        # a misconfiguration, not a customer problem. Record it as a failure so a
        # human takes over, instead of the message sitting unanswered in a
        # conversation with no owner.
        created = await handover("failure", "customer agent is not provisioned", None)
        logger.warning(
            "auto-reply skipped: no customer agent conversation=%s handover_created=%s",
            conversation_id,
            created,
        )
        return

    # §8: intake belongs to the turn coordinator, not to six inline ways of
    # asking "did the customer send a photo?". Fetch the attachments once and
    # hand the coordinator the raw shape (§155 kinds + (mime, key) pairs).
    Attachment = _conversation_models().Attachment

    att_rows = (
        (
            await session.execute(
                select(Attachment).where(
                    Attachment.tenant_id == tenant_id,
                    Attachment.message_id == last_inbound.id,
                )
            )
        )
        .scalars()
        .all()
    )
    attachments: list[tuple[str, str | None]] = []
    # §9: the agent accepts no tenant credentials — the URL mapping is minted
    # HERE, outside the turn, from the durable storage keys.
    image_urls: dict[str, str] = {}
    transcript: str | None = None
    has_image = (last_inbound.content_type == "image") or bool(
        last_inbound.media_type and "image" in last_inbound.media_type
    )
    has_voice = (last_inbound.content_type == "voice") or bool(
        last_inbound.media_type and "audio" in last_inbound.media_type
    )
    for att in att_rows:
        mime = att.mime_type or ""
        if att.storage_key:
            attachments.append((mime, att.storage_key))
            if mime.startswith("image/"):
                has_image = True
                # ADR-062 (amended): the URL minted here is exactly what the
                # coordinator's vision pass sends to the external provider, so
                # it exists ONLY for a scanned attachment — the same gate the
                # runtime applies to its own media selection. A pending row
                # (no scanner configured, or a scanner outage), a quarantined
                # one, or a failed one gets NO URL: the coordinator counts the
                # photo as skipped and the turn answers without vision.
                if att.scan_status == "scanned":
                    # A customer's photo is PII: the provider gets a
                    # short-lived signed URL, never the permanent
                    # public URL anyone with the key could reuse.
                    image_urls[att.storage_key] = get_storage().signed_url(
                        att.storage_key, expires_in=900
                    )
                else:
                    logger.info(
                        "ai.image_refused_unscanned conversation=%s message=%s "
                        "scan_status=%s — no provider URL minted (ADR-062)",
                        conversation_id,
                        last_inbound.id,
                        att.scan_status,
                    )
            elif mime.startswith("audio/"):
                has_voice = True
        if att.transcription_status == "completed" and att.transcript_text:
            transcript = att.transcript_text.strip() or None

    body = last_inbound.body.strip() if last_inbound.body and last_inbound.body.strip() else None
    if body is not None and len(burst) > 1:
        # One thought, several fragments: the turn reads them together,
        # in order, instead of answering the first fragment alone.
        body = "\n".join(row.body.strip() for row in burst if row.body and row.body.strip())
    synthetic_body = False
    # A placeholder survives only where the coordinator has no vocabulary: an
    # image whose bytes were never captured durably has no key to mint a URL
    # from — and since ADR-062 an image whose scan never came back clean gets
    # no URL minted either — so build_turn would see nothing at all; say so in
    # words instead. Voice stays unplaceholdered: the coordinator surfaces an
    # untranscribed note as state ("we could not hear them yet"), never hides it.
    if body is None and has_image and not image_urls:
        body = "[Customer sent an image]"
        synthetic_body = True
    elif (
        body is None
        and not has_image
        and not has_voice
        and not attachments
        and last_inbound.media_url
    ):
        body = f"[Customer sent an attachment: {last_inbound.content_type}]"
        synthetic_body = True
    if body is None and not has_image and not has_voice and not attachments:
        return

    # Direct-Omni input: does this turn's audio actually reach the model? The
    # runtime re-derives the same condition against the newest inbound message
    # (which is this one); the coordinator needs the verdict to decide whether
    # the "voice not transcribed yet" context line belongs in the prompt.
    audio_rides = False
    if get_settings().ai_voice_audio_input:
        for att in att_rows:
            mime = (att.mime_type or "").lower()
            if (
                mime.startswith("audio/")
                and att.storage_key
                and att.scan_status == "scanned"
                and omni_audio_format(mime) is not None
            ):
                audio_rides = True
                break

    conversation = await ConversationService.get(session, tenant_id, conversation_id)
    # Agent Settings channels: the owner chooses which channels the reply agent
    # answers on. NULL means ALL channels, empty means none (the page
    # defaults to all). A channel the owner switched off simply waits for a
    # human — like the disabled-agent gate above, no handover row is created.
    if not agent_answers_on(getattr(agent, "channels", None), conversation.channel):
        logger.info(
            "auto-reply skipped: channel %s not enabled for agent conversation=%s",
            conversation.channel,
            conversation_id,
        )
        return
    # A6: never talk over a human. Closed and paused stay quiet forever —
    # a human ended them on purpose.
    if conversation.status in ("closed", "paused"):
        logger.info(
            "auto-reply skipped conversation=%s status=%s",
            conversation_id,
            conversation.status,
        )
        return
    if conversation.status == "waiting_human":
        # waiting_human is a HUMAN-COMMITMENT, not a life sentence. The
        # Oct-18 incident made the failure shape explicit: a dead handover
        # left a conversation in waiting_human for DAYS while the customer
        # kept messaging into silence. The re-arm rule, decided PER MESSAGE:
        # the commitment holds only when a staff member REPLIED after the
        # handover was created AND before THIS customer message — a human
        # is actively serving the thread. An open handover nobody picked
        # up, or one resolved without a reply, dissolves on the customer's
        # next message: the agent re-arms (and if it still cannot answer,
        # it hands over again — the failure path unchanged).
        active_commitment, handover_created_at = await _handover_commitment_active(
            session,
            tenant_id,
            conversation_id,
            customer_message_at=last_inbound.created_at,
        )
        if active_commitment:
            logger.info(
                "auto-reply skipped conversation=%s — a staff member took "
                "over after the handover (%s); A6 holds",
                conversation_id,
                handover_created_at,
            )
            return
        # Open handover nobody picked up (no staff reply after it), or a
        # resolved one: the commitment never took — re-open and answer.
        await ConversationService.set_status(session, tenant_id, conversation_id, "open")
        logger.info(
            "ai.waiting_human_rearmed conversation=%s — customer wrote again "
            "and no staff replied since the handover",
            conversation_id,
        )
    customer_id: uuid.UUID | None = conversation.customer_id

    # ai_processing consent gate: a customer whose latest ledger decision
    # revoked AI processing must not have their messages read by the
    # agent — the purpose was recordable but gated nothing. Hand over to
    # a human instead of silence; no model/history/knowledge processing
    # happens past this point for them. No record = allowed (the service
    # conversation they started), only an explicit revocation blocks.
    from app.core.consent import evaluate_ai_processing_consent

    ai_consent = await evaluate_ai_processing_consent(
        session, tenant_id, customer_id=customer_id, channel=conversation.channel or ""
    )
    if not ai_consent.allowed:
        created = await handover("policy", "customer revoked ai_processing consent", None)
        logger.info(
            "auto-reply skipped: ai_processing consent revoked conversation=%s handover_created=%s",
            conversation_id,
            created,
        )
        return

    # Abuse caps: a rolling-hour ceiling per conversation and per
    # customer (across conversations). Hitting one is a handover, not
    # silence and not another paid turn.
    conversation_replies = await _ai_replies_last_hour(
        session, tenant_id, conversation_id=conversation_id
    )
    customer_replies = (
        await _ai_replies_last_hour(session, tenant_id, customer_id=customer_id)
        if customer_id is not None
        else 0
    )
    if (
        conversation_replies >= MAX_AI_REPLIES_PER_CONVERSATION_HOUR
        or customer_replies >= MAX_AI_REPLIES_PER_CUSTOMER_HOUR
    ):
        created = await handover(
            "policy",
            f"rate_cap: conversation={conversation_replies}/"
            f"{MAX_AI_REPLIES_PER_CONVERSATION_HOUR} customer={customer_replies}/"
            f"{MAX_AI_REPLIES_PER_CUSTOMER_HOUR} per hour",
            None,
        )
        logger.warning(
            "ai.rate_cap_handover conversation=%s conversation_replies=%s "
            "customer_replies=%s handover_created=%s",
            conversation_id,
            conversation_replies,
            customer_replies,
            created,
        )
        return

    # Labelled staff turns + rolling summary of older messages. Best
    # effort like the other context reads: a failure here degrades to
    # the plain provider window, never blocks the reply.
    history_block: str | None = None
    try:
        from app.modules.ai.agents.customer.history import (
            HISTORY_LOAD_LIMIT,
            history_context,
        )

        thread = await ConversationService.list_messages(
            session, tenant_id, conversation_id, limit=HISTORY_LOAD_LIMIT
        )
        history_block = history_context(thread)
    except Exception:  # noqa: BLE001 — context is optional, the reply is not
        logger.warning("auto-reply continuing WITHOUT history context", exc_info=True)

    # The customer's name/locale ride the CONTEXT as store-owned facts (the
    # get_customer tool is gone). Best-effort: a missing row never blocks the
    # reply — the agent just talks to an unnamed customer.
    customer_name: str | None = None
    customer_locale: str | None = None
    # The store's timezone — the weekday the model sees must be the STORE's
    # today. Parameter-bound read on the shared metadata (the read-model
    # pattern): importing identity here would trip the boundary ratchet.
    tenant_timezone: str | None = None
    try:
        from app.core.db import Base

        tenants = Base.metadata.tables["tenants"]
        tz_row = (
            await session.execute(select(tenants.c.timezone).where(tenants.c.id == tenant_id))
        ).first()
        tenant_timezone = tz_row[0] if tz_row else None
    except Exception:  # noqa: BLE001 — context is optional, the reply is not
        logger.warning("auto-reply continuing WITHOUT the store timezone", exc_info=True)
    if customer_id is not None:
        try:
            from app.modules.customers.service import CustomerService

            customer = await CustomerService().get(session, tenant_id, customer_id)
            customer_name = customer.name
            customer_locale = customer.locale
        except Exception:  # noqa: BLE001 — identity context is optional, the reply is not
            logger.warning(
                "auto-reply continuing WITHOUT customer identity context customer=%s",
                customer_id,
                exc_info=True,
            )

    # Knowledge context is a bonus, never a hard dependency: if retrieval fails
    # the reply still goes out. That part is deliberate.
    #
    # But it must not fail QUIETLY. A misconfigured embedding model means RAG
    # contributes nothing to every reply from then on — answer quality drops and
    # nothing says so. WARNING (not INFO) so it is visible in normal log review,
    # and the message states what was actually lost rather than just "failed".
    #
    # §132: knowledge snippets are injected as a SEPARATE context block, not
    # appended to the system prompt — trusted instructions stay away from
    # untrusted retrieved content. The system prompt itself is no longer passed
    # from here: the runtime resolves it from the agent row.
    knowledge_context: str | None = None
    # A synthetic placeholder ("[Customer sent an image]") is OUR text, not the
    # customer's words — retrieving knowledge for it injects irrelevant
    # snippets into every unscanned-photo turn.
    retrieval_query = (None if synthetic_body else body) or transcript or ""
    if retrieval_query:
        try:
            from app.modules.ai.knowledge import retrieve_relevant

            snippets = await retrieve_relevant(
                session,
                tenant_id,
                query=retrieval_query,
                customer_id=customer_id,
                limit=KNOWLEDGE_SNIPPETS,
            )
            if snippets:
                knowledge_context = "\n".join(f"- {s}" for s in snippets)
        except Exception:  # noqa: BLE001 — context is optional, the reply is not
            logger.warning(
                "auto-reply continuing WITHOUT knowledge context — knowledge search "
                "failed (check the embedding model config)",
                exc_info=True,
            )

    # The no-resend ledger must be read BEFORE the turn: the coordinator
    # records the run's proposed media into sent_media, so reading the row
    # AFTER would filter out exactly what this turn proposed to deliver.
    from app.modules.ai.agents.customer.state import load_state

    pre_turn_state = await load_state(session, tenant_id, conversation_id)
    pre_turn_sent: set[str] = set(pre_turn_state.sent_media or []) if pre_turn_state else set()

    # The language of the no-handover fallback (below): the shop's response
    # language once read, else the customer's locale, else Arabic.
    fallback_language = "en" if (customer_locale or "").lower().startswith("en") else "ar"

    async def send_fallback(reason: str) -> None:
        """Answer instead of silence when handover is disabled.

        A blocked reply or a spent turn budget with ``handoff_enabled``
        off used to return without a word: no handover row (disabled) and
        no message either. The fallback promises no human — none is
        coming — and if the channel window forbids even that, the policy
        handover is the critical path that can still reach the customer
        with an approved template.
        """
        # Posted as a normal AI outbound message, threaded to the inbound
        # it answers, so the duplicate-answer guard treats a replayed
        # event as already answered.
        body = _FALLBACK_REPLIES.get(fallback_language, _FALLBACK_REPLIES["ar"])
        try:
            message = await ConversationService.add_message(
                session,
                tenant_id,
                conversation_id=conversation_id,
                direction="outbound",
                sender_type="ai",
                body=body,
                reply_to_message_id=reply_anchor.id,
            )
        except OutboundBlockedError:
            message = None
        sent = message is not None
        if sent:
            await add_outbox_event(
                session,
                aggregate_type="message",
                aggregate_id=message.id,
                event_type="message.outbound",
                tenant_id=tenant_id,
                payload={
                    "message_id": str(message.id),
                    "conversation_id": str(conversation_id),
                },
                aggregate_version=1,
            )
        if not sent:
            await handover(
                "messaging_window_closed",
                f"policy:fallback reply blocked ({reason})",
                None,
            )
        logger.warning(
            "ai.fallback_reply conversation=%s reason=%s sent=%s — handoff disabled",
            conversation_id,
            reason,
            sent,
        )

    # Deterministic human-request floor (P1-4): an explicit "عايز أكلم حد"
    # is not the model's choice to honour. Before any model call, hand the
    # conversation over with a fixed ack; the model never gets to talk the
    # customer out of the person they asked for. Handoff disabled in
    # settings keeps the honest no-human fallback — no promise either way.
    from app.modules.ai.agents.customer.human_request import explicit_human_request

    if not synthetic_body and explicit_human_request(body or transcript):
        handoff_enabled = await SettingsService(session, tenant_id).value(
            "customer_agent.handoff_enabled"
        )
        if not handoff_enabled:
            await send_fallback("customer_request")
            return
        ack = (
            "تمام، حوّلتك لفريقنا وهما هيتابعوا معاك هنا في أقرب وقت."
            if fallback_language == "ar"
            else "Done — I've passed you to our team and they'll continue with you here shortly."
        )
        try:
            ack_message = await ConversationService.add_message(
                session,
                tenant_id,
                conversation_id=conversation_id,
                direction="outbound",
                sender_type="ai",
                body=ack,
                reply_to_message_id=last_inbound.id,
            )
        except OutboundBlockedError:
            ack_message = None
        if ack_message is not None:
            await add_outbox_event(
                session,
                aggregate_type="message",
                aggregate_id=ack_message.id,
                event_type="message.outbound",
                tenant_id=tenant_id,
                payload={
                    "message_id": str(ack_message.id),
                    "conversation_id": str(conversation_id),
                },
                aggregate_version=1,
            )
        await handover(
            "customer_request",
            f"customer explicitly asked for a human: {(body or transcript or '')[:200]}",
            None,
        )
        logger.info(
            "ai.human_request_floor conversation=%s — explicit request handed over "
            "deterministically, no model turn",
            conversation_id,
        )
        return

    try:
        # §settings: build the style directive from customer_agent settings
        # (formality, response_language) plus the shop's ONE dialect — the
        # ``tenants.dialect`` column the owner sets on /settings/ai. The
        # registry key ``customer_agent.dialect`` is gone (Phase 2): it wrote a
        # second value no other reader used, so an owner who set the dialect
        # in one place changed only half the assistant. The column is read
        # with direct SQL, not an identity import — the boundary ratchet
        # forbids importing identity here (see the note below at the customer
        # lookup) — and resolved the same way the voice and sales-intelligence
        # readers resolve it: the owner's choice, else the currency's, else
        # neutral. A read that fails must never block the reply.
        SettingsService = _settings_service()

        _svc = SettingsService(session, tenant_id)
        dialect = await resolve_tenant_dialect(session, tenant_id)
        formality = await _svc.value("customer_agent.formality")
        resp_lang = await _svc.value("customer_agent.response_language")
        directive_parts: list[str] = []
        _DIALECT_AR = {
            "msa": "استخدم الفصحى",
            "egyptian": "استخدم اللهجة المصرية",
            "gulf": "استخدم اللهجة الخليجية",
            "levantine": "استخدم اللهجة الشامية",
            "maghrebi": "استخدم اللهجة المغربية",
        }
        _FORMALITY_AR = {
            "formal": "كن رسمياً",
            "friendly": "كن ودوداً",
            "casual": "كن غير رسمي",
        }
        if dialect and dialect in _DIALECT_AR:
            directive_parts.append(_DIALECT_AR[dialect])
        if formality and formality in _FORMALITY_AR:
            directive_parts.append(_FORMALITY_AR[formality])
        if resp_lang == "ar":
            directive_parts.append("ردّ بالعربية دائماً")
            fallback_language = "ar"
        elif resp_lang == "en":
            directive_parts.append("Always reply in English")
            fallback_language = "en"
        else:
            # "auto" (the default) = no directive (model matches the
            # customer's language); the deterministic fallback follows
            # the customer's own script so an English message never
            # earns an Arabic canned reply just because no locale is set.
            customer_text = (body or transcript or "").strip()
            if customer_text and customer_text.isascii():
                fallback_language = "en"
            elif customer_text:
                fallback_language = "ar"
        style_directive = "، ".join(directive_parts) if directive_parts else None

        # §settings: customer_agent.max_turns_before_handoff — after this many
        # customer-AI exchanges without resolution, hand off to a human staff
        # member instead of continuing the loop. Count outbound AI replies as
        # a proxy for completed exchanges — in the CURRENT episode only
        # (since the last staff reply or resolved handover), never over the
        # conversation's whole life: a lifetime count muted the agent
        # permanently once a long-lived thread crossed the cap.
        max_turns = await SettingsService(session, tenant_id).value(
            "customer_agent.max_turns_before_handoff"
        )
        if max_turns and max_turns > 0:
            ai_reply_count = await _ai_replies_in_current_episode(
                session, tenant_id, conversation_id
            )
            if ai_reply_count >= max_turns:
                handoff_enabled = await SettingsService(session, tenant_id).value(
                    "customer_agent.handoff_enabled"
                )
                if handoff_enabled:
                    created = await handover(
                        "max_turns",
                        f"reached {max_turns} turns without resolution",
                        None,
                    )
                    logger.info(
                        "ai.max_turns_handover conversation=%s turns=%s max=%s handover=%s",
                        conversation_id,
                        ai_reply_count,
                        max_turns,
                        created,
                    )
                    return
                logger.warning(
                    "ai.max_turns_reached_no_handover conversation=%s turns=%s max=%s",
                    conversation_id,
                    ai_reply_count,
                    max_turns,
                )
                await send_fallback("max_turns")
                return

        outcome = await run_customer_turn(
            session,
            TurnInput(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                agent_id=agent.id,
                inbound_message_id=last_inbound.id,
                customer_id=customer_id,
                customer_name=customer_name,
                customer_locale=customer_locale,
                channel=conversation.channel,
                tenant_timezone=tenant_timezone,
                body=body,
                content_type=last_inbound.content_type,
                attachments=attachments,
                transcript=transcript,
                image_urls=image_urls,
                audio_rides=audio_rides,
                knowledge_context=knowledge_context,  # §132: separate from system prompt
                style_directive=style_directive,
                history_context=history_block,
            ),
        )
    except AIBudgetExhaustedError as exc:
        # A spent ceiling is not a retryable failure, and letting it reach the
        # worker made it one: the message dead-lettered and the customer got
        # silence with nobody told. Hand it to a human instead — the note says
        # WHICH ceiling (monthly / daily / fairness) so the merchant can act.
        await handover("budget", f"budget:{exc.message}", None)
        logger.warning(
            "ai.budget_exhausted_handover conversation=%s reason=%s",
            conversation_id,
            exc.message,
        )
        return

    # §158: the memory for this run is persisted ONCE, inside AgentRunner
    # (same provenance rules, plus an explicit guardrail==allow check). The
    # duplicate write that used to live here produced two rows and two
    # embeddings per run.

    # §41/§12: the guardrail is evaluated inside the runner, and grounding
    # inside the coordinator — both withhold the reply. Nothing sendable
    # remains either way, so the hook only reacts: a guardrail verdict is a
    # guardrail handover, anything else (a grounding failure) hands the run to
    # a human rather than regenerating — v1 never spends a second model call
    # on a reply the deterministic check may bounce again.
    if outcome.blocked_reason == "empty_turn":
        return
    if outcome.blocked_reason is not None:
        # §settings: customer_agent.handoff_enabled gates non-critical
        # handovers (guardrail, low_confidence, no-reply). Critical ones
        # (budget, policy, no-agent) always proceed.
        handoff_enabled = await SettingsService(session, tenant_id).value(
            "customer_agent.handoff_enabled"
        )
        if not handoff_enabled:
            logger.warning(
                "ai.blocked_no_handover conversation=%s reason=%s — handoff disabled",
                conversation_id,
                outcome.blocked_reason,
            )
            await send_fallback(f"blocked:{outcome.blocked_reason}")
            return
        # §37: a reply withheld by the grounding re-check or the output
        # guardrail is a plain failure only when the run never looked at the
        # shop. A run that DID gather tool evidence (at least one tool call)
        # had real data in front of it and still could not answer confidently
        # — that is exactly `low_confidence`, the last §37 reason without a
        # producer until now. The writer, dedup and events are unchanged.
        made_tool_calls = bool(outcome.tool_calls_made)
        if outcome.blocked_reason.startswith("guardrail:"):
            await handover(
                "low_confidence" if made_tool_calls else "guardrail",
                outcome.blocked_reason,
                outcome.run_id,
            )
        else:
            await handover(
                "low_confidence" if made_tool_calls else "failure",
                outcome.blocked_reason,
                outcome.run_id,
            )
        logger.warning(
            "ai.turn_blocked conversation=%s reason=%s",
            conversation_id,
            outcome.blocked_reason,
        )
        return

    if not outcome.reply:
        # A turn that COMPLETED — not blocked, not handed over — yet produced
        # nothing sendable. The main empty-content routes are caught earlier
        # (the guardrail's validity check blocks them, and a blocked reason
        # hands over above), so what reaches here is an edge shape: a run that
        # exhausted its step budget without a final assistant message, or a
        # provider that answered with nothing usable. Whatever it is, the
        # customer WROTE SOMETHING and silence is not an answer — a human
        # takes the conversation rather than nobody.
        #
        # (Parked approval runs never reach the hook's turn path for this
        # agent: every customer tool is read-only, so no run ever suspends
        # awaiting a HIGH-risk approval here.)
        await handover("failure", "turn produced no reply", outcome.run_id)
        logger.warning(
            "ai.turn_empty_reply conversation=%s run=%s — handed to a human",
            conversation_id,
            outcome.run_id,
        )
        return

    # WhatsApp dressing (size buttons/list) derived from this turn's tool
    # evidence. When the reply fits Meta's interactive body limit it IS the
    # interactive message; a longer reply goes as text first and the choices
    # follow under a short prompt, so nothing the model said is truncated.
    interactive_spec = outcome.interactive if conversation.channel == "whatsapp" else None
    interactive_followup = None
    reply_kwargs: dict = {}
    if interactive_spec:
        limit = 4096 if interactive_spec.get("kind") == "list" else 1024
        if len(outcome.reply) <= limit:
            reply_kwargs = {
                "body": outcome.interactive_preview or outcome.reply,
                "content_type": "interactive",
                "provider_metadata": {"interactive": interactive_spec},
            }
        else:
            ar = not (customer_locale or "").lower().startswith("en")
            interactive_followup = {
                **interactive_spec,
                "body": "اختار المقاس المناسب" if ar else "Choose your size",
            }
    try:
        message = await ConversationService.add_message(
            session,
            tenant_id,
            conversation_id=conversation_id,
            direction="outbound",
            sender_type="ai",
            body=reply_kwargs.pop("body", outcome.reply),
            reply_to_message_id=reply_anchor.id,
            **reply_kwargs,
        )
    except OutboundBlockedError as exc:
        # §30: outside the customer-service window a free-form AI reply is not
        # allowed on this channel. Hand over to a human (who can send an
        # approved template) instead of letting the event fail — the customer
        # still needs an answer, and a failed event would be retried forever.
        await handover("messaging_window_closed", f"policy:{exc.message}", outcome.run_id)
        logger.warning(
            "ai.reply_blocked_by_policy conversation=%s reason=%s",
            conversation_id,
            exc.message,
        )
        return
    await add_outbox_event(
        session,
        aggregate_type="message",
        aggregate_id=message.id,
        event_type="message.outbound",
        tenant_id=tenant_id,
        payload={
            "message_id": str(message.id),
            "conversation_id": str(conversation_id),
        },
        # Messages are append-only and carry no VersionMixin column, so the
        # aggregate version is the constant 1 (created once, never mutated).
        aggregate_version=1,
    )

    if outcome.handover_reason is not None:
        # §37/P1-11: the turn REQUIRES the conversation to move. The ack (or,
        # for a policy handover, the model's own reply) already went out — now
        # it actually moves. This is the writer that gives `customer_request`
        # a producer: before it, a customer saying "اتكلم مع حد" was answered
        # by the model and nothing else ever learned they had asked. The note
        # says WHY: the customer's own words, or the §12.5 image verdict.
        await handover(
            outcome.handover_reason,
            outcome.handover_note or "customer asked for a human",
            outcome.run_id,
        )
        logger.info(
            "ai.turn_handover conversation=%s run=%s reason=%s note=%s",
            conversation_id,
            outcome.run_id,
            outcome.handover_reason,
            outcome.handover_note,
        )
        return

    if interactive_followup:
        followup_preview = "\n".join(
            [interactive_followup["body"]]
            + (
                [f"[ {size} ]" for size in outcome.interactive_sizes]
                if interactive_followup.get("kind") == "buttons"
                else [f"[ {interactive_followup.get('button', '')} ]"]
                + [f"- {size}" for size in outcome.interactive_sizes]
            )
        )
        try:
            followup = await ConversationService.add_message(
                session,
                tenant_id,
                conversation_id=conversation_id,
                direction="outbound",
                sender_type="ai",
                body=followup_preview,
                content_type="interactive",
                provider_metadata={"interactive": interactive_followup},
                reply_to_message_id=reply_anchor.id,
            )
            await add_outbox_event(
                session,
                aggregate_type="message",
                aggregate_id=followup.id,
                event_type="message.outbound",
                tenant_id=tenant_id,
                payload={
                    "message_id": str(followup.id),
                    "conversation_id": str(conversation_id),
                },
                aggregate_version=1,
            )
        except OutboundBlockedError as exc:
            logger.warning(
                "ai.interactive_send_blocked conversation=%s reason=%s",
                conversation_id,
                exc.message,
            )

    # The product card staff send, sent by the agent when the customer asked
    # to see the product/price. It carries the photo, so the loose photos
    # below are skipped when it goes out — one card, not a card plus dupes.
    card_sent = False
    if outcome.product_card_variant_id and conversation.channel == "whatsapp":
        try:
            async with session.begin_nested():
                await ConversationService.send_product_card(
                    session,
                    tenant_id,
                    conversation,
                    actor_user_id=None,
                    variant_id=uuid.UUID(outcome.product_card_variant_id),
                    lang="en" if (customer_locale or "").lower().startswith("en") else "ar",
                    sender_type="ai",
                )
            card_sent = True
        except Exception as exc:  # noqa: BLE001 - the text reply already went out
            logger.warning(
                "ai.product_card_failed conversation=%s reason=%s",
                conversation_id,
                exc,
            )

    if card_sent or not outcome.media:
        return

    async def send_media() -> None:
        """§13: deliver the collected product photos after the text reply.

        One outbound message per image, ONE outbox event per message. The
        no-resend rule filters against the PRE-TURN sent_media snapshot: the
        coordinator already recorded the run's proposed media on the state
        row, so a fresh read here would hide exactly this turn's photos. The
        state row itself needs no second patch — the coordinator owns it.
        """
        sent = set(pre_turn_sent)
        for item in outcome.media:
            if item["image_id"] in sent:
                continue  # §13: the no-resend rule
            try:
                media_message = await ConversationService.add_message(
                    session,
                    tenant_id,
                    conversation_id=conversation_id,
                    direction="outbound",
                    sender_type="ai",
                    media_url=item["image_url"],
                    media_type="image",
                    content_type="image",
                    reply_to_message_id=reply_anchor.id,
                )
            except OutboundBlockedError as exc:
                # The text went out; the window closed mid-delivery. Stop
                # sending photos rather than retrying into a closed window.
                logger.warning(
                    "ai.media_send_blocked conversation=%s reason=%s",
                    conversation_id,
                    exc.message,
                )
                break
            await add_outbox_event(
                session,
                aggregate_type="message",
                aggregate_id=media_message.id,
                event_type="message.outbound",
                tenant_id=tenant_id,
                payload={
                    "message_id": str(media_message.id),
                    "conversation_id": str(conversation_id),
                },
                aggregate_version=1,
            )
            sent.add(item["image_id"])

    await send_media()
