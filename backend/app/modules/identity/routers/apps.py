"""Apps (workspaces) HTTP routes: create, switch, price preview.

An app IS a workspace's vertical — one vertical per workspace, chosen at
creation, never changed after. These routes are the multi-app surface the
sign-in design adds:

* ``POST /api/v1/apps`` — "+ new app": a new workspace + tenant + starter
  subscription for the SAME account, signup steps 2–3 only (the app card
  and the shop data), starting from the clean pack. The response carries
  the plan/price so the UI shows it before confirming.
* ``POST /api/v1/apps/{app_id}/switch`` — move the session to another of
  the person's apps without logging out.
* ``GET /api/v1/apps/plan-preview`` — what a new app on a plan costs,
  read BEFORE confirming.

The list itself lives on ``GET /auth/me`` (``apps`` + ``last_used_app_id``):
sign-in never asks about the app, it goes straight to the last-used one,
and the switcher reads the session context it already has.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response

from app.core.errors import NotFoundError
from app.modules.identity import cookies, schemas, service
from app.modules.identity.deps import CurrentUserDep, DbSession

router = APIRouter(tags=["apps"])


@router.post("/apps", status_code=201, response_model=schemas.AppCreatedOut)
async def create_app(body: schemas.CreateAppRequest, user: CurrentUserDep, session: DbSession):
    """Create a new app for the same account ("+ new app").

    Steps 2–3 of signup only: the app choice and the shop data. No new
    person, no new password, no new email verification — and never a copy
    of the first app's data: the new app starts from the clean vertical
    pack. A new app is a new tenant + a new subscription (starter trial
    per the existing logic); there is no checkout here.
    """
    full = await service.UserService.get(session, user.id)
    tenant, workspace, plan = await service.AuthService.create_app(
        session,
        user=full,
        shop_name=body.shop_name or body.tenant_name or "",
        vertical=body.vertical,
        sector=body.sector,
        country_code=body.country_code,
        city=body.city,
        phone=body.phone,
        branches=body.branches,
        tables=body.tables,
        service_model=body.service_model,
        licence_number=body.licence_number,
        plan_code=body.plan_code,
    )
    return schemas.AppCreatedOut(
        app_id=workspace.id,
        workspace_id=workspace.id,
        tenant_id=tenant.id,
        name=workspace.name,
        slug=workspace.slug,
        vertical=body.vertical,
        plan_code=plan["plan_code"],
        plan_name=plan["plan_name"],
        price=plan["price"],
        currency=plan["currency"],
        trial_days=plan["trial_days"],
        trial_ends_at=plan["trial_ends_at"],
    )


@router.post("/apps/{app_id}/switch", response_model=schemas.TokenPair)
async def switch_app(
    app_id: uuid.UUID,
    body: schemas.RefreshRequest,
    request: Request,
    user: CurrentUserDep,
    session: DbSession,
    response: Response,
):
    """Move the session to another of the person's apps, without a logout.

    ``app_id`` is the workspace id the switcher lists. The workspace's
    born-in tenant is the tenant the session switches to; an app the
    person does not belong to answers 404 (not 403 — the switcher only
    ever lists the person's own apps, so anything else is not an app of
    theirs at all).
    """
    # Resolve the app through apps_for_user, never a bare workspaces
    # read: that row is RLS-guarded by app.tenant_id, and the session
    # may be bound to the person's OTHER app (creating a second app,
    # then /auth/me, leaves the binding wherever its loop ended), so
    # the bare read silently found nothing and switching answered
    # 404 "app not found" for an app /auth/me had just listed.
    # apps_for_user binds each tenant in turn and returns the app's
    # born-in tenant — exactly what the switch needs.
    apps = await service.AuthService.apps_for_user(session, user_id=user.id)
    target = next((app for app in apps if app["id"] == app_id), None)
    if target is None:
        raise NotFoundError("app not found")
    workspace_tenant = target["tenant_id"]
    refresh_token = body.refresh_token or request.cookies.get(cookies.REFRESH_COOKIE)
    full = await service.UserService.get(session, user.id)
    pair = await service.AuthService.switch_tenant(
        session, user=full, tenant_id=workspace_tenant, refresh_token=refresh_token
    )
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair


@router.get("/apps/plan-preview", response_model=schemas.PlanPreviewOut)
async def plan_preview(
    session: DbSession, plan_code: str = "starter", country_code: str | None = None
):
    """What a new app on ``plan_code`` costs — read BEFORE confirming.

    Only self-serve plans can be previewed; an unknown code is a client
    bug, not a fallback, and is refused. The price prefers the
    country-specific monthly row when a country is given.
    """
    plan = await service.AuthService.plan_preview(
        session, plan_code=plan_code, country_code=country_code
    )
    return schemas.PlanPreviewOut(**plan)
