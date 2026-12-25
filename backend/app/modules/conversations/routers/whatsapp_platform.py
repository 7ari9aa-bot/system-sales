"""WhatsApp platform routes: analytics/cost/quality/limits, Calling,
Groups, Marketing Messages and Direct Send.

Every write checks Meta's eligibility gate first and says the reason in
plain words; Meta still answers last. Stored pricing facts from status
webhooks are reported beside Meta's analytics so cost is visible even
before analytics permission exists.
"""

from __future__ import annotations

import json
import time
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.audit import write_audit_row
from app.core.errors import ConflictError
from app.modules.conversations.gateway.whatsapp_platform import (
    WhatsAppPlatformClient,
    eligibility,
)
from app.modules.conversations.routers._deps import TenantContext, require_permission
from app.modules.conversations.routers.inbox import _channel_config

router = APIRouter(tags=["whatsapp-platform"])


async def _credentials(ctx: TenantContext) -> dict:
    config = await _channel_config(ctx, "whatsapp")
    if not config:
        raise ConflictError("WhatsApp is not connected")
    return config


def _coexistence(credentials: dict) -> bool:
    config = credentials.get("config") if isinstance(credentials.get("config"), dict) else {}
    return str(credentials.get("onboarding_mode") or config.get("onboarding_mode") or "") == (
        "coexistence"
    )


async def _health(ctx: TenantContext) -> tuple[dict, dict, dict]:
    credentials = await _credentials(ctx)
    client = WhatsAppPlatformClient()
    phone = await client.phone_health(credentials)
    account: dict = {}
    try:
        account = await client.account_health(credentials)
    except Exception:  # noqa: BLE001 - limit/onboarding may need extra permission
        account = {}
    limit = account.get("whatsapp_business_manager_messaging_limit")
    gates = eligibility(
        display_phone=phone.get("display_phone_number"),
        coexistence=_coexistence(credentials),
        is_official_business_account=phone.get("is_official_business_account"),
        messaging_limit=int(limit)
        if isinstance(limit, (int, str)) and str(limit).lstrip("-").isdigit()
        else None,
        marketing_onboarded=str(account.get("marketing_messages_onboarding_status") or "").upper()
        == "ONBOARDED",
        calling_enabled=None,
    )
    return credentials, {"phone": phone, "account": account, "eligibility": gates}, gates


async def _audit(ctx, action, resource_id, after=None):
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        action=action,
        resource_type="whatsapp_platform",
        resource_id=str(resource_id),
        after=after,
    )


@router.get("/whatsapp/platform/health")
async def platform_health(ctx: TenantContext = Depends(require_permission("settings:read"))):
    _, health, _ = await _health(ctx)
    return health


@router.get("/whatsapp/platform/analytics")
async def platform_analytics(
    days: int = Query(default=30, ge=1, le=365),
    ctx: TenantContext = Depends(require_permission("settings:read")),
):
    credentials = await _credentials(ctx)
    end = int(time.time())
    start = end - days * 86400
    meta: dict = {}
    meta_error = None
    try:
        meta = await WhatsAppPlatformClient().analytics(credentials, start=start, end=end)
    except Exception as exc:  # noqa: BLE001 - stored facts below still answer
        meta_error = str(exc)[:300]
    rows = (
        (
            await ctx.session.execute(
                text(
                    "SELECT COALESCE(provider_metadata->'whatsapp_pricing'->>'category','unknown') "
                    "AS category, COUNT(*) AS messages, "
                    "SUM(CASE WHEN (provider_metadata->'whatsapp_pricing'->>'billable')::boolean "
                    "THEN 1 ELSE 0 END) AS billable "
                    "FROM messages WHERE tenant_id=:t AND channel='whatsapp' "
                    "AND provider_metadata ? 'whatsapp_pricing' "
                    "AND created_at >= now() - make_interval(days => :days) "
                    "GROUP BY 1 ORDER BY 2 DESC"
                ),
                {"t": ctx.tenant_id, "days": days},
            )
        )
        .mappings()
        .all()
    )
    return {
        "days": days,
        "meta": meta,
        "meta_error": meta_error,
        "stored_pricing": [dict(r) for r in rows],
    }


@router.get("/whatsapp/platform/template-analytics")
async def template_analytics(
    template_ids: str = Query(min_length=1),
    days: int = Query(default=30, ge=1, le=90),
    ctx: TenantContext = Depends(require_permission("settings:read")),
):
    credentials = await _credentials(ctx)
    end = int(time.time())
    return await WhatsAppPlatformClient().template_analytics(
        credentials,
        [i.strip() for i in template_ids.split(",") if i.strip()],
        start=end - days * 86400,
        end=end,
    )


# Calling -----------------------------------------------------------------


