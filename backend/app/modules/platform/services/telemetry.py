"""Visitor telemetry recording service — the only writer of visitor_events.

The router parses and validates; this service owns the write (AGENTS rule 2:
routers never write rows). The write is best-effort by contract — the API
returns ``{"ok": False}`` on refusal instead of raising, because a telemetry
write must never break the page that emitted it.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.field_auth import scrub_phone_text
from app.modules.platform.models import OpsAlert, VisitorEvent

_EVENT_TYPES = frozenset({"page_view", "click", "error", "performance", "rage_click"})
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def is_valid_event(body: Any) -> bool:
    """The ingest allowlist: unknown event types and malformed ids are refused."""
    if body.event_type not in _EVENT_TYPES:
        return False
    return bool(_ID_RE.match(body.visitor_id)) and bool(_ID_RE.match(body.session_id))


def _ip_hash(ip: str) -> str:
    """SALTED SHA-256 of the visitor IP.

    A bare SHA-256 of an IPv4 address is trivially reversible by enumeration
    (the whole space is ~4 billion); the deployment's JWT secret salts the
    input so the stored hash cannot be brute-forced offline. The column
    docstring and the access-matrix entry both promise "salted".
    """
    salt = get_settings().jwt_secret.encode()
    return hashlib.sha256(salt + ip.encode()).hexdigest()


def _clean_url(value: str | None, cap: int) -> str | None:
    """Origin+path only, contact-shaped runs scrubbed.

    The tracker sends pathname-only, but the endpoint is public: a
    query string can carry ``?email=`` / ``?token=`` and a dashboard
    path can embed a phone. Neither belongs in platform telemetry
    (disclosed retention: 90 days, see docs/PII_DATA_MAP.md).
    """
    if not value:
        return None
    cleaned = value.split("?", 1)[0].split("#", 1)[0]
    return scrub_phone_text(cleaned)[:cap] or None


def _clean_text(value: object, cap: int) -> str | None:
    """Free text (click label = element innerText) with contacts scrubbed.

    The tracker runs on dashboard pages too: a clicked customer row's
    label can be a name + phone. The label's shape is the UX signal;
    the digits are not.
    """
    if value is None:
        return None
    return scrub_phone_text(value)[:cap] or None


async def record_visitor_event(
    session: AsyncSession, body: Any, *, ip: str | None, user_agent: str | None
) -> None:
    """Insert one anonymous visitor event.

    Platform-level telemetry: visitor_events has no tenant column and no RLS —
    the IP is stored only as a salted hash, and every free-text field is
    capped so a client cannot use telemetry as a storage bucket.
    """
    metadata = {
        str(key)[:64]: scrub_phone_text(value)[:500]
        for key, value in list((body.metadata or {}).items())[:20]
    }
    # An expected auth refusal (401 "login required" on /dashboard etc.)
    # is a logged-out visit handled by the login redirect, not a fault —
    # never page the operator for it, even from an older cached client
    # that still forwards it. The event row below is still recorded.
    if body.event_type == "error" and body.status_code != 401:
        # A page crash must page the operator, not sit silently in a table
        # until a customer reports it (2026-12-09 sales-log crash).
        from app.core.ops_alerts import fire_and_forget

        kind = str((body.metadata or {}).get("kind") or "error")[:40]
        fire_and_forget(
            f"frontend {kind} error",
            (_clean_url(body.path, 200) or "")[:200],
            detail=(_clean_text(body.element, 300) or "")[:300],
        )
    await session.execute(
        insert(VisitorEvent).values(
            visitor_id=body.visitor_id,
            session_id=body.session_id,
            event_type=body.event_type,
            path=_clean_url(body.path, 512) or "/",
            url=_clean_url(body.url, 2048),
            referrer=_clean_url(body.referrer, 2048),
            element=_clean_text(body.element, 500),
            status_code=body.status_code,
            duration_ms=body.duration_ms,
            metadata_json=metadata,
            user_agent=(user_agent or "")[:1000] or None,
            ip_hash=_ip_hash(ip) if ip else None,
            created_at=datetime.now(UTC),
        )
    )


async def error_summary(session: AsyncSession, *, hours: int = 24) -> dict:
    """Operator dashboard data: client errors in the window, grouped."""
    from datetime import timedelta

    since = datetime.now(UTC) - timedelta(hours=max(1, min(hours, 24 * 30)))
    base = (
        select(func.count())
        .select_from(VisitorEvent)
        .where(VisitorEvent.event_type == "error", VisitorEvent.created_at >= since)
    )
    total = (await session.execute(base)).scalar_one()
    by_path = (
        await session.execute(
            select(VisitorEvent.path, func.count())
            .where(VisitorEvent.event_type == "error", VisitorEvent.created_at >= since)
            .group_by(VisitorEvent.path)
            .order_by(func.count().desc())
            .limit(20)
        )
    ).all()
    recent = (
        await session.execute(
            select(VisitorEvent.path, VisitorEvent.element, VisitorEvent.created_at)
            .where(VisitorEvent.event_type == "error", VisitorEvent.created_at >= since)
            .order_by(VisitorEvent.created_at.desc())
            .limit(20)
        )
    ).all()
    return {
        "window_hours": hours,
        "total_errors": int(total),
        "by_path": [{"path": r[0], "count": int(r[1])} for r in by_path],
        "recent": [
            {"path": r[0], "message": r[1], "at": r[2].isoformat() if r[2] else None}
            for r in recent
        ],
        "recent_ops_alerts": await recent_ops_alerts(session, since=since),
        "alerts_configured": bool((get_settings().ops_alert_webhook_url or "").strip()),
        "release": get_settings().resolved_build_sha or "unknown",
    }


async def recent_ops_alerts(
    session: AsyncSession, *, since: datetime, limit: int = 20
) -> list[dict]:
    """Persisted operator alerts in the window, newest first — the monitoring read.

    Same rows Luna's scheduled check reads through Supabase; surfaced here so
    the platform-admin observability summary shows them too.
    """
    rows = (
        (
            await session.execute(
                select(OpsAlert)
                .where(OpsAlert.created_at >= since)
                .order_by(OpsAlert.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "environment": r.environment,
            "kind": r.kind,
            "where": r.where_text,
            "detail": r.detail,
            "request_id": r.request_id,
            "fingerprint": r.fingerprint,
            "delivered": r.delivered,
            "at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
