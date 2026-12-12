"""Platform adapters for the Publish Gate.

Thin wrappers over the existing channel clients
(``conversations.gateway.facebook_pages`` / ``instagram``) — the gate
is their only marketing caller, and this module is the only place
that translates client exceptions into the gate's three honest
outcomes. Classification reads structured fields only (exception
type, ``details`` outcome/http status/provider code, the Instagram
failure classification) — never message prose.

Facebook: native scheduling via ``scheduled_publish_time``.
Instagram: no native scheduling; the gate's internal scheduler
submits at the approved time, so ``schedule_at`` must be None here.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.errors import CircuitOpenError, ExternalProviderError
from app.modules.marketing.publishing.contracts import (
    ProviderNotSubmitted,
    ProviderOutcomeUnknown,
    ProviderPost,
    ProviderReceipt,
    ProviderRejected,
)

logger = logging.getLogger(__name__)

# Meta rate-limit error codes: the publish was refused, not applied,
# and a later retry is the correct move (BLOCKED, not FAILED).
_RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, 80007})

_MAX_SCAN_PAGES = 4
_SCAN_LIMIT = 50


def classify_provider_error(exc: Exception) -> Exception:
    """Translate a client exception into a gate outcome exception."""
    if isinstance(exc, (ProviderRejected, ProviderNotSubmitted, ProviderOutcomeUnknown)):
        return exc
    if isinstance(exc, CircuitOpenError):
        return ProviderNotSubmitted("circuit breaker open; publish never left the gate")
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return ProviderNotSubmitted(f"connect failed before submit: {type(exc).__name__}")
    if isinstance(exc, httpx.TransportError):
        # Read/write timeout, dropped connection: the request may
        # have been accepted. UNKNOWN — probe, never retry.
        return ProviderOutcomeUnknown(f"transport failure after submit: {type(exc).__name__}")
    if isinstance(exc, ValueError):
        # Client-side validation (Meta limits) runs before any call.
        return ProviderRejected(f"content_invalid: {exc}")
    if isinstance(exc, ExternalProviderError):
        details = exc.details or {}
        outcome = details.get("outcome")
        if outcome == "not_submitted":
            return ProviderNotSubmitted(str(exc))
        if outcome == "rejected":
            return ProviderRejected(str(exc), provider_code=_code(details))
        if outcome == "unknown":
            return ProviderOutcomeUnknown(str(exc))
        status = details.get("provider_http_status")
        failure = getattr(exc, "failure", None)  # InstagramProviderError
        if isinstance(status, int) and status >= 500:
            return ProviderOutcomeUnknown(f"provider HTTP {status} on publish")
        if failure is not None:
            # Meta answered with a classified refusal: proven not
            # applied. Retryable kinds block and retry later.
            if getattr(failure, "retryable", False):
                return ProviderNotSubmitted(str(exc))
            return ProviderRejected(str(exc), provider_code=_code(details))
        code = details.get("provider_error_code")
        if isinstance(code, int) and code in _RATE_LIMIT_CODES:
            return ProviderNotSubmitted(str(exc))
        if isinstance(status, int) and 400 <= status < 500:
            return ProviderRejected(str(exc), provider_code=_code(details))
        # Unstructured provider error: outcome unproven. Safe side.
        return ProviderOutcomeUnknown(str(exc))
    logger.exception("marketing.publish adapter raised unexpectedly")
    return ProviderOutcomeUnknown(f"unexpected adapter error: {type(exc).__name__}")


def _code(details: dict[str, Any]) -> str | None:
    code = details.get("provider_error_code")
    return str(code) if code is not None else None


def _parse_time(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=UTC)
    if isinstance(value, str) and value:
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
            try:
                return datetime.strptime(value, fmt).astimezone(UTC)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            return None
    return None


class FacebookPublishAdapter:
    """Gate adapter over ``FacebookPagesClient`` (native scheduling)."""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    @staticmethod
    def _module() -> Any:
        from app.modules.conversations.gateway import facebook_pages

        return facebook_pages

    def _pages(self) -> Any:
        if self._client is None:
            self._client = self._module().facebook_pages
        return self._client

    @classmethod
    def _require_credentials(cls, credentials: dict[str, Any]) -> None:
        token, page_id = cls._module().page_token_and_id(credentials or {})
        if not token or not page_id:
            raise ProviderNotSubmitted("facebook page token or page id missing")

    async def publish(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        media_urls: tuple[str, ...],
        link: str | None,
        schedule_at: datetime | None,
        media_format: str = "feed",
    ) -> ProviderReceipt:
        if media_format != "feed":
            # No Facebook carousel/story implementation exists here;
            # refuse rather than silently posting a feed post instead.
            raise ProviderRejected(f"facebook {media_format} is not implemented")
        self._require_credentials(credentials)
        try:
            post_id = await self._pages().publish_post(
                credentials,
                message=caption,
                link=link,
                photo_urls=list(media_urls) or None,
                schedule_at=schedule_at,
            )
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc
        return ProviderReceipt(post_id=str(post_id), scheduled_at=schedule_at)

    async def _scan(self, credentials: dict[str, Any], *, scheduled: bool) -> list[ProviderPost]:
        posts: list[ProviderPost] = []
        after: str | None = None
        for _ in range(_MAX_SCAN_PAGES):
            page = await self._pages().list_posts(
                credentials, limit=_SCAN_LIMIT, after=after, scheduled=scheduled
            )
            for item in page.get("items") or []:
                posts.append(self._map(item, scheduled=scheduled))
            after = page.get("next")
            if not after:
                break
        return posts

    @staticmethod
    def _map(item: dict[str, Any], *, scheduled: bool) -> ProviderPost:
        scheduled_at = _parse_time(item.get("scheduled_publish_time"))
        is_published = bool(item.get("is_published", not scheduled))
        return ProviderPost(
            post_id=str(item.get("id")),
            caption=item.get("message"),
            permalink=item.get("permalink_url"),
            published_at=_parse_time(item.get("created_time")) if is_published else None,
            scheduled_at=scheduled_at if not is_published else None,
            is_published=is_published,
        )

    async def read_post(self, credentials: dict[str, Any], post_id: str) -> ProviderPost | None:
        self._require_credentials(credentials)
        try:
            for scheduled in (False, True):
                for post in await self._scan(credentials, scheduled=scheduled):
                    if post.post_id == post_id:
                        return post
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc
        return None

    async def find_candidates(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        since: datetime,
        until: datetime,
    ) -> list[ProviderPost]:
        self._require_credentials(credentials)
        wanted = caption.strip()
        found: list[ProviderPost] = []
        try:
            for scheduled in (False, True):
                for post in await self._scan(credentials, scheduled=scheduled):
                    if (post.caption or "").strip() != wanted:
                        continue
                    if post.is_published:
                        if post.published_at and since <= post.published_at <= until:
                            found.append(post)
                    elif post.scheduled_at and post.scheduled_at >= since:
                        # Native-scheduled: goes live in the future, so
                        # the window is open-ended on the right.
                        found.append(post)
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc
        return found

    async def delete_post(self, credentials: dict[str, Any], post_id: str) -> None:
        self._require_credentials(credentials)
        try:
            await self._pages().delete_post(credentials, post_id)
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc


class InstagramPublishAdapter:
    """Gate adapter over ``InstagramAdapter`` (internal scheduling)."""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _instagram(self) -> Any:
        if self._client is None:
            from app.modules.conversations.gateway import instagram

            self._client = instagram.instagram_adapter
        return self._client

    async def publish(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        media_urls: tuple[str, ...],
        link: str | None,
        schedule_at: datetime | None,
        media_format: str = "feed",
    ) -> ProviderReceipt:
        if schedule_at is not None:
            raise ProviderRejected("instagram has no native scheduling; gate submits at due time")
        if link:
            raise ProviderRejected("instagram posts carry no link field")
        try:
            if media_format == "story":
                if caption.strip():
                    raise ProviderRejected("instagram stories carry no caption")
                if len(media_urls) != 1:
                    raise ProviderRejected("an instagram story is exactly one picture")
                post_id = await self._instagram().publish_story(credentials, media_urls[0])
            elif media_format == "carousel":
                if not 2 <= len(media_urls) <= 10:
                    raise ProviderRejected("an instagram carousel is 2..10 pictures in order")
                # Gateway builds child containers in list order; the
                # approved slide order is preserved end to end.
                post_id = await self._instagram().publish_post(
                    credentials, list(media_urls), caption
                )
            elif media_format == "feed":
                if len(media_urls) != 1:
                    raise ProviderRejected(
                        "an instagram feed post is one picture; use carousel for 2..10"
                    )
                post_id = await self._instagram().publish_post(
                    credentials, list(media_urls), caption
                )
            else:
                raise ProviderRejected(f"unknown instagram media_format {media_format!r}")
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc
        return ProviderReceipt(post_id=str(post_id))

    async def _scan(self, credentials: dict[str, Any]) -> list[ProviderPost]:
        posts: list[ProviderPost] = []
        after: str | None = None
        for _ in range(_MAX_SCAN_PAGES):
            page = await self._instagram().list_media(credentials, limit=_SCAN_LIMIT, after=after)
            for item in page.get("items") or []:
                posts.append(
                    ProviderPost(
                        post_id=str(item.get("id")),
                        caption=item.get("caption"),
                        permalink=item.get("permalink"),
                        published_at=_parse_time(item.get("timestamp")),
                        scheduled_at=None,
                        is_published=True,
                    )
                )
            after = page.get("next")
            if not after:
                break
        return posts

    async def read_post(self, credentials: dict[str, Any], post_id: str) -> ProviderPost | None:
        try:
            for post in await self._scan(credentials):
                if post.post_id == post_id:
                    return post
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc
        return None

    async def find_candidates(
        self,
        credentials: dict[str, Any],
        *,
        caption: str,
        since: datetime,
        until: datetime,
    ) -> list[ProviderPost]:
        wanted = caption.strip()
        try:
            return [
                post
                for post in await self._scan(credentials)
                if (post.caption or "").strip() == wanted
                and post.published_at is not None
                and since <= post.published_at <= until
            ]
        except Exception as exc:  # noqa: BLE001 - classified at this boundary
            raise classify_provider_error(exc) from exc

    async def delete_post(self, credentials: dict[str, Any], post_id: str) -> None:
        # Instagram's API has no media delete for published posts; the
        # gate only deletes pre-live Facebook scheduled posts. Say so
        # honestly instead of pretending.
        raise ProviderRejected("instagram API cannot delete a published post")


def default_adapters() -> dict[str, Any]:
    return {"facebook": FacebookPublishAdapter(), "instagram": InstagramPublishAdapter()}
