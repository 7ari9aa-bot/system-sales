"""WhatsApp account routes: block/report a customer, the business profile,
deregistration and the two-step PIN.

Meta answers first on every write — nothing here reports success Meta did not
grant. The honest gates are Meta's own rules, stated before the call:

* block/unblock only within 24 hours of the customer's last message;
* there is no Cloud API report endpoint, so a report is recorded in FIHRIST
  (audit) and only the optional block reaches WhatsApp;
* deregister cannot run on a coexistence number and stops the number working
  on the Cloud API until it is registered again, so it needs the shop's
  settings permission and a typed confirmation;
* the PIN can be set/changed through the API but never disabled through it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.audit import write_audit_row
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.conversations.gateway.whatsapp_account import (
    WhatsAppAccountClient,
    check_block_user,
)
from app.modules.conversations.routers._deps import TenantContext, require_permission
from app.modules.conversations.routers.inbox import (
    _channel_config,
    _ensure_channel_access,
    _ensure_channel_send,
)
from app.modules.conversations.service import ConversationService

router = APIRouter(tags=["whatsapp-account"])

_BLOCK_WINDOW = timedelta(hours=24)


async def _credentials(ctx: TenantContext) -> dict:
    config = await _channel_config(ctx, "whatsapp")
    if not config:
        raise ConflictError("WhatsApp is not connected")
    return config


def _is_coexistence(credentials: dict) -> bool:
    config = credentials.get("config") if isinstance(credentials.get("config"), dict) else {}
    mode = credentials.get("onboarding_mode") or config.get("onboarding_mode")
    return str(mode or "") == "coexistence"


async def _audit(ctx: TenantContext, action: str, resource_id: str, after: dict | None = None):
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        action=action,
        resource_type="whatsapp_account",
        resource_id=resource_id,
        after=after,
    )


async def _customer_wa_id(ctx: TenantContext, conversation) -> str:
    """The customer's WhatsApp number, from the identity the send path uses."""
    row = (
        await ctx.session.execute(
            text(
                "SELECT external_id FROM customer_identities "
                "WHERE tenant_id = :t AND customer_id = :c AND channel = 'whatsapp' "
                "ORDER BY created_at LIMIT 1"
            ),
            {"t": ctx.tenant_id, "c": conversation.customer_id},
        )
    ).first()
    if row is None or not row[0]:
        raise NotFoundError("this customer has no WhatsApp number on record")
    return check_block_user(str(row[0]))


class BlockRequest(BaseModel):
    """Block, unblock, or report — the contact panel's three rows.

    `report` records the report in FIHRIST; `also_block` is the checkbox the
    real app shows on both dialogs. A plain block may carry `report` too.
    """

    action: Literal["block", "unblock", "report"]
    report: bool = False
    also_block: bool = False
    reason: str | None = Field(default=None, max_length=500)


