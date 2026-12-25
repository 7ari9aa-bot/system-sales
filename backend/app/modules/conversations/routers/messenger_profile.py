"""Messenger Platform settings: greeting, Get Started, persistent menu, ice breakers.

`MessengerProfile` (gateway/messenger_profile.py) has been written and tested since the first
Messenger pass, but nothing called it: the merchant could not set any of these from FIHRIST, so
the Page's Messenger profile stayed whatever it was in Meta Business Suite. The report listed the
whole settings lifecycle as missing for that reason, and this router is what makes it exist.

The split is deliberate and matches the rest of the module:

* Messenger is its own function with its own permission (`pages_messaging`), so these routes refuse
  with an explanation when the Page connection never granted it — they do not borrow Facebook's
  Page-management permission to reach Messenger.
* Meta is called FIRST and our row changes only after it answers. A greeting that Meta refused must
  never look saved here.
* Nothing is invented for the merchant: `GET` reads what Meta holds, so a screen shows the truth
  including settings made outside FIHRIST.
"""

from __future__ import annotations

import uuid

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from app.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.modules.conversations.gateway.facebook_pages import page_token_and_id
from app.modules.conversations.gateway.messenger_profile import MessengerProfile
from app.modules.conversations.routers._deps import TenantContext, require_permission
from app.modules.conversations.routers.inbox import (
    _allowed_channels,
    _channel_config,
    _sendable_channels,
)

router = APIRouter(tags=["messenger"])

_PROVIDER = "messenger"

#: The settings this router manages. Meta stores each under its own name in `me/messenger_profile`.
SETTINGS = ("greeting", "get_started", "persistent_menu", "ice_breakers")


class GreetingBody(BaseModel):
    text: str = Field(min_length=1, max_length=160)
    locale: str = Field(default="default", max_length=20)


class GetStartedBody(BaseModel):
    payload: str = Field(default="GET_STARTED", min_length=1, max_length=64)


class PersistentMenuBody(BaseModel):
    items: list[dict] = Field(min_length=1, max_length=5)
    locale: str = Field(default="default", max_length=20)
    composer_input_disabled: bool = False


class IceBreakersBody(BaseModel):
    questions: list[dict] = Field(min_length=1, max_length=3)
    locale: str = Field(default="default", max_length=20)


_BODIES = {
    "greeting": GreetingBody,
    "get_started": GetStartedBody,
    "persistent_menu": PersistentMenuBody,
    "ice_breakers": IceBreakersBody,
}


async def _credentials(ctx: TenantContext, *, send: bool) -> dict:
    """The Messenger channel's Page token, with the channel and send gates applied first."""
    allowed = await _allowed_channels(ctx)
    if allowed is not None and _PROVIDER not in allowed:
        raise PermissionDeniedError("channel is not enabled for this user")
    if send:
        sendable = await _sendable_channels(ctx)
        if sendable is not None and _PROVIDER not in sendable:
            raise PermissionDeniedError("sending is not enabled for this user on this channel")
    config = await _channel_config(ctx, _PROVIDER)
    token, page_id = page_token_and_id(config or {})
    if not token or not page_id:
        raise ConflictError("Messenger is not connected")
    # Changing the Page's Messenger profile IS a Messenger call: without `pages_messaging` Meta
    # refuses it, so the store is told which permission to grant instead of seeing a Meta error.
    from app.modules.customers.meta_scopes import missing_private_reply_scopes

    if send and missing_private_reply_scopes((config or {}).get("granted_scopes")):
        raise PermissionDeniedError(
            "Messenger profile settings need the pages_messaging permission; "
            "reconnect the Page and accept it"
        )
    return config or {}


def _http(request: Request) -> httpx.AsyncClient:
    client = getattr(request.app.state, "http", None)
    if client is None:  # pragma: no cover - the app always installs one
        raise ConflictError("outbound HTTP client is not available")
    return client


