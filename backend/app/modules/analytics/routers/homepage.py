"""``GET /analytics/homepage`` — the command centre's one call.

The route computes nothing: it hands the tenant and the caller's
permission codes to the homepage read model, which gates each section on
them (a section the caller may not see comes back ``null``). The shared
analytics router already carries the ``retail.core`` workspace gate, and
``AnalyticsReadCtx`` requires ``analytics:read``.
"""

from __future__ import annotations

from typing import Any

from app.modules.analytics import schemas
from app.modules.analytics import service as analytics_service

from ._deps import AnalyticsReadCtx, router


@router.get("/homepage", response_model=schemas.HomepageOut)
async def analytics_homepage(ctx: AnalyticsReadCtx) -> dict[str, Any]:
    """Today, the shift, dues, selling sizes, incoming goods, timeline."""
    return await analytics_service.homepage(
        ctx.session,
        ctx.tenant_id,
        permissions=getattr(ctx, "permission_codes", None) or set(),
    )
