"""Inbox completion tools: saved replies, greeting/away + business hours,
in-conversation consent, product cards, and the team report.

The shared inbox was strong at reading and sending but missing the tools
every reference inbox has around that core (WhatsApp Business quick
replies / greeting / away, Meta Business Suite saved replies, Shopify
Inbox availability + product sharing, Front/Intercom first-response and
team reporting). This module is those tools, in one place, on the same
rules as the rest of the inbox:

* a saved reply only fills the composer — a person presses send;
* greeting/away are OFF until the owner enables them in the UI, and stay
  silent while the customer agent answers unless the owner asks for both;
* a product card is rebuilt server-side from the catalog and shared
  inventory (the browser names a variant, never a price), then travels
  the normal outbound path, so window/policy rules apply unchanged;
* consent is recorded in the existing append-only ``consents`` ledger the
  marketing gate reads, with how it was obtained — never a bare boolean.

Cross-module reads (catalog, inventory, consents, tenants, users) are
parameter-bound SQL read models, the §137 precedent, so conversations
gains no new import edges. Services flush only; the caller commits.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.consent import MARKETING_PURPOSE, evaluate_outbound_consent
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.conversations.models import (
    INBOX_TOOL_CHANNELS,
    Conversation,
    InboxAutomationSettings,
    Message,
    SavedReply,
)

logger = logging.getLogger(__name__)

#: WhatsApp Business caps quick replies at 50; the same bound keeps the
#: picker a short list staff actually scan.
MAX_SAVED_REPLIES = 50
MAX_SAVED_REPLY_BODY = 4096
MAX_AUTO_TEXT = 1024
#: WhatsApp's greeting rule: first message, or after 14 days of silence.
GREETING_SILENCE_DAYS = 14
#: An away message repeats at most once per conversation per 12 hours —
#: enough to answer a new night, never a reply to every message.
AWAY_COOLDOWN_HOURS = 12

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_SHORTCUT_RE = re.compile(r"^[^\s/]{1,63}$")

CONSENT_METHODS = frozenset({"in_chat", "in_store", "phone", "website", "other"})


# ------------------------------------------------------------------ shared --


def _clean_channels(channels: list | None) -> list[str]:
    cleaned = []
    for channel in channels or []:
        name = str(channel).strip().lower()
        if name not in INBOX_TOOL_CHANNELS:
            raise ValidationError(f"unknown channel {channel!r}")
        if name not in cleaned:
            cleaned.append(name)
    return cleaned


def render_variables(body: str, *, customer_name: str | None, shop_name: str | None) -> str:
    """Fill ``{name}`` / ``{shop}``; anything else stays as written."""
    rendered = body.replace("{name}", (customer_name or "").strip())
    rendered = rendered.replace("{shop}", (shop_name or "").strip())
    # A missing name must not leave a double space mid-sentence.
    return re.sub(r"[ \t]{2,}", " ", rendered).strip()


async def _tenant_facts(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    row = (
        await session.execute(
            text("SELECT name, currency, timezone FROM tenants WHERE id = :t"),
            {"t": tenant_id},
        )
    ).first()
    if row is None:
        return {"name": "", "currency": "EGP", "timezone": None}
    return {"name": row[0] or "", "currency": row[1] or "EGP", "timezone": row[2]}


async def _audit(session, tenant_id, actor_user_id, action, resource_type, resource_id, after=None):
    from app.core.audit import write_audit_row

    await write_audit_row(
        session,
        tenant_id,
        actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        after=after,
    )


# ------------------------------------------------------------ saved replies --


def saved_reply_out(row: SavedReply) -> dict:
    return {
        "id": str(row.id),
        "title": row.title,
        "shortcut": row.shortcut,
        "body": row.body,
        "channels": list(row.channels or []),
        "usage_count": row.usage_count,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _validate_saved_reply(
    title: str, shortcut: str | None, body: str
) -> tuple[str, str | None, str]:
    title = (title or "").strip()
    body = (body or "").strip()
    shortcut = (shortcut or "").strip().lstrip("/") or None
    if not title:
        raise ValidationError("a saved reply needs a title")
    if len(title) > 127:
        raise ValidationError("a saved reply title is at most 127 characters")
    if not body:
        raise ValidationError("a saved reply needs a message")
    if len(body) > MAX_SAVED_REPLY_BODY:
        raise ValidationError(f"a saved reply is at most {MAX_SAVED_REPLY_BODY} characters")
    if shortcut is not None and not _SHORTCUT_RE.match(shortcut):
        raise ValidationError("a shortcut is one word without spaces or a slash")
    return title, shortcut, body


class SavedReplyService:
    @staticmethod
    async def list(session, tenant_id, *, channel: str | None = None) -> list[dict]:
        rows = (
            (
                await session.execute(
                    select(SavedReply)
                    .where(SavedReply.tenant_id == tenant_id)
                    .order_by(SavedReply.usage_count.desc(), SavedReply.title.asc())
                )
            )
            .scalars()
            .all()
        )
        out = [saved_reply_out(row) for row in rows]
        if channel:
            out = [r for r in out if not r["channels"] or channel in r["channels"]]
        return out

    @staticmethod
    async def _get(session, tenant_id, reply_id) -> SavedReply:
        row = (
            await session.execute(
                select(SavedReply).where(
                    SavedReply.tenant_id == tenant_id, SavedReply.id == reply_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("saved reply not found")
        return row

    @staticmethod
    async def _check_shortcut(session, tenant_id, shortcut, *, exclude_id=None) -> None:
        if not shortcut:
            return
        stmt = select(SavedReply.id).where(
            SavedReply.tenant_id == tenant_id, SavedReply.shortcut == shortcut
        )
        if exclude_id is not None:
            stmt = stmt.where(SavedReply.id != exclude_id)
        if (await session.execute(stmt)).scalar_one_or_none() is not None:
            raise ConflictError(f"the shortcut /{shortcut} is already used")

    @staticmethod
    async def create(session, tenant_id, *, actor_user_id, title, shortcut, body, channels):
        title, shortcut, body = _validate_saved_reply(title, shortcut, body)
        channels = _clean_channels(channels)
        count = (
            await session.execute(
                select(func.count())
                .select_from(SavedReply)
                .where(SavedReply.tenant_id == tenant_id)
            )
        ).scalar_one()
        if count >= MAX_SAVED_REPLIES:
            raise ConflictError(f"a shop keeps at most {MAX_SAVED_REPLIES} saved replies")
        await SavedReplyService._check_shortcut(session, tenant_id, shortcut)
        row = SavedReply(
            tenant_id=tenant_id,
            title=title,
            shortcut=shortcut,
            body=body,
            channels=channels,
            created_by_user_id=actor_user_id,
            updated_by_user_id=actor_user_id,
        )
        session.add(row)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError as exc:
            # Two staff saved the same shortcut at once: the partial
            # unique index is the arbiter, the answer is still a conflict.
            raise ConflictError(f"the shortcut /{shortcut} is already used") from exc
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "inbox.saved_reply.created",
            "saved_reply",
            row.id,
            after={"title": title, "shortcut": shortcut},
        )
        return saved_reply_out(row)

    @staticmethod
    async def update(
        session, tenant_id, reply_id, *, actor_user_id, title, shortcut, body, channels
    ):
        title, shortcut, body = _validate_saved_reply(title, shortcut, body)
        row = await SavedReplyService._get(session, tenant_id, reply_id)
        await SavedReplyService._check_shortcut(session, tenant_id, shortcut, exclude_id=row.id)
        row.title, row.shortcut, row.body = title, shortcut, body
        row.channels = _clean_channels(channels)
        row.updated_by_user_id = actor_user_id
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError as exc:
            raise ConflictError(f"the shortcut /{shortcut} is already used") from exc
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "inbox.saved_reply.updated",
            "saved_reply",
            row.id,
            after={"title": title, "shortcut": shortcut},
        )
        return saved_reply_out(row)

    @staticmethod
    async def delete(session, tenant_id, reply_id, *, actor_user_id) -> None:
        row = await SavedReplyService._get(session, tenant_id, reply_id)
        title = row.title
        await session.delete(row)
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "inbox.saved_reply.deleted",
            "saved_reply",
            reply_id,
            after={"title": title},
        )

    @staticmethod
    async def use(session, tenant_id, reply_id, *, customer_name=None) -> dict:
        """Render one reply for the composer and count the use.

        Counting at insert (not at send) is the honest signal: it measures
        which answers staff reach for, including ones they then edit.
        """
        row = await SavedReplyService._get(session, tenant_id, reply_id)
        row.usage_count += 1
        await session.flush()
        facts = await _tenant_facts(session, tenant_id)
        return {
            "id": str(row.id),
            "body": render_variables(
                row.body, customer_name=customer_name, shop_name=facts["name"]
            ),
            "usage_count": row.usage_count,
        }


# ----------------------------------------------- greeting / away / hours --


def validate_business_hours(hours: dict | None) -> dict:
    """Normalise ``{day: [[open, close], ...]}``; a closed day is ``[]``."""
    if hours is None:
        return {}
    if not isinstance(hours, dict):
        raise ValidationError("business hours must be an object keyed by weekday")
    cleaned: dict[str, list[list[str]]] = {}
    for day, intervals in hours.items():
        if day not in WEEKDAYS:
            raise ValidationError(f"unknown weekday {day!r}")
        if not isinstance(intervals, list) or len(intervals) > 3:
            raise ValidationError(f"{day}: at most three opening intervals")
        day_intervals = []
        for interval in intervals:
            if (
                not isinstance(interval, (list, tuple))
                or len(interval) != 2
                or not all(isinstance(t, str) and _TIME_RE.match(t) for t in interval)
            ):
                raise ValidationError(f'{day}: each interval is ["HH:MM", "HH:MM"]')
            if interval[0] == interval[1]:
                raise ValidationError(f"{day}: opening and closing cannot be the same time")
            day_intervals.append([interval[0], interval[1]])
        cleaned[day] = day_intervals
    return cleaned


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def is_open_at(business_hours: dict, timezone_name: str | None, now: datetime) -> bool:
    """Is the shop open at ``now`` (aware UTC) in its own timezone?

    No hours configured means "always open" — the away message then never
    fires on schedule, which is the safe reading of an empty schedule.
    An interval whose close is earlier than its open wraps past midnight,
    so yesterday's late interval can still cover the small hours.
    """
    if not business_hours:
        return True
    try:
        tz = ZoneInfo(timezone_name) if timezone_name else ZoneInfo("Africa/Cairo")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("Africa/Cairo")
    local = now.astimezone(tz)
    minute = local.hour * 60 + local.minute
    for offset in (0, -1):
        day = WEEKDAYS[(local.weekday() + offset) % 7]
        for open_at, close_at in business_hours.get(day) or []:
            start, end = _minutes(open_at), _minutes(close_at)
            if start < end:
                if offset == 0 and start <= minute < end:
                    return True
            else:  # wraps past midnight
                if offset == 0 and minute >= start:
                    return True
                if offset == -1 and minute < end:
                    return True
    return False


def decide_auto_reply(
    *,
    greeting_enabled: bool,
    away_enabled: bool,
    channel: str,
    channels: list,
    open_now: bool,
    is_first_inbound: bool,
    days_since_previous_inbound: float | None,
    last_greeting_at: datetime | None,
    last_away_at: datetime | None,
    agent_enabled: bool,
    send_when_agent_enabled: bool,
    now: datetime,
) -> str | None:
    """Pure greeting/away decision: ``"greeting"``, ``"away"`` or None.

    Away wins over greeting (outside hours the useful fact is when the
    shop returns); never both for one inbound. While the customer agent
    answers, both stay silent unless the owner opted into both.
    """
    if channels and channel not in channels:
        return None
    if agent_enabled and not send_when_agent_enabled:
        return None
    if away_enabled and not open_now:
        if last_away_at is None or now - last_away_at >= timedelta(hours=AWAY_COOLDOWN_HOURS):
            return "away"
        return None
    if greeting_enabled and open_now:
        first = is_first_inbound or (
            days_since_previous_inbound is not None
            and days_since_previous_inbound >= GREETING_SILENCE_DAYS
        )
        if not first:
            return None
        if last_greeting_at is not None and now - last_greeting_at < timedelta(
            days=GREETING_SILENCE_DAYS
        ):
            return None
        return "greeting"
    return None


def automation_out(row: InboxAutomationSettings | None, *, open_now: bool, timezone_name) -> dict:
    if row is None:
        return {
            "greeting_enabled": False,
            "greeting_text": "",
            "away_enabled": False,
            "away_text": "",
            "business_hours": {},
            "channels": [],
            "send_when_agent_enabled": False,
            "open_now": open_now,
            "timezone": timezone_name,
        }
    return {
        "greeting_enabled": row.greeting_enabled,
        "greeting_text": row.greeting_text,
        "away_enabled": row.away_enabled,
        "away_text": row.away_text,
        "business_hours": row.business_hours or {},
        "channels": list(row.channels or []),
        "send_when_agent_enabled": row.send_when_agent_enabled,
        "open_now": open_now,
        "timezone": timezone_name,
    }


class InboxAutomationService:
    @staticmethod
    async def _row(session, tenant_id) -> InboxAutomationSettings | None:
        return (
            await session.execute(
                select(InboxAutomationSettings).where(
                    InboxAutomationSettings.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def get(session, tenant_id) -> dict:
        row = await InboxAutomationService._row(session, tenant_id)
        facts = await _tenant_facts(session, tenant_id)
        open_now = is_open_at(
            (row.business_hours if row else {}) or {}, facts["timezone"], datetime.now(UTC)
        )
        return automation_out(row, open_now=open_now, timezone_name=facts["timezone"])

    @staticmethod
    async def put(session, tenant_id, *, actor_user_id, payload: dict) -> dict:
        greeting_text = str(payload.get("greeting_text") or "").strip()
        away_text = str(payload.get("away_text") or "").strip()
        greeting_enabled = bool(payload.get("greeting_enabled"))
        away_enabled = bool(payload.get("away_enabled"))
        if greeting_enabled and not greeting_text:
            raise ValidationError("write the greeting message before turning it on")
        if away_enabled and not away_text:
            raise ValidationError("write the away message before turning it on")
        if len(greeting_text) > MAX_AUTO_TEXT or len(away_text) > MAX_AUTO_TEXT:
            raise ValidationError(f"an automatic message is at most {MAX_AUTO_TEXT} characters")
        hours = validate_business_hours(payload.get("business_hours"))
        if away_enabled and not hours:
            raise ValidationError("set business hours before turning the away message on")
        channels = _clean_channels(payload.get("channels"))
        row = await InboxAutomationService._row(session, tenant_id)
        if row is None:
            row = InboxAutomationSettings(tenant_id=tenant_id)
            session.add(row)
        row.greeting_enabled = greeting_enabled
        row.greeting_text = greeting_text
        row.away_enabled = away_enabled
        row.away_text = away_text
        row.business_hours = hours
        row.channels = channels
        row.send_when_agent_enabled = bool(payload.get("send_when_agent_enabled"))
        row.updated_by_user_id = actor_user_id
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "inbox.automation.updated",
            "inbox_automation",
            row.id,
            after={
                "greeting_enabled": greeting_enabled,
                "away_enabled": away_enabled,
                "channels": channels,
            },
        )
        return await InboxAutomationService.get(session, tenant_id)

    @staticmethod
    async def _agent_enabled(session, tenant_id) -> bool:
        """The customer-agent switch, read as data (default ON in the registry)."""
        value = (
            await session.execute(
                text(
                    "SELECT value FROM tenant_settings WHERE tenant_id = :t "
                    "AND key = 'customer_agent.enabled' AND scope = 'tenant' LIMIT 1"
                ),
                {"t": tenant_id},
            )
        ).scalar_one_or_none()
        if isinstance(value, dict) and "v" in value:
            return bool(value["v"])
        return True

    @staticmethod
    async def maybe_send(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation: Conversation,
        customer_name: str | None,
        inbound_message_id: uuid.UUID,
    ) -> Message | None:
        """Send the greeting/away for one fresh inbound, if the rules say so.

        Called from ingest inside a savepoint: a failure here must never
        lose the customer's message, and the caller logs it.
        """
        row = await InboxAutomationService._row(session, tenant_id)
        if row is None or not (row.greeting_enabled or row.away_enabled):
            return None
        if conversation.status == "closed":
            return None
        now = datetime.now(UTC)
        facts = await _tenant_facts(session, tenant_id)
        previous_inbound = (
            await session.execute(
                select(func.max(Message.created_at)).where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation.id,
                    Message.direction == "inbound",
                    Message.sender_type == "customer",
                    Message.id != inbound_message_id,
                )
            )
        ).scalar_one_or_none()
        last_auto = dict(
            (
                await session.execute(
                    text(
                        "SELECT provider_metadata->>'auto_reply', MAX(created_at) "
                        "FROM messages WHERE tenant_id = :t AND conversation_id = :c "
                        "AND provider_metadata->>'auto_reply' IN ('greeting', 'away') "
                        "GROUP BY 1"
                    ),
                    {"t": tenant_id, "c": conversation.id},
                )
            ).all()
        )
        kind = decide_auto_reply(
            greeting_enabled=row.greeting_enabled,
            away_enabled=row.away_enabled,
            channel=conversation.channel,
            channels=list(row.channels or []),
            open_now=is_open_at(row.business_hours or {}, facts["timezone"], now),
            is_first_inbound=previous_inbound is None,
            days_since_previous_inbound=(
                (now - previous_inbound).total_seconds() / 86400
                if previous_inbound is not None
                else None
            ),
            last_greeting_at=last_auto.get("greeting"),
            last_away_at=last_auto.get("away"),
            agent_enabled=await InboxAutomationService._agent_enabled(session, tenant_id),
            send_when_agent_enabled=row.send_when_agent_enabled,
            now=now,
        )
        if kind is None:
            return None
        body = render_variables(
            row.greeting_text if kind == "greeting" else row.away_text,
            customer_name=customer_name,
            shop_name=facts["name"],
        )
        if not body:
            return None
        from app.core.events.writer import add_outbox_event
        from app.modules.conversations.service import ConversationService

        message = await ConversationService.add_message(
            session,
            tenant_id,
            conversation_id=conversation.id,
            direction="outbound",
            sender_type="system",
            body=body,
            provider_metadata={"auto_reply": kind},
            payload={"source": "inbox_automation", "auto_reply": kind},
        )
        await add_outbox_event(
            session,
            aggregate_type="message",
            aggregate_id=message.id,
            event_type="message.outbound",
            tenant_id=tenant_id,
            payload={"message_id": str(message.id), "conversation_id": str(conversation.id)},
        )
        await _audit(
            session,
            tenant_id,
            None,
            f"inbox.auto_reply.{kind}",
            "conversation",
            conversation.id,
            after={"channel": conversation.channel},
        )
        return message


# ------------------------------------------------------------------ consent --


class ConversationConsentService:
    """Marketing opt-in state for one conversation, on the existing ledger."""

    @staticmethod
    async def state(session, tenant_id, conversation: Conversation) -> dict:
        decision = await evaluate_outbound_consent(
            session,
            tenant_id,
            customer_id=conversation.customer_id,
            channel=conversation.channel,
            purpose=MARKETING_PURPOSE,
        )
        channels = [conversation.channel]
        if conversation.channel in ("facebook", "messenger"):
            channels = ["facebook", "messenger"]
        latest = (
            await session.execute(
                text(
                    "SELECT status, source, captured_at, proof FROM consents "
                    "WHERE tenant_id = :t AND customer_id = :c AND purpose = :p "
                    "AND channel = ANY(CAST(:channels AS text[])) "
                    "ORDER BY GREATEST(captured_at, COALESCE(revoked_at, captured_at)) DESC, "
                    "(status = 'revoked') DESC LIMIT 1"
                ),
                {
                    "t": tenant_id,
                    "c": conversation.customer_id,
                    "p": MARKETING_PURPOSE,
                    "channels": channels,
                },
            )
        ).first()
        return {
            "channel": conversation.channel,
            "purpose": MARKETING_PURPOSE,
            "granted": decision.allowed,
            "status": latest[0] if latest else None,
            "source": latest[1] if latest else None,
            "captured_at": latest[2].isoformat() if latest and latest[2] else None,
            "method": (latest[3] or {}).get("method") if latest else None,
        }

    @staticmethod
    async def record(
        session,
        tenant_id,
        conversation: Conversation,
        *,
        actor_user_id,
        granted: bool,
        method: str,
        note: str | None = None,
    ) -> dict:
        """Record a grant/revoke staff attest to, with how it was obtained.

        A grant without a method is refused: Meta's opt-in rule is that the
        person agreed to hear from this business, and the record must say
        where that agreement happened. Append-only, like the customer's
        own STOP/اشترك rows — the latest decision wins at the gate.
        """
        if method not in CONSENT_METHODS:
            raise ValidationError(
                f"say how the consent was obtained: one of {sorted(CONSENT_METHODS)}"
            )
        status = "granted" if granted else "revoked"
        await session.execute(
            text(
                "INSERT INTO consents "
                "(id, tenant_id, customer_id, channel, purpose, status, source, "
                " proof, captured_at, revoked_at, created_at) "
                "VALUES (:id, :t, :c, :channel, :purpose, :status, 'inbox_staff', "
                " CAST(:proof AS jsonb), now(), "
                " CASE WHEN CAST(:status AS varchar) = 'revoked' THEN now() END, now())"
            ),
            {
                "id": uuid.uuid4(),
                "t": tenant_id,
                "c": conversation.customer_id,
                "channel": conversation.channel,
                "purpose": MARKETING_PURPOSE,
                "status": status,
                "proof": json.dumps(
                    {
                        "conversation_id": str(conversation.id),
                        "method": method,
                        "note": (note or "").strip()[:255] or None,
                        "recorded_by": str(actor_user_id),
                    }
                ),
            },
        )
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            f"inbox.consent.{status}",
            "conversation",
            conversation.id,
            after={"channel": conversation.channel, "method": method},
        )
        return await ConversationConsentService.state(session, tenant_id, conversation)


# ------------------------------------------------------------- product card --


def _money(value, currency: str) -> str:
    amount = Decimal(str(value))
    text_amount = f"{amount:,.2f}".rstrip("0").rstrip(".")
    return f"{text_amount} {currency}"


def build_product_card_text(card: dict, *, lang: str, currency: str) -> str:
    """The card as the customer reads it. Pure, so both languages are tested."""
    ar = lang == "ar"
    lines = [card["title"]]
    if card.get("variant_label"):
        lines.append(card["variant_label"])
    price = _money(card["price"], currency)
    if card.get("compare_at_price") and Decimal(str(card["compare_at_price"])) > Decimal(
        str(card["price"])
    ):
        was = _money(card["compare_at_price"], currency)
        lines.append(f"{'السعر' if ar else 'Price'}: {price} ({'بدل' if ar else 'was'} {was})")
    else:
        lines.append(f"{'السعر' if ar else 'Price'}: {price}")
    if card["stock"] > 0:
        lines.append("متاح دلوقتي" if ar else "Available now")
    else:
        lines.append("غير متاح حاليًا" if ar else "Currently out of stock")
    if card.get("available_options"):
        label = "المقاسات/الألوان المتاحة" if ar else "Available sizes/colours"
        joined = ("، " if ar else ", ").join(card["available_options"])
        lines.append(f"{label}: {joined}")
    if card.get("note"):
        lines.append(card["note"])
    return "\n".join(lines)


class ProductCardService:
    @staticmethod
    async def card(session, tenant_id, variant_id) -> dict:
        """One variant as a card, read from catalog + shared inventory."""
        row = (
            await session.execute(
                text(
                    "SELECT p.id, p.title, p.status, v.id, v.option_values, v.price, "
                    "v.compare_at_price, v.is_active, "
                    "(SELECT url FROM product_images i WHERE i.tenant_id = :t "
                    " AND i.product_id = p.id AND (i.variant_id = v.id OR i.variant_id IS NULL) "
                    " ORDER BY (i.variant_id IS NULL), i.position LIMIT 1) AS image_url, "
                    "COALESCE((SELECT SUM(on_hand - quarantined - reserved) FROM "
                    "inventory_balances b "
                    " WHERE b.tenant_id = :t AND b.variant_id = v.id), 0) AS stock "
                    "FROM product_variants v JOIN products p ON p.id = v.product_id "
                    "WHERE v.tenant_id = :t AND p.tenant_id = :t AND v.id = :v"
                ),
                {"t": tenant_id, "v": variant_id},
            )
        ).first()
        if row is None:
            raise NotFoundError("product variant not found")
        if row[2] != "active" or not row[7]:
            raise ConflictError("this product is not active, so it cannot be sent to a customer")
        options = row[4] or {}
        variant_label = " / ".join(str(v) for v in options.values() if v)
        available = (
            (
                await session.execute(
                    text(
                        "SELECT DISTINCT v.option_values FROM product_variants v "
                        "JOIN inventory_balances b ON b.tenant_id = :t AND b.variant_id = v.id "
                        "WHERE v.tenant_id = :t AND v.product_id = :p AND v.is_active "
                        "GROUP BY v.id, v.option_values HAVING SUM(b.on_hand - "
                        "b.quarantined - b.reserved) > 0"
                    ),
                    {"t": tenant_id, "p": row[0]},
                )
            )
            .scalars()
            .all()
        )
        available_options = []
        for option_values in available:
            label = " / ".join(str(v) for v in (option_values or {}).values() if v)
            if label and label not in available_options:
                available_options.append(label)
        image_url = row[8] if isinstance(row[8], str) and row[8].startswith("https://") else None
        return {
            "product_id": str(row[0]),
            "title": row[1],
            "variant_id": str(row[3]),
            "variant_label": variant_label,
            "price": str(row[5]),
            "compare_at_price": str(row[6]) if row[6] is not None else None,
            "image_url": image_url,
            "stock": int(row[9] or 0),
            "available_options": available_options[:20],
        }

    @staticmethod
    async def send(
        session,
        tenant_id,
        conversation: Conversation,
        *,
        actor_user_id,
        variant_id,
        lang: str = "ar",
        note: str | None = None,
        sender_type: str = "agent",
    ) -> dict:
        """Send the card through the normal outbound path (policy included)."""
        if conversation.status == "closed":
            raise ConflictError("conversation is closed")
        card = await ProductCardService.card(session, tenant_id, variant_id)
        card["note"] = (note or "").strip()[:500] or None
        facts = await _tenant_facts(session, tenant_id)
        body = build_product_card_text(card, lang=lang, currency=facts["currency"])
        media_url = card["image_url"]
        kwargs: dict = {"content_type": "product_card"}
        if media_url and conversation.channel != "instagram":
            # Instagram attachments carry no caption; there the card is text
            # with the photo link, never a silently dropped caption.
            kwargs.update(media_url=media_url, media_type="image")
        elif media_url:
            body = f"{body}\n{media_url}"
        from app.core.events.writer import add_outbox_event
        from app.modules.conversations.service import ConversationService

        message = await ConversationService.add_message(
            session,
            tenant_id,
            conversation_id=conversation.id,
            direction="outbound",
            sender_type=sender_type,
            body=body,
            sender_user_id=actor_user_id,
            provider_metadata={
                "product_card": {
                    "product_id": card["product_id"],
                    "variant_id": card["variant_id"],
                    "price": card["price"],
                }
            },
            **kwargs,
        )
        await add_outbox_event(
            session,
            aggregate_type="message",
            aggregate_id=message.id,
            event_type="message.outbound",
            tenant_id=tenant_id,
            payload={"message_id": str(message.id), "conversation_id": str(conversation.id)},
        )
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "inbox.product_card.sent",
            "conversation",
            conversation.id,
            after={"variant_id": card["variant_id"], "title": card["title"]},
        )
        return {"id": str(message.id), "status": message.status, "card": card}


# ------------------------------------------------------------------- report --


class InboxReportService:
    """First-response / resolution / per-agent numbers for a period.

    Definitions follow Front/Intercom: first response is the first human
    or AI outbound after the conversation's first customer message in the
    period; resolved counts close actions in the period (the audit rows
    #484 writes), so reopening and closing again counts honestly.
    """

    @staticmethod
    async def report(session, tenant_id, *, days: int = 30, channels: set | None = None) -> dict:
        if days not in (7, 30, 90):
            raise ValidationError("the report period is 7, 30 or 90 days")
        since = datetime.now(UTC) - timedelta(days=days)
        channel_filter = ""
        params: dict = {"t": tenant_id, "since": since}
        if channels is not None:
            channel_filter = " AND channel = ANY(CAST(:channels AS text[]))"
            params["channels"] = sorted(channels)

        summary = (
            await session.execute(
                text(
                    "SELECT "
                    "(SELECT COUNT(*) FROM conversations WHERE tenant_id = :t "
                    f" AND created_at >= :since{channel_filter}) AS new_conversations, "
                    "(SELECT COUNT(*) FROM audit_logs WHERE tenant_id = :t "
                    " AND action = 'conversation.closed' AND created_at >= :since) AS resolved, "
                    "(SELECT COUNT(*) FROM messages WHERE tenant_id = :t AND direction = 'inbound' "
                    f" AND sender_type = 'customer' AND created_at >= "
                    f":since{channel_filter}) AS inbound, "
                    "(SELECT COUNT(*) FROM messages WHERE tenant_id = :t AND "
                    "direction = 'outbound' "
                    f" AND sender_type IN ('agent', 'ai') AND created_at >= "
                    f":since{channel_filter}) AS replies, "
                    "(SELECT COUNT(*) FROM conversations WHERE tenant_id = :t "
                    "AND status <> 'closed' "
                    f" AND assignee_user_id IS NULL{channel_filter}) AS unassigned_open, "
                    "(SELECT COUNT(*) FROM conversations WHERE tenant_id = :t "
                    "AND status <> 'closed' "
                    f" AND unread_count > 0{channel_filter}) AS waiting_unread"
                ),
                params,
            )
        ).first()

        first_response = (
            await session.execute(
                text(
                    "WITH first_in AS ("
                    " SELECT conversation_id, MIN(created_at) AS at FROM messages "
                    " WHERE tenant_id = :t AND direction = 'inbound' AND sender_type = 'customer' "
                    f" AND created_at >= :since{channel_filter} GROUP BY conversation_id), "
                    "first_out AS ("
                    " SELECT m.conversation_id, MIN(m.created_at) AS at FROM messages m "
                    " JOIN first_in f ON f.conversation_id = m.conversation_id "
                    " WHERE m.tenant_id = :t AND m.direction = 'outbound' "
                    " AND m.sender_type IN ('agent', 'ai') AND m.created_at >= f.at "
                    " GROUP BY m.conversation_id) "
                    "SELECT COUNT(*), "
                    " percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH "
                    "FROM (o.at - f.at))), "
                    " AVG(EXTRACT(EPOCH FROM (o.at - f.at))) "
                    "FROM first_in f JOIN first_out o ON o.conversation_id = f.conversation_id"
                ),
                params,
            )
        ).first()

        by_channel = (
            await session.execute(
                text(
                    "SELECT channel, "
                    "COUNT(*) FILTER (WHERE direction = 'inbound' AND sender_type = 'customer'), "
                    "COUNT(*) FILTER (WHERE direction = 'outbound' AND "
                    "sender_type IN ('agent','ai')) "
                    "FROM messages WHERE tenant_id = :t AND created_at >= :since "
                    f"{channel_filter} GROUP BY channel ORDER BY 2 DESC"
                ),
                params,
            )
        ).all()

        by_agent = (
            await session.execute(
                text(
                    "SELECT m.sender_user_id, COALESCE(NULLIF(u.full_name, ''), "
                    " split_part(u.email, '@', 1)), COUNT(*), COUNT(DISTINCT m.conversation_id) "
                    "FROM messages m LEFT JOIN users u ON u.id = m.sender_user_id "
                    "WHERE m.tenant_id = :t AND m.direction = 'outbound' "
                    "AND m.sender_type = 'agent' AND m.sender_user_id IS NOT NULL "
                    f"AND m.created_at >= :since{channel_filter.replace('channel', 'm.channel')} "
                    "GROUP BY m.sender_user_id, u.full_name, u.email ORDER BY 3 DESC LIMIT 50"
                ),
                params,
            )
        ).all()

        def _seconds(value):
            return round(float(value)) if value is not None else None

        return {
            "days": days,
            "since": since.isoformat(),
            "summary": {
                "new_conversations": int(summary[0] or 0),
                "resolved": int(summary[1] or 0),
                "inbound_messages": int(summary[2] or 0),
                "replies": int(summary[3] or 0),
                "unassigned_open": int(summary[4] or 0),
                "waiting_unread": int(summary[5] or 0),
            },
            "first_response": {
                "answered": int(first_response[0] or 0),
                "median_seconds": _seconds(first_response[1]),
                "average_seconds": _seconds(first_response[2]),
            },
            "by_channel": [
                {"channel": row[0], "inbound": int(row[1] or 0), "replies": int(row[2] or 0)}
                for row in by_channel
                if row[0]
            ],
            "by_agent": [
                {
                    "user_id": str(row[0]),
                    "name": row[1] or "",
                    "replies": int(row[2] or 0),
                    "conversations": int(row[3] or 0),
                }
                for row in by_agent
            ],
        }
