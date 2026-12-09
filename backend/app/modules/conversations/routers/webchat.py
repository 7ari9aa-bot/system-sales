"""Public webchat visitor routes."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, field_validator

from app.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.registry import get_adapter
from app.modules.conversations.routers._deps import DbSession
from app.modules.conversations.service import ConversationService

logger = logging.getLogger(__name__)

public_router = APIRouter(tags=["channels"])


class WebchatInbound(BaseModel):
    body: str = Field(min_length=1, max_length=4096)
    client_message_id: str | None = Field(default=None, max_length=64)
    visitor_name: str | None = Field(default=None, max_length=255)
    # S2: identity is SERVER-ISSUED; the session_token is presented in the
    # Authorization header ONLY (never body/query: logs + stored rows).

    @field_validator("body")
    @classmethod
    def _body_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message body cannot be blank")
        return value


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return (request.headers.get("x-session-token") or "").strip() or None


@public_router.post("/webchat/{public_key}/messages", status_code=201)
async def webchat_inbound(
    public_key: str, body: WebchatInbound, request: Request, session: DbSession
):
    from app.core.db import bind_tenant
    from app.core.security import create_visitor_token, decode_visitor_token

    adapter = get_adapter("webchat")
    if adapter is None:  # pragma: no cover — registry always has webchat
        raise NotFoundError("webchat disabled")
    tenant_id = await IngestService.resolve_tenant(session, "webchat", public_key)
    if tenant_id is None:
        raise NotFoundError("unknown widget key")

    session_key: str | None = None
    presented = _bearer_token(request)
    if presented:
        claims = decode_visitor_token(presented)
        if claims.get("tenant_id") != str(tenant_id):
            raise PermissionDeniedError("visitor session belongs to another tenant")
        if claims.get("widget") != public_key:
            raise PermissionDeniedError("visitor session belongs to another widget")
        session_key = str(claims["sub"])
    if not session_key:
        session_key = uuid.uuid4().hex

    # RLS: ingest writes tenant-scoped rows — bind the GUC before any insert.
    await bind_tenant(session, tenant_id)
    accepted = 0
    for message in adapter.parse_inbound({**body.model_dump(), "session_key": session_key}):
        conversation_id = await IngestService.ingest(
            session,
            tenant_id=tenant_id,
            message=message,
            idempotency_scope="webhook:webchat",
        )
        if conversation_id is not None:
            accepted += 1
    # NOTE: conversation_id is deliberately NOT returned — it leaked the
    # staff-side record id to an anonymous caller for no functional reason.
    return {
        "ok": True,
        "accepted": accepted,
        "session_token": create_visitor_token(session_key, str(tenant_id), widget=public_key),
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
    from app.core.security import decode_visitor_token

    adapter = get_adapter("webchat")
    if adapter is None:
        raise NotFoundError("webchat disabled")
    tenant_id = await IngestService.resolve_tenant(session, "webchat", public_key)
    if tenant_id is None:
        raise NotFoundError("unknown widget key")

    token = _bearer_token(request)
    if not token:
        raise ValidationError("session token required (Authorization: Bearer) to fetch messages")

    claims = decode_visitor_token(token)
    if claims.get("tenant_id") != str(tenant_id):
        raise PermissionDeniedError("visitor session belongs to another tenant")
    if claims.get("widget") != public_key:
        raise PermissionDeniedError("visitor session belongs to another widget")
    session_key = str(claims["sub"])

    await bind_tenant(session, tenant_id)

    conversation = await ConversationService.find_webchat_conversation(
        session, tenant_id, session_key
    )
    if conversation is None:
        return {"items": [], "next_cursor": None, "has_more": False}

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
        if has_more:
            items_to_show = rows[1:]
        else:
            items_to_show = rows
        next_cursor = (
            encode_cursor(items_to_show[-1].created_at, items_to_show[-1].id)
            if items_to_show
            else None
        )

    storage_keys = await ConversationService.attachment_storage_keys(
        session, tenant_id, [message.id for message in items_to_show]
    )
    media_urls: dict[uuid.UUID, str | None] = {}
    if storage_keys:
        from app.core.storage import get_storage

        storage = get_storage()
        for message_id, key in storage_keys.items():
            try:
                media_urls[message_id] = storage.signed_url(key)
            except Exception:
                logger.exception(
                    "media.signed_url_failed tenant=%s message=%s",
                    tenant_id,
                    message_id,
                )
                media_urls[message_id] = None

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
                "created_at": m.created_at.isoformat(),
            }
            for m in items_to_show
        ],
        "next_cursor": next_cursor,
        "has_more": has_more,
    }
