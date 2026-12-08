"""The sign-in / apps layer: one vertical per workspace, chosen at signup.

- The live-vertical list lives in ONE module (``app.core.verticals``) behind
  ``live_verticals()``; nothing else hardcodes a vertical id.
- Registration sets ``business.vertical`` reliably from the chosen card
  (explicit ``vertical`` wins; otherwise the signup ``sector`` maps to it),
  and the apparel starter tree is planted loudly — a failure fails signup,
  it is never swallowed.
- A tenant-created hook failure (e.g. AI provisioning) never fails signup.
- Google OAuth state carries the vertical (+ plan + country) through the
  round-trip; the missing-shop-name redirect is preserved.
- ``POST /api/v1/apps`` creates a new app (workspace + tenant + starter
  subscription) for the SAME account from the clean pack, never copying the
  first app's data, and answers with the plan/price.
- Login / ``/auth/me`` carry the user's apps + the last-used app, and
  ``POST /api/v1/apps/{app_id}/switch`` switches apps without a logout.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from app.core.verticals import (
    coming_soon_verticals,
    live_verticals,
)
from app.modules.catalog.models import Category
from app.modules.identity.models import Tenant
from app.modules.identity.schemas import RegisterRequest
from app.modules.identity.service import AuthService
from app.modules.settings.service import SettingsService


@pytest.fixture(autouse=True)
async def _code_redis(monkeypatch):
    """One Redis client per test, on the test's own loop.

    Same harness artifact as in test_email_verification_code.py: the
    process-wide client in app.core.redis is bound to whichever loop
    created it, and pytest-asyncio gives every test a fresh loop, so
    registration's verification-code queue is pointed at a fresh client
    here (mirroring test_auth_lockout's service_redis fixture).
    """
    import os

    import redis.asyncio as aioredis

    from app.modules.identity import service as identity_service

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    monkeypatch.setattr(identity_service, "get_redis_or_none", lambda: client)
    yield client
    await client.aclose()


def _email() -> str:
    return f"app-{uuid.uuid4().hex[:8]}@example.com"


async def _register(db, **kw):
    return await AuthService.register(
        db,
        tenant_name=kw.pop("tenant_name", "Apps Store"),
        tenant_slug=None,
        email=kw.pop("email", _email()),
        password="strong-password-1",
        full_name="Apps Owner",
        **kw,
    )


async def _vertical(db, tenant_id) -> str:
    return str((await SettingsService(db, tenant_id).resolve("business.vertical")).value)


async def _cats(db, tenant_id) -> int:
    # Creating a second app binds the session's tenant GUC to the new
    # tenant, so a bare query for the FIRST tenant's rows sees nothing
    # through RLS. Bind the tenant being counted first.
    from app.core.db import bind_tenant

    await bind_tenant(db, tenant_id)
    return len((await db.execute(select(Category).where(Category.tenant_id == tenant_id))).all())


async def _products(db, tenant_id) -> list:
    """The tenant's products (same bind-first rule as _cats)."""
    from app.core.db import bind_tenant
    from app.modules.catalog.models import Product

    await bind_tenant(db, tenant_id)
    return list((await db.execute(select(Product).where(Product.tenant_id == tenant_id))).scalars())


async def _settings(db, tenant_id) -> dict:
    """The tenant's business.* settings as plain rows (same bind-first
    rule as _cats). Reads rows directly because the settings service
    refuses keys the registry does not know."""
    from app.core.db import bind_tenant

    await bind_tenant(db, tenant_id)
    rows = (
        await db.execute(
            sa.text(
                "SELECT key, value->>'v' FROM tenant_settings "
                "WHERE tenant_id = :tid AND key LIKE 'business.%'"
            ),
            {"tid": tenant_id},
        )
    ).all()
    return {row[0]: row[1] for row in rows}


# ── the one live-vertical list ───────────────────────────────────────────────


def test_live_verticals_come_from_one_function() -> None:
    assert live_verticals() == ("general", "apparel")
    assert set(coming_soon_verticals()) == {"shoes", "restaurant", "pharmacy"}


def test_live_verticals_come_from_the_pack_registry(tmp_path, monkeypatch) -> None:
    """The pack registry — not a hardcoded tuple — is the source of the list.

    Flip the restaurant pack live in a copied packs directory and the launch
    gate moves with it, with no code change. (Fails on the old hardcoded
    list, which would still answer ("general", "apparel").)
    """
    import json
    import shutil
    from pathlib import Path

    import app.modules.settings.packs.loader as loader

    copied = tmp_path / "packs"
    shutil.copytree(Path(loader.PACKS_DIR), copied)
    restaurant = copied / "restaurant.json"
    data = json.loads(restaurant.read_text(encoding="utf-8"))
    data["live"] = True
    restaurant.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(loader, "PACKS_DIR", copied)
    assert live_verticals() == ("general", "apparel", "restaurant")
    assert set(coming_soon_verticals()) == {"shoes", "pharmacy"}


def test_the_register_schema_refuses_a_vertical_that_is_not_live() -> None:
    from pydantic import ValidationError as PydanticError

    for dead in ("pharmacy", "restaurant", "shoes", "nonsense"):
        with pytest.raises(PydanticError):
            RegisterRequest(
                email="a@example.dev",
                password="strong-password-1",
                shop_name="Store",
                vertical=dead,
            )
    for live in ("general", "apparel"):
        assert (
            RegisterRequest(
                email="a@example.dev",
                password="strong-password-1",
                shop_name="Store",
                vertical=live,
            ).vertical
            == live
        )


# ── registration sets the vertical reliably ──────────────────────────────────


async def test_register_with_apparel_sets_the_vertical_and_plants_the_tree(db) -> None:
    _user, tenant = await _register(db, vertical="apparel")
    assert await _vertical(db, tenant.id) == "apparel"
    assert await _cats(db, tenant.id) > 0


async def test_register_with_general_sets_the_vertical_and_plants_nothing(db) -> None:
    _user, tenant = await _register(db, vertical="general")
    assert await _vertical(db, tenant.id) == "general"
    assert await _cats(db, tenant.id) == 0


async def test_the_signup_sector_maps_to_the_vertical(db) -> None:
    # sector=apparel -> vertical apparel; sector=retail -> the general shop.
    _u1, apparel = await _register(db, sector="apparel")
    assert await _vertical(db, apparel.id) == "apparel"
    _u2, retail = await _register(db, sector="retail")
    assert await _vertical(db, retail.id) == "general"


async def test_an_explicit_vertical_wins_over_the_sector(db) -> None:
    _user, tenant = await _register(db, sector="retail", vertical="apparel")
    assert await _vertical(db, tenant.id) == "apparel"
    assert await _cats(db, tenant.id) > 0


async def test_a_failed_tree_plant_fails_signup_loudly(db, monkeypatch) -> None:
    """The apparel tree-plant used to be swallowed (``except Exception: pass``):
    a shop could land 'apparel' with no categories and nobody knew. Now the
    failure propagates and the atomic transaction rolls the signup back."""
    from app.modules.catalog.service import CatalogService

    real = CatalogService.create_category

    async def boom(*a, **k):
        raise RuntimeError("category tree plant failed")

    monkeypatch.setattr(CatalogService, "create_category", staticmethod(boom))
    email = _email()
    with pytest.raises(RuntimeError, match="category tree plant failed"):
        await _register(db, email=email, vertical="apparel")
    await db.rollback()
    assert (
        await db.execute(select(Tenant).where(Tenant.name == "Apps Store"))
    ).scalar_one_or_none() is None
    monkeypatch.setattr(CatalogService, "create_category", staticmethod(real))


async def test_a_failing_tenant_created_hook_does_not_fail_signup(db) -> None:
    """AI provisioning is an optional side effect: if it throws, signup still
    lands and the failure is logged, not fatal. The backfill path in
    provision.py is the retry for the agents that were not created."""
    # Wire the real AI provisioner too, so the test proves the guard around
    # the hook that actually runs in production, not just around a stub.
    import app.modules.ai.core.provisioning  # noqa: F401
    from app.core.tenancy import (
        dispatch_tenant_created_hooks,
        register_tenant_created_hook,
        tenant_created_hooks,
    )

    async def failing_hook(session, tenant_id):
        raise RuntimeError("canonical agent provisioning failed")

    register_tenant_created_hook(failing_hook)
    try:
        user, tenant = await _register(db, vertical="apparel")
        assert user.id is not None and tenant.id is not None
        assert await _vertical(db, tenant.id) == "apparel"
        # The dispatcher itself never raises for a failing hook either.
        await dispatch_tenant_created_hooks(db, tenant.id)
    finally:
        from app.core.tenancy import _tenant_created_hooks

        _tenant_created_hooks.remove(failing_hook)
        assert failing_hook not in tenant_created_hooks()


# ── "+ new app" ──────────────────────────────────────────────────────────────


async def test_create_app_makes_a_second_workspace_tenant_and_trial(db) -> None:
    user, first = await _register(db, vertical="apparel")
    first_cats = await _cats(db, first.id)
    assert first_cats > 0

    tenant, workspace, plan = await AuthService.create_app(
        db, user=user, shop_name="Second Shop", vertical="general"
    )
    assert tenant.id != first.id
    assert workspace.id != first.workspace_id
    assert workspace.tenant_id == tenant.id
    assert await _vertical(db, tenant.id) == "general"
    # Clean pack: nothing copied from the first app.
    assert await _cats(db, tenant.id) == 0
    assert await _cats(db, first.id) == first_cats
    # Starter trial, priced in the response.
    assert plan["plan_code"] == "starter"
    assert plan["currency"] == "EGP"
    assert plan["trial_days"] == 14
    assert plan["trial_ends_at"] is not None


async def test_create_app_with_apparel_plants_the_tree_only_in_the_new_app(db) -> None:
    user, first = await _register(db, vertical="general")
    assert await _cats(db, first.id) == 0
    tenant, _workspace, _plan = await AuthService.create_app(
        db, user=user, shop_name="Clothing Two", vertical="apparel"
    )
    assert await _cats(db, tenant.id) > 0
    assert await _cats(db, first.id) == 0


async def test_create_app_with_apparel_applies_the_clean_pack(db) -> None:
    """The second app starts from the pack, not just the tree: the preset's
    size sets + colours, and the pack's demo products with stock — while the
    first app keeps exactly what it had."""
    from app.core.db import bind_tenant
    from app.modules.catalog.apparel.options import ShopOptionsService

    user, first = await _register(db, vertical="general")
    first_products = await _products(db, first.id)
    tenant, _workspace, _plan = await AuthService.create_app(
        db, user=user, shop_name="Clothing Two", vertical="apparel"
    )
    assert await _vertical(db, tenant.id) == "apparel"
    await bind_tenant(db, tenant.id)
    options = await ShopOptionsService.get(db, tenant.id)
    assert options["size_sets"]["clothing"] == ["S", "M", "L", "XL", "XXL"]
    assert len(options["colours"]) == 18
    products = await _products(db, tenant.id)
    assert {p.slug for p in products} == {
        "cotton-tshirt",
        "linen-shirt",
        "jeans-trousers",
        "summer-dress",
        "winter-jacket",
    }
    # The first app is untouched: no pack leaked across.
    assert await _products(db, first.id) == first_products
    assert await _cats(db, first.id) == 0


async def test_create_app_refuses_a_vertical_that_is_not_live(db) -> None:
    from app.core.errors import ValidationError

    user, _first = await _register(db, vertical="general")
    with pytest.raises(ValidationError):
        await AuthService.create_app(db, user=user, shop_name="Pharmacy Two", vertical="pharmacy")


async def test_create_app_needs_a_shop_name(db) -> None:
    from app.core.errors import ValidationError

    user, _first = await _register(db, vertical="general")
    with pytest.raises(ValidationError):
        await AuthService.create_app(db, user=user, shop_name="   ", vertical="general")


# ── apps in the session context ──────────────────────────────────────────────


async def test_me_lists_the_apps_and_the_last_used_app(db) -> None:
    user, first = await _register(db, vertical="apparel")
    tenant2, workspace2, _plan = await AuthService.create_app(
        db, user=user, shop_name="Second Shop", vertical="general"
    )
    apps = await AuthService.apps_for_user(db, user_id=user.id)
    assert {a["vertical"] for a in apps} == {"apparel", "general"}
    assert {a["id"] for a in apps} == {first.workspace_id, workspace2.id}
    # Fresh sign-in lands in the default (first) app.
    assert await AuthService.last_used_app_id(db, user_id=user.id) == first.workspace_id
    # Switching moves the last-used app.
    pair, _u, _t = await AuthService.login(db, email=user.email, password="strong-password-1")
    switched = await AuthService.switch_tenant(
        db, user=user, tenant_id=tenant2.id, refresh_token=pair.refresh_token
    )
    assert switched is not None
    assert await AuthService.last_used_app_id(db, user_id=user.id) == workspace2.id


async def test_switching_to_an_app_you_do_not_belong_to_is_refused(db) -> None:
    from app.core.errors import PermissionDeniedError

    user, _first = await _register(db, vertical="general")
    _other_user, other = await _register(db, vertical="general")
    pair, _u, _t = await AuthService.login(db, email=user.email, password="strong-password-1")
    with pytest.raises(PermissionDeniedError):
        await AuthService.switch_tenant(
            db, user=user, tenant_id=other.id, refresh_token=pair.refresh_token
        )


# ── Google OAuth carries the choice ──────────────────────────────────────────


def test_google_authorize_carries_vertical_plan_and_country() -> None:
    from urllib.parse import parse_qs, urlparse

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.security import decode_token
    from app.modules.identity.deps import get_db
    from app.modules.identity.routers import google as google_router

    monkeypatch_google = google_router._google_config
    google_router._google_config = lambda: ("cid", "secret")
    try:
        app = FastAPI()
        app.include_router(google_router.router, prefix="/api/v1")

        async def _no_session():
            yield object()

        app.dependency_overrides[get_db] = _no_session
        client = TestClient(app, follow_redirects=False)
        res = client.get(
            "/api/v1/auth/google/authorize",
            params={
                "shop_name": "Brand",
                "vertical": "apparel",
                "plan_code": "pro",
                "country_code": "SA",
            },
        )
        assert res.status_code == 302
        claims = decode_token(parse_qs(urlparse(res.headers["location"]).query)["state"][0])
        assert claims["vertical"] == "apparel"
        assert claims["plan_code"] == "pro"
        assert claims["country_code"] == "SA"
        # A vertical that is not live is dropped, never invented or refused.
        res = client.get(
            "/api/v1/auth/google/authorize",
            params={"shop_name": "Brand", "vertical": "pharmacy"},
        )
        assert (
            decode_token(parse_qs(urlparse(res.headers["location"]).query)["state"][0])["vertical"]
            is None
        )
    finally:
        google_router._google_config = monkeypatch_google


async def test_google_signup_uses_the_carried_vertical(db) -> None:
    _pair, user, tenant_id = await AuthService.login_with_google(
        db,
        email=_email(),
        email_verified=True,
        tenant_name="Google Shop",
        vertical="apparel",
        plan_code="starter",
        country_code="SA",
    )
    assert user is not None
    assert await _vertical(db, tenant_id) == "apparel"
    assert await _cats(db, tenant_id) > 0
    row = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
    assert row.country_code == "SA"


# ── the apps routes ──────────────────────────────────────────────────────────


def _no_rate_limit(monkeypatch):
    from app.core.middleware import RateLimitMiddleware

    async def _passthrough(self, request, call_next):
        return await call_next(request)

    monkeypatch.setattr(RateLimitMiddleware, "dispatch", _passthrough)


async def _authed_client(db, monkeypatch, app_sessions_on_test_connection):
    """A real app + a committed owner, signed in through the login route.

    ``app_sessions_on_test_connection`` binds the APP's session factory to
    this test's connection (the test_auth_cookies pattern): without it the
    route's own sessions run on the process-wide engine — a different loop
    under pytest-asyncio — and cannot see this test's rows at all.
    """
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    email = _email()
    user, _tenant = await _register(db, email=email, vertical="apparel")
    await db.commit()
    _no_rate_limit(monkeypatch)
    # Sign in through the service, not through the client: an httpx client
    # opens itself on its first request, so logging in through it here
    # would make the test's own `async with client:` raise "cannot open a
    # client instance more than once". The bearer header authenticates
    # every call the test makes.
    pair, _u, _t = await AuthService.login(db, email=email, password="strong-password-1")
    # Flush the login's refresh-token row into the shared transaction:
    # the route sessions run on the test connection but are separate
    # sessions — a merely pending row is invisible to them, and the
    # switch route would answer "invalid or expired refresh token".
    await db.flush()
    client = AsyncClient(
        transport=ASGITransport(app=create_app()),
        base_url="http://test",
        headers={"Authorization": f"Bearer {pair.access_token}"},
    )
    # The pair rides along: the switch route rotates the refresh token,
    # and it arrives in the request body (the refresh cookie's path is
    # /api/v1/auth, so a browser would not send it to /api/v1/apps/...).
    return client, user, pair


async def test_apps_routes_create_switch_and_preview(
    db, monkeypatch, app_sessions_on_test_connection
) -> None:
    client, user, pair = await _authed_client(db, monkeypatch, app_sessions_on_test_connection)
    async with client:
        # The price is shown BEFORE confirming: the preview names it.
        r = await client.get("/api/v1/apps/plan-preview", params={"plan_code": "starter"})
        assert r.status_code == 200, r.text
        preview = r.json()
        assert preview["plan_code"] == "starter"
        assert preview["currency"] == "EGP"
        assert preview["trial_days"] == 14

        # "+ new app": steps 2-3 only, clean pack, plan/price in the answer.
        # The body is the exact shape apps.js createApp sends: vertical AND
        # sector together, plus the vertical's setup answers.
        r = await client.post(
            "/api/v1/apps",
            json={
                "shop_name": "Second Shop",
                "vertical": "general",
                "sector": "general",
                "country_code": "EG",
                "city": "Cairo",
                "phone": "+201234567890",
                "branches": "2",
                "tables": "8",
                "service_model": "dine-in",
                "licence_number": "LIC-9",
            },
        )
        assert r.status_code == 201, r.text
        created = r.json()
        assert created["vertical"] == "general"
        assert created["plan_code"] == "starter"
        assert created["currency"] == "EGP"
        assert created["trial_ends_at"] is not None
        assert created["tenant_id"] is not None

        # The session context now lists both apps, last-used is the new one
        # only after a switch — creating does not silently move the session.
        r = await client.get("/api/v1/auth/me")
        assert r.status_code == 200, r.text
        me = r.json()
        assert len(me["apps"]) == 2
        assert {a["vertical"] for a in me["apps"]} == {"apparel", "general"}
        # The frontend contract: every app entry carries workspace_id
        # (and last_used_at for multi-app ordering).
        assert all(a["workspace_id"] == a["id"] for a in me["apps"])
        assert all("last_used_at" in a for a in me["apps"])
        assert me["last_used_app_id"] is not None

        # Switch apps without logging out: a fresh pair for the new tenant.
        # The refresh token rides in the body (see _authed_client).
        app_id = created["app_id"]
        r = await client.post(
            f"/api/v1/apps/{app_id}/switch", json={"refresh_token": pair.refresh_token}
        )
        assert r.status_code == 200, r.text
        assert r.json()["access_token"]
        from app.core.security import decode_token

        claims = decode_token(r.json()["access_token"])
        assert claims["tenant_id"] == created["tenant_id"]

        # After the switch, /auth/me says the new app is last used.
        r = await client.get("/api/v1/auth/me")
        assert r.json()["last_used_app_id"] == app_id


async def test_apps_routes_refuse_a_vertical_that_is_not_live(
    db, monkeypatch, app_sessions_on_test_connection
) -> None:
    client, _user, _pair = await _authed_client(db, monkeypatch, app_sessions_on_test_connection)
    async with client:
        r = await client.post(
            "/api/v1/apps", json={"shop_name": "Pharmacy", "vertical": "pharmacy"}
        )
        assert r.status_code == 422, r.text
        r = await client.get("/api/v1/apps/plan-preview", params={"plan_code": "nope"})
        assert r.status_code in (400, 404, 422), r.text


async def test_login_response_carries_the_apps(
    db, monkeypatch, app_sessions_on_test_connection
) -> None:
    client, user, _pair = await _authed_client(db, monkeypatch, app_sessions_on_test_connection)
    async with client:
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "strong-password-1"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["apps"]) == 1
        assert body["apps"][0]["vertical"] == "apparel"
        assert body["last_used_app_id"] == body["apps"][0]["id"]


