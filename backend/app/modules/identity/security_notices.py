"""Queues a security notice instead of sending it inside the request.

The new-device and password-change templates are security email: they must
reach the account owner even when the request that triggered them is slow, and
they must not be lost when the provider is down. So the request only writes a
row; ``SecurityNoticeDelivery`` in ``email_delivery.py`` sends it from the
worker with a lease and a backoff.

The insert goes through a SECURITY DEFINER function rather than an ORM insert
for one concrete reason: sign-in runs *before* a tenant is bound, and
``security_notices`` is FORCE ROW LEVEL SECURITY, so a tenant-scoped INSERT
policy would refuse the row and the alert would silently never exist.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa

NEW_DEVICE = "new_device"
PASSWORD_CHANGED = "password_changed"

_MAX_LABEL = 120


def describe_device(user_agent: str | None) -> str:
    """A short, readable device label for the alert, never the raw 500-char UA."""
    if not user_agent:
        return ""
    cleaned = " ".join(user_agent.split())
    return cleaned[:_MAX_LABEL]


def local_time_text(now: datetime, timezone: str = "Africa/Cairo") -> str:
    """The moment of the sign-in in the store's own clock, in Arabic digits."""
    try:
        local = now.astimezone(ZoneInfo(timezone))
    except Exception:  # unknown zone must never block a security alert
        return ""
    return f"{local:%Y-%m-%d} الساعة {local:%H:%M}"


async def enqueue_security_notice(
    session,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID | None,
    email: str,
    kind: str,
    device_label: str = "",
    when_text: str = "",
) -> None:
    """Write the notice row. The caller's transaction owns it; no email is sent."""
    await session.execute(
        sa.text(
            "SELECT public.enqueue_security_notice("
            ":user_id, :tenant_id, :email, :kind, :device_label, :when_text)"
        ),
        {
            "user_id": user_id,
            "tenant_id": tenant_id,
            "email": email,
            "kind": kind,
            "device_label": device_label,
            "when_text": when_text,
        },
    )