@router.get("/messenger/profile")
async def read_profile(
    request: Request, ctx: TenantContext = Depends(require_permission("conversations:read"))
):
    """The Page's Messenger profile as Meta holds it, not as we last wrote it."""
    config = await _credentials(ctx, send=False)
    token, _page_id = page_token_and_id(config)
    profile = await MessengerProfile().get_profile(
        _http(request), token=token, fields=list(SETTINGS)
    )
    data = profile.get("data") or [{}]
    first = data[0] if isinstance(data, list) and data else {}
    return {"settings": {key: first.get(key) for key in SETTINGS}}


@router.put("/messenger/profile/{setting}")
async def write_profile(
    setting: str,
    body: dict,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Set one Messenger profile setting. Meta answers first, so a refusal is never "saved"."""
    if setting not in _BODIES:
        raise ValidationError(f"إعداد غير معروف: {setting}")
    try:
        parsed = _BODIES[setting](**body)
    except PydanticValidationError as exc:
        # Meta's own limits (160 chars of greeting, 5 menu items, 3 ice breakers) are checked
        # here, so a bad shape is a 400 with a reason instead of a 500 or a Meta refusal.
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", []))
        raise ValidationError(f"إعداد {setting} غير صالح: {first.get('msg')} ({where})") from exc
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    client = _http(request)
    profile = MessengerProfile()

    if setting == "greeting":
        await profile.set_greeting(client, token=token, text=parsed.text, locale=parsed.locale)
    elif setting == "get_started":
        await profile.set_get_started(client, token=token, payload=parsed.payload)
    elif setting == "persistent_menu":
        await profile.set_persistent_menu(
            client,
            token=token,
            items=parsed.items,
            locale=parsed.locale,
            composer_input_disabled=parsed.composer_input_disabled,
        )
    else:
        await profile.set_ice_breakers(
            client, token=token, questions=parsed.questions, locale=parsed.locale
        )
    return {"setting": setting, "saved": True}


@router.delete("/messenger/profile/{setting}")
async def clear_profile(
    setting: str,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Remove one setting. Meta has no per-field delete endpoint; it takes a field list."""
    if setting not in SETTINGS:
        raise ValidationError(f"إعداد غير معروف: {setting}")
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    await MessengerProfile().delete_fields(_http(request), token=token, fields=[setting])
    return {"setting": setting, "cleared": True}




class LabelBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class LabelAssignBody(BaseModel):
    label_id: str = Field(min_length=1, max_length=64)


class HandoverBody(BaseModel):
    action: str = Field(pattern="^(pass|take|request)$")
    target_app_id: str | None = Field(default=None, max_length=64)
    metadata: str | None = Field(default=None, max_length=1000)


class FeedbackBody(BaseModel):
    title: str = Field(default="قيّم تجربتك معنا", min_length=1, max_length=100)
    subtitle: str = Field(default="", max_length=200)
    button_title: str = Field(default="قيّم", min_length=1, max_length=30)
    question: str = Field(default="إزاي كانت تجربتك؟", min_length=1, max_length=200)
    privacy_url: str = Field(default="", max_length=500)
    expires_in_days: int = Field(default=7, ge=1, le=30)


async def _conversation_psid(ctx: TenantContext, conversation_id: uuid.UUID) -> str:
    """The PSID of a Messenger conversation, or a refusal naming why not."""
    from app.modules.conversations.customer_profile import customers
    from app.modules.conversations.service import ConversationService

    conversation = await ConversationService.resolve_live_conversation(
        ctx.session, ctx.tenant_id, conversation_id
    )
    if conversation.channel != _PROVIDER:
        raise ValidationError("هذا الإجراء لمحادثات ماسنجر فقط")
    identity = await customers().channel_identity(
        ctx.session, ctx.tenant_id, conversation.customer_id, _PROVIDER
    )
    psid = str(identity.external_id) if identity is not None and identity.external_id else ""
    if not psid:
        raise NotFoundError("لا توجد هوية ماسنجر لهذا العميل")
    return psid


@router.get("/messenger/labels")
async def list_labels(
    request: Request, ctx: TenantContext = Depends(require_permission("conversations:read"))
):
    """Custom labels as Meta holds them — the capability that used to report
    available while no code existed behind it."""
    config = await _credentials(ctx, send=False)
    token, _page_id = page_token_and_id(config)
    return {"labels": await MessengerProfile().list_labels(_http(request), token=token)}


@router.post("/messenger/labels")
async def create_label(
    body: LabelBody,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    return await MessengerProfile().create_label(_http(request), token=token, name=body.name)


@router.delete("/messenger/labels/{label_id}")
async def delete_label(
    label_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    await MessengerProfile().delete_label(_http(request), token=token, label_id=label_id)
    return {"deleted": True}


@router.get("/conversations/{conversation_id}/messenger/labels")
async def conversation_labels(
    conversation_id: uuid.UUID,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    psid = await _conversation_psid(ctx, conversation_id)
    config = await _credentials(ctx, send=False)
    token, _page_id = page_token_and_id(config)
    labels = await MessengerProfile().labels_for_user(_http(request), token=token, psid=psid)
    return {"labels": labels}


@router.post("/conversations/{conversation_id}/messenger/labels")
async def assign_label(
    conversation_id: uuid.UUID,
    body: LabelAssignBody,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    psid = await _conversation_psid(ctx, conversation_id)
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    await MessengerProfile().assign_label(
        _http(request), token=token, label_id=body.label_id, psid=psid
    )
    return {"assigned": True}


@router.delete("/conversations/{conversation_id}/messenger/labels/{label_id}")
async def unassign_label(
    conversation_id: uuid.UUID,
    label_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    psid = await _conversation_psid(ctx, conversation_id)
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    await MessengerProfile().unassign_label(
        _http(request), token=token, label_id=label_id, psid=psid
    )
    return {"assigned": False}


@router.post("/conversations/{conversation_id}/messenger/handover")
async def handover(
    conversation_id: uuid.UUID,
    body: HandoverBody,
    request: Request,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Pass / take / request thread control — outbound, not only receiving it."""
    psid = await _conversation_psid(ctx, conversation_id)
    config = await _credentials(ctx, send=True)
    token, _page_id = page_token_and_id(config)
    profile = MessengerProfile()
    if body.action == "pass":
        if not body.target_app_id:
            raise ValidationError("تسليم المحادثة يحتاج معرّف التطبيق المستلم")
        await profile.pass_thread_control(
            _http(request),
            token=token,
            psid=psid,
            target_app_id=body.target_app_id,
            metadata=body.metadata,
        )
    elif body.action == "take":
        await profile.take_thread_control(
            _http(request), token=token, psid=psid, metadata=body.metadata
        )
    else:
        await profile.request_thread_control(
            _http(request), token=token, psid=psid, metadata=body.metadata
        )
    return {"action": body.action, "done": True}


@router.post("/conversations/{conversation_id}/messenger/feedback")
async def send_feedback(
    conversation_id: uuid.UUID,
    body: FeedbackBody,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Send the CUSTOMER_FEEDBACK template; the rating returns on
    messaging_feedback and lands in the thread (ingest.apply_feedback)."""
    from app.modules.conversations.service import ConversationService

    conversation = await ConversationService.resolve_live_conversation(
        ctx.session, ctx.tenant_id, conversation_id
    )
    if conversation.channel != _PROVIDER:
        raise ValidationError("تقييم العميل لمحادثات ماسنجر فقط")
    message = await ConversationService.add_message(
        ctx.session,
        ctx.tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        body=body.title,
        content_type="template",
        provider_metadata={
            "customer_feedback": {
                "title": body.title,
                "subtitle": body.subtitle,
                "button_title": body.button_title,
                "privacy_url": body.privacy_url,
                "expires_in_days": body.expires_in_days,
                "questions": [
                    {
                        "id": "overall",
                        "type": "csat",
                        "title": body.question,
                        "score_label": "neg_pos",
                        "score_option": "five_stars",
                        "follow_up": {"type": "free_form", "placeholder": "قولنا أكتر"},
                    }
                ],
            }
        },
    )
    return {"message_id": str(message.id), "queued": message.status == "queued"}


__all__ = ["router", "SETTINGS"]