# ── frontend alignment (Worker 2 contracts) ──────────────────────────────────


async def test_retail_vertical_means_the_general_app(db) -> None:
    """The frontend's general-shop card is ``retail`` (apps.js
    FALLBACK_VERTICALS): a vertical of "retail" means the general app,
    exactly like a sector of "retail" does — never a 422, never apparel."""
    _user, tenant = await _register(db, vertical="retail")
    assert await _vertical(db, tenant.id) == "general"
    assert await _cats(db, tenant.id) == 0
    user, _first = await _register(db, vertical="general")
    tenant2, _ws, _plan = await AuthService.create_app(
        db, user=user, shop_name="Retail Two", vertical="retail", sector="retail"
    )
    assert await _vertical(db, tenant2.id) == "general"


async def test_create_app_accepts_the_frontend_body_and_stores_the_setup_answers(
    db,
) -> None:
    """POST /api/v1/apps takes the exact body apps.js createApp sends —
    vertical AND sector together, plus the vertical's setup answers —
    and stores the answers as business.* settings on the NEW tenant
    only."""
    user, first = await _register(db, vertical="general")
    tenant, _workspace, plan = await AuthService.create_app(
        db,
        user=user,
        shop_name="Cairo Branch Two",
        vertical="general",
        sector="general",
        country_code="EG",
        city="القاهرة",
        phone="+201234567890",
        branches="3",
        tables="12",
        service_model="dine-in",
        licence_number="LIC-123",
    )
    assert plan["plan_code"] == "starter"
    # Read the rows directly: business.city / .tables / .service_model /
    # .licence_number are plain tenant settings the identity module writes,
    # not registry keys — the settings service refuses unknown keys, and
    # whether they become registry keys is the settings round's call.
    settings = await _settings(db, tenant.id)
    assert settings["business.city"] == "القاهرة"
    assert settings["business.tables"] == "12"
    assert settings["business.service_model"] == "dine-in"
    assert settings["business.licence_number"] == "LIC-123"
    assert settings["business.phone"] == "+201234567890"
    # The first app never sees the second app's answers.
    assert "business.city" not in await _settings(db, first.id)


