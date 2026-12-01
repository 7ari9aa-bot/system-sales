"""What this workspace has, and what each product is waiting on.

The interface cannot decide for itself whether a screen exists: only the server
knows what was paid for and what is installed. This route is the one place the
interface asks, so "you did not buy this" and "you have not installed this" arrive
as different reasons instead of a missing menu item.

``GET /applications`` answers for the workspace in the request context — never for
an id in the body, so nobody can read another business's licences. It gathers the
facts once and judges every manifest, because gathering them per application would
be five queries times five applications for one screen.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.modules.applications.access import AccessFacts
from app.modules.applications.dependencies import evaluate
from app.modules.applications.install import install_entitled
from app.modules.applications.manifests import all_manifests
from app.modules.applications.repository import (
    entitled,
    installed,
    shop_profile,
    tenant_operational,
    workspace_active,
)
from app.modules.identity.deps import TenantCtxDep

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("")
async def list_applications(ctx: TenantCtxDep) -> dict[str, Any]:
    """Every application in the release, with this workspace's verdict on each."""
    workspace_id = ctx.workspace_id
    states = await installed(ctx.session, workspace_id=workspace_id) if workspace_id else {}
    industry, capabilities = await shop_profile(
        ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
    )
    base = AccessFacts(
        application_key="",
        tenant_operational=await tenant_operational(ctx.session, tenant_id=ctx.tenant_id),
        workspace_active=(
            await workspace_active(ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id)
            if workspace_id
            else True
        ),
        entitled_applications=await entitled(
            ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
        ),
        installation_states=states,
        industry=industry,
        enabled_capabilities=capabilities,
    )
    provisioned = bool(states)
    rows = []
    for manifest in all_manifests():
        decision = evaluate(
            replace(base, application_key=manifest.key),
            manifest.key,
            provisioned=provisioned,
        )
        rows.append(
            {
                "key": manifest.key,
                "title_ar": manifest.title_ar,
                "title_en": manifest.title_en,
                "category": manifest.category,
                "navigation_group": manifest.navigation_group,
                "allowed": decision.allowed,
                "reason": decision.reason,
            }
        )
    return {
        "workspace_id": str(workspace_id) if workspace_id else None,
        "applications": rows,
    }


@router.post("/install")
async def install_applications(ctx: TenantCtxDep) -> dict[str, Any]:
    """Record what this workspace is licensed for, so the gate has rows to read.

    A workspace that finished setup before the installations table existed has no
    rows, and the gate has to let it through as "not provisioned". This closes that
    window for the workspace making the request — and only for it: the id comes
    from the resolved context, never from the request body, so nobody can install a
    product into somebody else's business. It installs only what the live
    subscription already covers, so it cannot grant anything unpaid.
    """
    workspace_id = ctx.workspace_id
    if not workspace_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="choose a workspace before installing applications",
        )
    installed_keys = await install_entitled(
        ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
    )
    return {"workspace_id": str(workspace_id), "installed": installed_keys}
