"""WhatsApp Flows: create, upload the Flow JSON, publish, and list — from FIHRIST.

`gateway/whatsapp_flows.py` has been written and tested since the first WhatsApp pass, and the
interactive builder could already SEND a flow message and parse the `nfm_reply` that comes back.
But nothing ever created or published a Flow: `WhatsAppFlowsClient` had no caller at all, so the
lifecycle the report asks for ("create, publish, send flow message, receive nfm_reply, store the
result in the conversation") only existed from the second half onwards.

This router is the missing first half. The rules match the rest of the module:

* Meta answers first — a Flow that Meta refused is never reported as created or published;
* Meta's own validation errors on a Flow JSON are passed through, because the person who wrote the
  JSON is the only one who can fix it;
* a missing WABA id or token is a clear refusal, not a 500.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import ConflictError, ExternalProviderError, ValidationError
from app.modules.conversations import whatsapp_channel_state as channel_state
from app.modules.conversations.gateway.whatsapp_flow_endpoint import (
    STATUS_DECRYPT_FAILED,
    STATUS_SIGNATURE_FAILED,
    FlowEndpointError,
    check_endpoint_ready,
    check_signature,
    decrypt_request,
    encrypt_response,
    flow_screens,
    generate_keypair,
    route_action,
    uses_data_exchange,
    validate_flow_json,
)
from app.modules.conversations.gateway.whatsapp_flows import WhatsAppFlowsClient
from app.modules.conversations.routers._deps import DbSession, TenantContext, require_permission
from app.modules.conversations.routers.inbox import _channel_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/whatsapp/flows", tags=["whatsapp-flows"])


async def _credentials(ctx: TenantContext) -> dict:
    """The tenant's WhatsApp credentials, or a refusal that says what is missing."""
    config = await _channel_config(ctx, "whatsapp")
    if not config:
        raise ConflictError("WhatsApp is not connected")
    return config


class FlowCreateRequest(BaseModel):
    """A new Flow. It is a DRAFT until it is published, which is Meta's own rule.

    With `flow_json` the whole lifecycle runs in one call — create, upload, optionally
    publish — and the screens are recorded so the data-exchange endpoint can route them.
    `endpoint=True` points the Flow at this tenant's encrypted endpoint; Meta then also
    requires the signed public key on the number and an application connected to the Flow.
    """

    name: str = Field(min_length=1, max_length=200)
    categories: list[dict[str, Any]] | None = Field(
        default=None,
        description='e.g. [{"name": "OTHER"}]; Meta validates the name against its own list',
    )
    flow_json: dict[str, Any] | None = None
    endpoint: bool = False
    publish: bool = False


class FlowUpdateRequest(BaseModel):
    """Edit a Flow: metadata any time; the JSON only while Meta still calls it a draft."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    categories: list[dict[str, Any]] | None = None
    flow_json: dict[str, Any] | None = None
    endpoint: bool | None = None


class FlowAssetRequest(BaseModel):
    """The Flow JSON. Meta validates it and answers with its own errors, passed through."""

    flow_json: dict[str, Any] = Field(
        description="The flow.json body (version, screens, routing_model)"
    )


@router.get("/state")
async def flows_state(
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """Readiness in plain terms: key, endpoint, and what still blocks an endpoint Flow."""
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    settings = get_settings()
    blockers = check_endpoint_ready(
        has_key=bool(state["flow_key_uploaded_at"]),
        endpoint_uri=state["endpoint_uri"],
        app_secret=settings.whatsapp_app_secret or settings.meta_app_secret,
    )
    return {
        "connected": state["connected"],
        "endpoint_uri": state["endpoint_uri"],
        "key_uploaded_at": state["flow_key_uploaded_at"],
        "endpoint_blockers": blockers,
        "recorded_flows": state["recorded_flows"],
        # Meta's publish gate, stated before the owner hits it: creating is open to all,
        # publishing/sending needs a verified business and high message quality.
        "publish_gate": "النشر والإرسال عند ميتا يحتاجان توثيق النشاط التجاري وجودة رسائل عالية",
    }


@router.post("/key")
async def create_flow_key(
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Generate the RSA pair, store the private half encrypted, upload+sign the public half.

    Re-running replaces the key on the number; Flows already open keep the old key until
    their client re-fetches, which is Meta's 421 retry path.
    """
    credentials = await _credentials(ctx)
    private_pem, public_pem = generate_keypair()
    uploaded_at = datetime.now(UTC).isoformat()
    # Private half stored first (a crash after Meta signs a key we cannot decrypt with
    # would brick endpoint Flows), but only marked uploaded once Meta accepted it.
    await channel_state.store_flow_keypair(
        ctx.session,
        ctx.tenant_id,
        private_pem=private_pem,
        public_pem=public_pem,
        uploaded_at="",
    )
    await WhatsAppFlowsClient().upload_public_key(credentials, public_key_pem=public_pem)
    await channel_state.store_flow_keypair(
        ctx.session,
        ctx.tenant_id,
        private_pem=private_pem,
        public_pem=public_pem,
        uploaded_at=uploaded_at,
    )
    status = await WhatsAppFlowsClient().encryption_status(credentials)
    return {"key_uploaded_at": uploaded_at, **status}