async def test_apps_entries_carry_workspace_id_and_last_used_at(db) -> None:
    """The frontend's session context requires the workspace id under its
    own name (apps.js normaliseApp) and orders multi-app choice by
    last_used_at. ``id`` alone is not the contract."""
    user, first = await _register(db, vertical="apparel")
    tenant2, workspace2, _plan = await AuthService.create_app(
        db, user=user, shop_name="Second Shop", vertical="general"
    )
    apps = await AuthService.apps_for_user(db, user_id=user.id)
    assert len(apps) == 2
    by_id = {a["id"]: a for a in apps}
    for app in apps:
        assert app["workspace_id"] == app["id"]
        assert app["tenant_id"] in (first.id, tenant2.id)
    # Fresh sign-in has used the first app (login happens below); the
    # second has no use yet.
    pair, _u, _t = await AuthService.login(db, email=user.email, password="strong-password-1")
    apps = await AuthService.apps_for_user(db, user_id=user.id)
    by_id = {a["id"]: a for a in apps}
    assert by_id[first.workspace_id]["last_used_at"] is not None
    assert by_id[workspace2.id]["last_used_at"] is None
    # Switching moves the last-used timestamp to the second app.
    await AuthService.switch_tenant(
        db, user=user, tenant_id=tenant2.id, refresh_token=pair.refresh_token
    )
    apps = await AuthService.apps_for_user(db, user_id=user.id)
    by_id = {a["id"]: a for a in apps}
    assert by_id[workspace2.id]["last_used_at"] is not None


