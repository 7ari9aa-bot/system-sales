"""CONVERSATIONS service — the conversation/message core.

Durable ingest rule: the message row is written FIRST; the outbox/stream entry
is a trigger. Duplicate channel_message_id → return the existing row (idempotent
ingest at the service level as well as the DB unique constraint).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.consent import (
    MARKETING_PURPOSE,
    evaluate_outbound_consent,
    record_customer_consent_signal,
)
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.guardrails import AI_SENDER_TYPES, default_guardrail
from app.modules.conversations.media import MediaService, MediaStorage, is_safe_media_url
from app.modules.conversations.models import (
    CONVERSATION_STATUSES,
    Assignment,
    Attachment,
    Conversation,
    Message,
    normalize_conversation_status,
)
from app.modules.conversations.policy import (
    AD_WINDOW_PREFIX,
    MessagingPolicyService,
    OutboundBlockedError,
    ad_window_state,
    template_language,
)

logger = logging.getLogger(__name__)

#: HAMED 2026-12-25: his test shop carries seeded demo conversations
#: (marker in every seeded message payload). On those conversations ALL
#: sending restrictions are lifted by his order: messages store locally
#: as sent, no provider delivery, no messaging-window policy. Scoped by
#: the seed marker itself, so no other account/conversation is affected
#: and removing the seed restores every restriction.
DEMO_SEED_MARKER = "fihrist-demo-2026-12-25"

#: Template categories that are transactional by Meta's own definition.
#: Anything else — MARKETING, or a category we cannot read (template row
#: missing / category NULL, e.g. Meta reclassified it and sync has not
#: landed) — is marketing for consent purposes: fail closed, never open.
TRANSACTIONAL_TEMPLATE_CATEGORIES = frozenset({"UTILITY", "AUTHENTICATION"})


async def template_category(session, tenant_id, template_name, template_vars) -> str | None:
    """The stored category of the exact template+language being sent."""
    from app.modules.conversations.models import MessageTemplate

    return (
        await session.execute(
            select(MessageTemplate.category).where(
                MessageTemplate.tenant_id == tenant_id,
                MessageTemplate.name == template_name,
                MessageTemplate.language == template_language(template_vars),
            )
        )
    ).scalar_one_or_none()


def template_needs_marketing_consent(category: str | None) -> bool:
    return (category or "").strip().upper() not in TRANSACTIONAL_TEMPLATE_CATEGORIES


def _customer_service():
    """The customers module's service — one import site for the whole file
    (the module-boundary ratchet counts sites, and this file needs it in
    three places)."""
    from app.modules.customers.service import CustomerService

    return CustomerService


class ConversationService:
    @staticmethod
    async def is_demo_seeded_conversation(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> bool:
        found = (
            await session.execute(
                select(Message.id)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation_id,
                    Message.payload["demo_seed"].astext == DEMO_SEED_MARKER,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return found is not None

    @staticmethod
    async def get_or_create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        channel: str,
        allow_archived: bool = False,
    ) -> Conversation:
        # Customer row FOR SHARE first (resolving a merge redirect): a
        # conversation created while its customer merges either exists
        # before the merge snapshot (and is remapped/folded) or is created
        # for the survivor after it — never on the tombstone.
        # ``allow_archived`` only for the existing-thread resolver below:
        # a fresh conversation for an archived customer is refused.
        customer_id = (
            await _customer_service().lock_live_customer(
                session, tenant_id, customer_id, allow_archived=allow_archived
            )
        ).id
        conversation = (
            await session.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.customer_id == customer_id,
                    Conversation.channel == channel,
                    Conversation.status != "closed",
                )
                .order_by(Conversation.last_message_at.desc().nullslast())
                .limit(1)
            )
        ).scalar_one_or_none()
        if conversation is None:
            conversation = Conversation(
                tenant_id=tenant_id, customer_id=customer_id, channel=channel
            )
            session.add(conversation)
            await session.flush()
        return conversation

    @staticmethod
    async def find_webchat_conversation(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        session_key: str,
    ) -> Conversation | None:
        """Find the active webchat conversation for a visitor session key."""
        customer = await _customer_service().find_by_identity(
            session, tenant_id, "webchat", session_key
        )
        if customer is None:
            return None
        return (
            await session.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.customer_id == customer.id,
                    Conversation.channel == "webchat",
                )
                .order_by(Conversation.last_message_at.desc().nullslast())
                .limit(1)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def find_message(
        session: AsyncSession, tenant_id: uuid.UUID, message_id: uuid.UUID
    ) -> Message | None:
        """One message by id, or None. The read-only lookup callers need when an
        event names the message it carried.

        Deliberately does NOT scope by conversation: the caller owns that policy,
        because "is this message part of the conversation I am answering?" is the
        caller's question to answer, not this method's to assume.
        """
        return (
            await session.execute(
                select(Message).where(
                    Message.tenant_id == tenant_id,
                    Message.id == message_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def find_ai_reply(
        session: AsyncSession, tenant_id: uuid.UUID, inbound_message_id: uuid.UUID
    ) -> Message | None:
        """The AI outbound message already threaded to this inbound, or None.

        The duplicate-answer check reads THIS, not "any recent outbound": a
        human agent replying in parallel must not suppress the AI, and the AI
        must not suppress a human. Only ``sender_type='ai'`` rows threaded via
        ``reply_to_message_id`` count as "already answered".
        """
        return (
            await session.execute(
                select(Message)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.reply_to_message_id == inbound_message_id,
                    Message.direction == "outbound",
                    Message.sender_type == "ai",
                )
                .order_by(Message.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation:
        conversation = (
            await session.execute(
                select(Conversation).where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.id == conversation_id,
                )
            )
        ).scalar_one_or_none()
        if conversation is None:
            raise NotFoundError("المحادثة غير موجودة")
        return conversation

    @staticmethod
    async def resolve_conversation_for_read(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation:
        """The conversation a READ belongs to, following a fold pointer.

        No locks, no customer check, and above all no creation: a GET
        must never mint a conversation (the write resolver's
        ``get_or_create`` fallback did exactly that), and reading the
        notes/messages of a thread whose customer was archived is the
        inbox's normal state, not a 404. Where the fold pointer is
        absent the row itself is where its history lives, so it is
        returned as it stands.
        """
        seen: set[uuid.UUID] = set()
        current_id = conversation_id
        while True:
            if current_id in seen:
                raise ConflictError("المحادثة تشير إلى نفسها عبر الدمج؛ راجع المحادثتين")
            seen.add(current_id)
            conversation = (
                await session.execute(
                    select(Conversation).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.id == current_id,
                    )
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise NotFoundError("المحادثة غير موجودة")
            if conversation.merged_into_conversation_id is None:
                return conversation
            current_id = conversation.merged_into_conversation_id

    @staticmethod
    async def resolve_live_conversation(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Conversation:
        """The conversation a new message/note belongs to, merge-proof.

        Lock order is customer (FOR SHARE, following a merge redirect)
        then conversation: a merge holds both customer rows
        FOR UPDATE and folds open conversations under their row locks, so
        a door racing it blocks, then re-reads — and follows
        ``merged_into_conversation_id`` to the survivor conversation the
        history moved to, instead of writing onto the closed folded row
        where nobody would see it. ``populate_existing`` is load-bearing:
        without it the lock waits for the merge and hands back the stale
        pre-merge copy.

        ``for_update`` is for doors that UPDATE the conversation row
        (``add_message`` stamps last_message_at/unread): under FOR SHARE
        two concurrent messages on one conversation each held SHARE and
        deadlocked upgrading to write. A note creates a child row and
        never touches the conversation, so it keeps SHARE.

        An archived customer does not refuse here: archiving never
        closed the thread and the inbox still offers reply/notes on it,
        exactly as before this resolver existed. A merged-away customer
        still redirects to the survivor.
        """
        seen: set[uuid.UUID] = set()
        current_id = conversation_id
        while True:
            if current_id in seen:
                raise ConflictError("المحادثة تشير إلى نفسها عبر الدمج؛ راجع المحادثتين")
            seen.add(current_id)
            probe = (
                await session.execute(
                    select(Conversation.customer_id, Conversation.channel).where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.id == current_id,
                    )
                )
            ).one_or_none()
            if probe is None:
                raise NotFoundError("المحادثة غير موجودة")
            live_customer = await _customer_service().lock_live_customer(
                session, tenant_id, probe.customer_id, allow_archived=True
            )
            conversation = (
                await session.execute(
                    select(Conversation)
                    .where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.id == current_id,
                    )
                    .with_for_update(read=not for_update)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise NotFoundError("المحادثة غير موجودة")
            if conversation.merged_into_conversation_id is not None:
                current_id = conversation.merged_into_conversation_id
                continue
            if conversation.customer_id != live_customer.id:
                # The customer merged away and this row was not remapped
                # (created after the snapshot by a legacy producer, or a
                # closed row the fold never touched): the live thread for
                # this person on this channel is the survivor's.
                live = await ConversationService.get_or_create(
                    session,
                    tenant_id,
                    customer_id=live_customer.id,
                    channel=conversation.channel,
                    allow_archived=True,
                )
                if for_update:
                    # get_or_create returns the row unlocked; the caller
                    # is about to update it, so take the same lock (and
                    # fresh copy) the main path above holds.
                    live = (
                        await session.execute(
                            select(Conversation)
                            .where(
                                Conversation.tenant_id == tenant_id,
                                Conversation.id == live.id,
                            )
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        )
                    ).scalar_one()
                return live
            return conversation

    @staticmethod
    async def add_message(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID,
        direction: str,
        sender_type: str,
        body: str | None = None,
        media_url: str | None = None,
        media_type: str | None = None,
        channel_message_id: str | None = None,
        sender_user_id: uuid.UUID | None = None,
        payload: dict | None = None,
        content_type: str = "text",
        reply_to_message_id: uuid.UUID | None = None,
        provider_metadata: dict | None = None,
        template_name: str | None = None,
        template_vars: dict | None = None,
        media_storage: MediaStorage | None = None,
        inbound_media_bytes: tuple[bytes, str | None] | None = None,
    ) -> Message:
        # FOR UPDATE: this method stamps last_message_at/unread_count on
        # the row below; resolving under FOR SHARE deadlocked two
        # concurrent messages on the lock upgrade.
        conversation = await ConversationService.resolve_live_conversation(
            session, tenant_id, conversation_id, for_update=True
        )
        conversation_id = conversation.id
        # F22: a stored media URL is sender-controlled, and the inbox renders
        # it as <img>/<video>/<a>. Drop anything that is not an https: URL
        # (provider media, the app's own signed URLs) or an internal s3: URL
        # (outbound staff media, resolved by the send worker — it never
        # reaches the browser). Dropping, not refusing: a webhook that
        # carries a hostile URL must not fail the whole ingest, and a message
        # left with neither body nor media still fails the check below.
        if media_url is not None and not is_safe_media_url(media_url):
            logger.warning(
                "conversations.unsafe_media_url_dropped conversation=%s scheme=%s",
                conversation_id,
                (media_url.split(":", 1)[0] if ":" in media_url else "?")[:16],
            )
            media_url = None
        if not body and not media_url and not template_name and not inbound_media_bytes:
            raise ValidationError("message needs body, media or a template")

        # §173: AI-authored content is checked HERE, at the boundary that
        # actually inserts an outbound message — not only inside AgentRunner.
        #
        # The runner evaluates the FULL chain (it has the run's tool results for
        # the factual constraint). This boundary applies the content-only checks
        # (validity, PII leakage, injection echo), which is what can be judged
        # without a run. Without this, any future producer that is not the runner
        # — a send tool, an AI campaign, a journey step — would bypass the
        # guardrail entirely simply by inserting a message directly.
        if direction == "outbound" and sender_type in AI_SENDER_TYPES and body:
            verdict = default_guardrail().evaluate(body, {})
            if verdict.decision != "allow":
                raise OutboundBlockedError(
                    f"AI output blocked by guardrail: {verdict.reason}",
                    details={
                        "conversation_id": str(conversation_id),
                        "guardrail_decision": verdict.decision,
                        "guardrail_reason": verdict.reason,
                        "guardrail_checks": verdict.checks,
                    },
                )

        # §30-31: EVERY outbound producer (human composer, AI auto-reply,
        # automation, journeys, campaigns) funnels through here, so this is the
        # only place the channel policy has to be enforced. Outside the
        # customer-service window an approved template is mandatory — without
        # this the provider silently rejects the send and the agent believes
        # the customer was answered.
        decision = None
        demo_local = (
            direction == "outbound"
            and await ConversationService.is_demo_seeded_conversation(
                session, tenant_id, conversation_id
            )
        )
        # History imported from the provider (Conversations API backfill) was ALREADY sent,
        # days ago, outside this system. It is not a send: the window policy must not refuse
        # it, and it must never sit in `queued` where the send worker would deliver it again.
        backfilled = bool((provider_metadata or {}).get("backfilled"))
        if direction == "outbound" and not demo_local and not backfilled:
            decision = await MessagingPolicyService.evaluate_for_conversation(
                session,
                tenant_id,
                conversation,
                template_name=template_name,
                # The language the adapter will really send. Checking another one would approve
                # (or block) the wrong template: Meta reviews every language on its own.
                language=template_language(template_vars),
                sender_type=sender_type,
            )
            if not decision.allowed:
                raise OutboundBlockedError(
                    decision.reason,
                    details={
                        "conversation_id": str(conversation_id),
                        "channel": conversation.channel,
                        "requires_template": decision.requires_template,
                        "window_expires_at": (
                            decision.window_expires_at.isoformat()
                            if decision.window_expires_at
                            else None
                        ),
                    },
                )

        # §32: consent is per (customer, channel, purpose) and append-only.
        # Free-form text on this path is transactional by construction, but a
        # TEMPLATE carries Meta's own category: a MARKETING template sent
        # from the inbox composer is a promotional send whatever door it
        # came through, and it used to bypass the consent gate entirely
        # (only campaigns/journeys were gated). So the category decides:
        # UTILITY/AUTHENTICATION pass; MARKETING — and any category we
        # cannot read — must pass the same marketing-consent gate as
        # `add_promotional_message`, inside or outside the 24h window.
        # The verdict is stamped on the row so the send worker can
        # re-check it at delivery time (a STOP can land while queued).
        resolved_template_category: str | None = None
        marketing_template = False
        if direction == "outbound" and template_name and not demo_local and not backfilled:
            resolved_template_category = await template_category(
                session, tenant_id, template_name, template_vars
            )
            marketing_template = template_needs_marketing_consent(resolved_template_category)
            if marketing_template:
                consent = await evaluate_outbound_consent(
                    session,
                    tenant_id,
                    customer_id=conversation.customer_id,
                    channel=conversation.channel,
                    purpose=MARKETING_PURPOSE,
                )
                if not consent.allowed:
                    raise OutboundBlockedError(
                        consent.reason,
                        details={
                            "conversation_id": str(conversation_id),
                            "customer_id": str(conversation.customer_id),
                            "channel": consent.channel,
                            "purpose": consent.purpose,
                            "template_name": template_name,
                            "template_category": resolved_template_category,
                        },
                    )

        if channel_message_id is not None:
            existing = (
                await session.execute(
                    select(Message).where(
                        Message.tenant_id == tenant_id,
                        Message.channel_message_id == channel_message_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None and existing.conversation_id == conversation_id:
                return existing  # idempotent ingest
            if existing is not None:
                # Same provider id, DIFFERENT conversation: the id was only
                # unique within its chat/visitor (legacy un-namespaced
                # Telegram/webchat ids). Returning the other customer's
                # message would drop this one and leak across threads;
                # storing the id would violate the tenant unique index.
                # Keep the message, drop the colliding id.
                logger.warning(
                    "conversations.channel_message_id_collision conversation=%s other=%s",
                    conversation_id,
                    existing.conversation_id,
                )
                channel_message_id = None

        message = Message(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            direction=direction,
            sender_type=sender_type,
            sender_user_id=sender_user_id,
            body=body,
            media_url=media_url,
            media_type=media_type,
            channel_message_id=channel_message_id,
            # Source of truth for "which platform sent this message" — stamped
            # SERVER-SIDE from the conversation, so no caller can claim a
            # channel the message did not arrive on. Per-message channel
            # analytics (which platform is most interactive) read this column.
            channel=conversation.channel,
            payload={
                **(payload or {}),
                **({"demo_seed": DEMO_SEED_MARKER} if demo_local else {}),
                **({"purpose": MARKETING_PURPOSE} if marketing_template else {}),
            },
            # §155 canonical columns.
            content_type=content_type,
            reply_to_message_id=reply_to_message_id,
            provider_metadata={
                **(provider_metadata or {}),
                # The send is legal only because a person wrote it inside the longer window,
                # so the worker must tag it HUMAN_AGENT or the provider will refuse it.
                **({"human_agent": True} if decision is not None and decision.human_agent else {}),
                **({"demo_local": True, "demo_seed": DEMO_SEED_MARKER} if demo_local else {}),
                **(
                    {"template_category": resolved_template_category}
                    if template_name and not demo_local and not backfilled
                    else {}
                ),
            },
            template_name=template_name,
            template_vars=template_vars or {},
            status=(
                "received"
                if direction == "inbound"
                else ("sent" if demo_local or backfilled else "queued")
            ),
        )
        session.add(message)
        now = datetime.now(UTC)
        conversation.last_message_at = now
        if direction == "inbound":
            # §30: the window anchor. Only INBOUND moves it — last_message_at
            # also moves on outbound and would keep the window open forever.
            conversation.last_customer_message_at = now
            conversation.unread_count += 1
            if (provider_metadata or {}).get("from_ad"):
                # The customer arrived from a Click-to-Messenger / Click-to-Direct ad: Meta keeps
                # the standard window open for 7 days from this message.
                conversation.messaging_policy_state = ad_window_state(now)
        elif decision is not None:
            # Record the standing so the UI and the policy engine agree. An ad marker is kept:
            # overwriting it would drop the longer window the ad opened.
            if not str(conversation.messaging_policy_state or "").startswith(AD_WINDOW_PREFIX):
                conversation.messaging_policy_state = (
                    "template_only" if decision.requires_template else "open"
                )
        # §46: an agent or AI reply satisfies the first-response SLA. A no-op
        # when no SLA is running, and only for real replies — a system message
        # must not stop the clock.
        if direction == "outbound" and sender_type in ("agent", "ai") and not backfilled:
            from app.modules.operations.sla import SlaService

            await SlaService.mark_met(session, tenant_id, conversation_id=conversation_id)
        await session.flush()
        # §32 opt-out/opt-in: a customer who writes STOP (or اشترك) in chat
        # has made a consent decision; record it in the ledger the marketing
        # gate reads, in this same transaction. Backfilled history is
        # excluded — an old STOP must not revoke a grant made after it.
        if (
            direction == "inbound"
            and sender_type == "customer"
            and body
            and not (provider_metadata or {}).get("backfilled")
        ):
            await record_customer_consent_signal(
                session,
                tenant_id,
                customer_id=conversation.customer_id,
                channel=conversation.channel,
                body=body,
                message_id=message.id,
            )
        # §33-34: capture inbound media to durable storage NOW, while the
        # provider URL is still valid (they expire within hours). Placed after
        # the flush so message.id exists, and after the channel_message_id
        # dedupe above so a re-delivered webhook never re-fetches.
        #
        # Synchronous on purpose: this is the single choke point every inbound
        # message passes through, so a producer cannot forget to capture media.
        # Outbound media is ours already and is skipped.
        if direction == "inbound" and (media_url or inbound_media_bytes):
            fetched = None
            if inbound_media_bytes:
                # Bytes already resolved by the adapter (Telegram getFile: the
                # download URL embeds the bot token and must never be stored).
                import hashlib

                from app.core.storage import FetchedMedia

                data, mime = inbound_media_bytes
                fetched = FetchedMedia(
                    data=data,
                    content_type=mime or media_type,
                    checksum=hashlib.sha256(data).hexdigest(),
                )
            attachment = await MediaService.ingest_inbound_media(
                session,
                tenant_id,
                message=message,
                media_url=media_url,
                declared_media_type=media_type,
                storage=media_storage,
                fetched=fetched,
            )
            if attachment is not None and attachment.storage_key and not message.media_url:
                message.media_url = f"s3://{attachment.storage_key}"
            if (
                attachment is not None
                and attachment.scan_status == "failed"
                and not message.body
                and not message.media_url
            ):
                # The bytes could not be kept (policy, storage): the bubble
                # must say so instead of rendering an empty message.
                message.body = "[وسائط تعذر حفظها]"
        return message

    @staticmethod
    async def add_promotional_message(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID,
        sender_type: str = "system",
        body: str | None = None,
        media_url: str | None = None,
        media_type: str | None = None,
        sender_user_id: uuid.UUID | None = None,
        payload: dict | None = None,
        content_type: str = "text",
        template_name: str | None = None,
        template_vars: dict | None = None,
    ) -> Message:
        """Send a PROMOTIONAL message — the one §32 consent-checked door.

        `purpose` is deliberately NOT a parameter: the purpose of this method is
        marketing, so there is no flag for a caller to omit and no way to reach
        the send without the consent gate. A campaign, journey or broadcast that
        wants to reach customers uses this method; a transactional reply uses
        `add_message`.

        The gate runs BEFORE anything is written, so an opted-out customer is
        never left with a queued or half-sent message.
        """
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        consent = await evaluate_outbound_consent(
            session,
            tenant_id,
            customer_id=conversation.customer_id,
            channel=conversation.channel,
            purpose=MARKETING_PURPOSE,
        )
        if not consent.allowed:
            raise OutboundBlockedError(
                consent.reason,
                details={
                    "conversation_id": str(conversation_id),
                    "customer_id": str(conversation.customer_id),
                    "channel": consent.channel,
                    "purpose": consent.purpose,
                },
            )
        # §30-31 channel policy, §173 guardrail and the durable insert all still
        # apply — this door only adds the §32 check in front of them.
        return await ConversationService.add_message(
            session,
            tenant_id,
            conversation_id=conversation_id,
            direction="outbound",
            sender_type=sender_type,
            body=body,
            media_url=media_url,
            media_type=media_type,
            sender_user_id=sender_user_id,
            payload={**(payload or {}), "purpose": MARKETING_PURPOSE},
            content_type=content_type,
            template_name=template_name,
            template_vars=template_vars,
        )

    @staticmethod
    async def send_outbound_from_automation(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        body: str | None = None,
        template_name: str | None = None,
        template_vars: dict | None = None,
        channel: str = "whatsapp",
        source: str = "automation",
        correlation_id: str | None = None,
        media_url: str | None = None,
        media_type: str | None = None,
        content_type: str = "text",
    ) -> Message:
        """§30 — the ONE door automation actors (campaign/journey/workflow)
        send through.

        Resolves or opens the customer's conversation on the configured
        channel, then goes through ``add_promotional_message`` so the §32
        marketing-consent gate, the §30 channel/window policy, the §173
        guardrail chain and the durable queued outbound ALL apply — an
        automation never gets a side door around the rules a human sender
        follows.
        """
        conversation = await ConversationService.get_or_create(
            session, tenant_id, customer_id=customer_id, channel=channel
        )
        payload: dict = {"source": source}
        if correlation_id:
            payload["correlation_id"] = correlation_id
        return await ConversationService.add_promotional_message(
            session,
            tenant_id,
            conversation_id=conversation.id,
            body=body,
            media_url=media_url,
            media_type=media_type,
            content_type=content_type,
            template_name=template_name,
            template_vars=template_vars,
            payload=payload,
        )

    @staticmethod
    async def set_status(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        status: str,
    ) -> Conversation:
        """Move a conversation through the §156 lifecycle states.

        open | waiting_customer | waiting_human | waiting_ai | paused | closed
        Legacy "pending" is accepted and normalized to "open"; anything else
        outside the lifecycle is rejected.
        """
        normalized = normalize_conversation_status(status)
        if normalized not in CONVERSATION_STATUSES:
            raise ValidationError(
                f"status must be one of {sorted(CONVERSATION_STATUSES)}, got {status!r}"
            )
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        conversation.status = normalized
        await session.flush()
        return conversation

    @staticmethod
    async def assign(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        assigned_to_user_id: uuid.UUID | None,
        assigned_by_user_id: uuid.UUID | None,
        reason: str = "manual",
        rule_id: uuid.UUID | None = None,
        skip_locked: bool = False,
    ) -> Assignment | None:
        # ``skip_locked`` is the sweep's: it holds rows it already
        # touched, so waiting on a merge-held survivor could deadlock;
        # it gets None and retries next pass. Manual assignment waits.
        # Row lock: a manual assign and the assignment automation racing for
        # the same conversation must serialise, or both read the old
        # assignee and the loser's write silently wins. populate_existing:
        # without it the lock waits for the racing transaction and then
        # hands back this session's stale identity-map copy, so
        # previous_assignee (and the bell decision built on it) describes a
        # owner who no longer owns the conversation.
        # Follow a fold pointer: assigning the closed folded row would
        # hand work to someone on a conversation nobody opens. The lock
        # serialises against the merge folding it — populate_existing
        # then shows the pointer the merge committed.
        seen: set[uuid.UUID] = set()
        while True:
            if conversation_id in seen:
                raise ConflictError("المحادثة تشير إلى نفسها عبر الدمج؛ راجع المحادثتين")
            seen.add(conversation_id)
            conversation = (
                await session.execute(
                    select(Conversation)
                    .where(
                        Conversation.tenant_id == tenant_id,
                        Conversation.id == conversation_id,
                    )
                    .with_for_update(skip_locked=skip_locked)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if conversation is None:
                if skip_locked:
                    return None
                raise NotFoundError("المحادثة غير موجودة")
            if conversation.merged_into_conversation_id is None:
                break
            conversation_id = conversation.merged_into_conversation_id
        previous_assignee = conversation.assignee_user_id
        conversation.assignee_user_id = assigned_to_user_id
        assignment = Assignment(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            assigned_to_user_id=assigned_to_user_id,
            assigned_by_user_id=assigned_by_user_id,
            reason=reason,
            rule_id=rule_id,
        )
        session.add(assignment)
        await session.flush()
        # The assignee is told, via the outbox: assignment without a bell is
        # a queue nobody watches (Intercom/Zendesk notify on assign), and
        # importing notifications here would grow the module-boundary
        # ratchet. The automation worker consumes conversation.assigned and
        # rings the bell; self-assignment and re-assigning the same person
        # emit nothing.
        if (
            assigned_to_user_id is not None
            and assigned_to_user_id != assigned_by_user_id
            and assigned_to_user_id != previous_assignee
        ):
            from app.core.events.writer import add_outbox_event

            await add_outbox_event(
                session,
                aggregate_type="conversation",
                aggregate_id=conversation_id,
                event_type="conversation.assigned",
                tenant_id=tenant_id,
                payload={
                    "conversation_id": str(conversation_id),
                    "assignment_id": str(assignment.id),
                    "assigned_to_user_id": str(assigned_to_user_id),
                    "assigned_by_user_id": (
                        str(assigned_by_user_id) if assigned_by_user_id else None
                    ),
                    "reason": reason,
                },
            )
        return assignment

    @staticmethod
    async def close(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation:
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        conversation.status = "closed"
        conversation.unread_count = 0
        return conversation

    @staticmethod
    async def reopen(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation:
        """Undo a close, back to ``open`` so staff can reply on the same thread.

        Closing is how staff mark a conversation resolved; a customer's next
        message starts a fresh conversation (``get_or_create`` skips closed
        rows), so reopening is only for the close that should not have
        happened. A merged-away row stays closed: its history lives on the
        survivor, and reopening the folded row would split the thread again.
        Already-open is a no-op, so a double click never errors.
        """
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        if conversation.merged_into_conversation_id is not None:
            raise ConflictError("المحادثة مدمجة في محادثة أخرى ولا يمكن إعادة فتحها")
        if conversation.status == "closed":
            conversation.status = "open"
            await session.flush()
        return conversation

    # ------------------------------------------------------------------
    # §137: the inbox LIST is not here. It lives in ``conversations/inbox.py``
    # (``InboxQuery``), which answers Conversation + Customer + Last Message +
    # Assignment in one statement. It used to be two methods on this class —
    # ``list_inbox``, which imported ``CustomerService`` and bolted
    # ``customer_name`` onto ORM instances, and ``inbox_query``, which selected
    # three columns that no migration ever created. A write service that owns a
    # read is a read nobody can price and nobody tests.
    # ------------------------------------------------------------------

    @staticmethod
    async def quoted_targets(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, Message]:
        """Messages a page of replies quotes, even when older than the page.

        Scoped to the conversation (not just the tenant) so a forged reference
        can never surface another customer's text.
        """
        if not message_ids:
            return {}
        found = await session.execute(
            select(Message).where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation_id,
                Message.id.in_(message_ids),
            )
        )
        return {m.id: m for m in found.scalars()}

    @staticmethod
    async def list_messages(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        limit: int = 100,
        before_created_at=None,
        before_id: uuid.UUID | None = None,
        after_created_at=None,
        after_id: uuid.UUID | None = None,
    ) -> list[Message]:
        """Newest-first keyset fetch, returned oldest-first for display.

        Pass before_created_at (with before_id for stable ties) to page
        backwards through the history.
        Pass after_created_at (with after_id for stable ties) to page
        forwards / poll for newer messages.
        """
        await ConversationService.get(session, tenant_id, conversation_id)
        stmt = select(Message).where(
            Message.tenant_id == tenant_id,
            Message.conversation_id == conversation_id,
            Message.deleted_at.is_(None),
        )
        if after_created_at is not None and after_id is not None:
            stmt = stmt.where(
                tuple_(Message.created_at, Message.id) > tuple_(after_created_at, after_id)
            )
        elif after_created_at is not None:
            stmt = stmt.where(Message.created_at > after_created_at)
        elif before_created_at is not None and before_id is not None:
            stmt = stmt.where(
                tuple_(Message.created_at, Message.id) < tuple_(before_created_at, before_id)
            )
        elif before_created_at is not None:
            stmt = stmt.where(Message.created_at < before_created_at)

        if after_created_at is not None:
            stmt = stmt.order_by(Message.created_at.asc(), Message.id.asc()).limit(limit)
            return list((await session.execute(stmt)).scalars().all())
        else:
            stmt = stmt.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit)
            return list((await session.execute(stmt)).scalars().all())[::-1]

    @staticmethod
    async def audio_transcripts(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, tuple[str | None, str | None]]:
        """§35: (transcription_status, transcript_text) per audio-bearing message.

        The AI context builder needs voice transcripts and this is the only
        module allowed to read the attachment table; returning raw columns keeps
        the prompt-shaping decision on the AI side.
        """
        if not message_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    Attachment.message_id,
                    Attachment.transcription_status,
                    Attachment.transcript_text,
                ).where(
                    Attachment.tenant_id == tenant_id,
                    Attachment.message_id.in_(message_ids),
                    Attachment.mime_type.like("audio/%"),
                )
            )
        ).all()
        return {message_id: (status, text) for message_id, status, text in rows}

    @staticmethod
    async def attachment_storage_keys(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        message_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, str]:
        """Return tenant-scoped durable media keys for a page of messages."""
        if not message_ids:
            return {}
        rows = (
            await session.execute(
                select(Attachment.message_id, Attachment.storage_key).where(
                    Attachment.tenant_id == tenant_id,
                    Attachment.message_id.in_(message_ids),
                    Attachment.storage_key.is_not(None),
                )
            )
        ).all()
        return {message_id: key for message_id, key in rows if message_id and key}

    # Largest mute WhatsApp offers is "always"; we store it as a far-future date.
    MUTE_ALWAYS = datetime(9999, 12, 31, tzinfo=UTC)
    # WhatsApp allows three pinned chats; the store shares one pinned strip.
    MAX_PINNED = 3

    @staticmethod
    async def set_list_state(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        pinned: bool | None = None,
        muted_until: datetime | None | str = "keep",
        archived: bool | None = None,
        marked_unread: bool | None = None,
    ) -> Conversation:
        """Move a conversation's shared list flags. Only the named flags change.

        Pinned and archived are exclusive, as in WhatsApp: archiving unpins, and
        pinning an archived chat brings it back. Never touches the provider.
        """
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        now = datetime.now(UTC)
        if archived is True:
            conversation.archived_at = now
            conversation.pinned_at = None
        elif archived is False:
            conversation.archived_at = None
        if pinned is True:
            if conversation.pinned_at is None:
                held = (
                    await session.execute(
                        select(func.count())
                        .select_from(Conversation)
                        .where(
                            Conversation.tenant_id == tenant_id,
                            Conversation.pinned_at.is_not(None),
                            Conversation.id != conversation_id,
                        )
                    )
                ).scalar_one()
                if held >= ConversationService.MAX_PINNED:
                    raise ConflictError(
                        f"at most {ConversationService.MAX_PINNED} conversations can be pinned"
                    )
            conversation.pinned_at = conversation.pinned_at or now
            conversation.archived_at = None
        elif pinned is False:
            conversation.pinned_at = None
        if muted_until != "keep":
            conversation.muted_until = muted_until
        if marked_unread is not None:
            conversation.marked_unread = marked_unread
        await session.flush()
        return conversation

    @staticmethod
    async def mark_read(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation:
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        # ``conversations.unread_count`` is the ONE read-flag this system has:
        # inbound appends increment it in the same transaction and this call (and
        # ``close``) zeroes it. Messages carry no per-row read marker —
        # ``messages.status`` is the OUTBOUND delivery lifecycle
        # (received|queued|sending|sent|delivered|read, models.py:172) and
        # ``gateway/ingest.py:302`` drives "read" from provider receipts, so
        # rewriting inbound rows here would corrupt that state machine. The
        # ``select(Message)`` this used to run returned rows into the void: one
        # round trip per mark-read, no effect. InboxQuery reads this column live,
        # so the badge is correct the moment this transaction commits. Flush the
        # zero before returning: InboxQuery uses a textual SELECT, which does not
        # trigger SQLAlchemy's ORM autoflush and would otherwise observe the old
        # database value if the same request reads the inbox again.
        conversation.unread_count = 0
        conversation.marked_unread = False
        if conversation.channel == "webchat":
            # Webchat has no provider receipt to corrupt: staff opening the
            # chat IS the read signal, and the widget draws its ✓✓ from it.
            await session.execute(
                update(Message)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation.id,
                    Message.direction == "inbound",
                    Message.status == "received",
                )
                .values(status="read")
            )
        await session.flush()
        return conversation

    @staticmethod
    async def send_product_card(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation,
        *,
        actor_user_id: uuid.UUID | None,
        variant_id: uuid.UUID,
        lang: str = "ar",
        sender_type: str = "agent",
    ) -> dict:
        """The product card, through the one service that builds it.

        Exists so callers outside this module (the customer agent) send the
        same card staff send without importing the inbox-tools module.
        """
        from app.modules.conversations.inbox_tools import ProductCardService

        return await ProductCardService.send(
            session,
            tenant_id,
            conversation,
            actor_user_id=actor_user_id,
            variant_id=variant_id,
            lang=lang,
            sender_type=sender_type,
        )

    @staticmethod
    async def audit(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        action: str,
        resource_id: str,
    ) -> None:
        from app.core.audit import write_audit_row

        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action=action,
            resource_type="conversation",
            resource_id=resource_id,
        )

    @staticmethod
    async def reconcile_unknown_messages(
        session: AsyncSession,
        tenant_id: uuid.UUID | None = None,
        *,
        stuck_threshold_minutes: int = 15,
    ) -> list[dict]:
        """Reconcile messages stuck in 'unknown' or 'sending'.

        - If message was sending or unknown for longer than stuck_threshold_minutes,
          and no provider receipt arrived, transition to 'failed' with definitive error.
        - Emits an in-app notification / audit trail so agents know an
          outbound message failed delivery.
        """
        from datetime import timedelta

        cutoff = datetime.now(UTC) - timedelta(minutes=stuck_threshold_minutes)
        stmt = select(Message).where(
            Message.status.in_(["unknown", "sending"]),
            Message.created_at <= cutoff,
        )
        if tenant_id is not None:
            stmt = stmt.where(Message.tenant_id == tenant_id)

        stuck_messages = list((await session.execute(stmt)).scalars().all())
        results = []
        for msg in stuck_messages:
            old_status = msg.status
            msg.status = "failed"
            msg.error = (
                f"Reconciled from '{old_status}' after "
                f"{stuck_threshold_minutes}m: provider unacknowledged"
            )
            results.append(
                {
                    "message_id": str(msg.id),
                    "tenant_id": str(msg.tenant_id),
                    "conversation_id": str(msg.conversation_id),
                    "old_status": old_status,
                    "new_status": "failed",
                }
            )
        if results:
            await session.flush()
        return results

    @staticmethod
    async def retry_failed_message(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
    ) -> Message:
        """Re-queue a failed outbound message for one more send attempt.

        Only from ``failed``: a message already queued, sending, sent or
        delivered must never be sent again, and an ``unknown`` one may already
        have reached the customer (§130 reconciliation guard). The claim is a
        single conditional UPDATE — ``WHERE status='failed'`` — so two agents
        pressing Retry at once cannot double-send: the loser sees rowcount 0
        and gets a ConflictError instead of a second send. The caller stages
        the ``message.outbound`` event in the same transaction; the worker's
        own QUEUED→SENDING claim (§129) is what actually sends it.
        """
        from sqlalchemy import exists as sa_exists
        from sqlalchemy import update as sa_update

        # A retry addressed to the folded row retries on the survivor
        # conversation the message now lives in; only a genuinely closed
        # survivor refuses.
        conversation = await ConversationService.resolve_conversation_for_read(
            session, tenant_id, conversation_id
        )
        conversation_id = conversation.id
        demo_local = await ConversationService.is_demo_seeded_conversation(
            session, tenant_id, conversation_id
        )
        if conversation.status == "closed" and not demo_local:
            raise ConflictError("conversation is closed")
        message = await ConversationService.find_message(session, tenant_id, message_id)
        if message is None or message.conversation_id != conversation_id:
            raise NotFoundError("message not found")
        if message.direction != "outbound":
            raise ConflictError("only outbound messages can be retried")
        if demo_local:
            # Test-account demo thread: retry completes locally, no provider.
            message.status = "sent"
            message.error = None
            await session.flush()
            return message
        # The closed check above is check-then-act: a conversation closed
        # between the read and this UPDATE would still re-queue the message.
        # The guard is therefore ALSO in the claim itself (WHERE EXISTS ...
        # status != 'closed'), so the claim is atomic with the close.
        claimed = await session.execute(
            sa_update(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.id == message_id,
                Message.status == "failed",
                ~sa_exists().where(
                    Conversation.id == Message.conversation_id,
                    Conversation.status == "closed",
                ),
            )
            .values(status="queued", error=None)
        )
        if claimed.rowcount == 0:
            # Already re-queued (or picked up) by a concurrent retry.
            raise ConflictError("message is not failed")
        await session.flush()
        await session.refresh(message)
        return message
