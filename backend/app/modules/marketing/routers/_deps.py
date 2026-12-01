"""Shared dependencies, routers, and helpers for marketing routers."""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from app.core.pagination import decode_cursor, encode_cursor, page_slice, paginate
from app.modules.applications.dependencies import workspace_gate
from app.modules.billing.service import EntitlementService
from app.modules.identity.deps import (
    TenantContext,
    TenantCtxDep,
    get_tenant_ctx,
    require_permission,
)
from app.modules.marketing import analytics


async def _marketing_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Campaigns and attribution are the growth.marketing product, not the base shop.

    These routes were served to every workspace: campaigns, touchpoints, leads and the
    revenue attributed to each channel answered without asking what the workspace bought.
    """
    return await workspace_gate("growth.marketing", ctx)


router = APIRouter(tags=["marketing"], dependencies=[Depends(_marketing_gate)])
analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])

WriteCtx = Annotated[TenantContext, Depends(require_permission("marketing:write"))]

MAX_WINDOW_DAYS = 365
MAX_PAGE_SIZE = 200

_wire_money = analytics.wire_money


def _missing_query_params(*names: str) -> NoReturn:
    """Answer 422 in the shape the framework uses for a bad query parameter."""
    raise HTTPException(
        status_code=422,
        detail=[
            {
                "type": "missing",
                "loc": ["query", name],
                "msg": f"provide {' or '.join(names)}",
                "input": None,
            }
            for name in names
        ],
    )


__all__ = [
    "EntitlementService",
    "MAX_PAGE_SIZE",
    "MAX_WINDOW_DAYS",
    "TenantContext",
    "TenantCtxDep",
    "WriteCtx",
    "_missing_query_params",
    "_wire_money",
    "_marketing_gate",
    "analytics_router",
    "decode_cursor",
    "encode_cursor",
    "page_slice",
    "paginate",
    "require_permission",
    "router",
]