@router.get("/whatsapp/calls/settings")
async def call_settings(ctx: TenantContext = Depends(require_permission("settings:read"))):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().call_settings(credentials)


class CallSettingsRequest(BaseModel):
    status: Literal["ENABLED", "DISABLED"] | None = None
    call_icon_visibility: (
        Literal["DEFAULT", "DISABLE_ALL", "DISABLE_ONLY_WHEN_BUSINESS_HOURS"] | None
    ) = None
    callback_permission_status: Literal["ENABLED", "DISABLED"] | None = None


@router.put("/whatsapp/calls/settings")
async def update_call_settings(
    body: CallSettingsRequest,
    ctx: TenantContext = Depends(require_permission("settings:write")),
):
    credentials, _, gates = await _health(ctx)
    if not gates["calls_inbound"]["available"]:
        raise ConflictError("Calling is not available on a coexistence number")
    result = await WhatsAppPlatformClient().update_call_settings(
        credentials, body.model_dump(exclude_none=True)
    )
    await _audit(ctx, "whatsapp.calls.settings", "phone_number", body.model_dump(exclude_none=True))
    return result


@router.get("/whatsapp/calls/pending")
async def pending_calls(ctx: TenantContext = Depends(require_permission("conversations:read"))):
    """Ringing inbound calls (SDP offer in Redis, 90s) for the inbox to answer."""
    from app.core.redis import get_redis_or_none

    client = get_redis_or_none()
    if client is None:
        return {"calls": []}
    keys = await client.keys(f"wa:call:pending:{ctx.tenant_id}:*")
    calls = []
    for key in keys:
        raw = await client.get(key)
        if raw:
            calls.append(json.loads(raw))
    return {"calls": calls}


class CallActionRequest(BaseModel):
    action: Literal["connect", "pre_accept", "accept", "reject", "terminate"]
    call_id: str | None = Field(default=None, max_length=255)
    sdp: str | None = Field(default=None, max_length=65536)
    to: str | None = Field(default=None, max_length=32)


