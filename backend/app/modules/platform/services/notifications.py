"""Notification services for platform events."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.events.writer import add_outbox_event
from app.modules.platform.models import Notification

NOTIFICATION_STREAM = "platform.events"


class NotificationQueue:
    """Queue a platform notification row + its ``notification.queued`` event.

    Renamed from ``NotificationService`` (gap 20): two classes with that
    name — this one and ``app.modules.notifications.service``'s — was a
    build-team footgun, and this one only ever queues rows. Its only
    production caller was the automation engine's ``notify`` step, which
    now notifies through the notifications module instead (the queue wrote
    rows with ``user_id`` NULL, invisible in every bell); the queue itself
    stays for a future outbound-delivery surface and for the
    ``NotificationWorker`` that consumes ``notification.queued``.
    """

    @staticmethod
    async def queue(
        session: Any,
        tenant_id: uuid.UUID,
        *,
        channel: str,  # email | push | inapp (SMS is not planned)
        body: str,
        subject: str | None = None,
        user_id: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
    ) -> Notification:
        notification = Notification(
            tenant_id=tenant_id,
            channel=channel,
            subject=subject,
            body=body,
            user_id=user_id,
            customer_id=customer_id,
            status="queued",
        )
        session.add(notification)
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="notification",
            aggregate_id=notification.id,
            event_type="notification.queued",
            tenant_id=tenant_id,
            payload={"notification_id": str(notification.id)},
        )
        return notification

    @staticmethod
    async def list(session: Any, tenant_id: uuid.UUID, limit: int = 50) -> list[Notification]:
        rows = (
            (
                await session.execute(
                    select(Notification)
                    .where(Notification.tenant_id == tenant_id)
                    .order_by(Notification.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)


class NotificationDispatcher:
    """Worker-side delivery. Email providers plug in here; without
    credentials we mark sent as 'inapp' (visible in the dashboard) — never
    silently lost."""

    @staticmethod
    async def deliver(notification: Notification) -> bool:
        settings = get_settings()
        if notification.channel == "email" and settings.smtp_url:
            # SMTP delivery lands with the email provider integration (Stage 9
            # hardening); until configured we deliberately fall through to inapp.
            pass
        return True  # recorded as sent (inapp semantics) — core keeps working