async def test_a_second_app_does_not_steal_the_default(db) -> None:
    """The default is the FIRST app only. Every app used to mark its own
    membership default, so after "+ new app" the user held two defaults
    and default_tenant_for_user (scalar_one_or_none) raised
    MultipleResultsFound — login itself failed."""
    user, first = await _register(db, vertical="apparel")
    tenant2, _workspace2, _plan = await AuthService.create_app(
        db, user=user, shop_name="Second Shop", vertical="general"
    )
    defaults = (
        await db.execute(
            sa.text(
                "SELECT tenant_id FROM tenant_users WHERE user_id = :uid AND is_default IS TRUE"
            ),
            {"uid": user.id},
        )
    ).all()
    assert [row[0] for row in defaults] == [first.id]
    ws_defaults = (
        await db.execute(
            sa.text(
                "SELECT workspace_id FROM workspace_memberships "
                "WHERE user_id = :uid AND is_default IS TRUE"
            ),
            {"uid": user.id},
        )
    ).all()
    assert [row[0] for row in ws_defaults] == [first.workspace_id]
    # Login still lands in the first app.
    pair, _u, tenant_id = await AuthService.login(
        db, email=user.email, password="strong-password-1"
    )
    assert tenant_id == first.id
    assert pair is not None
    assert tenant2.id != first.id
