"""Message worker: consumes message events from the outbox relay.

Routing by payload["event_type"]:
- message.received → conversation pipeline (AI hook, serialized by lease)
- message.outbound → deliver via the channel adapter

Outbound state machine (spec §129/§130) — three phases so every state is
DURABLE before the next one starts:

    Phase 1 (TX)  claim:   QUEUED → SENDING, committed BEFORE the provider
                           call so a crash mid-request leaves an observable
                           in-flight state (never a silent re-queue).
    Phase 2 (no TX) send:  the provider call; no DB transaction is held
                           across the network hop.
    Phase 3 (TX)  outcome: the §127 ProcessedEvent inbox row commits in the
                           SAME transaction as the terminal status, making
                           at-least-once delivery exactly-once for the effect.

    QUEUED → SENDING → SENT → DELIVERED → READ
                    ├→ UNKNOWN   (no provider result: timeout/connection lost
                    │             — NEVER blindly retried; the retry dead-
                    │             letters for reconciliation, §130)
                    └→ FAILED    (definitive rejection — DLQ)

Reconciliation guards (§130): a message already in UNKNOWN or stuck in
SENDING is never resent — the event dead-letters with reason so the DLQ
inspect command (the manual reconciliation tool) and delivery webhooks
decide the outcome.

All received-path processing runs under the conversation lease (§126) so two
processors can never mutate one conversation concurrently.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy import update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal, bind_tenant
from app.core.errors import RateLimitExceededError, ValidationError
from app.core.events.bus import Event
from app.core.events.schemas import EventEnvelope, deserialize_event
from app.core.lease import ConversationBusy
from app.modules.ai.gateway import (
    AIBudgetFallbackRequested,
    reserve_budget,
    settle_reservation,
)
from app.modules.ai.usage import PLATFORM_BUCKET, record_usage
from app.modules.conversations.gateway.base import (
    ChannelAdapter,
    OutboundMessage,
    ProviderCredentials,
)
from app.modules.conversations.gateway.registry import get_adapter
from app.modules.conversations.models import Attachment, Conversation, Message
from app.modules.conversations.policy import MessagingPolicyService, template_language
from app.modules.conversations.voice import STTProvider, VoiceService, stt_cost_estimate
from app.modules.customers.models import CustomerIdentity
from app.modules.platform.models import DeliveryAttempt, Integration, ProcessedEvent
from app.workers.base import (
    DeferredError,
    PermanentError,
    RetryableError,
    StreamWorker,
    defer_unless_tenant_allows,
)
from app.workers.outbound_retry import is_transient_refusal, next_retry_delay

logger = logging.getLogger(__name__)

_UNKNOWN_REASON = "unknown delivery state — requires reconciliation"
_STUCK_SENDING_REASON = "stuck in sending — requires reconciliation"


def _event_message_id(envelope: EventEnvelope) -> uuid.UUID | None:
    """Which inbound message a `message.received` event asks us to answer.

    Three shapes, and the distinction is the whole point:

    * ``message_id`` stamped with a value — a normal ingest. THIS message is
      answered, even if a newer one has since arrived. Answering "whatever is
      newest" instead is how a delayed delivery replies to message B twice (once
      for B's own event, once for A's) and to A never — the customer who wrote
      first gets silence.
    * ``message_id`` present and null — the approval-resume event. It names no
      message (its aggregate_id is an APPROVAL id), and a resume is supposed to
      re-evaluate the conversation's current context.
    * ``message_id`` absent — an event staged before the key existed, whose
      aggregate_id really was the message id.

    An unparseable id is None rather than an exception: one malformed payload
    must not dead-letter a customer's message.
    """
    if "message_id" in envelope.payload:
        raw = envelope.payload.get("message_id")
    else:
        raw = envelope.aggregate_id
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


async def transcribe_inbound_voice(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    message_id: uuid.UUID | None,
    stt_provider: STTProvider | None = None,
    language: str | None = None,
) -> str | None:
    """§35: transcribe the pending audio attachment on an inbound message.

    Lives in the worker layer, not in `conversations`: it is the one place that
    has to see both the attachment table and the AI budget gate, and
    `conversations -> ai` closes a module import cycle (§36 rule set below is
    otherwise unchanged).

    - `message_id` is None when the event does not name one (an approval resume).
      There is no message whose audio could be pending, so nothing is transcribed
      and no provider is called — transcription belongs to the ingest that
      carried the note.
    - Nothing pending (text message, image, already transcribed) returns without
      touching the provider — the idempotency is the status column.
    - Budget is RESERVED before the call, never checked-and-hoped: transcription
      costs money, and a preflight lets concurrent voice notes overshoot the cap.
    - A block is not an error. The customer's note is already stored and stays
      delivered; raising here would retry and dead-letter a healthy ingest.
    - Every commit below is a checkpoint that RE-BINDS the tenant: the
      ``app.tenant_id`` GUC is transaction-local (``set_config(..., true)``),
      so a commit drops it and the next statement would run tenant-less
      under FORCE RLS — the attachment lookup seeing zero rows, settle and
      usage writes refused. Same checkpoint shape as marketing_publish.
    """
    if message_id is None:
        return None

    async def checkpoint() -> None:
        await session.commit()
        await bind_tenant(session, tenant_id)

    await bind_tenant(session, tenant_id)
    attachment = (
        await session.execute(
            select(Attachment).where(
                Attachment.tenant_id == tenant_id,
                Attachment.message_id == message_id,
                Attachment.transcription_status == "pending",
            )
        )
    ).scalar_one_or_none()
    if attachment is None:
        return None

    cost = stt_cost_estimate(attachment)
    try:
        reservation_id = await reserve_budget(session, tenant_id, estimated_cost=cost)
        await checkpoint()
    except (RateLimitExceededError, AIBudgetFallbackRequested) as exc:
        attachment.transcription_status = "failed"
        await checkpoint()
        logger.warning(
            "voice.stt_budget_blocked tenant=%s attachment=%s reason=%s",
            tenant_id,
            attachment.id,
            exc,
        )
        return None

    try:
        result = await VoiceService.transcribe(
            session,
            tenant_id,
            attachment_id=attachment.id,
            stt_provider=stt_provider,
            language=language,
        )
    finally:
        await settle_reservation(session, reservation_id)
        await checkpoint()

    if result.text:
        await record_usage(session, tenant_id, agent_id=PLATFORM_BUCKET, cost=cost)
        await checkpoint()
        return result.text
    return None


def uploaded_media_meta(media_type: str | None, provider_metadata: dict | None) -> dict:
    """What the provider adapter is told about a file an agent uploaded.

    The size travels with it because the link handed to the provider is a signed storage URL with
    no file extension: the size is the one thing the adapter can still check the limit against.
    """
    meta = provider_metadata or {}
    return {
        "media_type": media_type or "document",
        "filename": meta.get("filename") or "file",
        "media_size_bytes": meta.get("media_size_bytes"),
    }


def whatsapp_bsuid_meta(channel: str, identity) -> dict:
    """``{"bsuid": ...}`` when this WhatsApp customer has no phone to address.

    The identity row says so (``extra.identity_type == "bsuid"``); the shape
    check covers rows written before that was recorded. A phone identity
    returns nothing — Meta delivers to ``to`` when both are present, and a
    stale alias must never break a send the phone would have carried.
    """
    if channel != "whatsapp" or identity is None:
        return {}
    extra = identity.extra if isinstance(getattr(identity, "extra", None), dict) else {}
    external = str(getattr(identity, "external_id", "") or "")
    if extra.get("identity_type") == "bsuid" or re.fullmatch(
        r"[A-Z]{2}\.(ENT\.)?[A-Za-z0-9]+", external
    ):
        return {"bsuid": external}
    return {}


def outbound_meta(message: Message, *, media_meta: dict, reply_to_provider_id: str | None) -> dict:
    """What the channel adapter is told about a message beyond its text and file.

    Everything a send-time feature needs travels here, read from the row the agent's request
    stored. A key missing from this dict is a feature the customer silently does not get: the
    message still goes out, as plain text.
    """
    stored = message.provider_metadata or {}
    meta: dict = {**media_meta}
    if stored.get("instagram_heart"):
        meta["like_heart"] = True
    if stored.get("instagram_share_post_id"):
        meta["share_media_id"] = stored["instagram_share_post_id"]
    stored_quick = stored.get("quick_replies") or stored.get("instagram_quick_replies")
    if stored_quick:
        meta["quick_replies"] = [{"title": t, "payload": t} for t in stored_quick]
    if stored.get("human_agent"):
        meta["human_agent"] = True
    if stored.get("interactive"):
        meta["interactive"] = stored["interactive"]
    if stored.get("location"):
        meta["location"] = stored["location"]
    if stored.get("contacts"):
        meta["contacts"] = stored["contacts"]
    if stored.get("telegram_poll"):
        meta["telegram_poll"] = stored["telegram_poll"]
    for key in ("utility_template", "customer_feedback", "generic_template", "attachment_id"):
        if stored.get(key):
            meta[key] = stored[key]
    if reply_to_provider_id:
        key = (
            "reaction_to_provider_id"
            if message.content_type == "reaction"
            else "reply_to_provider_id"
        )
        meta[key] = reply_to_provider_id
    return meta


@dataclass(slots=True)
class _SendPlan:
    """Everything phase 2 needs, snapshotted while phase 1 still holds the TX."""

    adapter: ChannelAdapter
    credentials: ProviderCredentials
    outbound: OutboundMessage
    set_channel_message_id: bool  # webchat messages have no provider id
    # Set by phase 2 when the provider says the channel's token is dead (Instagram 190):
    # phase 3 then marks the channel as needing a reconnect, so it stops looking healthy.
    needs_reconnect: bool = False


class MessageWorker(StreamWorker):
    stream = "message.events"
    group = "message-workers"
    name = "message-worker"
    # §127: message_worker has its own finer-grained ProcessedEvent check
    # (per delivery phase), so skip the generic check in StreamWorker._process.
    _skip_generic_idempotency = True

    async def handle(self, event: Event) -> None:
        # Read the event through the §19 envelope's read half (finding 2): the
        # type and tenant claim come from the envelope, never hand-parsed from
        # payload/meta. A non-envelope entry raises PermanentError — it is
        # dead-lettered with its bytes kept for an operator, never processed
        # without a tenant and never dropped silently.
        try:
            envelope = deserialize_event(event)
        except (ValidationError, KeyError, TypeError, ValueError):
            # A non-envelope entry used to be dropped here with a warning —
            # invisible to every retry/DLQ surface. It can never succeed on
            # retry (the bytes will not become an envelope), so it
            # dead-letters immediately as a permanent failure: _on_dead_letter
            # cannot attribute it (no tenant), but the DLQ row keeps the bytes
            # for an operator to inspect.
            logger.warning("message.event_without_envelope id=%s", event.id)
            raise PermanentError("event is not a §19 envelope") from None

        if envelope.type == "message.received":
            await self._on_received(envelope)
        elif envelope.type == "message.outbound":
            await self._deliver(envelope)
        else:
            logger.debug("message.event_ignored type=%s", envelope.type)

    async def _on_dead_letter(self, event: Event, exc: Exception) -> None:
        """The customer-facing last will when a message event exhausts retries.

        The production incident this closes (telegram, 2026-10-16): a turn
        raised on every attempt, every write it made rolled back with the
        failed transaction, and after the final attempt the event went to the
        DLQ leaving NOTHING — no run row, no handover, no trace. The customer
        stared at silence and nobody was told. Everything this method writes
        rides a FRESH transaction that commits, because the handler's
        transaction is already dead when this runs. Total containment: a
        failure here is logged and swallowed — it must never break the ack or
        the DLQ routing that follows.
        """
        try:
            envelope = deserialize_event(event)
        except (ValidationError, KeyError, TypeError, ValueError):
            # No envelope → no tenant, no conversation to hand over. The DLQ
            # row itself is still written by _run_with_lineage, so the bytes
            # are kept for an operator; this method only adds the handover,
            # which needs a conversation to attribute.
            return  # no envelope → no tenant, no conversation to be honest to
        if envelope.type not in ("message.received", "message.outbound"):
            return
        conversation_id = envelope.payload.get("conversation_id")
        message_id = envelope.payload.get("message_id")
        if not conversation_id:
            # Same as above: nothing to hand over without a conversation, and
            # the DLQ row _run_with_lineage writes keeps the bytes.
            return
        from app.core.db import bind_tenant

        note = f"event dead-lettered after retries: {exc}"
        try:
            conversation_uuid = uuid.UUID(str(conversation_id))
        except (TypeError, ValueError):
            return
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await bind_tenant(session, envelope.tenant_id)
                    if envelope.type == "message.outbound" and message_id:
                        # The queued/sending row would sit in limbo forever —
                        # the retry budget is spent; say so on the row itself.
                        from sqlalchemy import update as sa_update

                        from app.modules.conversations.models import Message

                        await session.execute(
                            sa_update(Message)
                            .where(
                                Message.tenant_id == envelope.tenant_id,
                                Message.id == uuid.UUID(str(message_id)),
                                Message.direction == "outbound",
                                Message.status.in_(("queued", "sending")),
                            )
                            .values(status="failed", error=note[:500])
                        )
                    from app.modules.ai.handover import request_human_takeover

                    await request_human_takeover(
                        session,
                        envelope.tenant_id,
                        conversation_id=conversation_uuid,
                        reason="failure",
                        note=note,
                        run_id=None,
                    )
        except Exception:  # noqa: BLE001 — the last will must never break the DLQ flow
            logger.exception("message.dead_letter_trace_failed conversation=%s", conversation_id)

    def _dedupe_id(self, envelope: EventEnvelope) -> str:
        """Stable consumer-inbox key: the outbox row id survives crash-reclaim
        re-publishes; the per-XADD bus uuid would make replays look new."""
        return str(envelope.meta.get("outbox_id") or envelope.id)

    async def _handover_for_missing_ai(self, tenant_id: uuid.UUID, conversation_id: str) -> None:
        """Hand an unanswered conversation to a human when ai.hooks is missing.

        Best-effort and never raising: the message itself is already stored,
        and a handover failure must not turn an auto-reply gap into a worker
        retry storm. The handover is idempotent — one open handover per
        conversation — so a repeated ImportError converges on the same row.
        """
        try:
            conversation_uuid = uuid.UUID(str(conversation_id))
        except (TypeError, ValueError):
            return
        try:
            from app.modules.ai.handover import request_human_takeover

            async with SessionLocal() as session:
                async with session.begin():
                    await bind_tenant(session, tenant_id)
                    await request_human_takeover(
                        session,
                        tenant_id,
                        conversation_id=conversation_uuid,
                        reason="failure",
                        note="ai.hooks not installed — auto-reply unavailable",
                    )
        except Exception:
            logger.exception("ai.hooks handover failed conversation=%s", conversation_id)

    async def _on_received(self, envelope: EventEnvelope) -> None:
        conversation_id = envelope.payload.get("conversation_id")
        logger.info("message.received conversation=%s", conversation_id)
        if not conversation_id:
            # A valid envelope that names no conversation cannot be answered
            # or handed over — but it must not be silently marked done
            # either: it dead-letters as a permanent failure, so the DLQ
            # keeps the bytes for an operator instead of consuming the event
            # invisibly. (The same decision as a non-envelope entry in
            # handle(): a payload that can never name a conversation will not
            # become one on retry.)
            raise PermanentError("message.received without conversation_id")
        tenant_id = envelope.tenant_id
        dedupe_uuid = uuid.UUID(self._dedupe_id(envelope))
        # WHICH message this event carries — see _event_message_id.
        turn_message_id = _event_message_id(envelope)
        claimed = False
        try:
            from app.modules.ai.hooks import maybe_auto_reply
        except ImportError:
            # Narrowed to the import line on purpose: the import runs BEFORE
            # any claim exists, so there is no claim to drop here — the
            # conversation is handed to a human and the event is done. An
            # ImportError from anywhere ELSE in the handler used to be
            # swallowed by this same clause, so unrelated import failures
            # never retried or dead-lettered; they now fall through to the
            # generic handler below. Logged with the traceback: a missing
            # module is a deploy problem, and "not installed" without the
            # cause is not diagnosable.
            logger.exception(
                "ai.hooks not installed — handing conversation %s to a human",
                conversation_id,
            )
            await self._handover_for_missing_ai(tenant_id, conversation_id)
            return
        try:
            # Phase 1: Atomic durable processing claim (§127)
            # Checks for finished or active processing; reclaims stale in_progress claims (>5m);
            # inserts fresh claim. Committed BEFORE external work so crash leaves observable state.
            async with SessionLocal() as session:
                async with session.begin():
                    await bind_tenant(session, tenant_id)
                    existing = (
                        await session.execute(
                            select(ProcessedEvent)
                            .where(
                                ProcessedEvent.consumer_name == self.name,
                                ProcessedEvent.event_id == dedupe_uuid,
                            )
                            .with_for_update()
                        )
                    ).scalar_one_or_none()

                    if existing is not None:
                        if existing.status == "done":
                            logger.info("received.event_already_processed id=%s", envelope.id)
                            return
                        # Reclaim stale in_progress claim if older than 5 minutes
                        stale_cutoff = datetime.now(UTC) - timedelta(minutes=5)
                        if existing.processed_at and existing.processed_at < stale_cutoff:
                            logger.warning("received.reclaiming_stale_claim id=%s", envelope.id)
                            existing.processed_at = func.now()
                            claimed = True
                        else:
                            logger.info("received.event_already_in_progress id=%s", envelope.id)
                            return
                    else:
                        try:
                            session.add(
                                ProcessedEvent(
                                    consumer_name=self.name,
                                    event_id=dedupe_uuid,
                                    status="in_progress",
                                )
                            )
                            await session.flush()
                            claimed = True
                        except IntegrityError:
                            logger.info("received.event_already_claimed id=%s", envelope.id)
                            return

            # Phase 2: Transcribe inbound voice unless the customer-agent's
            # direct Omni audio path is explicitly enabled. That path reads
            # only scanner-cleared attachments in _conversation_context; if a
            # scan is pending, the model gets a safe "please type it" marker
            # rather than egressing unscanned bytes to Whisper or Omni.
            from app.core.config import get_settings

            async with SessionLocal() as session:
                await bind_tenant(session, tenant_id)
                if not get_settings().ai_voice_audio_input:
                    await transcribe_inbound_voice(session, tenant_id, message_id=turn_message_id)

            # Phase 3: AI Auto-reply (runs under conversation_lease internally)
            async with SessionLocal() as session:
                await bind_tenant(session, tenant_id)
                # The HTTP path binds the tenant CONTEXT (identity/deps) for
                # every request; the worker is that path's background
                # equivalent. Without it, anything reading a tenant-scoped
                # SECRET outside this session — DatabaseSecretStore resolves
                # its scope from the context, not the session — fails closed
                # with "no tenant in context" BEFORE the first model call:
                # every real social message dead-whiles the agent entirely.
                from app.core.tenancy import set_current_tenant

                set_current_tenant(tenant_id)
                try:
                    await maybe_auto_reply(
                        session,
                        tenant_id,
                        uuid.UUID(conversation_id),
                        inbound_message_id=turn_message_id,
                    )
                    await session.commit()
                finally:
                    from app.core.tenancy import reset_current_tenant

                    reset_current_tenant()

            # Phase 4: Finalize consumer-inbox ProcessedEvent (§127)
            async with SessionLocal() as session:
                async with session.begin():
                    await bind_tenant(session, tenant_id)
                    await session.execute(
                        update(ProcessedEvent)
                        .where(
                            ProcessedEvent.consumer_name == self.name,
                            ProcessedEvent.event_id == dedupe_uuid,
                        )
                        .values(status="done", processed_at=func.now())
                    )
        except ConversationBusy:
            # Retryable by contract (lease.py): clean up in_progress claim and re-raise
            # so the event is requeued instead of being left locked or marked done.
            if claimed:
                try:
                    async with SessionLocal() as session:
                        async with session.begin():
                            await bind_tenant(session, tenant_id)
                            await session.execute(
                                delete(ProcessedEvent).where(
                                    ProcessedEvent.consumer_name == self.name,
                                    ProcessedEvent.event_id == dedupe_uuid,
                                    ProcessedEvent.status == "in_progress",
                                )
                            )
                except Exception:
                    pass
            raise
        except Exception:
            # On any unhandled error that causes worker to retry:
            # clean up in_progress claim so retry can re-claim.
            if claimed:
                try:
                    async with SessionLocal() as session:
                        async with session.begin():
                            await bind_tenant(session, tenant_id)
                            await session.execute(
                                delete(ProcessedEvent).where(
                                    ProcessedEvent.consumer_name == self.name,
                                    ProcessedEvent.event_id == dedupe_uuid,
                                    ProcessedEvent.status == "in_progress",
                                )
                            )
                except Exception:
                    pass
            raise

    # ------------------------------------------------------- outbound ----

    async def _deliver(self, envelope: EventEnvelope) -> None:
        message_id_raw = envelope.payload.get("message_id")
        if not message_id_raw:
            logger.warning("outbound.event_missing_message_id id=%s", envelope.id)
            return
        message_id = uuid.UUID(str(message_id_raw))
        tenant_id = envelope.tenant_id

        # Phase 1 — claim (§129): QUEUED -> SENDING committed before the
        # provider call, so a crash mid-request leaves an observable
        # in-flight state and a retry dead-letters instead of resending.
        plan = None
        permanent_reason: str | None = None
        async with SessionLocal() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                # §48 — checked BEFORE claiming, so a suspended tenant's message
                # stays QUEUED rather than being sent, and is deferred rather
                # than dead-lettered: it resumes if the tenant is reactivated.
                await defer_unless_tenant_allows(session, tenant_id, "allows_channels")
                try:
                    plan = await self._deliver_one(session, tenant_id, message_id)
                except PermanentError as exc:
                    # The failed/sending status write must SURVIVE: flush it
                    # as part of this commit, dead-letter after the commit.
                    # (Raising inside the tx used to roll the write back,
                    # leaving the message queued forever.)
                    await session.flush()
                    permanent_reason = str(exc)
        if permanent_reason is not None:
            # The message is failed and committed; the event is about to dead-letter. Ring the
            # owner's bell first, so the customer's unanswered question is visible somewhere a
            # person looks. (Phase 3 already notifies a failed SEND; this covers the ones that
            # die before the provider is ever called.)
            await self._notify_phase_one_failure(tenant_id, message_id, permanent_reason)
            raise PermanentError(permanent_reason)
        if plan is None:
            return

        # Phase 2 — the provider call (no transaction held across the hop).
        status, provider_id, error = await self._send(plan)

        # A refusal Meta itself calls temporary (a rate limit) is tried again later instead of
        # failing for good. Only FAILED qualifies: UNKNOWN may already have reached the customer
        # and is never resent. See ``outbound_retry`` for the rules and the codes.
        if status == "failed":
            await self._defer_if_transient(tenant_id, message_id, plan, error)

        # Phase 3 — outcome (§127): the ProcessedEvent consumer-inbox row
        # commits in the SAME transaction as the terminal status, so a
        # replayed event can never apply the effect twice; a replay whose
        # twin already finished dies on the unique constraint inside the
        # savepoint and returns silently.
        async with SessionLocal() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                try:
                    async with session.begin_nested():
                        session.add(
                            ProcessedEvent(
                                consumer_name=self.name,
                                event_id=uuid.UUID(self._dedupe_id(envelope)),
                                status="done",
                            )
                        )
                        await session.flush()
                except IntegrityError:
                    logger.info("outbound.event_already_processed id=%s", envelope.id)
                    return
                await self._apply_outcome(
                    session, tenant_id, message_id, plan, status, provider_id, error
                )

        if status == "failed":
            raise PermanentError(error or "delivery failed")
        if status == "unknown":
            # Retryable on purpose: the runtime retries, but the retry hits
            # the §130 reconciliation guard in _deliver_one and dead-letters
            # — blind resending is forbidden (§129).
            raise RetryableError(error or "unknown delivery outcome")

    async def _defer_if_transient(
        self, tenant_id: uuid.UUID, message_id: uuid.UUID, plan: _SendPlan, error: str | None
    ) -> None:
        """Put a temporarily refused message back in the queue and defer the event, or return.

        Returning means "not retryable, carry on to the normal FAILED outcome". Raising
        ``DeferredError`` re-stages the event after a delay without spending the retry budget.

        No ``ProcessedEvent`` is written for a deferred attempt: that row means "the effect
        happened", and the consumer inbox would otherwise swallow the retry (the redelivered event
        keeps the same outbox id on purpose) and leave the message queued for ever. The refusal
        itself is still recorded as a ``DeliveryAttempt``, which is also what counts the budget.
        """
        if not is_transient_refusal(error):
            return
        async with SessionLocal() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                refused = (
                    await session.execute(
                        select(func.count())
                        .select_from(DeliveryAttempt)
                        .where(
                            DeliveryAttempt.tenant_id == tenant_id,
                            DeliveryAttempt.message_id == message_id,
                            DeliveryAttempt.outcome == "failed",
                        )
                    )
                ).scalar_one()
                delay = next_retry_delay(int(refused) + 1)
                if delay is None:
                    return  # the budget is spent: let it fail, and tell the owner, as before
                message = (
                    await session.execute(
                        select(Message).where(
                            Message.tenant_id == tenant_id, Message.id == message_id
                        )
                    )
                ).scalar_one_or_none()
                if message is None or message.status != "sending":
                    return
                message.status = "queued"
                message.error = f"retrying in {delay}s: {error}"[:500]
                session.add(
                    DeliveryAttempt(
                        tenant_id=tenant_id,
                        message_id=message_id,
                        provider=plan.adapter.name,
                        outcome="failed",
                        request_payload={
                            "customer_ref": plan.outbound.customer_ref,
                            "template_name": plan.outbound.template_name,
                            "has_media": bool(plan.outbound.media_url),
                            "will_retry_in_seconds": delay,
                        },
                        error=error,
                    )
                )
        raise DeferredError(
            f"transient provider refusal, retrying in {delay}s", delay_seconds=delay
        )

    async def _deliver_one(
        self, session, tenant_id: uuid.UUID, message_id: uuid.UUID
    ) -> _SendPlan | None:
        """Phase 1: guards + claim. Returns the send plan, or None to skip.

        Raises PermanentError for states that must dead-letter immediately:
        reconciliation-required (§130) and structurally undeliverable messages.
        """
        message = (
            await session.execute(
                select(Message).where(Message.tenant_id == tenant_id, Message.id == message_id)
            )
        ).scalar_one_or_none()
        if message is None:
            return None
        # §130 reconciliation guards: a previous attempt ended in a state
        # whose provider outcome is unobservable — never resend; dead-letter
        # for manual reconciliation (delivery webhooks may still flip the
        # message status afterwards).
        if message.status in ("unknown", "sending"):
            reason = _UNKNOWN_REASON if message.status == "unknown" else _STUCK_SENDING_REASON
            logger.warning(
                "outbound.requires_reconciliation id=%s status=%s",
                message.id,
                message.status,
            )
            raise PermanentError(reason)
        # Idempotent re-delivery guard: never resend something already in
        # flight or delivered (dedupe on republish/replay).
        if message.status != "queued":
            logger.info("outbound.skip_not_queued id=%s status=%s", message.id, message.status)
            return None

        conversation = (
            await session.execute(
                select(Conversation).where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.id == message.conversation_id,
                )
            )
        ).scalar_one()

        # A retry re-queues the message, but the conversation can be closed
        # before the worker picks it up — retry_failed_message's claim is
        # atomic with the close, and this is the same guard at SEND time, so
        # a closed conversation never sends. Failed, not skipped: the row
        # must say why it will never go out.
        if conversation.status == "closed":
            message.status = "failed"
            message.error = "conversation is closed"
            raise PermanentError("conversation is closed")

        # §30: re-evaluate the channel policy at SEND time, not only when the
        # message was created. A reply queued during a backlog can easily be
        # delivered after the 24h window has closed, and the provider would
        # reject it silently — the sender would never know the customer was not
        # reached.
        # The re-check must judge the SAME send the composer judged: without
        # sender_type a person's human-agent-window reply (day 2-7) was
        # accepted at compose and failed here, and without the template's
        # own language a non-Arabic template was checked against "ar".
        decision = await MessagingPolicyService.evaluate_for_conversation(
            session,
            tenant_id,
            conversation,
            template_name=message.template_name,
            language=template_language(message.template_vars),
            sender_type=message.sender_type,
        )
        if not decision.allowed:
            message.status = "failed"
            message.error = f"blocked by messaging policy: {decision.reason}"
            raise PermanentError(decision.reason)

        # §32 re-check at SEND time: consent was evaluated when the
        # message was queued, but a STOP / revocation can land while it
        # waits (backlog, retry, scheduled campaign). A queued marketing
        # send — stamped purpose=marketing, or a template whose CURRENT
        # category is MARKETING/unreadable (Meta reclassifies templates)
        # — must still be consented at the moment it leaves, or it fails
        # here instead of reaching someone who opted out.
        is_marketing = (message.payload or {}).get("purpose") == "marketing"
        if message.template_name and not is_marketing:
            from app.modules.conversations.service import (
                template_category,
                template_needs_marketing_consent,
            )

            category = await template_category(
                session, tenant_id, message.template_name, message.template_vars
            )
            is_marketing = template_needs_marketing_consent(category)
        if is_marketing:
            from app.core.consent import MARKETING_PURPOSE, evaluate_outbound_consent

            consent = await evaluate_outbound_consent(
                session,
                tenant_id,
                customer_id=conversation.customer_id,
                channel=conversation.channel,
                purpose=MARKETING_PURPOSE,
            )
            if not consent.allowed:
                message.status = "failed"
                message.error = f"blocked by marketing consent: {consent.reason}"
                raise PermanentError(consent.reason)

        identity = (
            await session.execute(
                select(CustomerIdentity).where(
                    CustomerIdentity.tenant_id == tenant_id,
                    CustomerIdentity.customer_id == conversation.customer_id,
                    CustomerIdentity.channel == conversation.channel,
                )
            )
        ).scalar_one_or_none()
        if identity is None:
            message.status = "failed"
            message.error = "no channel identity for customer"
            raise PermanentError("no channel identity for customer")

        integration = (
            await session.execute(
                select(Integration).where(
                    Integration.tenant_id == tenant_id,
                    Integration.provider == conversation.channel,
                    Integration.kind == "channel",
                )
            )
        ).scalar_one_or_none()

        # A channel that is not connected must not send. Meta's PARTNER_REMOVED (the merchant took
        # our app off their account) and the owner's own disconnect both land here: without this
        # gate the message went to the provider anyway, so a dead channel kept "answering" people
        # who could never receive it, and the inbox showed no reason.
        if integration is not None and integration.status not in ("active", "connected"):
            message.status = "failed"
            message.error = f"channel {integration.status}"
            raise PermanentError(f"channel not connected: {integration.status}")

        adapter = get_adapter(conversation.channel)
        if adapter is None:
            message.status = "failed"
            message.error = f"channel not configured: {conversation.channel}"
            raise PermanentError(f"channel not configured: {conversation.channel}")

        # Claim: ATOMIC conditional update — two concurrent deliveries of the
        # same event (at-least-once redelivery / duplicate republish) can no
        # longer both pass a read-then-write guard and double-send.
        claim = await session.execute(
            sa_update(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.id == message.id,
                Message.status == "queued",
            )
            .values(status="sending")
        )
        if claim.rowcount == 0:
            logger.info("outbound.claim_lost id=%s — another worker claimed it", message.id)
            return None
        await session.flush()
        # §68: integration credentials are encrypted at rest — decrypt lazily,
        # only after the claim is won (a lost claim must not audit a read).
        # The decryption writes ONE "integration.credentials.read" audit row
        # per integration per event.
        credentials_config: dict = {}
        if integration is not None:
            from app.modules.platform.service import IntegrationCredentialsService

            credentials_config = dict(integration.config or {})
            decrypted = await IntegrationCredentialsService.decrypt(session, integration)
            credentials_config.update(decrypted)
        # A staff reply that quotes a message: hand the provider the quoted
        # message's own id. Scoped to this tenant AND conversation, so a stale or
        # forged reference can never quote another customer's message.
        reply_to_provider_id: str | None = None
        if message.reply_to_message_id is not None:
            reply_to_provider_id = (
                await session.execute(
                    select(Message.channel_message_id).where(
                        Message.tenant_id == tenant_id,
                        Message.conversation_id == conversation.id,
                        Message.id == message.reply_to_message_id,
                    )
                )
            ).scalar_one_or_none()
        if message.content_type == "reaction" and not reply_to_provider_id:
            # Without its target a reaction would go out as a plain text message
            # holding just an emoji. Fail it instead.
            message.status = "failed"
            message.error = "reaction target is not available"
            raise PermanentError("reaction target is not available")
        media_url = message.media_url
        media_meta: dict = {}
        if media_url and media_url.startswith("s3://"):
            # A file an agent uploaded: the row holds our object key (a signed
            # link would expire), so a fresh link is made now for the provider
            # to download from, and its kind and name are passed along.
            from app.modules.conversations.outbound_media_service import OutboundMediaService

            media_meta = uploaded_media_meta(message.media_type, message.provider_metadata)
            try:
                if conversation.channel == "whatsapp":
                    # WhatsApp gets the BYTES: the adapter uploads them through
                    # Graph media upload and sends by id, so delivery never
                    # depends on Meta fetching our signed link in time.
                    from app.core.storage import get_storage

                    fetched = await get_storage().read_object(media_url[len("s3://") :])
                    # The attachment row holds the mime the upload was
                    # validated as; storage may only know octet-stream.
                    attachment_mime = (
                        await session.execute(
                            select(Attachment.mime_type).where(
                                Attachment.tenant_id == tenant_id,
                                Attachment.message_id == message.id,
                            )
                        )
                    ).scalar_one_or_none()
                    media_meta = {
                        **media_meta,
                        "media_bytes": fetched.data,
                        "media_mime": attachment_mime
                        or fetched.content_type
                        or "application/octet-stream",
                    }
                else:
                    media_url = OutboundMediaService.link_for_provider(media_url[len("s3://") :])
            except Exception as exc:  # noqa: BLE001
                message.status = "failed"
                message.error = "the uploaded file could not be read from storage"
                raise PermanentError("uploaded file unavailable") from exc
        return _SendPlan(
            adapter=adapter,
            credentials=ProviderCredentials(config=credentials_config),
            outbound=OutboundMessage(
                tenant_id=tenant_id,
                conversation_id=conversation.id,
                message_id=message.id,
                customer_ref=identity.external_id,
                body=message.body,
                media_url=media_url,
                # §31: previously never passed, so an approved template could
                # not actually be delivered even when one was required.
                template_name=message.template_name,
                template_vars=message.template_vars or {},
                meta={
                    **outbound_meta(
                        message, media_meta=media_meta, reply_to_provider_id=reply_to_provider_id
                    ),
                    **whatsapp_bsuid_meta(conversation.channel, identity),
                },
            ),
            set_channel_message_id=conversation.channel != "webchat",
        )

    async def _send(self, plan: _SendPlan) -> tuple[str, str | None, str | None]:
        """Phase 2: call the adapter; classify, never propagate blindly.

        Returns (status, provider_id, error).
        """
        try:
            provider_id = await plan.adapter.send(plan.credentials, plan.outbound)
        except Exception as exc:  # noqa: BLE001 — classified below
            logger.exception("outbound.send_failed message=%s", plan.outbound.message_id)
            failure = getattr(exc, "failure", None)
            plan.needs_reconnect = getattr(failure, "kind", None) == "reconnect"
            return _classify_send_failure(exc), None, str(exc)[:500]
        return "sent", provider_id, None

    async def _apply_outcome(
        self,
        session,
        tenant_id: uuid.UUID,
        message_id: uuid.UUID,
        plan: _SendPlan,
        status: str,
        provider_id: str | None,
        error: str | None,
    ) -> None:
        """Phase 3: terminal status, committed atomically with ProcessedEvent."""
        message = (
            await session.execute(
                select(Message).where(Message.tenant_id == tenant_id, Message.id == message_id)
            )
        ).scalar_one_or_none()
        if message is None:
            return
        message.status = status
        message.error = error
        if status == "sent" and plan.set_channel_message_id:
            # Never store an empty provider id: it is not an identity, and
            # the second one collides on uq_messages_tenant_channel_message_id
            # (a reaction legitimately returns no new id).
            if message.channel_message_id is None and provider_id:
                message.channel_message_id = provider_id
        # §130: one DeliveryAttempt row per provider send attempt, committed in
        # the SAME transaction as the status flip — the audit cannot exist
        # without its outcome. The provider's id for this event is the message
        # id the adapter returned (provider_timestamp stays NULL here: only a
        # later delivery receipt knows when the provider saw the message).
        session.add(
            DeliveryAttempt(
                tenant_id=tenant_id,
                message_id=message.id,
                provider=plan.adapter.name,
                # column contract: sending | sent | unknown | failed
                outcome=status,
                request_payload={
                    "customer_ref": plan.outbound.customer_ref,
                    "template_name": plan.outbound.template_name,
                    "has_media": bool(plan.outbound.media_url),
                },
                provider_event_id=provider_id,
                error=error,
            )
        )
        if status == "sent":
            # §53/§171: canonical usage event, recorded in the SAME transaction
            # as the SENT status flip — a replayed send skips this phase via the
            # ProcessedEvent marker, so no double metering.
            from decimal import Decimal

            from app.modules.billing.service import BillingService

            await BillingService.record_usage(
                session, tenant_id, feature="messages_outbound", quantity=Decimal("1")
            )
        elif status in ("failed", "unknown"):
            if plan.needs_reconnect:
                await self._flag_channel_for_reconnect(session, tenant_id, message)
            # Both terminal failures dead-letter the event for MANUAL
            # reconciliation (§130) — and until now that was the whole story:
            # the row said "failed", nobody was told, and a customer who had
            # asked a question waited forever for an answer that had already
            # been written. A notification in the SAME transaction as the
            # status flip is what makes the dead letter visible — the same
            # shape the handover's bell uses, so the owner can go reconcile.
            await self._notify_delivery_failed(
                session, tenant_id, message=message, status=status, error=error
            )
        await session.flush()

    async def _notify_delivery_failed(
        self,
        session,
        tenant_id: uuid.UUID,
        *,
        message,
        status: str,
        error: str | None,
    ) -> None:
        """Ring the owner's bell when an outbound message dies in the queue.

        Owner lookup via SQL rather than `identity.models` — the same import-
        cycle shape handover.py uses. One bell per message, deduped: an
        `unknown` outcome that later flips on a delivery webhook must not
        double-notify, and a replayed event skips this phase entirely via the
        ProcessedEvent marker anyway.
        """
        if status not in ("failed", "unknown"):
            return

        try:
            # Savepoint: a DB error in the bell must not abort the worker
            # transaction that records the delivery outcome itself.
            async with session.begin_nested():
                await self._notify_delivery_failed_inner(
                    session, tenant_id, message=message, status=status, error=error
                )
        except Exception:  # noqa: BLE001 — a bell is best-effort by contract
            logger.warning(
                "outbound.delivery_failed_notification_failed message=%s",
                message.id,
                exc_info=True,
            )

    async def _notify_delivery_failed_inner(
        self,
        session,
        tenant_id: uuid.UUID,
        *,
        message,
        status: str,
        error: str | None,
    ) -> None:
        from sqlalchemy import text as sa_text

        from app.modules.notifications.service import NotificationService

        owner_ids = (
            (
                await session.execute(
                    sa_text(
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
                kind="delivery_failed",
                title="Message delivery failed",
                title_ar="تعذّر إرسال رسالة إلى عميل",
                body=(
                    f"An outbound message to a customer could not be delivered "
                    f"(outcome: {status}). The customer is still waiting for a "
                    f"reply — the message needs manual reconciliation."
                ),
                body_ar=(
                    "تعذّر إرسال رسالة إلى عميل"
                    + ("، ومش متأكدين وصلت ولا لأ." if status == "unknown" else ".")
                    + " العميل ما زال بانتظار الرد — "
                    "افتح المحادثة وأعد إرسال الرسالة يدوياً."
                ),
                payload={
                    "message_id": str(message.id),
                    "conversation_id": str(message.conversation_id),
                    "outcome": status,
                    "error": error,
                },
                dedup_key=f"delivery_failed:{message.id}",
            )

    async def _notify_phase_one_failure(
        self, tenant_id: uuid.UUID, message_id: uuid.UUID, reason: str
    ) -> None:
        """Ring the owner's bell for a message that died BEFORE the provider call.

        A PermanentError raised while the message is being prepared (a reaction without its
        target, an uploaded file the bucket will not read, a channel with no adapter) marks the
        message failed and dead-letters the event — and that was the whole story: the customer
        had asked something, the reply was never sent, and nobody was told. Same bell shape and
        same dedup key as a failed send, so a retry of this event cannot ring it twice.

        Best-effort by contract: the failure is already committed, and a bell that cannot be
        written must not replace the real error with its own.
        """
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await bind_tenant(session, tenant_id)
                    message = (
                        await session.execute(
                            select(Message).where(
                                Message.tenant_id == tenant_id, Message.id == message_id
                            )
                        )
                    ).scalar_one_or_none()
                    if message is None:
                        return
                    await self._notify_delivery_failed(
                        session, tenant_id, message=message, status="failed", error=reason
                    )
        except Exception:  # noqa: BLE001 — a bell is best-effort by contract
            logger.warning(
                "outbound.phase_one_notification_failed message=%s",
                message_id,
                exc_info=True,
            )

    async def _flag_channel_for_reconnect(self, session, tenant_id: uuid.UUID, message) -> None:
        """The provider refused our token: show the channel as needing a reconnect.

        Until now a dead Instagram token (error 190) only failed each message, and the channel
        kept reporting itself as active, so nobody was told to reconnect. Only a live channel is
        demoted (the same step the verify route takes); one already in another state is left
        alone. This is a signal: if it cannot be recorded, the failed message is still recorded.
        """
        conversation = (
            await session.execute(
                select(Conversation).where(
                    Conversation.tenant_id == tenant_id, Conversation.id == message.conversation_id
                )
            )
        ).scalar_one_or_none()
        if conversation is None:
            return
        integration = (
            await session.execute(
                select(Integration).where(
                    Integration.tenant_id == tenant_id,
                    Integration.provider == conversation.channel,
                    Integration.kind == "channel",
                )
            )
        ).scalar_one_or_none()
        if integration is None or integration.status not in ("active", "connected"):
            return
        integration.status = "reauth_required"
        config = dict(integration.config or {})
        connection = dict(config.get("_connection") or {})
        connection["failure"] = "token_rejected"
        config["_connection"] = connection
        integration.config = config
        logger.warning(
            "outbound.channel_needs_reconnect tenant=%s provider=%s",
            tenant_id,
            conversation.channel,
        )


def _classify_send_failure(exc: Exception) -> str:
    """Map a provider call failure to UNKNOWN (result unknown) or FAILED
    (definitive rejection). Timeouts/connection errors mid-request are
    UNKNOWN — the request may have reached the provider. A definitive HTTP
    status rejection is FAILED — the provider answered and refused."""
    from httpx import HTTPError, HTTPStatusError, TimeoutException

    if isinstance(exc, TimeoutException):
        return "unknown"
    if isinstance(exc, HTTPStatusError):
        # HTTPStatusError subclasses HTTPError — check it FIRST, else a
        # definitive 4xx/5xx dead-letters as "unknown" needing reconciliation.
        return "failed"
    if isinstance(exc, HTTPError):
        return "unknown"
    text = str(exc).lower()
    if any(marker in text for marker in ("timeout", "timed out", "connection", "unreachable")):
        return "unknown"
    return "failed"
