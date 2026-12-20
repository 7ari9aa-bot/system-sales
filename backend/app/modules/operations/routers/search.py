"""Search endpoints for operations."""

from __future__ import annotations

from typing import Annotated

from fastapi import Query

from app.core.errors import PermissionDeniedError
from app.core.search import ENTITY_PERMISSIONS, get_search
from app.modules.applications.dependencies import workspace_gate
from app.modules.operations.schemas import SearchHit
from app.modules.platform.services.channel_access import allowed_providers

from ._deps import TenantCtxDep, search_router

#: The application each searchable group's own screen is gated on.
#: Products and orders live behind retail.core (catalog/orders routers),
#: customers behind customer.engagement (customers router); the inbox
#: carries no workspace gate, so conversations carry none here either.
#: Search answers a group only when the workspace is entitled to the
#: screen that group opens — never a single gate for the whole route,
#: which would kill the palette for a workspace entitled to some
#: groups and not others.
_GROUP_APPLICATIONS = {
    "product": "retail.core",
    "order": "retail.core",
    "customer": "customer.engagement",
}


@search_router.get("", response_model=list[SearchHit])
async def global_search(
    ctx: TenantCtxDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    per_group: Annotated[int | None, Query(ge=1, le=10)] = None,
):
    """§45: unified search through the SearchPort (engine-agnostic).

    Permission-aware: each entity group (products, customers, orders,
    conversations) answers only when the caller holds that entity's
    read permission AND the workspace is entitled to that group's
    application, and customer phone/email snippets need pii:read.
    Conversations additionally obey the inbox's per-user channel
    visibility: a channel disabled for this user is absent here too.
    ``per_group`` caps each group separately (the Ctrl+K palette, which
    discloses a group only when ``group_truncated`` says more exist);
    without it ``limit`` caps the merged list.
    """
    permission_codes = frozenset(ctx.permission_codes)
    entity_types = [kind for kind, code in ENTITY_PERMISSIONS.items() if code in permission_codes]
    # Entitlement per group, asked once per application and only for
    # groups this caller could see anyway.
    entitled: dict[str, bool] = {}
    for kind in list(entity_types):
        application = _GROUP_APPLICATIONS.get(kind)
        if application is None:
            continue
        if application not in entitled:
            try:
                await workspace_gate(application, ctx)
                entitled[application] = True
            except PermissionDeniedError:
                entitled[application] = False
        if not entitled[application]:
            entity_types.remove(kind)
    allowed_channels: frozenset[str] | None = frozenset()
    if "conversation" in entity_types:
        allowed = await allowed_providers(ctx.session, ctx.tenant_id, ctx.user.id, ctx.role_code)
        allowed_channels = None if allowed is None else frozenset(allowed)
    hits = await get_search().search(
        ctx.session,
        ctx.tenant_id,
        q,
        entity_types=entity_types,
        limit=limit,
        permission_codes=permission_codes,
        allowed_channels=allowed_channels,
        per_group=per_group,
    )
    return [
        SearchHit(
            entity_type=h.entity_type,
            entity_id=h.entity_id,
            title=h.title,
            snippet=h.snippet,
            group_truncated=h.group_truncated,
        )
        for h in hits
    ]
