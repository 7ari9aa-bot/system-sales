"""Put the Instagram history the walker read into the shop's own inbox.

The writer is the Messenger one, shared on purpose: dedupe by Meta's message id (so a
message the webhook already delivered is never stored twice), silence (no
``message.received`` outbox event, so the Customer Agent never answers history), and honest
time (the messaging window and unread count are reset to Meta's own numbers, never "now").
Only the walk differs — Instagram's Conversations API shape and hosts live in
``gateway/instagram_backfill.py``.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.conversations.gateway.instagram_backfill import (
    DEFAULT_MAX_CONVERSATIONS,
    DEFAULT_MAX_PAGES,
    DEFAULT_PAGE_SIZE,
    MAX_MESSAGE_DETAILS_PER_CONVERSATION,
    InstagramBackfill,
)
from app.modules.conversations.messenger_backfill_service import MessengerBackfillService

logger = logging.getLogger(__name__)


class InstagramBackfillService:
    """Walk Meta's Instagram conversations with the caps, then store what came back."""

    @classmethod
    async def backfill_tenant(
        cls,
        tenant_id: uuid.UUID,
        *,
        session: AsyncSession,
        account_id: str,
        token: str,
        login: str | None = None,
        page_id: str | None = None,
        http=None,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_conversations: int = DEFAULT_MAX_CONVERSATIONS,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> dict[str, Any]:
        """One call per store. ``account_id`` is the IG account on both login paths; the
        Facebook-login path additionally needs the linked ``page_id`` its list hangs off."""
        import httpx

        owned = None
        if http is None:
            owned = httpx.AsyncClient(timeout=30)
            http = owned
        try:
            walk = await InstagramBackfill().walk(
                http,
                account_id=account_id,
                token=token,
                login=login,
                page_id=page_id,
                page_size=page_size,
                max_conversations=max_conversations,
                max_pages=max_pages,
            )
        finally:
            if owned is not None:
                await owned.aclose()

        summary = await MessengerBackfillService.persist(
            session,
            tenant_id,
            page_id=account_id,
            result=walk,
            channel="instagram",
            max_messages_per_conversation=MAX_MESSAGE_DETAILS_PER_CONVERSATION,
        )
        summary.update(
            {
                "stopped": walk.stopped,
                "error": walk.error,
                "conversations_read": len(walk.conversations),
                "pages_read": walk.pages_read,
            }
        )
        logger.info(
            "instagram.backfill_done tenant=%s stopped=%s stored=%s duplicates=%s",
            tenant_id,
            walk.stopped,
            summary.get("messages_stored"),
            summary.get("duplicates"),
        )
        return summary
