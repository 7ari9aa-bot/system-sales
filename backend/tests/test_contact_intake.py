"""Public-website intake (audit F7/F8): contact-sales + support leads.

The contact-sales form used to discard every submission (onSubmit only
``setSent(true)``). These tests pin the replacement: a public POST stores a
durable ``contact_leads`` row, a bad kind/email is refused, and the admin
plane lists the queue while a non-admin is refused.
"""

from __future__ import annotations

import uuid

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.main import create_app
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.platform.models import ContactLead

PAYLOAD = {
    "kind": "contact_sales",
    "email": "owner@example.com",
    "name": "Test Owner",
    "topic": "workflow",
    "message": "We need help with the next step.",
    "locale": "ar",
    "country": "EG",
    "source_url": "https://fihrist.world/eg/ar/contact-sales",
}


def _admin_app(db: AsyncSession, *, platform_admin: bool):
    """The real app with the tenant context overridden to a (non-)admin."""
    tenant_id = uuid.uuid4()
    ctx = TenantContext(
        session=db,
        user=AuthedUser(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            role_code="owner",
            is_platform_admin=platform_admin,
        ),
        tenant_id=tenant_id,
        role_code="owner",
        permission_codes=set(),
    )
    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app, tenant_id


async def _post(app, payload: dict):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post("/api/v1/public/contact-leads", json=payload)


async def _get(app, path: str):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


async def test_public_post_stores_a_lead(db: AsyncSession, app_sessions_on_test_connection):
    app = create_app()
    response = await _post(app, PAYLOAD)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["ok"] is True
    lead_id = uuid.UUID(body["id"])

    # The read policy gates on a bound tenant GUC (the owner console binds one
    # before reading); a bare session sees nothing.
    await bind_tenant(db, uuid.uuid4())
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "contact_sales"
    assert stored.email == "owner@example.com"
    assert stored.topic == "workflow"
    assert stored.status == "new"
    assert stored.country == "EG"


async def test_public_post_support_kind(db: AsyncSession, app_sessions_on_test_connection):
    app = create_app()
    response = await _post(app, {**PAYLOAD, "kind": "support", "topic": "billing"})
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "support"
    assert stored.topic == "billing"


async def test_public_post_refuses_bad_kind_and_bad_email(app_sessions_on_test_connection):
    app = create_app()
    response = await _post(app, {**PAYLOAD, "kind": "carrier_pigeon"})
    assert response.status_code == 422
    response = await _post(app, {**PAYLOAD, "email": "not-an-email"})
    assert response.status_code == 422


async def test_public_post_unknown_topic_kept_as_other(
    db: AsyncSession, app_sessions_on_test_connection
):
    app = create_app()
    response = await _post(app, {**PAYLOAD, "topic": "something-new"})
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.topic == "other"


async def test_admin_lists_leads_and_moves_status(
    db: AsyncSession, app_sessions_on_test_connection
):
    app, tenant_id = _admin_app(db, platform_admin=True)
    await bind_tenant(db, tenant_id)
    created = await _post(create_app(), PAYLOAD)
    assert created.status_code == 201, created.text

    listed = await _get(app, "/api/v1/platform/admin/contact-leads")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 1
    assert body["items"][0]["email"] == "owner@example.com"
    assert body["items"][0]["status"] == "new"

    lead_id = body["items"][0]["id"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        moved = await client.patch(
            f"/api/v1/platform/admin/contact-leads/{lead_id}",
            json={"status": "contacted"},
        )
    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "contacted"


async def test_admin_list_refuses_non_admin(db: AsyncSession, app_sessions_on_test_connection):
    app, _tenant_id = _admin_app(db, platform_admin=False)
    response = await _get(app, "/api/v1/platform/admin/contact-leads")
    assert response.status_code == 403


async def test_admin_list_paging_bounds_refused(db: AsyncSession, app_sessions_on_test_connection):
    app, _tenant_id = _admin_app(db, platform_admin=True)
    response = await _get(app, "/api/v1/platform/admin/contact-leads?limit=-1")
    assert response.status_code == 422
    response = await _get(app, "/api/v1/platform/admin/contact-leads?limit=201")
    assert response.status_code == 422
