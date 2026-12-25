"""Outbound marketing-consent gate (spec §32).

Consent is NOT a boolean: it is scoped by (customer, channel, purpose) and kept
as an append-only ledger (``app.modules.privacy.models.Consent``). This module
answers one question for a promotional send — *may we send this to this customer
on this channel?*

It is called from ``ConversationService.add_promotional_message``, the ONE door
that can produce a ``purpose="marketing"`` message. There is deliberately no
``purpose`` argument anywhere on the generic outbound path: a caller cannot
forget to declare marketing, because marketing is the only thing the door sends.

Why ``app/core`` and not ``app.modules.privacy``: ``privacy`` imports
``customers``, and ``customers`` <-> ``conversations`` is already an import
cycle, so a ``conversations -> privacy`` import closes a NEW cycle
(``conversations -> customers -> privacy``). The boundary ratchet in
``tests/test_module_boundaries.py`` counts function-scope imports too, so a lazy
import does not help — ``app.core.guardrails`` lives here for the same reason.

The ledger is read with SQL rather than the ORM model so that ``app/core`` stays
free of domain-module imports (the same rule that keeps ``guardrails.py``
model-free); ``app/core/db.py`` and ``app/core/lease.py`` already query with
``text()``.
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError

# The purpose a promotional send is recorded and gated under.
MARKETING_PURPOSE = "marketing"

# The purposes the Consent ledger records (see privacy/router.py ConsentGrant).
CONSENT_PURPOSES = frozenset({"service_messages", MARKETING_PURPOSE, "ai_processing", "analytics"})

# Purposes that may NOT reach a customer without a currently-granted consent.
#
# Only "marketing". A service message is the customer's own order/support
# conversation, and refusing a shipping notification for lack of *marketing*
# consent would be a serious regression. ai_processing is gated at
# PROCESSING time (evaluate_ai_processing_consent), not send time;
# analytics remains a recorded purpose with no gate yet.
CONSENT_REQUIRED_PURPOSES = frozenset({MARKETING_PURPOSE})


def purpose_requires_consent(purpose: str) -> bool:
    """True when this purpose may not be sent without a granted consent."""
    return purpose in CONSENT_REQUIRED_PURPOSES


def validate_purpose(purpose: str) -> str:
    """Reject a purpose the Consent ledger cannot record."""
    normalized = purpose.strip().lower()
    if normalized not in CONSENT_PURPOSES:
        raise ValidationError(
            f"unknown message purpose {purpose!r}; expected one of {sorted(CONSENT_PURPOSES)}"
        )
    return normalized


@dataclass(frozen=True, slots=True)
class ConsentDecision:
    """The verdict, plus everything the caller needs to explain it."""

    allowed: bool
    reason: str
    purpose: str
    channel: str
    required: bool


# The latest decision for (tenant, customer, channel, purpose) wins: a grant that
# was later revoked, or a revocation followed by a re-grant, both resolve to
# whichever happened last. `revoked_at` is set in place by the revoke endpoint,
# so the decision instant is GREATEST(captured_at, revoked_at). An exact tie
# resolves to REVOKED: marketing fails closed, never open. `facebook` and
# `messenger` are one Meta surface with two names in this codebase (a Page
# conversation vs its Messenger thread), so a consent recorded under either
# name governs both — otherwise an opt-out on one spelling would not stop a
# send addressed under the other.
_LATEST_CONSENT_STATUS = text(
    """
    SELECT status
      FROM consents
     WHERE tenant_id = :tenant_id
       AND customer_id = :customer_id
       AND channel = ANY(CAST(:channels AS text[]))
       AND purpose = :purpose
     ORDER BY GREATEST(captured_at, COALESCE(revoked_at, captured_at)) DESC,
              (status = 'revoked') DESC
     LIMIT 1
    """
)


def _channel_aliases(channel: str) -> list[str]:
    """facebook/messenger are one Meta surface with two names (see above)."""
    if channel in ("facebook", "messenger"):
        return [channel, "messenger" if channel == "facebook" else "facebook"]
    return [channel]


async def _latest_consent_status(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    channel: str,
    purpose: str,
) -> str | None:
    return (
        await session.execute(
            _LATEST_CONSENT_STATUS,
            {
                "tenant_id": tenant_id,
                "customer_id": customer_id,
                "channels": _channel_aliases(channel),
                "purpose": purpose,
            },
        )
    ).scalar_one_or_none()


AI_PROCESSING_PURPOSE = "ai_processing"


async def evaluate_ai_processing_consent(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID | None,
    channel: str,
) -> ConsentDecision:
    """May the AI agent process this customer's messages at all?

    The ``ai_processing`` purpose was recordable in the ledger but never
    gated anything: a customer (or staff, on their behalf) could revoke
    it and the agent kept reading and answering. Semantics mirror the
    marketing gate's ledger but not its default: marketing requires an
    affirmative grant, while AI processing is part of the service
    conversation the customer started, so NO record means allowed and
    only an explicit latest ``revoked`` blocks. Requiring a grant would
    silence the agent for every existing customer overnight. A blocked
    turn must hand over to a human — never silence, never a model call.
    """
    if customer_id is None:
        return ConsentDecision(
            allowed=True,
            reason="no customer identity to hold an ai_processing consent",
            purpose=AI_PROCESSING_PURPOSE,
            channel=channel,
            required=False,
        )
    status = await _latest_consent_status(
        session,
        tenant_id,
        customer_id=customer_id,
        channel=channel,
        purpose=AI_PROCESSING_PURPOSE,
    )
    if status == "revoked":
        return ConsentDecision(
            allowed=False,
            reason=f"ai_processing consent revoked for channel {channel!r}",
            purpose=AI_PROCESSING_PURPOSE,
            channel=channel,
            required=True,
        )
    return ConsentDecision(
        allowed=True,
        reason=f"ai_processing consent state: {status or 'no consent on record'}",
        purpose=AI_PROCESSING_PURPOSE,
        channel=channel,
        required=True,
    )


async def evaluate_outbound_consent(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    channel: str,
    purpose: str,
) -> ConsentDecision:
    """Decide whether consent permits sending on this channel for this purpose.

    Tenant-scoped: the lookup always filters ``tenant_id``, so a grant recorded
    for one tenant can never authorise a send for another.
    """
    resolved = validate_purpose(purpose)
    if not purpose_requires_consent(resolved):
        return ConsentDecision(
            allowed=True,
            reason=f"purpose {resolved!r} does not require consent",
            purpose=resolved,
            channel=channel,
            required=False,
        )

    status = await _latest_consent_status(
        session, tenant_id, customer_id=customer_id, channel=channel, purpose=resolved
    )

    if status == "granted":
        return ConsentDecision(
            allowed=True,
            reason=f"{resolved} consent granted for channel {channel!r}",
            purpose=resolved,
            channel=channel,
            required=True,
        )
    return ConsentDecision(
        allowed=False,
        reason=(
            f"no granted {resolved} consent for channel {channel!r} "
            f"(consent state: {status or 'no consent on record'})"
        ),
        purpose=resolved,
        channel=channel,
        required=True,
    )


__all__ = [
    "consent_signal",
    "record_customer_consent_signal",
    "record_meta_messaging_optin",
    "record_whatsapp_marketing_preference",
    "CONSENT_PURPOSES",
    "CONSENT_REQUIRED_PURPOSES",
    "MARKETING_PURPOSE",
    "ConsentDecision",
    "evaluate_outbound_consent",
    "evaluate_ai_processing_consent",
    "AI_PROCESSING_PURPOSE",
    "purpose_requires_consent",
    "validate_purpose",
]


# ------------------------------------------------- customer opt-in / opt-out --
#
# WhatsApp/Meta policy: honour an opt-out the moment the customer sends it and
# record it where the send gate reads. Before this, the gate read a ledger
# that a customer's own "STOP" never reached — the only writers were staff
# endpoints — so a customer who opted out in chat kept receiving marketing.
#
# This is a compliance keyword, not assistant routing: it matches ONLY a
# whole message that is exactly an opt-out/opt-in phrase (the shape every
# platform's STOP handling uses), never a substring of a sentence, so
# "وقف الطلب" (stop the order) or "لا ترسل قبل الجمعة" changes nothing.
# Bare "cancel" / "إلغاء" / "end" are deliberately absent: in a shop chat
# those name the ORDER, not marketing. Every phrase below is marketing-
# scoped or the platform-standard keyword itself. Matching normalizes
# Arabic spelling (hamza/ya/ta-marbuta variants, diacritics, tatweel)
# and edge noise (punctuation, emoji), so "أوقف الرسائل!!" and
# "اوقف الرسايل" and "🛑 STOP" are the same signal.
def _normalize_signal(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text).strip().lower()
    # Diacritics (fatha..sukun, superscript alef) and tatweel carry no
    # meaning in a keyword.
    normalized = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", normalized)
    normalized = normalized.translate(
        str.maketrans({"إ": "ا", "أ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
    )
    normalized = normalized.replace("'", "").replace("\u2019", "")
    normalized = re.sub(r"^[^\w]+|[^\w]+$", "", normalized, flags=re.UNICODE)
    return " ".join(normalized.split())


_OPT_OUT_PHRASES = frozenset(
    _normalize_signal(phrase)
    for phrase in {
        "stop",
        "stopall",
        "stop all",
        "stop messages",
        "stop messaging me",
        "stop sending",
        "stop sending messages",
        "please stop",
        "unsubscribe",
        "unsubscribe me",
        "opt out",
        "opt-out",
        "opt me out",
        "cancel subscription",
        "remove me",
        "remove me from the list",
        "no more messages",
        "dont message me",
        "do not message me",
        "dont send messages",
        "do not send messages",
        "إلغاء الاشتراك",
        "ألغي الاشتراك",
        "إيقاف الرسائل",
        "أوقف الرسائل",
        "وقف الرسائل",
        "أوقفوا الرسائل",
        "وقفوا الرسائل",
        "توقف عن الإرسال",
        "متبعتش",
        "ما تبعتش",
        "متبعتش تاني",
        "متبعتوليش",
        "ما تبعتوليش",
        "بطلوا تبعتوا",
        "بطلو تبعتو",
        "لا ترسل",
        "لا ترسلوا",
        "لا أريد رسائل",
        "لا أريد عروض",
        "مش عايز رسائل",
        "مش عاوز رسائل",
        "مش عايز عروض",
        "مش عاوز عروض",
        "كفاية رسائل",
        "احذف رقمي",
        "شيل رقمي",
        "احذفوني من القائمة",
        "شيلوني من القائمة",
    }
)
# Deliberately NOT "start" / "ابدأ" / "الاشتراك": those are how a customer
# opens a conversation or names a subscription they are asking about, not
# agreement to marketing. Treating them as opt-in manufactured consent
# (the fake-consent START bug). Only an explicit subscribe/opt-in counts.
_OPT_IN_PHRASES = frozenset(
    _normalize_signal(phrase)
    for phrase in {
        "subscribe",
        "opt in",
        "opt-in",
        "اشترك",
        "تفعيل الاشتراك",
    }
)


def consent_signal(body: str | None) -> str | None:
    """``"revoked"`` / ``"granted"`` when the WHOLE message is that phrase, else None."""
    if not body or len(body) > 64:
        return None
    normalized = _normalize_signal(body)
    if normalized in _OPT_OUT_PHRASES:
        return "revoked"
    if normalized in _OPT_IN_PHRASES:
        return "granted"
    return None


async def record_customer_consent_signal(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    channel: str,
    body: str | None,
    message_id: uuid.UUID | None = None,
) -> str | None:
    """Record a customer's own opt-out/opt-in in the ledger the gate reads.

    Returns the status recorded, or None when the message is not a signal or
    the ledger already says it (a repeated STOP must not spam the ledger).
    Written with SQL for the same import-boundary reason the read above is.
    """
    signal = consent_signal(body)
    if signal is None:
        return None
    current = await evaluate_outbound_consent(
        session, tenant_id, customer_id=customer_id, channel=channel, purpose=MARKETING_PURPOSE
    )
    if signal == "revoked" and not current.allowed:
        # A STOP with no grant on record still lands as a suppression:
        # otherwise a later staff-side grant, recorded in ignorance of
        # the STOP, silently re-enables marketing to someone who opted
        # out. Only an already-recorded revocation dedupes.
        latest = await _latest_consent_status(
            session, tenant_id, customer_id=customer_id, channel=channel, purpose=MARKETING_PURPOSE
        )
        if latest == "revoked":
            return None
    if signal == "granted" and current.allowed:
        return None
    await session.execute(
        text(
            """
            INSERT INTO consents
                (id, tenant_id, customer_id, channel, purpose, status, source,
                 proof, captured_at, revoked_at, created_at)
            VALUES
                (:id, :tenant_id, :customer_id, :channel, :purpose, :status,
                 'customer_message', CAST(:proof AS jsonb), now(),
                 CASE WHEN :status = 'revoked' THEN now() END, now())
            """
        ),
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "customer_id": customer_id,
            "channel": channel,
            "purpose": MARKETING_PURPOSE,
            "status": signal,
            "proof": json.dumps(
                {"message_id": str(message_id) if message_id else None, "phrase": body}
            ),
        },
    )
    return signal


async def record_whatsapp_marketing_preference(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    value: str,
    occurred_at,
    detail: str | None = None,
) -> str | None:
    """A ``user_preferences`` webhook: the customer stopped/resumed marketing in WhatsApp.

    ``stop`` always lands as a revocation — even with no prior grant on record,
    because the suppression must outrank a later staff-side grant made in
    ignorance of it. ``resume`` only lifts a revocation WE recorded: it must
    never manufacture a marketing consent for someone who never opted in here.
    The row is stamped with Meta's event time, so an out-of-order delivery
    (stop, then an older resume) still resolves to the newest decision, and an
    exact replay writes nothing twice.
    """
    from datetime import UTC, datetime

    if value not in ("stop", "resume"):
        return None
    status = "revoked" if value == "stop" else "granted"
    when = occurred_at if isinstance(occurred_at, datetime) else datetime.now(UTC)
    latest = (
        await session.execute(
            text(
                """
                SELECT status, GREATEST(captured_at, COALESCE(revoked_at, captured_at)) AS at,
                       source
                  FROM consents
                 WHERE tenant_id = :tenant_id AND customer_id = :customer_id
                   AND channel = 'whatsapp' AND purpose = :purpose
                 ORDER BY at DESC, (status = 'revoked') DESC
                 LIMIT 1
                """
            ),
            {"tenant_id": tenant_id, "customer_id": customer_id, "purpose": MARKETING_PURPOSE},
        )
    ).first()
    if latest is not None:
        latest_at = latest.at
        if latest_at is not None and latest_at.tzinfo is None:
            latest_at = latest_at.replace(tzinfo=UTC)
        if latest.status == status and latest_at is not None and latest_at >= when:
            return None  # replay, or an older copy of a decision already recorded
        if value == "resume" and latest.status != "revoked":
            return None  # nothing of ours to lift; do not manufacture consent
    elif value == "resume":
        return None
    await session.execute(
        text(
            """
            INSERT INTO consents
                (id, tenant_id, customer_id, channel, purpose, status, source,
                 proof, captured_at, revoked_at, created_at)
            VALUES
                (:id, :tenant_id, :customer_id, 'whatsapp', :purpose, :status,
                 'whatsapp_user_preferences', CAST(:proof AS jsonb), :captured_at,
                 CASE WHEN :status = 'revoked' THEN :captured_at END, now())
            """
        ),
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "customer_id": customer_id,
            "purpose": MARKETING_PURPOSE,
            "status": status,
            "proof": json.dumps({"value": value, "detail": detail}),
            "captured_at": when,
        },
    )
    return status


async def record_meta_messaging_optin(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID,
    channel: str,
    proof: dict,
) -> str | None:
    """A ``messaging_optins`` webhook: the customer opted in on a Meta surface.

    Recorded under ``service_messages`` — the conversation they just agreed to — and
    deliberately NOT under ``marketing``: an opt-in tap is not a marketing grant in this
    ledger's semantics, and Meta deprecated the recurring-notifications opt-in flow that
    used to make it one (2026-02-10). Manufacturing marketing consent from it would let
    campaigns reach people who never agreed to marketing.

    Idempotent: a redelivery while the latest service-messages decision is already a grant
    from this source writes nothing twice. The caller must never put a notification token
    in ``proof`` — it is a credential, not evidence.
    """
    latest = (
        await session.execute(
            text(
                """
                SELECT status, source
                  FROM consents
                 WHERE tenant_id = :tenant_id AND customer_id = :customer_id
                   AND channel = :channel AND purpose = 'service_messages'
                 ORDER BY GREATEST(captured_at, COALESCE(revoked_at, captured_at)) DESC,
                          (status = 'revoked') DESC
                 LIMIT 1
                """
            ),
            {"tenant_id": tenant_id, "customer_id": customer_id, "channel": channel},
        )
    ).first()
    if latest is not None and latest.status == "granted" and latest.source == "meta_optin":
        return None
    await session.execute(
        text(
            """
            INSERT INTO consents
                (id, tenant_id, customer_id, channel, purpose, status, source,
                 proof, captured_at, revoked_at, created_at)
            VALUES
                (:id, :tenant_id, :customer_id, :channel, 'service_messages', 'granted',
                 'meta_optin', CAST(:proof AS jsonb), now(), NULL, now())
            """
        ),
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "customer_id": customer_id,
            "channel": channel,
            "proof": json.dumps(proof, default=str),
        },
    )
    return "granted"