@router.get("")
async def list_flows(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    """The Flows on this WhatsApp Business Account, as Meta lists them."""
    credentials = await _credentials(ctx)
    return {"items": await WhatsAppFlowsClient().list(credentials, limit=limit)}


@router.post("", status_code=201)
async def create_flow(
    body: FlowCreateRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Create a Flow, optionally with its JSON, endpoint and publish in one call."""
    credentials = await _credentials(ctx)
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    endpoint = body.endpoint or uses_data_exchange(body.flow_json)
    endpoint_uri = state["endpoint_uri"] if endpoint else None
    if endpoint:
        blockers = check_endpoint_ready(
            has_key=bool(state["flow_key_uploaded_at"]),
            endpoint_uri=endpoint_uri,
            app_secret=get_settings().whatsapp_app_secret or get_settings().meta_app_secret,
        )
        if blockers:
            raise ConflictError("؛ ".join(blockers))
    if body.flow_json is not None:
        validate_flow_json(body.flow_json)
    client = WhatsAppFlowsClient()
    created = await client.create(
        credentials,
        name=body.name,
        categories=body.categories,
        endpoint_uri=endpoint_uri,
        application_id=(get_settings().meta_app_id or None) if endpoint else None,
    )
    flow_id = str(created.get("id"))
    validation: list = []
    if body.flow_json is not None:
        result = await _upload(client, credentials, flow_id, body.flow_json)
        validation = result.get("validation_errors") or []
    await channel_state.record_flow(
        ctx.session,
        ctx.tenant_id,
        flow_id,
        {
            "name": body.name,
            "endpoint": endpoint,
            "screens": flow_screens(body.flow_json),
        },
    )
    published = False
    if body.publish:
        await client.publish(credentials, flow_id=flow_id)
        published = True
    return {
        "flow_id": flow_id,
        "status": "PUBLISHED" if published else (created.get("status") or "DRAFT"),
        "validation": validation,
        "endpoint_uri": endpoint_uri,
    }


@router.post("/{flow_id}/assets")
async def upload_flow_json(
    flow_id: str,
    body: FlowAssetRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Attach the Flow JSON to a draft Flow.

    Meta validates the JSON here and refuses it with its own message naming the screen or field at
    fault. That message is what the person who wrote the JSON needs, so it is passed through
    unchanged rather than replaced with "something went wrong".
    """
    credentials = await _credentials(ctx)
    result = await _upload(WhatsAppFlowsClient(), credentials, flow_id, body.flow_json)
    await channel_state.record_flow(
        ctx.session,
        ctx.tenant_id,
        flow_id,
        {"screens": flow_screens(body.flow_json), "endpoint": uses_data_exchange(body.flow_json)},
    )
    return {"flow_id": flow_id, "validation": result.get("validation_errors") or [], "saved": True}


async def _upload(client, credentials, flow_id, flow_json) -> dict:
    try:
        return await client.upload_asset(credentials, flow_id=flow_id, flow_json=flow_json)
    except ExternalProviderError as exc:
        # A 400 from Meta here is OUR JSON being wrong, not Meta being down: answering 502 would
        # send the author hunting for an outage instead of the missing screen title.
        if _is_rejected_json(exc):
            raise ValidationError(f"ميتا رفضت الـFlow JSON: {_meta_message(exc)}") from exc
        raise


@router.post("/{flow_id}/publish")
async def publish_flow(
    flow_id: str,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Publish a Flow so it can be sent. A Flow with no valid JSON is refused by Meta here."""
    credentials = await _credentials(ctx)
    result = await WhatsAppFlowsClient().publish(credentials, flow_id=flow_id)
    return {"flow_id": flow_id, "published": True, "meta": result.get("success", True)}


@router.get("/{flow_id}")
async def get_flow(
    flow_id: str,
    ctx: TenantContext = Depends(require_permission("conversations:read")),
):
    credentials = await _credentials(ctx)
    return await WhatsAppFlowsClient().get(credentials, flow_id=flow_id)


@router.patch("/{flow_id}")
async def update_flow(
    flow_id: str,
    body: FlowUpdateRequest,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Edit name/categories/endpoint, and the JSON while the Flow is still a draft.

    A published Flow's JSON is frozen at Meta — the honest edit is deprecate + create the
    replacement, which the screen offers; Meta's refusal is passed through, not hidden.
    """
    credentials = await _credentials(ctx)
    state = await channel_state.channel_state(ctx.session, ctx.tenant_id)
    client = WhatsAppFlowsClient()
    if body.name is not None or body.categories is not None or body.endpoint is not None:
        await client.update_metadata(
            credentials,
            flow_id=flow_id,
            name=body.name,
            categories=body.categories,
            endpoint_uri=state["endpoint_uri"] if body.endpoint else None,
            application_id=(get_settings().meta_app_id or None) if body.endpoint else None,
        )
    validation: list = []
    if body.flow_json is not None:
        validate_flow_json(body.flow_json)
        result = await _upload(client, credentials, flow_id, body.flow_json)
        validation = result.get("validation_errors") or []
        await channel_state.record_flow(
            ctx.session,
            ctx.tenant_id,
            flow_id,
            {
                "screens": flow_screens(body.flow_json),
                "endpoint": uses_data_exchange(body.flow_json),
            },
        )
    if body.name is not None:
        await channel_state.record_flow(ctx.session, ctx.tenant_id, flow_id, {"name": body.name})
    return {"flow_id": flow_id, "saved": True, "validation": validation}


@router.post("/{flow_id}/deprecate")
async def deprecate_flow(
    flow_id: str,
    ctx: TenantContext = Depends(require_permission("conversations:write")),
):
    """Irreversible at Meta: no new sends/opens; sessions already open finish."""
    credentials = await _credentials(ctx)
    await WhatsAppFlowsClient().deprecate(credentials, flow_id=flow_id)
    return {"flow_id": flow_id, "status": "DEPRECATED"}


@router.post("/endpoint/{tenant_id}")
async def flow_data_exchange(tenant_id: uuid.UUID, request: Request, session: DbSession):
    """Meta's encrypted data-exchange calls for this tenant's number. No user auth exists
    here by design: the X-Hub signature + RSA envelope are the authentication, and both
    fail closed. Status codes are protocol (432 signature, 421 decrypt), not decoration."""
    raw = await request.body()
    settings = get_settings()
    secret = settings.whatsapp_app_secret or settings.meta_app_secret
    if not check_signature(raw, request.headers.get("x-hub-signature-256"), secret):
        return Response(status_code=STATUS_SIGNATURE_FAILED)
    try:
        import json as _json

        body = _json.loads(raw or b"{}")
    except ValueError:
        return Response(status_code=400)
    if not isinstance(body, dict):
        return Response(status_code=400)
    await bind_tenant(session, tenant_id)
    private_pem = await channel_state.flow_private_key(session, tenant_id)
    if not private_pem:
        # Meta encrypts to a key we no longer hold: 421 makes the client re-fetch the
        # public key, which is the only recovery path Meta defines.
        return Response(status_code=STATUS_DECRYPT_FAILED)
    try:
        payload, aes_key, iv = decrypt_request(body, private_pem)
        if (payload.get("data") or {}).get("error"):
            logger.warning(
                "whatsapp flow endpoint error tenant=%s error=%s",
                tenant_id,
                str((payload.get("data") or {}).get("error"))[:300],
            )
        screens = await channel_state.recorded_screens(session, tenant_id)
        reply = route_action(payload, screens=screens)
    except FlowEndpointError as exc:
        return Response(status_code=exc.status)
    return Response(content=encrypt_response(reply, aes_key, iv), media_type="text/plain")


def _is_rejected_json(exc: Exception) -> bool:
    """True when Meta's answer is about the Flow JSON itself rather than the service."""
    text = str(exc)
    return " 400 " in text and ("INVALID" in text.upper() or "validation" in text.lower())


def _meta_message(exc: Exception) -> str:
    """Meta's own words, without our wrapper prefix, so the author can act on them."""
    text = str(exc)
    marker = "failed: "
    return text.split(marker, 1)[-1][:400] if marker in text else text[:400]


__all__ = ["router"]
