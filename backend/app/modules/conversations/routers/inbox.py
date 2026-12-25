"""Staff inbox and conversation management routes."""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.conversations.gateway.instagram_limits import InstagramLimitError, check_upload
from app.modules.conversations.gateway.messenger_media import (
    SENDABLE_REACTIONS,
    MessengerLimitError,
)
from app.modules.conversations.gateway.messenger_media import (
    check_upload as messenger_check_upload,
)
from app.modules.conversations.gateway.telegram_media import (
    TelegramLimitError,
)
from app.modules.conversations.gateway.telegram_media import (
    check_upload as telegram_check_upload,
)
from app.modules.conversations.gateway.whatsapp import REACTION_REMOVED
from app.modules.conversations.inbox import InboxQuery, decode_keyset
from app.modules.conversations.inbox_tools import (
    ConversationConsentService,
    InboxAutomationService,
    InboxReportService,
    ProductCardService,
    SavedReplyService,
)
from app.modules.conversations.outbound_media import (
    ABSOLUTE_MAX_BYTES,
    OutboundMediaSpec,
    check_caption,
    check_outbound_media,
    content_type_for,
    safe_filename,
)
from app.modules.conversations.outbound_media_service import OutboundMediaService
from app.modules.conversations.routers._deps import (
    AssignmentRuleRequest,
    AssignRequest,
    ConversationConsentRequest,
    ConversationNoteRequest,
    InboxAutomationRequest,
    ListStateRequest,
    ProductCardRequest,
    ReactionRequest,
    ReadSignalRequest,
    SavedReplyRequest,
    SavedReplyUseRequest,
    SendMessageRequest,
    TenantContext,
    TenantCtxDep,
    _inbox_page,
    _redact_inbox_item,
    require_permission,
)
from app.modules.conversations.service import ConversationService
from app.modules.platform.services import channel_access as _channel_access

logger = logging.getLogger(__name__)

_FILE_CHANNELS = ("whatsapp", "instagram", "messenger", "telegram", "webchat")

router = APIRouter(tags=["inbox"])


#: The provider error code inside a stored send failure, e.g.
#: ``whatsapp send failed: 400 {"error": {"code": 131030, ...}}``.
_ERROR_CODE_RE = re.compile(r'"code"\s*:\s*(-?\d+)')


def _send_error_code(error: str | None) -> int | None:
    """The Meta/provider error code buried in a stored send failure, or None.

    There is no ``error_code`` column — the worker stores ``str(exc)[:500]``,
    and the adapter's exception already embeds the provider's JSON body, so
    the code is recovered from the text at read time. The frontend maps the
    code to a sentence the owner can act on (friendlySendError); without it
    the bubble could only print the raw JSON. A failure the server wrote
    itself ("blocked by messaging policy: ...") carries no code and answers
    None — its text is already human-readable.
    """
    if not isinstance(error, str) or not error:
        return None
    tail = error[error.find("{") :]
    if tail.startswith("{"):
        try:
            body = json.loads(tail)
        except ValueError:
            body = None
        if isinstance(body, dict):
            nested = body.get("error")
            if isinstance(nested, dict) and isinstance(nested.get("code"), int):
                return nested["code"]
            if isinstance(body.get("code"), int):
                return body["code"]
    match = _ERROR_CODE_RE.search(error)
    return int(match.group(1)) if match else None


def _is_single_emoji(value: str) -> bool:
    """One emoji, any emoji — WhatsApp's rule for a reaction.

    A single emoji is not a single code point: ❤️ is a heart plus a variation
    selector, 👨‍👩‍👧 is joined with ZWJs, 👍🏽 carries a skin tone, 🇪🇬 is two
    regional indicators and 1️⃣ is a digit plus a keycap mark. Those joiners
    and modifiers are not counted; what remains must be exactly one base
    (two for a flag), and plain letters/digits/punctuation never count.
    """
    if any(ch.isspace() for ch in value):
        return False
    joiners = {"\u200d", "\ufe0f", "\u20e3"}
    bases = [ch for ch in value if ch not in joiners and not ("\U0001f3fb" <= ch <= "\U0001f3ff")]
    if not bases:
        return False
    if all("\U0001f1e6" <= ch <= "\U0001f1ff" for ch in bases):
        return len(bases) == 2  # a flag
    if len(bases) == 1 and bases[0] in "0123456789#*":
        return "\u20e3" in value  # a keycap, not a typed digit
    # ZWJ sequences (families, professions) are one emoji with several bases.
    if "\u200d" in value:
        return all(ord(ch) > 0x2000 for ch in bases)
    return len(bases) == 1 and ord(bases[0]) > 0x2000


async def _allowed_channels(ctx: TenantContext) -> set[str] | None:
    return await _channel_access.allowed_providers(
        ctx.session, ctx.tenant_id, ctx.user.id, ctx.role_code
    )


async def _sendable_channels(ctx: TenantContext) -> set[str] | None:
    """Providers this user may SEND on — the stricter can_send grant."""
    return await _channel_access.sendable_providers(
        ctx.session, ctx.tenant_id, ctx.user.id, ctx.role_code
    )


async def _channel_config(ctx: TenantContext, provider: str) -> dict | None:
    """The tenant's saved credentials for one connected channel (None when not connected)."""
    return await _channel_access.channel_credentials_config(ctx.session, ctx.tenant_id, provider)


async def _ensure_channel_access(ctx: TenantContext, conversation) -> None:
    allowed = await _allowed_channels(ctx)
    if allowed is not None and conversation.channel not in allowed:
        raise PermissionDeniedError("channel is not enabled for this user")


async def _ensure_channel_send(ctx: TenantContext, conversation) -> None:
    """The SEND enforcement point: visibility is not permission to reply.

    The owner console can set can_send=False on a member (view-only); the
    send route used to check is_enabled alone, so the advertised control was
    inert (deep self-review HIGH).
    """
    sendable = await _sendable_channels(ctx)
    if sendable is not None and conversation.channel not in sendable:
        raise PermissionDeniedError("sending is not enabled for this user on this channel")


async def _is_demo_seeded(ctx: TenantContext, conversation) -> bool:
    return await ConversationService.is_demo_seeded_conversation(
        ctx.session, ctx.tenant_id, conversation.id
    )


