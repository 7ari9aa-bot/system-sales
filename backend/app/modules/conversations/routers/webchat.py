"""Public webchat visitor routes + the staff webchat controls.

Visitor surface (no account, widget key in the path, server-issued session
token in the Authorization header only):

* ``GET  /webchat/{key}/config``   branding/prechat/proactive/away/CSAT
* ``POST /webchat/{key}/messages`` text (+ prechat identity, page context)
* ``GET  /webchat/{key}/messages`` poll: messages, staff typing, status
* ``POST /webchat/{key}/uploads``  a visitor file, then named by a message
* ``POST /webchat/{key}/typing``   visitor is typing (ephemeral)
* ``POST /webchat/{key}/read``     visitor read the shop's replies (real ✓✓)
* ``POST /webchat/{key}/end``      visitor ends the chat
* ``POST /webchat/{key}/csat``     visitor rates the chat

Staff surface (authenticated): widget settings, staff typing, presence,
CSAT request and visitor block — each wired to a real inbox/settings button.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update

from app.core.errors import (
    NotFoundError,
    PermissionDeniedError,
    RateLimitExceededError,
    StorageUnavailableError,
    ValidationError,
)
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.registry import get_adapter
from app.modules.conversations.models import Attachment, Message
from app.modules.conversations.routers._deps import (
    DbSession,
    TenantContext,
    require_permission,
)
from app.modules.conversations.service import ConversationService
from app.modules.conversations.webchat_media import (
    ABSOLUTE_MAX_BYTES,
    ACCEPT,
    MAX_BYTES,
    check_webchat_media,
)
from app.modules.conversations.webchat_service import (
    WebchatSettingsService,
    allow_new_session,
    allow_upload,
    clean_contact,
    clean_page_context,
    is_typing,
    origin_allowed,
    set_typing,
)

logger = logging.getLogger(__name__)

public_router = APIRouter(tags=["channels"])
staff_router = APIRouter(tags=["channels"])


class WebchatInbound(BaseModel):
    body: str = Field(default="", max_length=4096)
    client_message_id: str | None = Field(default=None, max_length=64)
    visitor_name: str | None = Field(default=None, max_length=255)
    visitor_phone: str | None = Field(default=None, max_length=31)
    visitor_email: str | None = Field(default=None, max_length=320)
    # An upload from POST /webchat/{key}/uploads; body becomes its caption.
    attachment_id: uuid.UUID | None = None
    # Embedding-page context from the loader (proactive/UTM attribution).
    page_context: dict | None = None
    page_origin: str | None = Field(default=None, max_length=500)
    # Honeypot: a field no human sees. Filled = a bot; refused silently-ish.
    website: str | None = Field(default=None, max_length=200)
    # S2: identity is SERVER-ISSUED; the session_token is presented in the
    # Authorization header ONLY (never body/query: logs + stored rows).


class TypingRequest(BaseModel):
    typing: bool = True


class CsatRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class WidgetSettingsRequest(BaseModel):
    widget: dict = Field(default_factory=dict)


class BlockRequest(BaseModel):
    blocked: bool = True


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return (request.headers.get("x-session-token") or "").strip() or None


def _client_ip(request: Request) -> str:
    # The shared answer: X-Forwarded-For trusted only to the configured
    # proxy depth. The first entry is attacker-injectable, so keying the
    # new-session cap on it let a script rotate it freely.
    from app.core.client_ip import client_ip

    return client_ip(request)


async def _resolve_widget(session, public_key: str) -> uuid.UUID:
    if get_adapter("webchat") is None:  # pragma: no cover — registry always has it
        raise NotFoundError("webchat disabled")
    tenant_id = await IngestService.resolve_tenant(session, "webchat", public_key)
    if tenant_id is None:
        raise NotFoundError("unknown widget key")
    return tenant_id


async def _visitor_session(
    session,
    request: Request,
    *,
    public_key: str,
    tenant_id: uuid.UUID,
    mint: bool,
) -> tuple[str, bool]:
    """(session_key, is_new). With ``mint`` a first contact gets a fresh key,
    capped per IP so spam cannot mint customers (and AI turns) unbounded."""
    from app.core.security import decode_visitor_token

    presented = _bearer_token(request)
    if presented:
        claims = decode_visitor_token(presented)
        if claims.get("tenant_id") != str(tenant_id):
            raise PermissionDeniedError("visitor session belongs to another tenant")
        if claims.get("widget") != public_key:
            raise PermissionDeniedError("visitor session belongs to another widget")
        return str(claims["sub"]), False
    if not mint:
        raise ValidationError("session token required (Authorization: Bearer)")
    if not await allow_new_session(public_key, _client_ip(request)):
        raise RateLimitExceededError("too many new chats from this connection; try again later")
    return uuid.uuid4().hex, True


async def _guard_visitor(session, tenant_id, session_key, widget, page_origin) -> None:
    if not origin_allowed(widget["allowed_domains"], page_origin):
        raise PermissionDeniedError("this website is not allowed to use this chat")
    if await WebchatSettingsService.customer_blocked(session, tenant_id, session_key):
        raise PermissionDeniedError("this visitor is blocked")


def _token(session_key: str, tenant_id: uuid.UUID, public_key: str) -> str:
    from app.core.security import create_visitor_token

    return create_visitor_token(session_key, str(tenant_id), widget=public_key)


@public_router.get("/webchat/{public_key}/config")
async def webchat_config(
    public_key: str,
    request: Request,
    session: DbSession,
    origin: Annotated[str | None, Query(max_length=500)] = None,
):
    """Everything the widget needs to draw itself honestly for this shop."""
    from app.core.db import bind_tenant
    from app.modules.conversations.inbox_tools import InboxAutomationService

    tenant_id = await _resolve_widget(session, public_key)
    await bind_tenant(session, tenant_id)
    settings = await WebchatSettingsService.get(session, tenant_id)
    widget = settings["widget"]
    facts = await WebchatSettingsService.tenant_facts(session, tenant_id)
    automation = await InboxAutomationService.get(session, tenant_id)
    # Away state is business-hours truth, never a faked "online" dot: open_now
    # is only meaningful when the shop configured hours at all.
    has_hours = bool(automation["business_hours"])
    return {
        "shop_name": facts["name"],
        "allowed": origin_allowed(widget["allowed_domains"], origin),
        "widget": widget,
        "away": {
            "has_hours": has_hours,
            "open_now": automation["open_now"] if has_hours else None,
            "away_text": automation["away_text"] if automation["away_enabled"] else "",
        },
        "uploads": {"accept": ACCEPT, "max_bytes": MAX_BYTES},
    }


@public_router.post("/webchat/{public_key}/messages", status_code=201)
async def webchat_inbound(
    public_key: str, body: WebchatInbound, request: Request, session: DbSession
):
    from app.core.db import bind_tenant

    adapter = get_adapter("webchat")
    tenant_id = await _resolve_widget(session, public_key)
    if body.website:  # honeypot filled: a bot, not a customer
        raise ValidationError("message refused")
    text_body = body.body.strip()
    if not text_body and body.attachment_id is None:
        raise ValidationError("message body cannot be blank")
    phone, email = clean_contact(body.visitor_phone, body.visitor_email)
    name = (body.visitor_name or "").strip()[:255] or None

    session_key, _is_new = await _visitor_session(
        session, request, public_key=public_key, tenant_id=tenant_id, mint=True
    )
    await bind_tenant(session, tenant_id)
    widget = (await WebchatSettingsService.get(session, tenant_id))["widget"]
    await _guard_visitor(session, tenant_id, session_key, widget, body.page_origin)
    if widget["prechat_required"] and not name:
        raise ValidationError(
            "tell the shop your name before sending", details={"reason": "prechat"}
        )

    attachment = None
    if body.attachment_id is not None:
        attachment = (
            await session.execute(
                select(Attachment).where(
                    Attachment.tenant_id == tenant_id,
                    Attachment.id == body.attachment_id,
                    Attachment.message_id.is_(None),
                    Attachment.storage_key.like(f"webchat-uploads/{tenant_id}/{session_key}/%"),
                )
            )
        ).scalar_one_or_none()
        if attachment is None:
            raise NotFoundError("uploaded file not found")

    page_context = clean_page_context(body.page_context)
    payload = {
        "body": text_body or (attachment.filename if attachment else ""),
        "client_message_id": body.client_message_id,
        "visitor_name": name,
        "session_key": session_key,
        **({"page_context": page_context} if page_context else {}),
        **(
            {"attachment": {"filename": attachment.filename, "mime": attachment.mime_type}}
            if attachment
            else {}
        ),
    }
    accepted = 0
    conversation_id = None
    for message in adapter.parse_inbound(payload):
        conversation_id = await IngestService.ingest(
            session,
            tenant_id=tenant_id,
            message=message,
            idempotency_scope="webhook:webchat",
        )
        if conversation_id is not None:
            accepted += 1
    if attachment is not None and conversation_id is None and body.client_message_id:
        # A deduped retry: the message already exists; claim the file onto
        # it instead of leaving an orphan the visitor thinks was sent.
        existing = (
            await session.execute(
                select(Message).where(
                    Message.tenant_id == tenant_id,
                    Message.channel_message_id
                    == f"webchat:{session_key}:{body.client_message_id.strip()}",
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            conversation_id = existing.conversation_id
    if conversation_id is not None:
        conversation = await ConversationService.get(session, tenant_id, conversation_id)
        if name or phone or email:
            await WebchatSettingsService.apply_prechat_identity(
                session, tenant_id, conversation.customer_id, name=name, phone=phone, email=email
            )
        if attachment is not None:
            # Tie the stored file to THIS message (by its client id when the
            # widget sent one — "latest inbound" races a concurrent send),
            # and stamp the canonical media kind so every surface renders it.
            stmt = select(Message).where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation_id,
                Message.direction == "inbound",
            )
            if body.client_message_id:
                stmt = stmt.where(
                    Message.channel_message_id
                    == f"webchat:{session_key}:{body.client_message_id.strip()}"
                )
            created = (
                await session.execute(stmt.order_by(Message.created_at.desc()).limit(1))
            ).scalar_one_or_none()
            if created is not None:
                kind = (attachment.kind or "document").strip()
                created.content_type = {
                    "image": "image",
                    "video": "video",
                    "audio": "voice",
                }.get(kind, "file")
                created.media_type = attachment.mime_type
                meta = dict(created.provider_metadata or {})
                meta["filename"] = attachment.filename
                created.provider_metadata = meta
                attachment.message_id = created.id
                attachment.conversation_id = conversation_id
                await session.flush()
    await set_typing(tenant_id, session_key, "visitor", False)
    # NOTE: conversation_id is deliberately NOT returned — it leaked the
    # staff-side record id to an anonymous caller for no functional reason.
    return {
        "ok": True,
        "accepted": accepted,
        "session_token": _token(session_key, tenant_id, public_key),
    }


@public_router.post("/webchat/{public_key}/uploads", status_code=201)
async def webchat_upload(public_key: str, request: Request, session: DbSession):
    """Store a visitor file; the next message names it by ``attachment_id``.

    Raw body, like the staff upload. The bytes are checked (allowlist, magic
    bytes, size) before anything is stored, and the object key carries the
    visitor session so only that visitor can claim the upload.
    """
    import hashlib
    from urllib.parse import unquote

    from app.core.db import bind_tenant
    from app.core.storage import FetchedMedia, get_storage

    tenant_id = await _resolve_widget(session, public_key)
    session_key, _is_new = await _visitor_session(
        session, request, public_key=public_key, tenant_id=tenant_id, mint=True
    )
    await bind_tenant(session, tenant_id)
    widget = (await WebchatSettingsService.get(session, tenant_id))["widget"]
    await _guard_visitor(
        session, tenant_id, session_key, widget, request.headers.get("x-page-origin")
    )
    if not await allow_upload(public_key, session_key):
        raise RateLimitExceededError("too many files in this chat; try again later")
    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > ABSOLUTE_MAX_BYTES:
            raise ValidationError(
                "the file is too large for website chat",
                details={"reason": "too_large", "max_bytes": ABSOLUTE_MAX_BYTES},
            )
    filename = unquote(request.headers.get("x-filename") or "") or None
    spec = check_webchat_media(
        content_type=request.headers.get("content-type"), data=bytes(chunks), filename=filename
    )
    storage = get_storage()
    if not storage.configured:
        raise StorageUnavailableError()
    stored = await storage.store(
        FetchedMedia(
            data=bytes(chunks),
            content_type=spec.mime,
            checksum=hashlib.sha256(bytes(chunks)).hexdigest(),
        ),
        prefix=f"webchat-uploads/{tenant_id}/{session_key}",
        original_url="",
    )
    if not stored.durable or not stored.storage_key:
        raise StorageUnavailableError()
    attachment = Attachment(
        tenant_id=tenant_id,
        conversation_id=None,
        message_id=None,
        storage_key=stored.storage_key,
        mime_type=spec.mime,
        size=spec.size,
        checksum=stored.checksum,
        # Visitor-supplied bytes: pending until the media scan pipeline
        # verdicts them, exactly like provider media.
        scan_status="pending",
        processing_status="pending",
        kind=spec.kind,
        filename=spec.filename,
    )
    session.add(attachment)
    await session.flush()
    return {
        "attachment_id": str(attachment.id),
        "kind": spec.kind,
        "content_type": spec.mime,
        "size": spec.size,
        "filename": spec.filename,
        "session_token": _token(session_key, tenant_id, public_key),
    }


@public_router.get("/webchat/{public_key}/messages")
async def webchat_list_messages(
    public_key: str,
    request: Request,
    session: DbSession,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    after: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Retrieve or poll messages for a webchat visitor conversation."""
    from app.core.db import bind_tenant

    tenant_id = await _resolve_widget(session, public_key)
    session_key, _ = await _visitor_session(
        session, request, public_key=public_key, tenant_id=tenant_id, mint=False
    )
    await bind_tenant(session, tenant_id)

    conversation = await ConversationService.find_webchat_conversation(
        session, tenant_id, session_key
    )
    staff_typing = await is_typing(tenant_id, session_key, "staff")
    if conversation is None:
        return {
            "items": [],
            "next_cursor": None,
            "has_more": False,
            "status": None,
            "staff_typing": staff_typing,
            "unread": 0,
            "csat_requested": False,
        }

    after_created_at, after_id = decode_cursor(after) if after else (None, None)
    before_created_at, before_id = decode_cursor(cursor) if cursor else (None, None)

    if after is not None:
        rows = await ConversationService.list_messages(
            session,
            tenant_id,
            conversation.id,
            limit=limit + 1,
            after_created_at=after_created_at,
            after_id=after_id,
        )
        has_more = len(rows) > limit
        items_to_show = rows[:limit]
        next_cursor = (
            encode_cursor(items_to_show[-1].created_at, items_to_show[-1].id)
            if items_to_show
            else after
        )
    else:
        rows = await ConversationService.list_messages(
            session,
            tenant_id,
            conversation.id,
            limit=limit + 1,
            before_created_at=before_created_at,
            before_id=before_id,
        )
        has_more = len(rows) > limit
        items_to_show = rows[1:] if has_more else rows
        next_cursor = (
            encode_cursor(items_to_show[-1].created_at, items_to_show[-1].id)
            if items_to_show
            else None
        )

    storage_keys = await ConversationService.attachment_storage_keys(
        session, tenant_id, [message.id for message in items_to_show]
    )
    filenames: dict[uuid.UUID, str | None] = {}
    if items_to_show:
        filenames = {
            message_id: filename
            for message_id, filename in (
                await session.execute(
                    select(Attachment.message_id, Attachment.filename).where(
                        Attachment.tenant_id == tenant_id,
                        Attachment.message_id.in_([m.id for m in items_to_show]),
                    )
                )
            ).all()
            if message_id
        }
    media_urls: dict[uuid.UUID, str | None] = {}
    if storage_keys:
        from app.core.storage import get_storage

        storage = get_storage()
        for message_id, key in storage_keys.items():
            try:
                media_urls[message_id] = storage.signed_url(key)
            except Exception:
                logger.exception(
                    "media.signed_url_failed tenant=%s message=%s", tenant_id, message_id
                )
                media_urls[message_id] = None

    unread = (
        await session.execute(
            select(func.count())
            .select_from(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation.id,
                Message.direction == "outbound",
                Message.sender_type != "system",
                Message.status.in_(("sent", "delivered")),
            )
        )
    ).scalar_one()
    latest_outbound = (
        await session.execute(
            select(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation.id,
                Message.direction == "outbound",
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    csat_requested = bool(
        latest_outbound
        and (latest_outbound.provider_metadata or {}).get("csat_request")
        and not await _csat_recorded_after(session, tenant_id, conversation.id, latest_outbound)
    )

    return {
        "items": [
            {
                "id": str(m.id),
                "direction": m.direction,
                "sender_type": m.sender_type,
                "body": m.body,
                "media_url": media_urls.get(m.id, m.media_url),
                "media_type": m.media_type,
                "content_type": m.content_type,
                "filename": filenames.get(m.id) or (m.provider_metadata or {}).get("filename"),
                # Real lifecycle: outbound ✓✓ only after the visitor's own
                # /read call; inbound "read" only after staff opened the chat.
                "status": m.status,
                "csat_request": bool((m.provider_metadata or {}).get("csat_request")),
                "created_at": m.created_at.isoformat(),
            }
            for m in items_to_show
        ],
        "next_cursor": next_cursor,
        # Cursor for paging BACK through history (pass as ?cursor=).
        "older_cursor": (
            encode_cursor(items_to_show[0].created_at, items_to_show[0].id)
            if items_to_show and has_more and after is None
            else None
        ),
        "has_more": has_more,
        "status": conversation.status,
        "staff_typing": staff_typing,
        "unread": int(unread or 0),
        "csat_requested": csat_requested,
    }


async def _csat_recorded_after(session, tenant_id, conversation_id, after_message) -> bool:
    row = (
        await session.execute(
            select(Message.id)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation_id,
                Message.created_at > after_message.created_at,
                Message.payload["csat"].astext.is_not(None),
            )
            .limit(1)
        )
    ).first()
    return row is not None


async def _visitor_conversation(session, request, public_key):
    from app.core.db import bind_tenant

    tenant_id = await _resolve_widget(session, public_key)
    session_key, _ = await _visitor_session(
        session, request, public_key=public_key, tenant_id=tenant_id, mint=False
    )
    await bind_tenant(session, tenant_id)
    conversation = await ConversationService.find_webchat_conversation(
        session, tenant_id, session_key
    )
    return tenant_id, session_key, conversation


@public_router.post("/webchat/{public_key}/typing")
async def webchat_visitor_typing(
    public_key: str, body: TypingRequest, request: Request, session: DbSession
):
    tenant_id, session_key, _conversation = await _visitor_conversation(
        session, request, public_key
    )
    if body.typing and await WebchatSettingsService.customer_blocked(
        session, tenant_id, session_key
    ):
        raise PermissionDeniedError("this visitor is blocked")
    await set_typing(tenant_id, session_key, "visitor", body.typing)
    return {"ok": True}


@public_router.post("/webchat/{public_key}/read")
async def webchat_visitor_read(public_key: str, request: Request, session: DbSession):
    """The visitor actually saw the shop's replies — the only honest ✓✓."""
    tenant_id, _session_key, conversation = await _visitor_conversation(
        session, request, public_key
    )
    if conversation is None:
        return {"ok": True, "read": 0}
    result = await session.execute(
        update(Message)
        .where(
            Message.tenant_id == tenant_id,
            Message.conversation_id == conversation.id,
            Message.direction == "outbound",
            Message.status.in_(("sent", "delivered")),
        )
        .values(status="read")
    )
    await session.flush()
    return {"ok": True, "read": result.rowcount or 0}


@public_router.post("/webchat/{public_key}/end")
async def webchat_visitor_end(public_key: str, request: Request, session: DbSession):
    tenant_id, session_key, conversation = await _visitor_conversation(session, request, public_key)
    if conversation is not None and conversation.status != "closed":
        await ConversationService.close(session, tenant_id, conversation.id)
    await set_typing(tenant_id, session_key, "visitor", False)
    widget = (await WebchatSettingsService.get(session, tenant_id))["widget"]
    return {"ok": True, "csat_enabled": widget["csat_enabled"]}


@public_router.post("/webchat/{public_key}/csat", status_code=201)
async def webchat_visitor_csat(
    public_key: str, body: CsatRequest, request: Request, session: DbSession
):
    """Record the visitor's rating in the thread staff already read.

    One rating per chat cycle: a second submit with no new shop reply since
    the last rating returns the recorded one instead of stacking stars.
    """
    tenant_id, _session_key, conversation = await _visitor_conversation(
        session, request, public_key
    )
    if await WebchatSettingsService.customer_blocked(session, tenant_id, _session_key):
        raise PermissionDeniedError("this visitor is blocked")
    if conversation is None:
        raise NotFoundError("no chat to rate yet")
    widget = (await WebchatSettingsService.get(session, tenant_id))["widget"]
    if not widget["csat_enabled"]:
        raise ValidationError("ratings are turned off for this shop")
    last_csat = (
        await session.execute(
            select(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation.id,
                Message.payload["csat"].astext.is_not(None),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if last_csat is not None:
        newer_outbound = (
            await session.execute(
                select(Message.id)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation.id,
                    Message.direction == "outbound",
                    Message.sender_type != "system",
                    Message.created_at > last_csat.created_at,
                )
                .limit(1)
            )
        ).first()
        if newer_outbound is None:
            return {"ok": True, "already_recorded": True}
    stars = "★" * body.rating + "☆" * (5 - body.rating)
    comment = (body.comment or "").strip()
    message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        channel="webchat",
        direction="inbound",
        sender_type="system",
        body=f"تقييم الزائر: {stars} ({body.rating}/5)" + (f" — {comment}" if comment else ""),
        content_type="text",
        status="received",
        payload={"csat": {"rating": body.rating, "comment": comment or None}},
        provider_metadata={"csat": True},
    )
    session.add(message)
    conversation.last_message_at = datetime.now(UTC)
    conversation.unread_count = (conversation.unread_count or 0) + 1
    await session.flush()
    return {"ok": True, "already_recorded": False}


# ------------------------------------------------------------------- staff --


async def _staff_webchat_conversation(ctx: TenantContext, conversation_id: uuid.UUID):
    conversation = await ConversationService.get(ctx.session, ctx.tenant_id, conversation_id)
    if conversation.channel != "webchat":
        raise ValidationError("this control only exists for website chat")
    from app.modules.conversations.routers.inbox import _ensure_channel_access

    await _ensure_channel_access(ctx, conversation)
    return conversation


async def _session_key_for(ctx: TenantContext, conversation) -> str | None:
    row = (
        await ctx.session.execute(
            text(
                "SELECT external_id FROM customer_identities "
                "WHERE tenant_id = :t AND channel = 'webchat' AND customer_id = :c LIMIT 1"
            ),
            {"t": ctx.tenant_id, "c": conversation.customer_id},
        )
    ).first()
    return row[0] if row else None


@staff_router.get("/webchat/settings")
async def get_webchat_settings(
    ctx: TenantContext = Depends(require_permission("settings:read")),
):
    return await WebchatSettingsService.get(ctx.session, ctx.tenant_id)


@staff_router.put("/webchat/settings")
async def put_webchat_settings(
    body: WidgetSettingsRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    return await WebchatSettingsService.put(ctx.session, ctx.tenant_id, body.widget)


@staff_router.post("/conversations/{conversation_id}/webchat-typing")
async def staff_webchat_typing(
    conversation_id: uuid.UUID,
    body: TypingRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await _staff_webchat_conversation(ctx, conversation_id)
    session_key = await _session_key_for(ctx, conversation)
    if session_key:
        await set_typing(ctx.tenant_id, session_key, "staff", body.typing)
    return {"ok": True}


@staff_router.get("/conversations/{conversation_id}/webchat-presence")
async def staff_webchat_presence(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    conversation = await _staff_webchat_conversation(ctx, conversation_id)
    session_key = await _session_key_for(ctx, conversation)
    visitor_typing = (
        await is_typing(ctx.tenant_id, session_key, "visitor") if session_key else False
    )
    row = (
        await ctx.session.execute(
            text("SELECT is_blocked FROM customers WHERE id = :id AND tenant_id = :t"),
            {"id": conversation.customer_id, "t": ctx.tenant_id},
        )
    ).first()
    return {"visitor_typing": visitor_typing, "blocked": bool(row and row[0])}


@staff_router.post("/conversations/{conversation_id}/webchat-csat-request", status_code=201)
async def staff_webchat_csat_request(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Ask the visitor to rate — a real message; the widget draws the stars."""
    conversation = await _staff_webchat_conversation(ctx, conversation_id)
    if conversation.status == "closed":
        raise ValidationError("conversation is closed")
    widget = (await WebchatSettingsService.get(ctx.session, ctx.tenant_id))["widget"]
    if not widget["csat_enabled"]:
        raise ValidationError("visitor ratings are turned off in the widget settings")
    message = await ConversationService.add_message(
        ctx.session,
        ctx.tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        sender_user_id=ctx.user.id,
        body="يهمنا رأيك — قيّم المحادثة دي من فضلك ⭐",
        provider_metadata={"csat_request": True},
    )
    return {"ok": True, "message_id": str(message.id)}


@staff_router.post("/conversations/{conversation_id}/webchat-block")
async def staff_webchat_block(
    conversation_id: uuid.UUID,
    body: BlockRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await _staff_webchat_conversation(ctx, conversation_id)
    await ctx.session.execute(
        text("UPDATE customers SET is_blocked = :b WHERE id = :id AND tenant_id = :t"),
        {"b": body.blocked, "id": conversation.customer_id, "t": ctx.tenant_id},
    )
    await ctx.session.flush()
    return {"ok": True, "blocked": body.blocked}