@router.post("/whatsapp/calls/action")
async def call_action(
    body: CallActionRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials, _, gates = await _health(ctx)
    if body.action == "connect" and not gates["calls_outbound"]["available"]:
        reason = gates["calls_outbound"]["reason"]
        raise ConflictError(
            "WhatsApp does not allow business-initiated calls from Egyptian numbers"
            if reason == "region"
            else "Calling is not available on a coexistence number"
        )
    result = await WhatsAppPlatformClient().call_action(
        credentials, action=body.action, call_id=body.call_id, sdp=body.sdp, to=body.to
    )
    if body.action in ("accept", "reject", "terminate") and body.call_id:
        from app.core.redis import get_redis_or_none

        client = get_redis_or_none()
        if client is not None:
            await client.delete(f"wa:call:pending:{ctx.tenant_id}:{body.call_id}")
    await _audit(ctx, f"whatsapp.calls.{body.action}", body.call_id or body.to or "call")
    return result


class CallMessageRequest(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    kind: Literal["voice_call", "call_permission_request"]
    body: str = Field(min_length=1, max_length=1024)


@router.post("/whatsapp/calls/message")
async def call_message(
    body: CallMessageRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().send_call_message(
        credentials, to=body.to, kind=body.kind, body_text=body.body
    )


@router.get("/whatsapp/calls/permissions")
async def call_permissions(
    user_wa_id: str = Query(min_length=7),
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().call_permissions(credentials, user_wa_id)


# Groups ------------------------------------------------------------------


@router.get("/whatsapp/groups")
async def list_groups(ctx: TenantContext = Depends(require_permission("conversations:read"))):
    credentials, _, gates = await _health(ctx)
    if not gates["groups"]["available"]:
        return {"data": [], "eligibility": gates["groups"]}
    result = await WhatsAppPlatformClient().list_groups(credentials)
    return {**result, "eligibility": gates["groups"]}


class GroupCreateRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=512)
    join_approval_mode: Literal["auto_approve", "approval_required"] = "auto_approve"


@router.post("/whatsapp/groups")
async def create_group(
    body: GroupCreateRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials, _, gates = await _health(ctx)
    if not gates["groups"]["available"]:
        raise ConflictError("Groups need an Official Business Account on a Cloud-API-only number")
    result = await WhatsAppPlatformClient().create_group(
        credentials,
        subject=body.subject,
        description=body.description,
        join_approval_mode=body.join_approval_mode,
    )
    await _audit(ctx, "whatsapp.groups.created", body.subject)
    return result


@router.get("/whatsapp/groups/{group_id}/invite-link")
async def group_invite_link(
    group_id: str, ctx: TenantContext = Depends(require_permission("conversations:read"))
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().invite_link(credentials, group_id)


@router.post("/whatsapp/groups/{group_id}/invite-link/reset")
async def group_invite_reset(
    group_id: str, ctx: TenantContext = Depends(require_permission("conversations:write"))
):
    credentials = await _credentials(ctx)
    result = await WhatsAppPlatformClient().invite_link(credentials, group_id, reset=True)
    await _audit(ctx, "whatsapp.groups.invite_reset", group_id)
    return result


class JoinRequestsRequest(BaseModel):
    action: Literal["approve", "reject"]
    user_ids: list[str] = Field(min_length=1, max_length=8)


@router.get("/whatsapp/groups/{group_id}/join-requests")
async def group_join_requests(
    group_id: str, ctx: TenantContext = Depends(require_permission("conversations:read"))
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().join_requests(credentials, group_id)


@router.post("/whatsapp/groups/{group_id}/join-requests")
async def group_join_decide(
    group_id: str,
    body: JoinRequestsRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().join_requests(
        credentials, group_id, action=body.action, user_ids=body.user_ids
    )


class GroupMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


@router.post("/whatsapp/groups/{group_id}/message")
async def group_message(
    group_id: str,
    body: GroupMessageRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials = await _credentials(ctx)
    return await WhatsAppPlatformClient().send_group_text(
        credentials, group_id=group_id, text=body.text
    )


# Marketing Messages + Direct Send ----------------------------------------


class MarketingSendRequest(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    template_name: str = Field(min_length=1, max_length=512)
    language: str = Field(min_length=2, max_length=15)
    components: list[dict] | None = None
    ttl_seconds: int | None = Field(default=None, ge=30, le=2592000)


@router.post("/whatsapp/marketing-messages/send")
async def marketing_send(
    body: MarketingSendRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials, _, gates = await _health(ctx)
    if not gates["marketing_messages"]["available"]:
        raise ConflictError(
            "Marketing Messages is not onboarded for this account in WhatsApp Manager"
        )
    # §32: this endpoint sends a MARKETING template to a raw phone number,
    # bypassing the conversation doors — so it must run the same consent
    # gate itself. The number resolves to a customer through the WhatsApp
    # identity (or the customer phone); no customer, or no granted
    # marketing consent on WhatsApp, means no send. Fail closed.
    import re as _re

    from app.core.consent import MARKETING_PURPOSE, evaluate_outbound_consent

    digits = _re.sub(r"\D", "", body.to)
    customer_id = (
        await ctx.session.execute(
            text(
                "SELECT customer_id FROM customer_identities "
                "WHERE tenant_id = :t AND channel = 'whatsapp' "
                "AND regexp_replace(external_id, '\\D', '', 'g') = :digits "
                "LIMIT 1"
            ),
            {"t": ctx.tenant_id, "digits": digits},
        )
    ).scalar_one_or_none()
    if customer_id is None:
        customer_id = (
            await ctx.session.execute(
                text(
                    "SELECT id FROM customers WHERE tenant_id = :t "
                    "AND deleted_at IS NULL "
                    "AND regexp_replace(COALESCE(phone, ''), '\\D', '', 'g') = :digits "
                    "LIMIT 1"
                ),
                {"t": ctx.tenant_id, "digits": digits},
            )
        ).scalar_one_or_none()
    if customer_id is None:
        raise ConflictError(
            "no customer on file for that number — marketing needs recorded consent"
        )
    consent = await evaluate_outbound_consent(
        ctx.session,
        ctx.tenant_id,
        customer_id=customer_id,
        channel="whatsapp",
        purpose=MARKETING_PURPOSE,
    )
    if not consent.allowed:
        raise ConflictError(consent.reason)
    result = await WhatsAppPlatformClient().send_marketing_template(
        credentials,
        to=body.to,
        template_name=body.template_name,
        language=body.language,
        components=body.components,
        ttl_seconds=body.ttl_seconds,
    )
    await _audit(ctx, "whatsapp.marketing_messages.sent", body.template_name)
    return result


class DirectSendRequest(BaseModel):
    to: str = Field(min_length=7, max_length=32)
    category: Literal["utility", "authentication"] = "utility"
    text: str = Field(min_length=1, max_length=4096)
    ttl_seconds: int | None = Field(default=None, ge=30, le=43200)


@router.post("/whatsapp/direct-send")
async def direct_send(
    body: DirectSendRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    credentials, _, gates = await _health(ctx)
    if not gates["direct_send"]["available"]:
        raise ConflictError("Direct Send utility needs a messaging limit of 100,000 or unlimited")
    result = await WhatsAppPlatformClient().direct_send(
        credentials,
        to=body.to,
        category=body.category,
        text=body.text,
        ttl_seconds=body.ttl_seconds,
    )
    await _audit(ctx, "whatsapp.direct_send.sent", body.category)
    return result
