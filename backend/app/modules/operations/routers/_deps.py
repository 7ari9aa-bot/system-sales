"""Shared router and dependencies for operations search."""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.identity.deps import (
    TenantCtxDep as TenantCtxDep,  # noqa: F401  — re-exported for the routers
)

search_router = APIRouter(prefix="/search", tags=["search"])