@router.get("/conversations/{conversation_id}/block-state")
async def block_state(
    conversation_id: uuid.UUID,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Whether this customer is on Meta's block list for our number."""
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    await _ensure_channel_access(ctx, conversation)
    if conversation.channel != "whatsapp":
        raise ValidationError("blocking is a WhatsApp action")
    credentials = await _credentials(ctx)
    wa_id = await _customer_wa_id(ctx, conversation)
    blocked = await WhatsAppAccountClient().blocked_users(credentials)
    last = conversation.last_customer_message_at
    within = bool(last and datetime.now(UTC) - last <= _BLOCK_WINDOW)
    return {"blocked": wa_id in blocked, "can_block": within, "can_unblock": within}


@router.post("/conversations/{conversation_id}/block")
async def block_customer(
    conversation_id: uuid.UUID,
    body: BlockRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    conversation = await ConversationService.resolve_conversation_for_read(
        ctx.session, ctx.tenant_id, conversation_id
    )
    await _ensure_channel_access(ctx, conversation)
    await _ensure_channel_send(ctx, conversation)
    if conversation.channel != "whatsapp":
        raise ValidationError("blocking is a WhatsApp action")
    credentials = await _credentials(ctx)
    wa_id = await _customer_wa_id(ctx, conversation)
    client = WhatsAppAccountClient()
    wants_block = body.action == "block" or (body.action == "report" and body.also_block)
    wants_unblock = body.action == "unblock"
    if wants_block or wants_unblock:
        last = conversation.last_customer_message_at
        if not last or datetime.now(UTC) - last > _BLOCK_WINDOW:
            raise ConflictError(
                "WhatsApp only lets you block or unblock someone who messaged "
                "the shop in the last 24 hours"
            )
        if wants_block:
            await client.block(credentials, wa_id)
        else:
            await client.unblock(credentials, wa_id)
    reported = body.action == "report" or body.report
    await _audit(
        ctx,
        f"whatsapp.customer.{body.action}",
        str(conversation.id),
        after={
            "blocked": True if wants_block else False if wants_unblock else None,
            "reported": reported,
            "reason": (body.reason or "").strip()[:500] or None,
            # The report itself never leaves FIHRIST: Meta has no Cloud API
            # report endpoint. Recorded so nobody later claims otherwise.
            "report_sent_to_whatsapp": False,
        },
    )
    return {
        "blocked": True if wants_block else False if wants_unblock else None,
        "reported": reported,
        "report_sent_to_whatsapp": False,
    }


class ProfileUpdateRequest(BaseModel):
    about: str | None = Field(default=None, max_length=139)
    address: str | None = Field(default=None, max_length=256)
    description: str | None = Field(default=None, max_length=512)
    email: str | None = Field(default=None, max_length=128)
    websites: list[str] | None = Field(default=None, max_length=2)
    vertical: str | None = Field(default=None, max_length=32)


@router.get("/whatsapp/business-profile")
async def get_business_profile(
    ctx: TenantContext = Depends(require_permission("settings:read")),
):
    credentials = await _credentials(ctx)
    profile = await WhatsAppAccountClient().get_profile(credentials)
    return {**profile, "coexistence": _is_coexistence(credentials)}


@router.put("/whatsapp/business-profile")
async def update_business_profile(
    body: ProfileUpdateRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    credentials = await _credentials(ctx)
    fields = body.model_dump(exclude_none=True)
    profile = await WhatsAppAccountClient().update_profile(credentials, fields)
    await _audit(ctx, "whatsapp.business_profile.updated", "business_profile", after=fields)
    return {**profile, "coexistence": _is_coexistence(credentials)}


class DeregisterRequest(BaseModel):
    """Typed confirmation: the owner writes the word, not just a click."""

    confirm: str = Field(min_length=1, max_length=64)


@router.post("/whatsapp/deregister")
async def deregister_number(
    body: DeregisterRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    if body.confirm.strip().upper() not in ("DEREGISTER", "إلغاء التسجيل"):
        raise ValidationError("type DEREGISTER to confirm")
    credentials = await _credentials(ctx)
    if _is_coexistence(credentials):
        raise ConflictError(
            "This number also runs in the WhatsApp Business app (coexistence), "
            "so Meta does not allow deregistering it through the API"
        )
    await WhatsAppAccountClient().deregister(credentials)
    await _audit(ctx, "whatsapp.number.deregistered", "phone_number")
    return {"deregistered": True}


class PinRequest(BaseModel):
    pin: str = Field(min_length=6, max_length=6)
    confirm: str = Field(min_length=1, max_length=64)


@router.post("/whatsapp/pin")
async def set_two_step_pin(
    body: PinRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    if body.confirm.strip().upper() not in ("PIN", "الرقم السري"):
        raise ValidationError("type PIN to confirm")
    credentials = await _credentials(ctx)
    # The PIN value itself is never audited, logged or returned.
    await WhatsAppAccountClient().set_pin(credentials, body.pin)
    await _audit(ctx, "whatsapp.two_step_pin.changed", "phone_number")
    return {"pin_changed": True, "can_disable_via_api": False}
