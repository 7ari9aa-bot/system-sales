"""Public sales-lead intake (audit F7): the contact-sales form must store the
lead. The old form `preventDefault()`ed and showed a fake success screen
while discarding every submission; this pins the endpoint that replaced it.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.leads.models import PublicLead
from app.modules.leads.schemas import PublicLeadIn


def test_public_leads_route_is_registered() -> None:
    """DB-free: the intake route exists on the public API."""
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/public/leads" in paths


async def test_create_public_lead_stores_the_submission(
    db: AsyncSession,
) -> None:
    """Service-level: the row lands with status new (rolled back by the fixture)."""
    from app.modules.leads.service import create_public_lead

    lead = await create_public_lead(
        db,
        PublicLeadIn(
            email="buyer@store.example",
            topic="workflow",
            message="We need WhatsApp + POS for two branches.",
            country_code="eg",
        ),
    )
    assert lead.status == "new"
    stored = (await db.execute(select(PublicLead).where(PublicLead.id == lead.id))).scalar_one()
    assert stored.email == "buyer@store.example"
    assert stored.topic == "workflow"
    assert stored.country_code == "EG"


def test_lead_schema_rejects_bad_email_and_free_topic() -> None:
    with pytest.raises(ValidationError):
        PublicLeadIn(email="not-an-email", topic="workflow")
    with pytest.raises(ValidationError):
        PublicLeadIn(email="buyer@store.example", topic="anything-goes")
    with pytest.raises(ValidationError):
        PublicLeadIn(email="buyer@store.example", topic="workflow", message="x" * 2001)


@pytest.mark.asyncio
async def test_post_public_lead_returns_201_and_is_visible(
    db: AsyncSession, app_sessions_on_test_connection
) -> None:
    """HTTP-level, inside the test transaction: the 201 means stored, and
    the row is visible to the test session (rolled back afterwards)."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/public/leads",
            json={
                "email": "owner@shop.example",
                "topic": "context",
                "message": "Orders and stock, please.",
                "country_code": "sa",
            },
        )
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "new"

        stored = (
            await db.execute(select(PublicLead).where(PublicLead.id == body["id"]))
        ).scalar_one()
        assert stored.email == "owner@shop.example"
        assert stored.country_code == "SA"


@pytest.mark.asyncio
async def test_post_public_lead_rejects_bad_input() -> None:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (
            await client.post(
                "/api/v1/public/leads",
                json={"email": "not-an-email", "topic": "workflow"},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/public/leads",
                json={"email": "owner@shop.example", "topic": "nope"},
            )
        ).status_code == 422
        assert (
            await client.post("/api/v1/public/leads", json={"topic": "workflow"})
        ).status_code == 422
