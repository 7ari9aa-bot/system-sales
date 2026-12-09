"""Public-website intake (audit F7/F8): contact-sales + support leads.

The contact-sales form used to discard every submission (onSubmit only
``setSent(true)``). These tests pin the replacement: a public POST stores a
durable ``contact_leads`` row, a bad kind/email is refused, and the admin
plane lists the queue while a non-admin is refused.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import turnstile
from app.core.config import get_settings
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


async def _admin_app(db: AsyncSession, *, platform_admin: bool):
    """The real app with the tenant context overridden to a (non-)admin.

    The override replaces get_tenant_ctx, so build_tenant_context — which
    normally sets the app.is_platform_admin GUC from the users row — never
    runs. The SELECT/UPDATE policies on contact_leads read that GUC, so it
    is set here on the shared test session, exactly as the real dependency
    would set it for this caller.
    """
    await db.execute(
        sa_text("SELECT set_config('app.is_platform_admin', :v, true)"),
        {"v": "true" if platform_admin else "false"},
    )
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

    # The read policy admits only the platform-admin GUC (the owner console
    # binds it before reading); a bare or tenant-bound session sees nothing.
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "contact_sales"
    assert stored.email == "owner@example.com"
    assert stored.topic == "workflow"
    assert stored.status == "new"
    assert stored.country == "EG"


async def test_public_post_plan_change_request_from_settings(
    db: AsyncSession, app_sessions_on_test_connection
):
    """The settings plan page has no checkout to call, so a plan-change request is a
    contact-sales lead on the billing topic. This pins the exact payload the settings
    form sends, so a drift on either side breaks loudly."""
    app = create_app()
    response = await _post(
        app,
        {
            **PAYLOAD,
            "topic": "billing",
            "message": "Current plan: Starter\nRequest: change_plan\nRequested plan: Pro",
        },
    )
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "contact_sales"
    assert stored.topic == "billing"
    assert stored.status == "new"
    assert "Starter" in stored.message
    assert "Pro" in stored.message


async def test_public_post_support_kind(db: AsyncSession, app_sessions_on_test_connection):
    app = create_app()
    response = await _post(app, {**PAYLOAD, "kind": "support", "topic": "billing"})
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "support"
    assert stored.topic == "billing"


async def test_public_post_waitlist_kind(db: AsyncSession, app_sessions_on_test_connection):
    """Deep-audit A43: the AE/QA + sector waitlists post kind=waitlist with a
    specific topic; the row must be stored, not discarded or coerced."""
    app = create_app()
    response = await _post(
        app,
        {
            **PAYLOAD,
            "kind": "waitlist",
            "topic": "waitlist_restaurant",
            "country": "AE",
            "message": "Waitlist: restaurant\nWhatsApp: +971 501234567",
        },
    )
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.kind == "waitlist"
    assert stored.topic == "waitlist_restaurant"
    assert stored.country == "AE"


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
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.topic == "other"


async def test_admin_lists_leads_and_moves_status(
    db: AsyncSession, app_sessions_on_test_connection
):
    app, tenant_id = await _admin_app(db, platform_admin=True)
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
    app, _tenant_id = await _admin_app(db, platform_admin=False)
    response = await _get(app, "/api/v1/platform/admin/contact-leads")
    assert response.status_code == 403


async def test_admin_list_paging_bounds_refused(db: AsyncSession, app_sessions_on_test_connection):
    app, _tenant_id = await _admin_app(db, platform_admin=True)
    response = await _get(app, "/api/v1/platform/admin/contact-leads?limit=-1")
    assert response.status_code == 422
    response = await _get(app, "/api/v1/platform/admin/contact-leads?limit=201")
    assert response.status_code == 422


async def test_non_admin_session_sees_zero_leads(db: AsyncSession, app_sessions_on_test_connection):
    # MEDIUM-2: the SELECT policy admits only the platform-admin GUC — a
    # tenant-bound session (any tenant) sees zero rows, never another
    # visitor's email.
    created = await _post(create_app(), PAYLOAD)
    assert created.status_code == 201, created.text
    lead_id = uuid.UUID(created.json()["id"])

    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'false', true)"))
    rows = (await db.execute(select(ContactLead))).scalars().all()
    assert rows == []

    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    rows = (await db.execute(select(ContactLead))).scalars().all()
    assert [row.id for row in rows] == [lead_id]


async def test_public_post_waitlist_topic_is_kept(
    db: AsyncSession, app_sessions_on_test_connection
):
    # UX HIGH-1: the register page promises a waitlist for sectors that are
    # not live yet; the topic has to exist for the lead to carry it.
    app = create_app()
    response = await _post(app, {**PAYLOAD, "topic": "waitlist"})
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.topic == "waitlist"


@pytest.mark.parametrize("bad_url", ["javascript:alert(1)", "http://example.com/x", "not a url"])
async def test_non_https_source_url_is_dropped_not_refused(
    bad_url, db: AsyncSession, app_sessions_on_test_connection
):
    # M2: source_url is caller-supplied and rendered in the owner console —
    # only an https: URL with a host is kept. A bad referrer drops to None
    # rather than losing the lead.
    app = create_app()
    response = await _post(app, {**PAYLOAD, "source_url": bad_url})
    assert response.status_code == 201, response.text
    lead_id = uuid.UUID(response.json()["id"])
    await bind_tenant(db, uuid.uuid4())
    await db.execute(sa_text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    stored = (await db.execute(select(ContactLead).where(ContactLead.id == lead_id))).scalar_one()
    assert stored.source_url is None


# ------------------------------------------------------------------ turnstile --


@pytest.fixture
def _secret_on(monkeypatch):
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret-for-intake")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _cloudflare(monkeypatch, handler):
    """Route turnstile's outbound call to ``handler``; nothing touches the network.

    The real client class is captured before patching: turnstile.httpx IS the
    httpx module, so calling httpx.AsyncClient inside the factory would call
    the factory itself (RecursionError).
    """
    _RealClient = httpx.AsyncClient

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return _RealClient(*a, **kw)

    monkeypatch.setattr(turnstile.httpx, "AsyncClient", factory)


def _refuse(request):
    return httpx.Response(200, json={"success": False, "error-codes": ["invalid-input-response"]})


def _ok(request):
    return httpx.Response(200, json={"success": True})


async def test_turnstile_on_refuses_a_missing_token(_secret_on, monkeypatch):
    _cloudflare(monkeypatch, _refuse)
    response = await _post(create_app(), PAYLOAD)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "captcha_required"


async def test_turnstile_on_refuses_an_invalid_token(_secret_on, monkeypatch):
    _cloudflare(monkeypatch, _refuse)
    response = await _post(create_app(), {**PAYLOAD, "captcha_token": "invalid-token"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "captcha_required"


async def test_turnstile_on_accepts_a_valid_token(
    _secret_on, monkeypatch, db: AsyncSession, app_sessions_on_test_connection
):
    _cloudflare(monkeypatch, _ok)
    response = await _post(create_app(), {**PAYLOAD, "captcha_token": "good-token"})
    assert response.status_code == 201, response.text
