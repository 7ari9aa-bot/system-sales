"""What this workspace has, and what each product is waiting on.

The sidebar cannot decide for itself whether a screen exists: only the server
knows what was paid for and what setup finished. This route is the one place the
interface asks, so "you did not buy this" and "you have not finished setting this
up" arrive as different reasons instead of a missing menu item.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.platform.applications.access import describe
from app.platform.applications.install import install_entitled
from app.platform.applications.repository import default_workspace, entitled, installed
from app.platform.applications.shell import build_shell
from app.platform.identity.deps import TenantCtxDep

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("")
async def list_applications(ctx: TenantCtxDep) -> dict[str, Any]:
    """Every application, with this workspace's verdict on it."""
    workspace_id = getattr(ctx, "workspace_id", None)
    if workspace_id is None:
        # A shop with one branch has nothing to choose, so its own menu opens without a
        # header. Several branches still need `X-Workspace-Id`: picking one for the user
        # would be the silent widening §151 forbids.
        workspace_id = await default_workspace(ctx.session, tenant_id=ctx.tenant_id)
    states = await installed(ctx.session, workspace_id=workspace_id) if workspace_id else {}
    facts = {
        "entitled_applications": await entitled(
            ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
        ),
        "installation_states": states,
    }
    return {
        "workspace_id": str(workspace_id) if workspace_id else None,
        "current_application": _chosen_application(ctx),
        "applications": [dict(row) for row in describe(facts)],
    }


def _chosen_application(ctx: TenantCtxDep) -> str:
    """The sector this account picked at signup; accounts older than the choice get apparel."""
    return getattr(ctx, "application_key", None) or DEFAULT_APPLICATION


DEFAULT_APPLICATION = "apparel"


async def _facts(ctx: TenantCtxDep) -> tuple[dict[str, Any], uuid.UUID | None]:
    """What the gate needs, read once, for the workspace on this request."""
    workspace_id = getattr(ctx, "workspace_id", None)
    if workspace_id is None:
        # Same rule as the list above: one branch opens without a header, several need one.
        workspace_id = await default_workspace(ctx.session, tenant_id=ctx.tenant_id)
    states = await installed(ctx.session, workspace_id=workspace_id) if workspace_id else {}
    return (
        {
            "entitled_applications": await entitled(
                ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
            ),
            "installation_states": states,
        },
        workspace_id,
    )


@router.get("/shell")
async def application_shell(ctx: TenantCtxDep) -> dict[str, Any]:
    """The modules, screens and settings sections this workspace may see.

    The chosen sector decides the shell: a pharmacy account gets a pharmacy
    menu, not the shop's. Modules whose commercial application is not allowed
    are left out, so the interface never offers a screen the gate refuses.
    """
    facts, workspace_id = await _facts(ctx)
    rows = describe(facts)
    allowed = frozenset(row["key"] for row in rows if row["allowed"])
    chosen = _chosen_application(ctx)
    reason = next((row["reason"] for row in rows if row["key"] == chosen), "unknown_application")
    shell = build_shell(
        chosen,
        allowed_applications=allowed,
        # The caller's own grants, so the menu and the screen agree with the 403 the API gives.
        permission_codes=frozenset(getattr(ctx, "permission_codes", None) or ()),
    )
    return {
        "workspace_id": str(workspace_id) if workspace_id else None,
        "application": chosen,
        "allowed": chosen in allowed,
        "reason": reason,
        **shell,
    }


@router.post("/install")
async def install_applications(ctx: TenantCtxDep) -> dict[str, Any]:
    """Record what this workspace is licensed for, so the gate has something to read.

    A workspace that finished setup before the installations table existed has no
    rows, and the gate has to let it through as "not configured yet". This closes
    that window for the workspace making the request - and only for it: the id
    comes from the resolved context, never from the request body, so nobody can
    install a product into somebody else's business. It installs only what the
    live subscription already covers, so it cannot grant anything unpaid.
    """
    workspace_id = getattr(ctx, "workspace_id", None)
    if workspace_id is None:
        workspace_id = await default_workspace(ctx.session, tenant_id=ctx.tenant_id)
    if not workspace_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="choose a workspace before installing applications",
        )
    installed_keys = await install_entitled(
        ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
    )
    return {
        "workspace_id": str(workspace_id),
        "installed": installed_keys,
    }
