"""Shared dependencies, request models, and redaction helpers for conversation routes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.field_auth import PII_FIELDS, redact_fields
from app.modules.conversations.inbox import encode_keyset

# Re-exports: the sibling routers import their identity dependencies from
# here (the aggregator contract) — the alias form marks them as deliberate
# re-exports so a lint sweep cannot read them as dead and break the chain.
from app.modules.identity.deps import (  # noqa: F401
    AuthedUser as AuthedUser,
)
from app.modules.identity.deps import (
    DbSession as DbSession,
)
from app.modules.identity.deps import (
    TenantContext as TenantContext,
)
from app.modules.identity.deps import (
    TenantCtxDep as TenantCtxDep,
)
from app.modules.identity.deps import (
    require_permission as require_permission,
)
from app.modules.identity.deps import (
    tenant_may_use_api as tenant_may_use_api,
)

# ---------- staff inbox request schemas ----------


class SendMessageRequest(BaseModel):
    """§30: outside the customer-service window a free-form reply is refused,
    so the caller must supply an APPROVED template instead."""

    body: str | None = Field(default=None, max_length=4096)
    template_name: str | None = Field(default=None, max_length=127)
    template_vars: dict | None = None
    template_language: str = Field(default="ar", max_length=15)
    # The message being replied to (our messages.id). Optional; checked against
    # the conversation in the route.
    reply_to_message_id: uuid.UUID | None = None
    # An upload from POST /conversations/{id}/media. `body` then becomes its
    # caption (images, videos and documents only).
    media_id: uuid.UUID | None = None
    # Instagram only: send the heart sticker, or one of the shop's own posts (its media id) as a
    # card. Neither carries free text, so neither needs `body`.
    instagram_heart: bool = False
    instagram_share_post_id: str | None = Field(default=None, max_length=64)
    # Instagram/Messenger: up to 13 tap-to-reply buttons under a TEXT message
    # (Meta: 20 characters each). `instagram_quick_replies` is the legacy name,
    # kept as an alias so older clients keep working.
    quick_replies: list[str] | None = Field(default=None, max_length=13)
    instagram_quick_replies: list[str] | None = Field(default=None, max_length=13)
    # WhatsApp only: buttons, a list, a link button, a product/catalog card, a
    # location request or a Flow under a message. A flat description (kind +
    # text + choices); it is checked against Meta's limits in the route.
    interactive: dict | None = None
    # WhatsApp only: the attach menu's shared place ({latitude, longitude,
    # name?, address?}) or contact cards ([{name, phones, email?, org?}]).
    # Each is the whole message; neither carries a caption.
    location: dict | None = None
    contacts: list[dict] | None = Field(default=None, max_length=10)


class ReadSignalRequest(BaseModel):
    """Opening a chat sends the read receipt; typing adds the "typing…" indicator."""

    typing: bool = False
    # The agent stopped / sent: Messenger & Instagram clear the indicator only
    # on typing_off (Meta otherwise leaves it up to ~25s).
    typing_off: bool = False


class ReactionRequest(BaseModel):
    """An emoji reaction to one message. An empty emoji withdraws our reaction."""

    emoji: str = Field(default="", max_length=16)


class ListStateRequest(BaseModel):
    """Shared list flags for one conversation. Only the fields sent change.

    ``mute`` is a duration: "8h" | "1w" | "always" | "off". Anything else is a
    validation error, so the client can never write an arbitrary date.
    """

    pinned: bool | None = None
    archived: bool | None = None
    marked_unread: bool | None = None
    mute: Literal["8h", "1w", "always", "off"] | None = None


class AssignRequest(BaseModel):
    user_id: uuid.UUID | None = None


class AssignmentRuleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=127)
    strategy: Literal["round_robin", "least_loaded"] = "round_robin"
    channels: list[str] = Field(default_factory=list, max_length=8)
    member_user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    max_open_per_member: int | None = Field(default=None, gt=0, le=10000)
    escalate_after_minutes: int | None = Field(default=None, gt=0, le=60 * 24 * 30)
    priority: int = Field(default=100, ge=0, le=100000)
    enabled: bool = True


class ConversationNoteRequest(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    mentioned_user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    idempotency_key: str | None = Field(default=None, max_length=128)


# §146 on the inbox surface. The read model ships the customer's phone under
# ``customer_phone``, which is NOT the bare ``phone`` key ``PII_FIELDS`` names —
# so ``redact_fields``' default set would walk past it and leak the number. The
# explicit set is applied only when the caller lacks ``pii:read``, because
# ``redact_fields`` with ``fields_to_redact`` redacts UNCONDITIONALLY; the same
# same trap the customer summary's redaction avoids.
# The handle and the photo identify a person as surely as a phone number does.
_INBOX_PII_FIELDS = PII_FIELDS | frozenset(
    {"customer_phone", "customer_handle", "customer_avatar_url", "customer_about"}
)


def _redact_inbox_item(item: dict, *, permission_codes: set[str]) -> dict:
    """One inbox row as the caller is allowed to see it (§146)."""
    if "pii:read" in permission_codes:
        return dict(item)
    return redact_fields(
        item, permission_codes=permission_codes, fields_to_redact=_INBOX_PII_FIELDS
    )


def _inbox_page(items: list[dict], limit: int) -> tuple[list[dict], str | None]:
    """Split a ``limit + 1`` fetch into ``(page, next_cursor)``.

    The cursor is the page's own SORT KEY, not ``created_at``: the read model
    orders by ``last_message_at DESC NULLS LAST``, and paging on any other
    column skips or repeats rows the moment the two disagree — which they do on
    every active conversation. ``None`` is load-bearing for the never-messaged
    tail; see ``inbox.encode_keyset``.
    """
    if len(items) <= limit:
        return items, None
    boundary = items[limit - 1]
    # The row's own sort key, NULL included. Falling back to ``created_at``
    # here would hand ``InboxQuery.page`` a DATED cursor for a tail row, which
    # re-admits every dated row that sorts above it — the duplication this
    # whole branch exists to avoid, arriving one page in.
    at = boundary["last_message_at"]
    return items[:limit], encode_keyset(
        datetime.fromisoformat(at) if at else None, uuid.UUID(boundary["id"])
    )


class SavedReplyRequest(BaseModel):
    title: str = Field(min_length=1, max_length=127)
    shortcut: str | None = Field(default=None, max_length=63)
    body: str = Field(min_length=1, max_length=4096)
    channels: list[str] = Field(default_factory=list, max_length=8)


class SavedReplyUseRequest(BaseModel):
    customer_name: str | None = Field(default=None, max_length=255)


class InboxAutomationRequest(BaseModel):
    greeting_enabled: bool = False
    greeting_text: str = Field(default="", max_length=1024)
    away_enabled: bool = False
    away_text: str = Field(default="", max_length=1024)
    business_hours: dict = Field(default_factory=dict)
    channels: list[str] = Field(default_factory=list, max_length=8)
    send_when_agent_enabled: bool = False


class ConversationConsentRequest(BaseModel):
    granted: bool
    method: Literal["in_chat", "in_store", "phone", "website", "other"]
    note: str | None = Field(default=None, max_length=255)


class ProductCardRequest(BaseModel):
    variant_id: uuid.UUID
    lang: Literal["ar", "en"] = "ar"
    note: str | None = Field(default=None, max_length=500)
