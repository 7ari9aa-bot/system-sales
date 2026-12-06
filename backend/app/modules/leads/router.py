"""Public sales-lead intake — POST /api/v1/public/leads.

No auth, no tenant context: a visitor has neither yet. The contact-sales
form used to `preventDefault()` and show a fake success screen while
discarding every lead (audit F7); this endpoint stores the submission and
the form shows a real confirmation only after the 201 comes back.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.identity.deps import DbSession
from app.modules.leads.schemas import PublicLeadIn, PublicLeadOut
from app.modules.leads.service import create_public_lead

router = APIRouter(tags=["leads"])


@router.post("/public/leads", status_code=201, response_model=PublicLeadOut)
async def submit_public_lead(session: DbSession, body: PublicLeadIn) -> PublicLeadOut:
    lead = await create_public_lead(session, body)
    return PublicLeadOut(id=lead.id, status=lead.status)
