"""Contact-leads intake — the only writer/reader of ``contact_leads``.

The router parses and validates; this service owns the rows (AGENTS rule 2:
routers never write rows). The table is platform-level, not tenant-scoped:
the visitor has no tenant yet, so there is no tenant GUC to bind and no
outbox event — the row itself is the record, and the owner console is the
reader.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.platform.models import ContactLead

KINDS = frozenset({"contact_sales", "support", "waitlist"})

# The topics the forms offer. Anything else is stored as "other" rather than
# refused: a new topic the frontend added must not lose the lead.
TOPICS = frozenset(
    {
        "workflow",
        "context",
        "governance",
        "billing",
        "technical",
        "account",
        "waitlist",
        "waitlist_market",
        "waitlist_restaurant",
        "waitlist_pharmacy",
        "other",
    }
)

STATUSES = frozenset({"new", "contacted", "qualified", "converted", "lost"})


async def create_contact_lead(
    session: AsyncSession,
    *,
    kind: str,
    email: str,
    name: str | None = None,
    topic: str | None = None,
    message: str | None = None,
    locale: str | None = None,
    country: str | None = None,
    source_url: str | None = None,
) -> uuid.UUID:
    """Store one intake submission. Raises ValueError on a bad kind.

    A Core ``insert()`` with explicit timestamps, not an ORM ``add`` + flush:
    the ORM emits ``INSERT ... RETURNING`` for the server-default timestamps,
    and Postgres checks a RETURNING against the SELECT policy — which the
    public session cannot pass (no tenant GUC to bind). The telemetry writer
    (``platform/services/telemetry.py``) does exactly this for the same
    reason: the id and timestamps are supplied here, so nothing needs to be
    read back. The INSERT policy (``WITH CHECK (true)``) is the only gate on
    the write; Turnstile (when configured) and the anonymous-write rate
    bucket are the abuse controls.
    """
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    # M2: source_url is caller-supplied (the page the visitor was on) and is
    # rendered in the owner console — only an https: URL with a host is kept.
    # Anything else (javascript:, data:, relative, unparseable) is dropped to
    # None rather than refused: a bad referrer must not lose the lead.
    source_url_clean = (source_url.strip() or None) if source_url else None
    if source_url_clean:
        parts = urlsplit(source_url_clean)
        if parts.scheme.lower() != "https" or not parts.netloc:
            source_url_clean = None
    now = datetime.now(UTC)
    lead_id = uuid.uuid4()
    await session.execute(
        insert(ContactLead).values(
            id=lead_id,
            kind=kind,
            email=email.strip().lower(),
            name=(name.strip() or None) if name else None,
            topic=topic if topic in TOPICS else ("other" if topic else None),
            message=(message.strip() or None) if message else None,
            locale=(locale.strip() or None) if locale else None,
            country=(country.strip().upper() or None) if country else None,
            source_url=source_url_clean,
            status="new",
            created_at=now,
            updated_at=now,
        )
    )
    return lead_id


async def list_contact_leads(
    session: AsyncSession,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[ContactLead]]:
    """Newest first, paged. The admin plane is the only caller."""
    query = select(ContactLead)
    count_query = select(func.count(ContactLead.id))
    if kind is not None:
        query = query.where(ContactLead.kind == kind)
        count_query = count_query.where(ContactLead.kind == kind)
    if status is not None:
        query = query.where(ContactLead.status == status)
        count_query = count_query.where(ContactLead.status == status)
    total = (await session.execute(count_query)).scalar_one()
    rows = (
        (
            await session.execute(
                query.order_by(ContactLead.created_at.desc(), ContactLead.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return total, list(rows)


async def set_contact_lead_status(
    session: AsyncSession, *, lead_id: uuid.UUID, status: str
) -> ContactLead | None:
    """Move one lead's status. Returns None when the id does not exist."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    lead = (
        await session.execute(select(ContactLead).where(ContactLead.id == lead_id))
    ).scalar_one_or_none()
    if lead is None:
        return None
    lead.status = status
    await session.flush()
    # The flush expires the server-computed updated_at (onupdate default);
    # reload it here, while the session is still open. Reading it later —
    # after the route wrapper commits — is the MissingGreenlet trap the
    # repo's guard test exists to catch.
    await session.refresh(lead)
    return lead


def contact_lead_out(lead: ContactLead) -> dict[str, Any]:
    return {
        "id": str(lead.id),
        "kind": lead.kind,
        "email": lead.email,
        "name": lead.name,
        "topic": lead.topic,
        "message": lead.message,
        "locale": lead.locale,
        "country": lead.country,
        "source_url": lead.source_url,
        "status": lead.status,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "updated_at": lead.updated_at.isoformat() if lead.updated_at else None,
    }