@router.get("/conversations")
async def list_conversations(
    ctx: TenantCtxDep,
    status: str | None = None,
    customer_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """The conversation list, served by the §137 inbox read model.

    Wire shape is unchanged; the read behind it is one statement instead of
    two, and it no longer runs out of the write service.
    """
    before_at, before_id = decode_keyset(cursor) if cursor else (None, None)
    rows = await InboxQuery.page(
        ctx.session,
        ctx.tenant_id,
        status=status,
        customer_id=customer_id,
        channels=await _allowed_channels(ctx),
        limit=limit + 1,
        before_at=before_at,
        before_id=before_id,
    )
    page, next_cursor = _inbox_page(rows, limit)
    return {
        "items": [
            {
                key: _redact_inbox_item(item, permission_codes=ctx.permission_codes)[key]
                for key in (
                    "id",
                    "customer_id",
                    "customer_name",
                    "customer_phone",
                    "channel",
                    "status",
                    "unread_count",
                    "assignee_user_id",
                    "last_message_at",
                    "pinned_at",
                    "muted_until",
                    "archived_at",
                    "marked_unread",
                )
            }
            for item in page
        ],
        "next_cursor": next_cursor,
    }


@router.get("/inbox")
async def inbox_query(
    ctx: TenantCtxDep,
    status: str | None = None,
    assignee_user_id: uuid.UUID | None = None,
    unassigned: bool = False,
    channel: str | None = None,
    customer_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    archived: bool | None = None,
    search: str | None = None,
    unread_only: bool = False,
    waiting_only: bool = False,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """§137 ``InboxQuery``: the whole inbox page in one read.

    Conversation + customer + last message + assignment + unread + SLA clock,
    with §99's views (``my`` / ``unassigned`` / status slices) expressed as SQL
    predicates. Before this endpoint had a read model of its own it answered
    none of the last-message or SLA columns and the browser joined ``/sla/risk``
    into it; the filters it does have now are why "My Inbox" can page correctly.

    ``conversation_id`` reads ONE row back by id — the open conversation the
    poll refreshes even when the current filter excludes it (a colleague
    reassigned it away, it was archived). The channel allowlist still
    applies, so a row on a channel the caller may not see answers empty,
    exactly as the list does; and with no ``archived`` named, that one row
    answers archived or not. Every other caller keeps the old default:
    no ``archived`` means the unarchived list.
    """
    before_at, before_id = decode_keyset(cursor) if cursor else (None, None)
    rows = await InboxQuery.page(
        ctx.session,
        ctx.tenant_id,
        status=status,
        assignee_user_id=assignee_user_id,
        unassigned=unassigned,
        channel=channel,
        channels=await _allowed_channels(ctx),
        customer_id=customer_id,
        conversation_id=conversation_id,
        archived=archived if archived is not None else (None if conversation_id else False),
        search=search,
        unread_only=unread_only,
        waiting_only=waiting_only,
        limit=limit + 1,
        before_at=before_at,
        before_id=before_id,
    )
    page, next_cursor = _inbox_page(rows, limit)
    # Whole-inbox per-channel counts ride along (B-05): badges/filter counts
    # must not be sums of this page. Only on the first page — a cursor page
    # does not need them and polling refreshes them with the first page. A
    # one-row read-back is not a page either: its caller already holds the
    # counts from the list poll beside it.
    counts = (
        await InboxQuery.counts(
            ctx.session,
            ctx.tenant_id,
            channels=await _allowed_channels(ctx),
            user_id=ctx.user.id,
        )
        if cursor is None and conversation_id is None
        else None
    )
    return {
        "items": [_redact_inbox_item(i, permission_codes=ctx.permission_codes) for i in page],
        "next_cursor": next_cursor,
        "counts": counts,
    }


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    ctx: TenantCtxDep,
    conversation_id: uuid.UUID,
    cursor: str | None = None,
    after_cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    # after_cursor = delta read: only messages newer than the boundary
    # the client already holds (realtime ticks used to re-download the
    # newest 50 whole). Same cursor encoding as the before page.
    before_created_at, before_id = decode_cursor(cursor) if cursor else (None, None)
    after_created_at, after_id = decode_cursor(after_cursor) if after_cursor else (None, None)
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    # The service fetches newest-first (keyset) and returns oldest-first for
    # display; the extra (oldest) row only signals that more history exists.
    rows = await ConversationService.list_messages(
        ctx.session,
        ctx.tenant_id,
        conversation_id,
        limit=limit + 1,
        before_created_at=before_created_at,
        before_id=before_id,
        after_created_at=after_created_at,
        after_id=after_id,
    )
    next_cursor = None
    if after_created_at is not None:
        # Forward page: overflow is the NEWEST row; the boundary for the
        # next delta is the last displayed row.
        if len(rows) > limit:
            rows = rows[:limit]
        if rows:
            next_cursor = encode_cursor(rows[-1].created_at, rows[-1].id)
    elif len(rows) > limit:
        rows = rows[1:]  # drop the overflow row (oldest) from the display page
        boundary = rows[0]  # oldest displayed row = next page's keyset boundary
        next_cursor = encode_cursor(boundary.created_at, boundary.id)
    on_page = {m.id for m in rows}
    outside_page = await ConversationService.quoted_targets(
        ctx.session,
        ctx.tenant_id,
        conversation_id,
        [
            m.reply_to_message_id
            for m in rows
            if m.reply_to_message_id and m.reply_to_message_id not in on_page
        ],
    )
    storage_keys = await ConversationService.attachment_storage_keys(
        ctx.session, ctx.tenant_id, [message.id for message in rows]
    )
    media_urls = {}
    if storage_keys:
        from app.core.storage import get_storage

        storage = get_storage()
        for message_id, key in storage_keys.items():
            try:
                media_urls[message_id] = storage.signed_url(key)
            except Exception:
                logger.exception(
                    "media.signed_url_failed tenant=%s message=%s",
                    ctx.tenant_id,
                    message_id,
                )
                # A durable private object must never fall back to its expired
                # provider URL when signing fails.
                media_urls[message_id] = None
    enriched = await _enrich_carts(ctx, rows)
    return {
        "items": _present_messages(rows, media_urls, outside_page, enriched),
        "next_cursor": next_cursor,
    }


async def _enrich_carts(ctx: TenantContext, rows) -> dict:
    """Retailer ids in catalog carts -> FIHRIST name/price/stock, one query for the page.

    The price shown is OUR price from the variant, never the number the customer's phone
    sent (`shown_price` stays in the payload for reference and is labelled as theirs).
    A retailer id we do not know stays unenriched — the card says so instead of guessing.
    """
    from app.modules.conversations.gateway.whatsapp_catalog import variant_id_from_retailer
    from app.modules.conversations.gateway.whatsapp_order import parse_order

    retailer_ids: set[str] = set()
    for m in rows:
        if m.content_type == "order" and m.direction == "inbound" and not m.deleted:
            cart = parse_order((m.payload or {}).get("raw"))
            if cart:
                retailer_ids.update(i["retailer_id"] for i in cart["items"])
    if not retailer_ids:
        return {}
    skus = [r for r in retailer_ids if variant_id_from_retailer(r) is None]
    variant_ids = [v for r in retailer_ids if (v := variant_id_from_retailer(r))]
    from sqlalchemy import text as _text

    found = (
        await ctx.session.execute(
            _text(
                "SELECT v.id, v.sku, v.option_values, v.price, p.title, "
                "(SELECT url FROM product_images i WHERE i.tenant_id = :t "
                " AND i.product_id = p.id AND (i.variant_id = v.id OR i.variant_id IS NULL) "
                " ORDER BY (i.variant_id IS NULL), i.position LIMIT 1) AS image_url, "
                "COALESCE((SELECT SUM(on_hand - quarantined - reserved) "
                "FROM inventory_balances b WHERE b.tenant_id = :t AND b.variant_id = v.id), 0) "
                "AS stock, (SELECT currency FROM tenants WHERE id = :t) AS currency "
                "FROM product_variants v JOIN products p ON p.id = v.product_id "
                "WHERE v.tenant_id = :t AND p.tenant_id = :t "
                "AND (v.sku = ANY(:skus) OR v.id::text = ANY(:vids))"
            ),
            {"t": ctx.tenant_id, "skus": skus, "vids": variant_ids},
        )
    ).all()
    out: dict = {}
    for row in found:
        options = row[2] or {}
        label = " / ".join(str(v) for v in options.values() if v)
        entry = {
            "variant_id": str(row[0]),
            "name": row[4],
            "variant_label": label,
            "price": str(row[3]),
            "currency": row[7] or "EGP",
            "image_url": (
                row[5] if isinstance(row[5], str) and row[5].startswith("https://") else None
            ),
            "stock": int(row[6] or 0),
        }
        if row[1]:
            out[row[1]] = entry
        out[f"fihrist:{row[0]}"] = entry
    return {r: out[r] for r in retailer_ids if r in out}


def _present_messages(
    rows, media_urls: dict, outside_page: dict | None = None, enriched: dict | None = None
) -> list[dict]:
    """Shape a page of messages the way a chat client draws them.

    A reaction is not a message of its own: WhatsApp shows it as a small emoji
    under the message it targets. We store it as a row (it arrives as one), so
    fold each reaction into its target here and drop the row from the list.
    Only the newest reaction per sender counts (WhatsApp lets a person change
    or remove theirs; an empty emoji removes it).
    """
    by_id = {m.id: m for m in rows}
    quotable = {**(outside_page or {}), **by_id}
    reactions: dict = {}
    # Order by when the PROVIDER says it happened: two reactions in one webhook
    # batch share a database timestamp, so created_at alone cannot tell which
    # is the newer one.
    for m in sorted(rows, key=_provider_order):
        if m.content_type != "reaction" or m.reply_to_message_id not in by_id:
            continue
        emoji = (m.body or "").strip()
        reactions.setdefault(m.reply_to_message_id, {})[m.direction] = (
            "" if emoji == REACTION_REMOVED else emoji
        )

    items: list[dict] = []
    for m in rows:
        if m.content_type == "reaction" and m.reply_to_message_id in by_id:
            continue  # shown on its target, not as a line of its own
        quoted = quotable.get(m.reply_to_message_id) if m.reply_to_message_id else None
        items.append(
            {
                "id": str(m.id),
                "direction": m.direction,
                "sender_type": m.sender_type,
                # Where an OUTBOUND message came from: "whatsapp_business_app" for a reply the
                # merchant typed on their phone (an echo), "whatsapp_history" for one imported
                # from the app's own log, None for anything sent here. The bubble labels it, so
                # a human reply from the phone is never drawn as the AI's.
                "source": _message_source(m),
                "body": None if m.deleted else m.body,
                "media_url": None if m.deleted else media_urls.get(m.id, m.media_url),
                "media_type": None if m.deleted else m.media_type,
                # The name an agent's document was sent under (None for inbound media).
                "filename": None if m.deleted else (m.provider_metadata or {}).get("filename"),
                "content_type": m.content_type,
                "card": None if m.deleted else _present_card(m),
                "status": m.status,
                # Why this send failed (provider refusal, closed window, dead
                # token). The bubble shows it with a Retry button; without the
                # field the frontend could only draw a silent red icon.
                "error": None if m.deleted else m.error,
                # The provider's numeric error code (131030, 190, ...) recovered
                # from the stored failure text — the frontend maps it to a
                # sentence the owner can act on. None for failures the server
                # wrote itself, whose text is already human-readable.
                "error_code": None if m.deleted else _send_error_code(m.error),
                "edited": bool(m.edited),
                "deleted": bool(m.deleted),
                "created_at": m.created_at.isoformat(),
                "reply_to": _present_quote(m, quoted),
                "reactions": [e for e in (reactions.get(m.id) or {}).values() if e],
                # What WE reacted with, so the menu can offer to withdraw it.
                "my_reaction": (reactions.get(m.id) or {}).get("outbound") or "",
                # The tap-to-reply buttons we sent under this message (Instagram).
                "quick_replies": [] if m.deleted else _quick_replies(m),
                # The buttons / list / link button we sent (WhatsApp), for the bubble to draw.
                "interactive": None if m.deleted else _present_interactive(m),
                # A cart the customer sent from the catalog (WhatsApp): products and quantities.
                "order": None if m.deleted else _present_order(m, enriched or {}),
                # The structured half of a WhatsApp message: a place with coordinates, a contact
                # card, or the id of the option the customer tapped. The body keeps the one-line
                # text the list needs; this is what a map, a card or a bot routes on.
                "structured": None if m.deleted else _present_structured(m),
                # A WhatsApp call event, drawn as the call bubble the real
                # app shows instead of a system pill.
                "call": None if m.deleted else _present_call(m),
                "telegram_sender": None
                if m.deleted
                else ((m.provider_metadata or {}).get("telegram") or {}).get("sender_name")
                if isinstance((m.provider_metadata or {}).get("telegram"), dict)
                else None,
                "telegram_poll": None
                if m.deleted
                else (m.provider_metadata or {}).get("telegram_poll"),
            }
        )
    return items


_CALL_EVENTS = {"connect", "terminate", "call_recording_available", "call_transcription_available"}


def _present_call(m) -> dict | None:
    """The checked call shape; anything else falls back to the note text."""
    meta = m.provider_metadata if isinstance(m.provider_metadata, dict) else {}
    call = meta.get("whatsapp_call")
    if not isinstance(call, dict) or call.get("event") not in _CALL_EVENTS:
        return None
    out = {
        "event": call["event"],
        "direction": "outbound" if call.get("direction") == "outbound" else "inbound",
    }
    duration = call.get("duration")
    if isinstance(duration, int) and 0 < duration <= 86400:
        out["duration"] = duration
    if isinstance(call.get("status"), str) and call["status"][:32].isprintable():
        out["status"] = call["status"][:32]
    return out


def _message_source(m) -> str | None:
    """The import origin stamped on a message, or None for a live one."""
    meta = m.provider_metadata if isinstance(m.provider_metadata, dict) else {}
    source = meta.get("imported_from")
    if not isinstance(source, str):
        return None
    return source.strip() or None


_CARD_KEYS = ("share", "story_reply", "story_mention")


def _present_interactive(m) -> dict | None:
    """The interactive message we sent, rebuilt and checked, or None.

    Never the stored dict as-is: it is run through the same builder that produced what Meta got,
    so the browser only ever sees a checked shape, and a row whose spec no longer passes (a rule
    that tightened since) shows its plain text instead of failing the whole conversation.
    """
    spec = (m.provider_metadata or {}).get("interactive")
    if not spec or m.direction != "outbound":
        return None
    from app.modules.conversations.gateway.whatsapp_interactive import build_interactive

    try:
        return build_interactive(spec)
    except ValidationError:
        return None


def _present_order(m, enriched: dict | None = None) -> dict | None:
    """The cart a customer sent, re-read through the same checker that produced its summary.

    The stored webhook body never leaves as-is: only the checked shape does, so a hostile or
    broken payload cannot put anything else on the agent's screen. Customer messages only.
    """
    if m.content_type != "order" or m.direction != "inbound":
        return None
    payload = m.payload if isinstance(m.payload, dict) else {}
    from app.modules.conversations.gateway.whatsapp_order import parse_order

    cart = parse_order(payload.get("raw"))
    if cart is None:
        return None
    known = enriched or {}
    total = 0.0
    priced = True
    for item in cart["items"]:
        entry = known.get(item["retailer_id"])
        item["product"] = entry
        if entry is None:
            priced = False
        else:
            total += float(entry["price"]) * item["quantity"]
    cart["total"] = round(total, 2) if priced and cart["items"] else None
    cart["currency"] = next(
        (i["product"]["currency"] for i in cart["items"] if i.get("product")), None
    )
    return cart


def _present_structured(m) -> dict | None:
    """The checked structured payload of a WhatsApp message, or None.

    Rebuilt from the stored webhook body at read time, so a row written before this existed still
    shows its map pin or its contact card, and a row whose payload no longer passes (a shape Meta
    changed) falls back to its plain text instead of failing the thread.
    """
    if m.direction != "inbound":
        # What WE shared (the shop's location, a contact card) is rebuilt from
        # the spec stored at send time through the same builders Meta got, so
        # the bubble draws the real card instead of the one-line preview text.
        stored = getattr(m, "provider_metadata", None)
        meta = stored if isinstance(stored, dict) else {}
        from app.modules.conversations.gateway.whatsapp_structured import (
            build_contacts,
            build_location,
            parse_contacts,
            parse_location,
        )

        try:
            if m.content_type == "location" and meta.get("location"):
                location = parse_location({"location": build_location(meta["location"])})
                return {"type": "location", **location} if location else None
            if m.content_type == "contact" and meta.get("contacts"):
                contacts = parse_contacts({"contacts": build_contacts(meta["contacts"])})
                return {"type": "contacts", "contacts": contacts} if contacts else None
        except ValidationError:
            return None
        return None
    payload = m.payload if isinstance(m.payload, dict) else {}
    from app.modules.conversations.gateway.whatsapp_structured import structured_payload

    return structured_payload(str(m.content_type or ""), payload.get("raw"))


def _quick_replies(m) -> list[str]:
    meta = m.provider_metadata or {}
    raw = meta.get("quick_replies") or meta.get("instagram_quick_replies")
    return [t for t in raw if isinstance(t, str)] if isinstance(raw, list) else []


def _present_card(m) -> dict | None:
    """The shared post, the story someone replied to, the story that mentioned us, or the ad.

    Instagram sends these as links, not files. Only the known shapes leave here, with a web link
    (https) and a short title: the raw webhook body never reaches the browser. A Click-to-Messenger
    / Click-to-Direct referral rides the same field, because it is the same kind of thing — context
    about how the thread started, not a message the customer wrote.
    """
    referral = _present_referral(m)
    if referral is not None:
        return referral
    payload = m.payload if isinstance(m.payload, dict) else {}
    raw = payload.get("raw") if isinstance(payload.get("raw"), dict) else {}
    ig = raw.get("_ig") if isinstance(raw.get("_ig"), dict) else {}
    for key in _CARD_KEYS:
        data = ig.get(key)
        if isinstance(
            data, str
        ):  # a reply-to-story arrives as {"story": {"url": ...}} or a bare url
            data = {"url": data}
        if not isinstance(data, dict):
            continue
        url = data.get("url")
        url = url if isinstance(url, str) and url.startswith("https://") else None
        title = data.get("title")
        title = title[:200] if isinstance(title, str) and title.strip() else None
        kind = data.get("kind") if key == "share" and isinstance(data.get("kind"), str) else key
        return {"type": key, "kind": kind, "url": url, "title": title}
    return None


def _provider_order(m) -> tuple:
    # Staff reactions carry no provider timestamp, and created_at is the
    # TRANSACTION timestamp (func.now()): a react and its withdrawal in one
    # transaction share it exactly, so the fold order was whatever the
    # unordered select returned — a withdrawn heart could win. The staff
    # path stamps reacted_at (epoch, sub-second) at creation; inbound rows
    # fall back to the provider's own timestamp.
    reacted_at = (m.provider_metadata or {}).get("reacted_at")
    try:
        return (m.created_at, float(reacted_at))
    except (TypeError, ValueError):
        pass
    raw = ((m.payload or {}).get("raw") or {}).get("timestamp")
    try:
        provider_time = float(raw)
    except (TypeError, ValueError):
        provider_time = 0.0
    return (m.created_at, provider_time)


def _present_referral(m) -> dict | None:
    """The ad or m.me link that started the conversation, as a card, or None.

    `_referral_details` already checked the shape when the message was ingested; this reads the
    stored copy and keeps only printable strings, so an old row written before that check existed
    cannot put anything odd on the screen either.
    """
    stored = (getattr(m, "provider_metadata", None) or {}).get("referral")
    if not isinstance(stored, dict) or not stored:
        return None
    fields = {
        name: stored[name][:255]
        for name in ("source", "type", "ref", "ad_id", "ref_source", "headline")
        if isinstance(stored.get(name), str) and stored[name].strip()
    }
    if not fields:
        return None
    return {
        "type": "referral",
        "kind": "ad" if str(fields.get("source") or "").upper() == "ADS" else "link",
        "url": None,
        "title": fields.get("headline") or fields.get("ref") or fields.get("source"),
        **fields,
    }


def _present_quote(m, quoted) -> dict | None:
    """The quoted message a reply shows above its text, or None if not a reply."""
    if quoted is None:
        # We never stored the target (older than our history): keep the fact it
        # was a reply so the client can draw an unavailable-quote placeholder.
        if (m.provider_metadata or {}).get("reply_to_provider_id") and m.content_type != "reaction":
            return {"id": None, "available": False}
        return None
    return {
        "id": str(quoted.id),
        "available": not quoted.deleted,
        "direction": quoted.direction,
        "content_type": quoted.content_type,
        "body": None if quoted.deleted else (quoted.body or "")[:200],
    }


@router.post("/conversations/{conversation_id}/media", status_code=201)
async def upload_media(
    conversation_id: uuid.UUID,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Store a file an agent is about to send. The raw file is the request body.

    The response carries a ``media_id``; the send request names it. Nothing
    reaches the customer from here.
    """
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    await _ensure_channel_send(ctx, conversation)
    if conversation.channel not in _FILE_CHANNELS:
        raise ValidationError(
            "sending files is only available on WhatsApp, Instagram, Messenger, "
            "Telegram and website chat"
        )
    if conversation.status == "closed":
        raise ConflictError("conversation is closed")

    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > ABSOLUTE_MAX_BYTES:
            raise ValidationError(
                "the file is too large to send on WhatsApp",
                details={"reason": "too_large", "max_bytes": ABSOLUTE_MAX_BYTES},
            )
    if conversation.channel == "instagram":
        # Instagram has its own formats and sizes (jpg/png only, pdf only, 8 MB per image):
        # WhatsApp's rules would let through files Instagram then refuses.
        try:
            ig = check_upload(request.headers.get("content-type"), bytes(chunks))
        except InstagramLimitError as exc:
            raise ValidationError(str(exc), details={"reason": exc.code}) from exc
        spec = OutboundMediaSpec(
            mime=ig.mime,
            # The inbox calls a PDF a "document"; Instagram's Send API calls it a "file".
            kind="document" if ig.kind == "file" else ig.kind,
            size=ig.size,
            filename=safe_filename(_decoded_filename(request.headers.get("x-filename"))),
        )
    elif conversation.channel == "webchat":
        # Our own surface: the same allowlist the visitor upload obeys, so a
        # file staff send is always one the widget can render.
        from app.modules.conversations.webchat_media import check_webchat_media

        wc = check_webchat_media(
            content_type=request.headers.get("content-type"),
            data=bytes(chunks),
            filename=_decoded_filename(request.headers.get("x-filename")),
        )
        spec = OutboundMediaSpec(mime=wc.mime, kind=wc.kind, size=wc.size, filename=wc.filename)
    elif conversation.channel in ("messenger", "telegram"):
        # Each has its own formats and sizes, and a file it would refuse must fail here, while
        # the agent can still pick another, not after it was "sent".
        check = (
            messenger_check_upload if conversation.channel == "messenger" else telegram_check_upload
        )
        try:
            up = check(request.headers.get("content-type"), bytes(chunks))
        except (MessengerLimitError, TelegramLimitError) as exc:
            raise ValidationError(str(exc), details={"reason": exc.code}) from exc
        spec = OutboundMediaSpec(
            mime=up.mime,
            # The inbox calls a Messenger "file" a "document".
            kind="document" if up.kind == "file" else up.kind,
            size=up.size,
            filename=safe_filename(_decoded_filename(request.headers.get("x-filename"))),
        )
    else:
        spec = check_outbound_media(
            content_type=request.headers.get("content-type"),
            data=bytes(chunks),
            filename=_decoded_filename(request.headers.get("x-filename")),
            as_sticker=request.headers.get("x-as-sticker", "").lower() == "true",
        )
    attachment = await OutboundMediaService.store_upload(
        ctx.session, ctx.tenant_id, conversation_id=conversation_id, spec=spec, data=bytes(chunks)
    )
    return {
        "media_id": str(attachment.id),
        "kind": spec.kind,
        "content_type": spec.mime,
        "size": spec.size,
        "filename": spec.filename,
    }


def _decoded_filename(raw: str | None) -> str | None:
    """The browser percent-encodes the name so a non-ASCII one survives a header."""
    from urllib.parse import unquote

    return unquote(raw) if raw else None


class StartConversationRequest(BaseModel):
    channel: str = Field(max_length=31)
    phone: str = Field(min_length=7, max_length=32)
    name: str | None = Field(default=None, max_length=200)


@router.post("/conversations/start", status_code=201)
async def start_conversation(
    body: StartConversationRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Start a chat the API actually allows starting.

    Only WhatsApp can initiate (an approved template outside the 24h
    window); Instagram/Messenger/Telegram cannot message first, so they
    are refused honestly instead of drawing a dead new-chat button.
    """
    if body.channel != "whatsapp":
        raise ValidationError(
            "this channel cannot start a conversation; the customer must write first"
        )
    from app.modules.customers.services.customer import CustomerService

    digits = re.sub(r"\D", "", body.phone)
    if not 7 <= len(digits) <= 15:
        raise ValidationError("that phone number cannot be used")
    customer = await CustomerService.get_or_create_by_identity(
        ctx.session,
        ctx.tenant_id,
        "whatsapp",
        digits,
        name=(body.name or "").strip() or None,
        phone=body.phone,
    )
    if customer.is_blocked:
        raise ValidationError("that customer is unavailable")
    conversation = await ConversationService.get_or_create(
        ctx.session, ctx.tenant_id, customer_id=customer.id, channel="whatsapp"
    )
    return {"conversation_id": str(conversation.id), "customer_id": str(customer.id)}


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def send_message(
    conversation_id: uuid.UUID,
    body: SendMessageRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    from app.core.events.writer import add_outbox_event

    # A reply addressed to the folded row is a reply on the survivor
    # conversation its history moved to — resolve before the closed /
    # quoted-message / media checks, which all speak about the thread
    # the message will actually land in.
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    conversation_id = conversation.id
    demo_seeded = await _is_demo_seeded(ctx, conversation)
    if not demo_seeded:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
        if conversation.status == "closed":
            raise ConflictError("conversation is closed")
    instagram_extra = body.instagram_heart or bool(body.instagram_share_post_id)
    if instagram_extra:
        if conversation.channel != "instagram":
            raise ValidationError("a heart or a shared post can only be sent on Instagram")
        if body.instagram_heart and body.instagram_share_post_id:
            raise ValidationError("send either a heart or a post, not both")
        if body.body or body.template_name or body.media_id is not None:
            raise ValidationError("a heart or a shared post carries nothing else")
    requested_quick = (
        body.quick_replies if body.quick_replies is not None else body.instagram_quick_replies
    )
    quick_replies = [t.strip() for t in (requested_quick or []) if t and t.strip()]
    if requested_quick is not None:
        if conversation.channel not in ("instagram", "messenger", "telegram"):
            raise ValidationError(
                "quick replies can only be sent on Instagram, Messenger or Telegram"
            )
        if not quick_replies:
            raise ValidationError("a quick reply needs a title")
        if not body.body or body.media_id is not None or body.template_name or instagram_extra:
            raise ValidationError("quick replies go under a plain text message")
        if any(len(t) > 20 for t in quick_replies):
            raise ValidationError("a quick reply is at most 20 characters")
        if len(set(quick_replies)) != len(quick_replies):
            raise ValidationError("quick replies must be different from each other")
    interactive_text: str | None = None
    if body.interactive is not None:
        if conversation.channel != "whatsapp":
            raise ValidationError("buttons and lists can only be sent on WhatsApp")
        if body.template_name or body.media_id is not None or instagram_extra or quick_replies:
            raise ValidationError("an interactive message carries nothing else")
        # Its text lives in the spec; a separate `body` would be silently ignored.
        if body.body:
            raise ValidationError("write the text inside the interactive message, not beside it")
        from app.modules.conversations.gateway.whatsapp_interactive import preview_text

        interactive_text = preview_text(body.interactive)  # raises, naming the bad field
        if body.interactive.get("kind") == "order_status":
            # Meta's order_status updates an order_details (WhatsApp Payments) reference.
            # Payments is not offered to Egyptian numbers, so without a payments
            # configuration on this tenant the send would only fail at Meta — refuse here
            # with the reason, and point at the utility template that does work.
            from app.modules.conversations import whatsapp_channel_state as _state

            state = await _state.channel_state(ctx.session, ctx.tenant_id)
            if not state["payments_enabled"]:
                raise ConflictError(
                    "حالة الطلب order_status مرتبطة بـWhatsApp Payments غير المتاحة "
                    "للأرقام المصرية — أرسل تحديث الطلب كقالب utility"
                )
    shared_text: str | None = None
    shared_kwargs: dict = {}
    if body.location is not None or body.contacts is not None:
        if conversation.channel != "whatsapp":
            raise ValidationError("a location or contact card can only be sent on WhatsApp")
        if body.location is not None and body.contacts is not None:
            raise ValidationError("send a location or a contact card, not both")
        if (
            body.body
            or body.template_name
            or body.media_id is not None
            or instagram_extra
            or quick_replies
            or interactive_text is not None
        ):
            raise ValidationError("a location or contact card carries nothing else")
        from app.modules.conversations.gateway.whatsapp_structured import (
            build_contacts,
            build_location,
            contacts_preview,
            location_preview,
        )

        if body.location is not None:
            location = build_location(body.location)  # raises, naming the bad field
            shared_text = location_preview(location)
            shared_kwargs = {
                "content_type": "location",
                "provider_metadata": {"location": location},
            }
        else:
            contacts = build_contacts(body.contacts)
            shared_text = contacts_preview(contacts)
            shared_kwargs = {
                "content_type": "contact",
                "provider_metadata": {"contacts": contacts},
            }
    if (
        not body.body
        and not body.template_name
        and body.media_id is None
        and not instagram_extra
        and interactive_text is None
        and shared_text is None
    ):
        raise ValidationError("message needs body, media_id or template_name")
    if body.media_id is not None and body.template_name:
        raise ValidationError("a template cannot carry an uploaded file")
    if body.media_id is not None and conversation.channel == "instagram" and body.body:
        # An Instagram attachment is a message of its own: text beside it would be dropped
        # without a word, so it is refused. The text goes as its own message.
        raise ValidationError(
            "an Instagram file cannot have a caption; send the text as its own message",
            details={"reason": "caption_not_allowed"},
        )
    if body.reply_to_message_id is not None:
        # The quoted message must belong to THIS conversation. Anything else is
        # reported as not found, so the answer never confirms that a message
        # exists in some other customer's conversation.
        from sqlalchemy import select as _select

        from app.modules.conversations.models import Message as _Message

        found = (
            await ctx.session.execute(
                _select(_Message.id).where(
                    _Message.tenant_id == ctx.tenant_id,
                    _Message.conversation_id == conversation_id,
                    _Message.id == body.reply_to_message_id,
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError("quoted message not found")

    media = None
    caption = body.body
    media_kwargs: dict = {}
    if body.instagram_heart:
        # Stored like an incoming heart (a sticker holding the heart): both look the same.
        caption = "\u2764\ufe0f"
        media_kwargs = {"content_type": "sticker", "provider_metadata": {"instagram_heart": True}}
    elif body.instagram_share_post_id:
        post_id = body.instagram_share_post_id.strip()
        if not post_id.isdigit():
            raise ValidationError("not an Instagram post id")
        caption = None
        media_kwargs = {
            "content_type": "share",
            "provider_metadata": {"instagram_share_post_id": post_id},
        }
    elif quick_replies:
        media_kwargs = {"provider_metadata": {"quick_replies": quick_replies}}
    elif interactive_text is not None:
        caption = interactive_text
        media_kwargs = {
            "content_type": "interactive",
            "provider_metadata": {"interactive": body.interactive},
        }
    elif shared_text is not None:
        caption = shared_text
        media_kwargs = shared_kwargs
    if body.media_id is not None:
        media = await OutboundMediaService.claim(
            ctx.session, ctx.tenant_id, media_id=body.media_id, conversation_id=conversation_id
        )
        kind = media.kind or "document"
        caption = check_caption(kind, body.body)
        media_kwargs = {
            "media_url": f"s3://{media.storage_key}",
            "media_type": kind,
            "content_type": content_type_for(kind),
            # The size travels with the message so the send worker can check it against the
            # channel's limit (an Instagram signed link has no file extension to read it from).
            "provider_metadata": {"filename": media.filename, "media_size_bytes": media.size},
        }

    # The policy decision lives in ConversationService.add_message so that the
    # AI, automation and campaigns are bound by exactly the same rule.
    message = await ConversationService.add_message(
        ctx.session,
        ctx.tenant_id,
        conversation_id=conversation_id,
        direction="outbound",
        sender_type="agent",
        body=caption,
        sender_user_id=ctx.user.id,
        template_name=body.template_name,
        template_vars=body.template_vars,
        reply_to_message_id=body.reply_to_message_id,
        **media_kwargs,
    )
    if media is not None:
        await OutboundMediaService.attach(ctx.session, media, message)
    if demo_seeded:
        # Stored locally as sent; nothing leaves FIHRIST.
        return {"id": str(message.id), "status": message.status}
    await add_outbox_event(
        ctx.session,
        aggregate_type="message",
        aggregate_id=message.id,
        event_type="message.outbound",
        tenant_id=ctx.tenant_id,
        payload={"message_id": str(message.id), "conversation_id": str(message.conversation_id)},
    )
    return {"id": str(message.id), "status": message.status}


@router.post("/conversations/{conversation_id}/messages/{message_id}/retry")
async def retry_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Re-send a message that failed — the same authorization as sending.

    Only from ``failed`` (the service's conditional claim refuses anything
    else, so a second retry while one is in flight is a 409, never a second
    send). The message is re-queued and a fresh ``message.outbound`` event is
    staged in the same transaction, so "row re-queued + work queued" is
    atomic; the worker's QUEUED→SENDING claim is what actually sends it.
    """
    from app.core.events.writer import add_outbox_event

    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    demo_seeded = await _is_demo_seeded(ctx, conversation)
    if not demo_seeded:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
    message = await ConversationService.retry_failed_message(
        ctx.session, ctx.tenant_id, conversation_id, message_id
    )
    if demo_seeded:
        return {"id": str(message.id), "status": message.status}
    await add_outbox_event(
        ctx.session,
        aggregate_type="message",
        aggregate_id=message.id,
        event_type="message.outbound",
        tenant_id=ctx.tenant_id,
        payload={"message_id": str(message.id), "conversation_id": str(message.conversation_id)},
    )
    return {"id": str(message.id), "status": message.status}


@router.post("/conversations/{conversation_id}/messages/{message_id}/reaction", status_code=201)
async def react_to_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: ReactionRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """React to a message with an emoji (an empty emoji withdraws ours).

    It travels as a message of its own (queued, sent by the worker) so it gets the
    same channel policy, access checks and delivery tracking as any other send.
    """
    from sqlalchemy import select as _select

    from app.core.events.writer import add_outbox_event
    from app.modules.conversations.models import Message as _Message

    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    conversation_id = conversation.id
    demo_seeded = await _is_demo_seeded(ctx, conversation)
    if not demo_seeded:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
        if conversation.status == "closed":
            raise ConflictError("conversation is closed")
    if not demo_seeded and conversation.channel not in (
        "whatsapp",
        "instagram",
        "messenger",
        "telegram",
    ):
        raise ValidationError(
            "reactions are only supported on WhatsApp, Instagram, Messenger and Telegram"
        )
    emoji = body.emoji.strip()
    if emoji and not _is_single_emoji(emoji):
        raise ValidationError("reaction must be a single emoji")
    if (
        not demo_seeded
        and conversation.channel == "messenger"
        and emoji
        and emoji not in SENDABLE_REACTIONS
    ):
        # Messenger takes a reaction as a sender action naming one of its six emoji, and Meta
        # refuses any other with an error. Refuse it here, with a message the agent can read.
        raise ValidationError("Messenger only accepts its own six reaction emoji")
    if (
        not demo_seeded
        and conversation.channel == "instagram"
        and emoji
        and emoji not in ("\u2764\ufe0f", "\u2764")
    ):
        # Instagram's Send API lets a business react with the heart only.
        raise ValidationError("Instagram only lets a business react with a heart")

    target = (
        await ctx.session.execute(
            _select(_Message).where(
                _Message.tenant_id == ctx.tenant_id,
                _Message.conversation_id == conversation_id,
                _Message.id == message_id,
            )
        )
    ).scalar_one_or_none()
    # A reaction to another conversation's message is reported as not found, the
    # same answer as a message that does not exist.
    if target is None:
        raise NotFoundError("message not found")
    if target.deleted or target.content_type == "reaction" or not target.channel_message_id:
        raise ConflictError("this message cannot be reacted to")

    message = await ConversationService.add_message(
        ctx.session,
        ctx.tenant_id,
        conversation_id=conversation_id,
        direction="outbound",
        sender_type="agent",
        body=emoji or REACTION_REMOVED,
        sender_user_id=ctx.user.id,
        content_type="reaction",
        reply_to_message_id=target.id,
        # Sub-second stamp so react -> withdraw folds in true order even
        # inside one transaction (created_at cannot tell them apart).
        provider_metadata={"reacted_at": datetime.now(UTC).timestamp()},
    )
    if demo_seeded:
        return {"id": str(message.id), "target_id": str(target.id), "emoji": emoji}
    await add_outbox_event(
        ctx.session,
        aggregate_type="message",
        aggregate_id=message.id,
        event_type="message.outbound",
        tenant_id=ctx.tenant_id,
        payload={"message_id": str(message.id), "conversation_id": str(message.conversation_id)},
    )
    return {"id": str(message.id), "target_id": str(target.id), "emoji": emoji}


async def _eligible_assignees(ctx: TenantContext, channel: str | None = None) -> list[dict]:
    """Members who could actually open a conversation — the assignment pool.

    Identity answers who is an active member holding ``conversations:read``
    (its read model, so this module never reaches into identity's tables);
    when a channel is named, the per-user channel-access grant narrows it
    further, through the same predicate ``_ensure_channel_access`` enforces
    on the assignee's own requests. Someone deactivated, without the
    permission, or locked out of the channel would never see the
    conversation handed to them, so they are not offered — and ``assign``
    refuses them from this same pool.
    """
    from app.modules.identity.services.user import UserService

    members = await UserService.members_with_permission(
        ctx.session, ctx.tenant_id, "conversations:read"
    )
    if channel is None:
        return members
    allowed_by_member = await _channel_access.allowed_providers_bulk(
        ctx.session,
        ctx.tenant_id,
        [(member["id"], member["role_code"]) for member in members],
    )
    return [
        member
        for member in members
        if allowed_by_member.get(member["id"]) is None or channel in allowed_by_member[member["id"]]
    ]


@router.get("/inbox/assignees")
async def list_assignees(
    channel: str | None = None,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Who a conversation can be assigned to: eligible members, by name.

    The settings roster (``GET /users``) carries every teammate's email and
    role, so it stays behind ``settings:read`` — which staff and cashiers,
    the very people who work the inbox, do not hold. Assignment only needs
    an id and a display name, so this answers exactly that and nothing
    more: no email (a member with no name is shown by the part of their
    address before the @, never the whole address), no role. Only members
    who could open the conversation are listed; ``channel`` (the open
    conversation's channel, when the menu asks) applies their channel
    access too.

    The named channel is the caller's word, so it is checked before it
    narrows anything: an invented name would answer with exactly the
    all-access members (owner/manager pass every channel check, nobody
    else passes a channel that does not exist) — a role oracle — and a
    real channel the caller themselves is locked out of would let them
    enumerate who else is locked out of it by subtraction. Unknown name:
    refused. Known but not theirs: the same refusal opening a
    conversation on it earns.
    """
    if channel is not None:
        if channel not in _channel_access.known_providers():
            raise ValidationError("unknown channel")
        allowed = await _allowed_channels(ctx)
        if allowed is not None and channel not in allowed:
            raise PermissionDeniedError("channel is not enabled for this user")
    return [
        {"id": str(member["id"]), "name": member["name"]}
        for member in await _eligible_assignees(ctx, channel)
    ]


@router.post("/conversations/{conversation_id}/assign")
async def assign(
    conversation_id: uuid.UUID,
    body: AssignRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    # S11 (IDOR): any user id used to be accepted — including one belonging to
    # another tenant — and the resulting FK error told the caller whether that
    # user exists (a cross-tenant existence oracle). The assignee must come
    # from the eligible pool the roster offers: an active member holding
    # conversations:read with access to this conversation's channel.
    # Non-member and ineligible member get the SAME refusal, so the answer
    # never distinguishes "not on this team" from "on it but cannot open
    # this chat". Assigning to oneself needs no pool lookup: the caller just
    # passed conversations:write and this channel's access check above.
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    if body.user_id is not None and body.user_id != ctx.user.id:
        eligible = await _eligible_assignees(ctx, conversation.channel)
        if body.user_id not in {member["id"] for member in eligible}:
            raise NotFoundError("لا يمكن إسناد هذه المحادثة إلى هذا العضو")

    assignment = await ConversationService.assign(
        ctx.session,
        ctx.tenant_id,
        conversation_id,
        assigned_to_user_id=body.user_id,
        assigned_by_user_id=ctx.user.id,
    )
    # The new assignee rides back so the inbox redraws from the server's
    # answer, not from what it asked for (null = unassigned).
    return {
        "id": str(assignment.id),
        "conversation_id": str(assignment.conversation_id),
        "assignee_user_id": str(body.user_id) if body.user_id else None,
    }


def _rule_out(rule, member_names: dict) -> dict:
    return {
        "id": str(rule.id),
        "name": rule.name,
        "enabled": rule.enabled,
        "priority": rule.priority,
        "strategy": rule.strategy,
        "channels": list(rule.channels or []),
        "members": [
            {"user_id": str(member), "name": member_names.get(uuid.UUID(str(member)))}
            for member in (rule.member_user_ids or [])
        ],
        "max_open_per_member": rule.max_open_per_member,
        "escalate_after_minutes": rule.escalate_after_minutes,
        "last_assigned_user_id": (
            str(rule.last_assigned_user_id) if rule.last_assigned_user_id else None
        ),
    }


async def _validate_rule_members(ctx: TenantContext, body: AssignmentRuleRequest) -> None:
    """Every named pool member must be eligible on at least one covered
    channel — a rule naming someone who can never open the work is a
    configuration error the merchant should hear about now, not a queue
    that silently never moves. Same refusal shape as manual assignment."""
    if not body.member_user_ids:
        return
    channels = body.channels or [None]
    eligible: set[uuid.UUID] = set()
    for channel in channels:
        eligible.update(member["id"] for member in await _eligible_assignees(ctx, channel))
    if any(member not in eligible for member in body.member_user_ids):
        raise NotFoundError(
            "أحد أعضاء القاعدة لم يعد مؤهلًا لاستلام المحادثات؛ أزِله من القاعدة ثم احفظ"
        )


@router.get("/inbox/assignment-rules")
async def list_assignment_rules(
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    rules = await AssignmentRuleService.list_rules(ctx.session, ctx.tenant_id)
    names = {member["id"]: member["name"] for member in await _eligible_assignees(ctx, None)}
    return [_rule_out(rule, names) for rule in rules]


@router.post("/inbox/assignment-rules", status_code=201)
async def create_assignment_rule(
    body: AssignmentRuleRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    await _validate_rule_members(ctx, body)
    rule = await AssignmentRuleService.create_rule(
        ctx.session,
        ctx.tenant_id,
        name=body.name,
        strategy=body.strategy,
        channels=body.channels,
        member_user_ids=body.member_user_ids,
        max_open_per_member=body.max_open_per_member,
        escalate_after_minutes=body.escalate_after_minutes,
        priority=body.priority,
        enabled=body.enabled,
    )
    names = {member["id"]: member["name"] for member in await _eligible_assignees(ctx, None)}
    return _rule_out(rule, names)


@router.put("/inbox/assignment-rules/{rule_id}")
async def update_assignment_rule(
    rule_id: uuid.UUID,
    body: AssignmentRuleRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    await _validate_rule_members(ctx, body)
    rule = await AssignmentRuleService.update_rule(
        ctx.session,
        ctx.tenant_id,
        rule_id,
        name=body.name,
        strategy=body.strategy,
        channels=body.channels,
        member_user_ids=body.member_user_ids,
        max_open_per_member=body.max_open_per_member,
        escalate_after_minutes=body.escalate_after_minutes,
        priority=body.priority,
        enabled=body.enabled,
    )
    names = {member["id"]: member["name"] for member in await _eligible_assignees(ctx, None)}
    return _rule_out(rule, names)


@router.delete("/inbox/assignment-rules/{rule_id}")
async def delete_assignment_rule(
    rule_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    await AssignmentRuleService.delete_rule(ctx.session, ctx.tenant_id, rule_id)
    return {"ok": True}


@router.post("/inbox/assignment-rules/run")
async def run_assignment_rules(
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    """One automation pass now (the scheduler also runs it every 5 minutes)."""
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    async def eligible_for_channel(channel: str) -> list[uuid.UUID]:
        return [member["id"] for member in await _eligible_assignees(ctx, channel)]

    return await AssignmentRuleService.sweep(
        ctx.session, ctx.tenant_id, eligible_for_channel=eligible_for_channel
    )


@router.get("/conversations/{conversation_id}/notes")
async def list_conversation_notes(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    from app.modules.conversations.internal_notes import ConversationNoteService

    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    return await ConversationNoteService.list_notes(ctx.session, ctx.tenant_id, conversation_id)


@router.post("/conversations/{conversation_id}/notes", status_code=201)
async def create_conversation_note(
    conversation_id: uuid.UUID,
    body: ConversationNoteRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    from app.modules.conversations.internal_notes import ConversationNoteService

    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    eligible = [member["id"] for member in await _eligible_assignees(ctx, conversation.channel)]
    return await ConversationNoteService.create_note(
        ctx.session,
        ctx.tenant_id,
        conversation_id,
        author_user_id=ctx.user.id,
        body=body.body,
        mentioned_user_ids=body.mentioned_user_ids,
        eligible_ids=eligible,
        idempotency_key=body.idempotency_key,
    )


@router.post("/conversations/{conversation_id}/close")
async def close(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    closed = await ConversationService.close(ctx.session, ctx.tenant_id, conversation_id)
    await ConversationService.audit(
        ctx.session, ctx.tenant_id, ctx.user.id, "conversation.closed", str(conversation_id)
    )
    return {"ok": True, "status": closed.status}


@router.post("/conversations/{conversation_id}/reopen")
async def reopen(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Undo a close. Same grant and channel check as closing: the person who
    may resolve a conversation may also bring it back."""
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    reopened = await ConversationService.reopen(ctx.session, ctx.tenant_id, conversation_id)
    await ConversationService.audit(
        ctx.session, ctx.tenant_id, ctx.user.id, "conversation.reopened", str(conversation_id)
    )
    return {"ok": True, "status": reopened.status}


_MUTE_FOR = {"8h": timedelta(hours=8), "1w": timedelta(weeks=1)}


@router.post("/conversations/{conversation_id}/list-state")
async def set_list_state(
    conversation_id: uuid.UUID,
    body: ListStateRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Pin, mute, archive or mark a conversation unread, for the whole store.

    These are inbox-only flags. Nothing is sent to the channel provider.
    """
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    muted_until: datetime | None | str = "keep"
    if body.mute == "off":
        muted_until = None
    elif body.mute == "always":
        muted_until = ConversationService.MUTE_ALWAYS
    elif body.mute in _MUTE_FOR:
        muted_until = datetime.now(UTC) + _MUTE_FOR[body.mute]
    updated = await ConversationService.set_list_state(
        ctx.session,
        ctx.tenant_id,
        conversation_id,
        pinned=body.pinned,
        archived=body.archived,
        marked_unread=body.marked_unread,
        muted_until=muted_until,
    )
    await ConversationService.audit(
        ctx.session, ctx.tenant_id, ctx.user.id, "conversation.list_state", str(conversation_id)
    )
    return {
        "id": str(updated.id),
        "pinned_at": updated.pinned_at.isoformat() if updated.pinned_at else None,
        "muted_until": updated.muted_until.isoformat() if updated.muted_until else None,
        "archived_at": updated.archived_at.isoformat() if updated.archived_at else None,
        "marked_unread": bool(updated.marked_unread),
    }


@router.post("/conversations/{conversation_id}/read")
async def mark_read(ctx: TenantCtxDep, conversation_id: uuid.UUID):
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    await ConversationService.mark_read(ctx.session, ctx.tenant_id, conversation_id)
    return {"ok": True}


@router.post("/conversations/{conversation_id}/telegram/poll", status_code=201)
async def send_telegram_poll(
    conversation_id: uuid.UUID,
    body: dict,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """A real Bot API poll (sendPoll, non-anonymous so answers can return)."""
    from app.core.events.writer import add_outbox_event

    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    if conversation.channel != "telegram":
        raise ValidationError("polls can only be sent on Telegram")
    demo = await _is_demo_seeded(ctx, conversation)
    if not demo:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
    question = str(body.get("question") or "").strip()
    options = [str(o).strip() for o in (body.get("options") or []) if str(o).strip()]
    if (
        not question
        or len(question) > 300
        or not (2 <= len(options) <= 10)
        or any(len(o) > 100 for o in options)
    ):
        raise ValidationError("a poll needs a question and 2-10 options")
    message = await ConversationService.add_message(
        ctx.session,
        ctx.tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        body=f"[استطلاع: {question}]",
        sender_user_id=ctx.user.id,
        content_type="unsupported",
        provider_metadata={"telegram_poll": {"question": question, "options": options}},
    )
    if not demo:
        await add_outbox_event(
            ctx.session,
            aggregate_type="message",
            aggregate_id=message.id,
            event_type="message.outbound",
            tenant_id=ctx.tenant_id,
            payload={"message_id": str(message.id), "conversation_id": str(conversation.id)},
        )
    return {"id": str(message.id), "status": message.status}


@router.patch("/conversations/{conversation_id}/messages/{message_id}")
async def edit_telegram_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: dict,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Edit OUR Telegram message (Bot API editMessageText); other channels refuse."""
    from sqlalchemy import select as _select

    from app.modules.conversations.gateway.base import ProviderCredentials
    from app.modules.conversations.gateway.registry import get_adapter
    from app.modules.conversations.models import Message as _Message

    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    if conversation.channel != "telegram":
        raise ValidationError("only Telegram messages can be edited")
    demo = await _is_demo_seeded(ctx, conversation)
    if not demo:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
    text = str(body.get("body") or "").strip()
    if not text:
        raise ValidationError("edited text is required")
    target = (
        await ctx.session.execute(
            _select(_Message).where(
                _Message.tenant_id == ctx.tenant_id,
                _Message.conversation_id == conversation.id,
                _Message.id == message_id,
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise NotFoundError("message not found")
    if target.direction != "outbound" or target.deleted or not target.channel_message_id:
        raise ConflictError("only our sent Telegram messages can be edited")
    if not demo:
        config = await _channel_config(ctx, "telegram")
        if not config:
            raise ConflictError("telegram is not connected")
        chat_id, _, bare = target.channel_message_id.rpartition(":")
        await get_adapter("telegram").edit_message(
            ProviderCredentials(config=config), chat_id, bare, text
        )
    meta = dict(target.provider_metadata or {})
    meta.setdefault("original_body", target.body)
    target.provider_metadata = meta
    target.body = text
    target.edited = True
    await ctx.session.flush()
    return {"id": str(target.id), "body": target.body, "edited": True}


@router.delete("/conversations/{conversation_id}/messages/{message_id}")
async def delete_telegram_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Delete OUR Telegram message (Bot API deleteMessage)."""
    from sqlalchemy import select as _select

    from app.modules.conversations.gateway.base import ProviderCredentials
    from app.modules.conversations.gateway.registry import get_adapter
    from app.modules.conversations.models import Message as _Message

    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    if conversation.channel != "telegram":
        raise ValidationError("only Telegram messages can be deleted")
    demo = await _is_demo_seeded(ctx, conversation)
    if not demo:
        await _ensure_channel_access(ctx, conversation)
        await _ensure_channel_send(ctx, conversation)
    target = (
        await ctx.session.execute(
            _select(_Message).where(
                _Message.tenant_id == ctx.tenant_id,
                _Message.conversation_id == conversation.id,
                _Message.id == message_id,
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise NotFoundError("message not found")
    if target.direction != "outbound" or target.deleted or not target.channel_message_id:
        raise ConflictError("only our sent Telegram messages can be deleted")
    if not demo:
        config = await _channel_config(ctx, "telegram")
        if not config:
            raise ConflictError("telegram is not connected")
        chat_id, _, bare = target.channel_message_id.rpartition(":")
        await get_adapter("telegram").delete_message(
            ProviderCredentials(config=config), chat_id, bare
        )
    target.deleted = True
    await ctx.session.flush()
    return {"id": str(target.id), "deleted": True}


@router.post("/conversations/{conversation_id}/read-signal")
async def send_read_signal(
    conversation_id: uuid.UUID,
    body: ReadSignalRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Show the customer we read their chat (blue ticks, Seen) and, while we type, "typing…".

    WhatsApp and Instagram.

    This is separate from ``/read``, which only clears OUR unread badge. It needs
    the same rights as sending, because the customer sees it as the business acting.
    A failure is reported as ``sent: false`` and never raised: it is a courtesy.
    """
    from app.modules.conversations.read_signal_service import ReadSignalService

    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    await _ensure_channel_send(ctx, conversation)
    result = await ReadSignalService.send(
        ctx.session,
        ctx.tenant_id,
        conversation,
        typing=body.typing,
        typing_off=body.typing_off,
        load_channel_config=lambda: _channel_access.channel_credentials_config(
            ctx.session, ctx.tenant_id, conversation.channel
        ),
    )
    return {"sent": result.sent, "skipped": result.skipped}


@router.post("/conversations/{conversation_id}/refresh-profile")
async def refresh_customer_profile(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Learn who an Instagram or Messenger customer is (name, photo) when the chat shows a number.

    Meant to be called in the background when a chat row is a bare number or has no photo. It is
    rate-limited by what is already known (a week after a success, six hours after a refusal),
    never raises for a refusal, and does not touch the webhook or the message pipeline.
    """
    from app.modules.conversations.customer_profile import CustomerProfileService

    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    await _ensure_channel_access(ctx, conversation)
    if conversation.channel not in ("instagram", "messenger") or conversation.customer_id is None:
        return {"updated": False, "reason": "not_supported_channel"}
    channel = conversation.channel
    config = await _channel_access.channel_credentials_config(ctx.session, ctx.tenant_id, channel)
    if not config or not config.get("api_key"):
        return {"updated": False, "reason": "not_connected"}
    enrich = (
        CustomerProfileService.enrich_messenger_for
        if channel == "messenger"
        else CustomerProfileService.enrich_instagram_for
    )
    updated = await enrich(ctx.session, ctx.tenant_id, conversation.customer_id, config)
    if updated is None:
        return {"updated": False, "reason": "no_customer"}
    return {"updated": updated}


@router.post("/conversations/messages/reconcile")
async def reconcile_messages(
    minutes: Annotated[int, Query(ge=1, le=1440)] = 15,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Reconcile messages stuck in 'unknown' or 'sending' for longer than threshold."""
    reconciled = await ConversationService.reconcile_unknown_messages(
        ctx.session, ctx.tenant_id, stuck_threshold_minutes=minutes
    )
    return {"reconciled_count": len(reconciled), "items": reconciled}


# ------------------------------------------------------- inbox completion --
# Saved replies, greeting/away + business hours, in-conversation consent,
# product cards and the team report (inbox_tools.py). Same permission and
# channel-access rules as the rest of the inbox; automation changes are a
# settings decision, so they need settings:write, not just reply rights.


@router.get("/inbox/saved-replies")
async def list_saved_replies(
    channel: str | None = None,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    return {"items": await SavedReplyService.list(ctx.session, ctx.tenant_id, channel=channel)}


@router.post("/inbox/saved-replies", status_code=201)
async def create_saved_reply(
    body: SavedReplyRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    return await SavedReplyService.create(
        ctx.session,
        ctx.tenant_id,
        actor_user_id=ctx.user.id,
        title=body.title,
        shortcut=body.shortcut,
        body=body.body,
        channels=body.channels,
    )


@router.put("/inbox/saved-replies/{reply_id}")
async def update_saved_reply(
    reply_id: uuid.UUID,
    body: SavedReplyRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    return await SavedReplyService.update(
        ctx.session,
        ctx.tenant_id,
        reply_id,
        actor_user_id=ctx.user.id,
        title=body.title,
        shortcut=body.shortcut,
        body=body.body,
        channels=body.channels,
    )


@router.delete("/inbox/saved-replies/{reply_id}")
async def delete_saved_reply(
    reply_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    await SavedReplyService.delete(ctx.session, ctx.tenant_id, reply_id, actor_user_id=ctx.user.id)
    return {"ok": True}


@router.post("/inbox/saved-replies/{reply_id}/use")
async def use_saved_reply(
    reply_id: uuid.UUID,
    body: SavedReplyUseRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Render one reply into the composer; sending stays a human action."""
    return await SavedReplyService.use(
        ctx.session, ctx.tenant_id, reply_id, customer_name=body.customer_name
    )


@router.get("/inbox/automation")
async def get_inbox_automation(
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    return await InboxAutomationService.get(ctx.session, ctx.tenant_id)


@router.put("/inbox/automation")
async def put_inbox_automation(
    body: InboxAutomationRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    return await InboxAutomationService.put(
        ctx.session, ctx.tenant_id, actor_user_id=ctx.user.id, payload=body.model_dump()
    )


@router.get("/conversations/{conversation_id}/consent")
async def conversation_consent(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    await _ensure_channel_access(ctx, conversation)
    return await ConversationConsentService.state(ctx.session, ctx.tenant_id, conversation)


@router.post("/conversations/{conversation_id}/consent")
async def record_conversation_consent(
    conversation_id: uuid.UUID,
    body: ConversationConsentRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    await _ensure_channel_access(ctx, conversation)
    return await ConversationConsentService.record(
        ctx.session,
        ctx.tenant_id,
        conversation,
        actor_user_id=ctx.user.id,
        granted=body.granted,
        method=body.method,
        note=body.note,
    )


@router.post("/conversations/{conversation_id}/product-card", status_code=201)
async def send_product_card(
    conversation_id: uuid.UUID,
    body: ProductCardRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    await _ensure_channel_access(ctx, conversation)
    await _ensure_channel_send(ctx, conversation)
    return await ProductCardService.send(
        ctx.session,
        ctx.tenant_id,
        conversation,
        actor_user_id=ctx.user.id,
        variant_id=body.variant_id,
        lang=body.lang,
        note=body.note,
    )


@router.get("/inbox/report")
async def inbox_report(
    days: Annotated[int, Query()] = 30,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    return await InboxReportService.report(
        ctx.session, ctx.tenant_id, days=days, channels=await _allowed_channels(ctx)
    )


@router.get("/inbox/report.csv")
async def inbox_report_csv(
    days: Annotated[int, Query()] = 30,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """The same report as CSV (BOM so Excel reads the Arabic names)."""
    import csv
    import io

    from fastapi.responses import Response

    report = await InboxReportService.report(
        ctx.session, ctx.tenant_id, days=days, channels=await _allowed_channels(ctx)
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["section", "key", "value", "extra"])
    for key, value in report["summary"].items():
        writer.writerow(["summary", key, value, ""])
    for key, value in report["first_response"].items():
        writer.writerow(["first_response", key, value, ""])
    for row in report["by_channel"]:
        writer.writerow(["channel", row["channel"], row["inbound"], row["replies"]])
    for row in report["by_agent"]:
        # A teammate name starting with = + - @ would run as a formula
        # when the owner opens the export in Excel.
        name = str(row["name"])
        if name.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|"):
            name = "'" + name
        writer.writerow(["agent", name, row["replies"], row["conversations"]])
    await ConversationService.audit(
        ctx.session, ctx.tenant_id, ctx.user.id, "inbox.report.exported", str(days)
    )
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="inbox-report-{days}d.csv"'},
    )
