"""Reading back the Instagram DMs that happened before the channel was connected.

Meta's Conversations API is the only place an Instagram professional account can see the
threads it already had: a webhook only delivers what happens AFTER the subscription, so a
store that connects today would open an empty inbox even though customers wrote last week.
The Messenger walker cannot do this job — it reads a Page's Messenger conversations, and an
Instagram Login connection has no Page at all. This walker speaks Instagram's own shape on
both login paths:

* **Instagram Login** — ``GET graph.instagram.com/{ig-id}/conversations?platform=instagram``
  with the Instagram token (``instagram_business_basic`` +
  ``instagram_business_manage_messages``).
* **Facebook Login** — ``GET graph.facebook.com/{page-id}/conversations?platform=instagram``
  with the Page token (``instagram_basic`` + ``instagram_manage_messages`` +
  ``pages_manage_metadata``). The list hangs off the PAGE, not the IG account.

Either way the list returns conversation ids, ``updated_time`` and participants; the thread
itself is two more reads: ``GET /{conversation-id}?fields=messages`` lists message ids, and
``GET /{message-id}?fields=id,created_time,from,to,message,attachments,shares,is_unsupported``
returns one message. Meta only returns DETAILS for the 20 most recent messages in a thread —
asking for an older one answers as if it were deleted — so the walk never asks for more.

Two limits are Meta's, not ours, and are respected rather than worked around: conversations
sitting in the Requests folder with no activity for 30 days are not returned at all (their
absence is not proof of deletion, and nothing here deletes on the strength of it), and a
shared post/Reel comes back as a media URL only. On top of that the walk is capped per run
so one connect cannot exhaust the app's rate limit.

Idempotency is a property of the RESULT: every record carries Meta's own stable ids, so the
writer dedupes by message id against whatever the webhooks already delivered, and a retry
stores nothing twice.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.errors import ExternalProviderError
from app.core.instagram_version import INSTAGRAM_API_VERSION
from app.modules.conversations.gateway.messenger_backfill import BackfillResult

logger = logging.getLogger(__name__)

#: The caps. Conversations/pages mirror ``meta_linking.BACKFILL_BOUNDS["instagram"]``;
#: messages per thread is Meta's own detail limit, not a choice.
DEFAULT_PAGE_SIZE = 25
DEFAULT_MAX_CONVERSATIONS = 50
DEFAULT_MAX_PAGES = 3
MAX_MESSAGE_DETAILS_PER_CONVERSATION = 20

_CONVERSATION_FIELDS = "id,updated_time,participants"
_MESSAGE_FIELDS = "id,created_time,from,to,message,attachments,shares,is_unsupported"

#: Attachment kinds Meta names on a conversation message, mapped to our media types.
_MEDIA_TYPES = {"image": "image", "video": "video", "audio": "audio", "file": "file"}


def _created_at(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _media_of(detail: dict[str, Any]) -> tuple[str | None, str | None]:
    """(media_url, media_type) from a message detail, or (None, None).

    Attachments arrive as ``attachments.data[]`` with ``image_data``/``video_data`` URLs; a
    share carries only the shared media's URL. Nothing is invented: a detail with no URL we
    can point at yields no media, and the writer counts a text-less row as skipped.
    """
    attachments = detail.get("attachments")
    rows = attachments.get("data") if isinstance(attachments, dict) else None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for key, media_type in (("image_data", "image"), ("video_data", "video")):
            data = row.get(key)
            url = data.get("url") if isinstance(data, dict) else None
            if url:
                return str(url), media_type
        url = row.get("url") or (row.get("payload") or {}).get("url")
        if url:
            kind = str(row.get("type") or "").lower()
            return str(url), _MEDIA_TYPES.get(kind, "file")
    shares = detail.get("shares")
    share_rows = shares.get("data") if isinstance(shares, dict) else None
    for row in share_rows or []:
        if isinstance(row, dict) and row.get("link"):
            return str(row["link"]), "share"
    return None, None


class InstagramBackfill:
    """A capped, retryable walk of an Instagram account's DM history."""

    def __init__(self, *, api_version: str = INSTAGRAM_API_VERSION) -> None:
        self._api_version = api_version

    async def _get(
        self, http: httpx.AsyncClient, url: str, token: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        resp = await http.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ExternalProviderError(
                f"instagram backfill: not JSON ({resp.status_code})"
            ) from exc
        if not isinstance(payload, dict):
            raise ExternalProviderError("instagram backfill: unexpected payload")
        err = payload.get("error")
        if resp.status_code >= 500 or resp.status_code == 429 or isinstance(err, dict):
            message = err.get("message") if isinstance(err, dict) else None
            raise ExternalProviderError(
                f"instagram backfill: {resp.status_code} {message or ''}".strip()
            )
        return payload

    async def walk(
        self,
        http: httpx.AsyncClient,
        *,
        account_id: str,
        token: str,
        login: str | None = None,
        page_id: str | None = None,
        with_messages: bool = True,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_conversations: int = DEFAULT_MAX_CONVERSATIONS,
        max_pages: int = DEFAULT_MAX_PAGES,
        max_messages_per_conversation: int = MAX_MESSAGE_DETAILS_PER_CONVERSATION,
    ) -> BackfillResult:
        """Read up to the caps and say which cap stopped it.

        ``account_id`` is the IG professional account (the identity participants and message
        senders are compared against). ``login == "instagram"`` reads on graph.instagram.com;
        otherwise the Page token reads the linked Page's Instagram conversations, which needs
        ``page_id`` — without it there is nothing honest to ask Meta, so the walk reports the
        error instead of guessing an endpoint.
        """
        result = BackfillResult()
        if login == "instagram":
            base = f"https://graph.instagram.com/{self._api_version}"
            list_id = account_id
        else:
            base = f"https://graph.facebook.com/{self._api_version}"
            list_id = str(page_id or "")
            if not list_id:
                result.stopped = "error"
                result.error = "instagram backfill: no page id for the Facebook-login path"
                return result

        url = f"{base}/{list_id}/conversations"
        params: dict[str, Any] | None = {
            "platform": "instagram",
            "fields": _CONVERSATION_FIELDS,
            "limit": max(1, min(page_size, 100)),
        }
        while True:
            if result.pages_read >= max_pages:
                result.stopped = "capped"
                break
            try:
                payload = await self._get(http, url, token, params)
            except ExternalProviderError as exc:
                result.stopped = "error"
                result.error = str(exc)
                logger.warning("instagram.backfill_stopped error=%s", exc)
                break
            result.pages_read += 1
            for conversation in payload.get("data") or []:
                if len(result.conversations) >= max_conversations:
                    result.stopped = "capped"
                    break
                if isinstance(conversation, dict):
                    result.conversations.append(conversation)
            if result.stopped == "capped":
                break
            next_url = ((payload.get("paging") or {}).get("next")) or None
            if not next_url:
                result.stopped = "exhausted"
                break
            url, params = next_url, None

        if with_messages:
            cap = max(0, min(max_messages_per_conversation, MAX_MESSAGE_DETAILS_PER_CONVERSATION))
            for conversation in result.conversations:
                cid = str(conversation.get("id") or "")
                if not cid:
                    continue
                try:
                    batch = await self._thread_messages(http, base, cid, token, cap=cap)
                except ExternalProviderError as exc:
                    # One unreadable thread must not throw away the conversations already read.
                    logger.warning("instagram.backfill_messages_failed conversation=%s", cid)
                    result.error = result.error or str(exc)
                    continue
                result.messages.extend(batch)
                result.messages_by_conversation[cid] = batch
        return result

    async def _thread_messages(
        self, http: httpx.AsyncClient, base: str, conversation_id: str, token: str, *, cap: int
    ) -> list[dict[str, Any]]:
        """One thread's newest messages, in the writer's shape.

        ``fields=messages`` lists ids (all of them); details exist only for the 20 most
        recent, so the ids are ordered by their own ``created_time`` and only the newest
        ``cap`` are ever asked for. A detail Meta refuses (deleted, unsupported) is skipped,
        never fabricated.
        """
        payload = await self._get(http, f"{base}/{conversation_id}", token, {"fields": "messages"})
        messages = payload.get("messages")
        rows = messages.get("data") if isinstance(messages, dict) else None
        stubs = [row for row in rows or [] if isinstance(row, dict) and row.get("id")]
        stubs.sort(
            key=lambda row: (
                _created_at(row.get("created_time")) or datetime.min.replace(tzinfo=UTC)
            ),
            reverse=True,
        )
        out: list[dict[str, Any]] = []
        for stub in stubs[:cap]:
            mid = str(stub["id"])
            try:
                detail = await self._get(http, f"{base}/{mid}", token, {"fields": _MESSAGE_FIELDS})
            except ExternalProviderError:
                logger.warning("instagram.backfill_message_failed message=%s", mid)
                continue
            if detail.get("is_unsupported"):
                continue
            media_url, media_type = _media_of(detail)
            out.append(
                {
                    "id": str(detail.get("id") or mid),
                    "message": detail.get("message"),
                    "from": detail.get("from") or {},
                    "to": detail.get("to") or {},
                    "created_time": detail.get("created_time") or stub.get("created_time"),
                    "media_url": media_url,
                    "media_type": media_type,
                }
            )
        return out
