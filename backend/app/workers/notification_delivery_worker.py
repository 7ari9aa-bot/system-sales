"""Notification delivery worker — consumes ``notification.email`` and
``notification.push`` events from the outbox stream and delivers them through
provider adapters.

The notification service ``dispatch`` method already gates delivery on
``notifications.email_enabled`` / ``notifications.push_enabled`` before staging
the outbox event.  This worker is the SECOND gate: it re-checks the setting at
delivery time so a tenant that disables email after an event was staged does
not send a stale message.

Provider selection:

* Email: ``ResendEmailProvider`` (production) or ``FakeEmailProvider`` (tests).
* Push: ``FCMPushProvider`` (production) or ``FakePushProvider`` (tests).

The worker subscribes to the ``notification.events`` stream (same stream the
existing ``NotificationWorker`` uses for ``notification.queued``) with its own
consumer group so the two workers do not steal from each other.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.db import SessionLocal, bind_tenant
from app.core.errors import ValidationError
from app.core.events.bus import Event
from app.core.events.schemas import deserialize_event
from app.core.settings_read import setting_bool
from app.modules.notifications.providers import (
    EmailProvider,
    FCMPushProvider,
    PermanentDeliveryError,
    PushProvider,
    PushTokenInvalidError,
    ResendEmailProvider,
)
from app.workers.base import PermanentError, StreamWorker

logger = logging.getLogger(__name__)

#: Type of the injectable settings checker.  In production the default opens
#: its own ``SessionLocal()``; tests pass a closure over the shared fixture
#: session so it sees uncommitted data.
SettingsChecker = Callable[[uuid.UUID, str], Awaitable[bool]]

#: Type of the injectable device-token lookup: (tenant_id, user_id) -> tokens.
#: In production the default reads ``push_device_tokens`` (see
#: ``app.modules.notifications.push_tokens``); tests pass a closure over
#: canned tokens. While the table does not exist the default returns ``[]``
#: and the push send is skipped — the same behaviour as the old hardcoded
#: ``token = None``, but now with a real lookup behind it.
TokenResolver = Callable[[uuid.UUID, uuid.UUID], Awaitable[list[str]]]

#: (tenant_id, token) -> prune a token FCM reported dead.
TokenPruner = Callable[[uuid.UUID, str], Awaitable[None]]


async def _default_email_enabled(tenant_id: uuid.UUID, key: str) -> bool:
    async with SessionLocal() as session:
        async with session.begin():
            await bind_tenant(session, tenant_id)
            return await setting_bool(session, tenant_id, key)


async def _default_token_resolver(tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str]:
    from app.modules.notifications.push_tokens import resolve_push_tokens

    async with SessionLocal() as session:
        async with session.begin():
            await bind_tenant(session, tenant_id)
            return await resolve_push_tokens(session, tenant_id, user_id)


async def _default_token_pruner(tenant_id: uuid.UUID, token: str) -> None:
    from app.modules.notifications.push_tokens import prune_push_token

    async with SessionLocal() as session:
        async with session.begin():
            await bind_tenant(session, tenant_id)
            await prune_push_token(session, tenant_id, token)


class NotificationDeliveryWorker(StreamWorker):
    """Drains ``notification.email`` and ``notification.push`` from the outbox."""

    stream = "notification.events"
    group = "notification-delivery"
    name = "notification-delivery-worker"

    def __init__(
        self,
        bus: Any,
        *,
        email_provider: EmailProvider | None = None,
        push_provider: PushProvider | None = None,
        settings_checker: SettingsChecker | None = None,
        token_resolver: TokenResolver | None = None,
        token_pruner: TokenPruner | None = None,
    ) -> None:
        super().__init__(bus)
        self._email_provider = email_provider or ResendEmailProvider()
        self._push_provider = push_provider or FCMPushProvider()
        self._settings_checker = settings_checker or _default_email_enabled
        self._token_resolver = token_resolver or _default_token_resolver
        self._token_pruner = token_pruner or _default_token_pruner

    async def handle(self, event: Event) -> None:
        try:
            envelope = deserialize_event(event)
        except (ValidationError, KeyError, TypeError, ValueError):
            logger.warning("notification_delivery.event_without_envelope id=%s", event.id)
            return

        if envelope.type == "notification.email":
            await self._handle_email(envelope)
        elif envelope.type == "notification.push":
            await self._handle_push(envelope)
        # Other event types (notification.queued etc.) are left to the
        # existing NotificationWorker.

    async def _handle_email(self, envelope) -> None:
        payload = envelope.payload
        to = payload.get("to")
        subject = payload.get("subject", "")
        body = payload.get("body", "")
        if not to:
            logger.warning("notification.email missing 'to' — skipping")
            return

        # Second gate: re-check email_enabled at delivery time.
        enabled = await self._settings_checker(envelope.tenant_id, "notifications.email_enabled")
        if not enabled:
            logger.info(
                "notification.email skipped — email_enabled is False for %s",
                envelope.tenant_id,
            )
            return

        # Stable across retries of this event (outbox id survives relay
        # re-publish), so Resend dedupes a crash-after-accept retry.
        dedupe = str(envelope.meta.get("outbox_id") or envelope.id)
        try:
            await self._email_provider.send(
                to=to,
                subject=subject,
                body=body,
                idempotency_key=f"notification-email:{dedupe}",
            )
        except PermanentDeliveryError as exc:
            # Review-3 F8: a permanent provider rejection dead-letters
            # immediately instead of burning the retry budget.
            raise PermanentError(str(exc)) from exc

    async def _handle_push(self, envelope) -> None:
        payload = envelope.payload
        title = payload.get("title", "")
        body = payload.get("body", "")
        sound = payload.get("sound")
        user_id = payload.get("user_id")
        if not user_id:
            logger.warning("notification.push missing 'user_id' — skipping")
            return

        # Second gate: re-check push_enabled at delivery time.
        enabled = await self._settings_checker(envelope.tenant_id, "notifications.push_enabled")
        if not enabled:
            logger.info(
                "notification.push skipped — push_enabled is False for %s",
                envelope.tenant_id,
            )
            return

        if self._push_provider is None:
            logger.debug(
                "notification.push no provider configured — skipping for %s",
                envelope.tenant_id,
            )
            return

        # Device tokens live in push_device_tokens (see
        # app.modules.notifications.push_tokens). Until that table's
        # migration lands the resolver returns [] and the send is skipped —
        # the push path is ready, the storage is the blocker.
        tokens = await self._token_resolver(envelope.tenant_id, uuid.UUID(str(user_id)))
        if not tokens and payload.get("token"):
            # Backwards compatibility: an event staged with its token inline.
            tokens = [payload["token"]]
        if not tokens:
            logger.debug(
                "notification.push no device token for user %s — skipping "
                "(push_device_tokens is not provisioned yet)",
                user_id,
            )
            return

        # Per-token isolation (Review-2 MED-3): one token's failure must not
        # abort the rest. A dead token (UNREGISTERED) is pruned and is NOT
        # a failure — retrying it would only dead-letter the whole event.
        # A transient failure is raised after every token was attempted, so
        # the event retries; FCM has no idempotency key, so a retry may
        # re-push to tokens that already succeeded — removing that needs a
        # per-token delivery record (with the push-token migration).
        first_error: Exception | None = None
        permanent = 0
        for token in tokens:
            try:
                await self._push_provider.send(token=token, title=title, body=body, sound=sound)
            except PushTokenInvalidError:
                # Dead token: prune and move on — NOT a delivery failure
                # (landed Review-2 semantics; retrying can never succeed
                # and dead-lettering the event would only add noise).
                logger.info("notification.push pruning dead token tenant=%s", envelope.tenant_id)
                try:
                    await self._token_pruner(envelope.tenant_id, token)
                except Exception:  # noqa: BLE001 — prune is best-effort
                    logger.warning("notification.push prune_failed", exc_info=True)
            except PermanentDeliveryError:
                # Review-3 F8: permanent for this token (bad payload etc.),
                # but other tokens may still succeed — collect, don't abort.
                permanent += 1
            except Exception as exc:  # noqa: BLE001 — collected, raised below
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error
        if permanent and permanent == len(tokens):
            raise PermanentError("push permanently rejected for every device token")
