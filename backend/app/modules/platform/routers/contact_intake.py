"""Public website intake — contact-sales + support leads (audit F7/F8).

``POST /public/contact-leads`` is the endpoint the contact-sales form and
the support page submit to. Before it, the form's onSubmit only did
``setSent(true)`` and every lead was discarded; now each submission is a
durable ``contact_leads`` row the owner console lists.

Shape follows the public telemetry router (``routers/telemetry.py``): no
auth, ``DbSession`` straight from the pool, Turnstile verified exactly like
the auth routes (a no-op while no secret is configured), and the anonymous
write bucket in the rate-limit middleware keeps one IP from filling the
table. No IP is stored — the row holds only what the team needs to reply.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, EmailStr, Field

from app.core import turnstile
from app.core.client_ip import client_ip
from app.modules.identity.deps import DbSession
from app.modules.platform.services import contact_intake

router = APIRouter(prefix="/public", tags=["public"])


class ContactLeadIn(BaseModel):
    kind: Literal["contact_sales", "support"]
    email: EmailStr
    name: str | None = Field(default=None, max_length=255)
    topic: str | None = Field(default=None, max_length=63)
    message: str | None = Field(default=None, max_length=4000)
    locale: str | None = Field(default=None, max_length=5)
    country: str | None = Field(default=None, max_length=2)
    source_url: str | None = Field(default=None, max_length=2048)
    captcha_token: str | None = Field(default=None, max_length=2048)


class ContactLeadCreated(BaseModel):
    ok: bool = True
    id: str


@router.post("/contact-leads", status_code=201, response_model=ContactLeadCreated)
async def submit_contact_lead(
    request: Request, session: DbSession, body: ContactLeadIn
) -> ContactLeadCreated:
    """Store one contact-sales / support submission and confirm receipt."""
    await turnstile.verify(
        body.captcha_token,
        # The caller's IP, for the Turnstile check. Inlined (rather than
        # importing identity's `_client_meta`) so the platform module keeps
        # no cross-module edge — the boundary ratchet forbids new ones.
        ip=client_ip(request),
    )
    lead_id = await contact_intake.create_contact_lead(
        session,
        kind=body.kind,
        email=str(body.email),
        name=body.name,
        topic=body.topic,
        message=body.message,
        locale=body.locale,
        country=body.country,
        source_url=body.source_url,
    )
    return ContactLeadCreated(id=str(lead_id))
