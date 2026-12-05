"""Public sales-lead intake service.

One rule: store the lead. The router owns the HTTP shape, this module owns
the row. `flush()` only — the caller (CommitBeforeResponseRoute) owns the
transaction, per the repo's service contract.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.leads.models import PublicLead
from app.modules.leads.schemas import PublicLeadIn


async def create_public_lead(session: AsyncSession, body: PublicLeadIn) -> PublicLead:
    lead = PublicLead(
        email=str(body.email),
        topic=body.topic,
        message=body.message,
        country_code=body.country_code.upper() if body.country_code else None,
        status="new",
    )
    session.add(lead)
    await session.flush()
    return lead
