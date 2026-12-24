"""One approval inbox (Batch N, ledger I16) — aggregation, not a fourth queue.

Three approval surfaces coexist with different semantics: the v1
HIGH-risk tool queue (``/ai/approvals``), kernel plan approvals
(``/ai/v2/plan-approvals``, L3/L4 hash-bound) and L2 draft reviews
(``/ai/v2/draft-reviews``, review/dismiss, never an approval). Each
keeps its own decide contract; this endpoint is the one operator
mental model over them: every pending decision owed, normalized to
{source, id, title, status, risk, created_at, expires_at, decidable,
detail_path, decide_path}, soonest expiry first.

Least disclosure: no payloads or operands ride the inbox — the detail
endpoints (which enforce the capability's own permission) carry those.
A flag-off surface reports ``available: false`` for its source instead
of 404ing the whole inbox or silently reading as empty. Reading needs
``ai:approve``, the same grant every source needs.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.modules.ai.routers._deps import ApproveCtx

router = APIRouter(prefix="/ai", tags=["ai"])


class ApprovalInboxItemOut(BaseModel):
    source: str  # tool_approval | plan_approval | draft_review
    id: str
    title: str
    status: str
    risk: str | None = None
    created_at: str | None = None
    expires_at: str | None = None
    decidable: bool = True
    detail_path: str
    decide_path: str


class ApprovalInboxSourceOut(BaseModel):
    source: str
    available: bool
    count: int
    truncated: bool = False


class ApprovalInboxOut(BaseModel):
    items: list[ApprovalInboxItemOut]
    sources: list[ApprovalInboxSourceOut]
    total_pending: int


def _decider(ctx: Any):
    from app.modules.ai.kernel.decide_surface import Decider

    return Decider(
        tenant_id=str(ctx.tenant_id),
        user_id=str(ctx.user.id),
        permissions=frozenset(ctx.permission_codes),
        role_code=ctx.role_code,
        workspace_id=str(ctx.workspace_id) if ctx.workspace_id else None,
        branch_id=str(ctx.location_id) if getattr(ctx, "location_id", None) else None,
        currency=getattr(ctx, "currency", None),
    )


@router.get("/approval-inbox", response_model=ApprovalInboxOut)
async def approval_inbox(
    ctx: ApproveCtx,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []

    # v1 HIGH-risk tool approvals — always mounted.
    from app.modules.ai.approvals import ApprovalService

    rows, truncated = await ApprovalService.list_for_tenant(
        ctx.session, ctx.tenant_id, status="PENDING", limit=limit
    )
    for row in rows:
        items.append(
            {
                "source": "tool_approval",
                "id": str(row.id),
                "title": row.action,
                "status": row.status,
                "risk": row.risk_level,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "decidable": True,
                "detail_path": "/api/v1/ai/approvals?status=PENDING",
                "decide_path": f"/api/v1/ai/approvals/{row.id}/decide",
            }
        )
    sources.append(
        {
            "source": "tool_approval",
            "available": True,
            "count": len(rows),
            "truncated": truncated,
        }
    )

    # Kernel plan approvals — flag-gated; off is reported, not hidden.
    # Only the surface-off refusal is "unavailable"; a real failure
    # (DB, permission wiring) propagates instead of reading as empty.
    from app.modules.ai.kernel import decide_surface
    from app.modules.ai.kernel.decide_surface import DecideSurfaceError

    try:
        runtime = decide_surface.build_runtime(ctx.session)
        listing = await decide_surface.list_pending(runtime, _decider(ctx), limit=limit)
    except DecideSurfaceError:
        listing = None
    if listing is None:
        sources.append(
            {"source": "plan_approval", "available": False, "count": 0, "truncated": False}
        )
    else:
        for card in listing.get("items") or []:
            items.append(
                {
                    "source": "plan_approval",
                    "id": str(card.get("request_id")),
                    "title": str(
                        (card.get("plan") or {}).get("summary") or card.get("capability") or ""
                    ),
                    "status": str(card.get("status") or "pending"),
                    "risk": card.get("risk"),
                    "created_at": card.get("created_at"),
                    "expires_at": card.get("expires_at"),
                    "decidable": bool(card.get("decidable", True)),
                    "detail_path": f"/api/v1/ai/v2/plan-approvals/{card.get('request_id')}",
                    "decide_path": f"/api/v1/ai/v2/plan-approvals/{card.get('request_id')}/decide",
                }
            )
        sources.append(
            {
                "source": "plan_approval",
                "available": True,
                "count": len(listing.get("items") or []),
                "truncated": bool(listing.get("truncated")),
            }
        )

    # L2 draft reviews — flag-gated the same way.
    from app.modules.ai.kernel import draft_review
    from app.modules.ai.kernel.draft_review import DraftReviewError

    try:
        store = draft_review.build_store(ctx.session)
        drafts = await draft_review.list_drafts(store, _decider(ctx), limit=limit)
    except DraftReviewError:
        drafts = None
    if drafts is None:
        sources.append(
            {"source": "draft_review", "available": False, "count": 0, "truncated": False}
        )
    else:
        for card in drafts.get("items") or []:
            items.append(
                {
                    "source": "draft_review",
                    "id": str(card.get("plan_id")),
                    "title": str(
                        (card.get("plan") or {}).get("summary") or card.get("capability") or ""
                    ),
                    "status": str(card.get("state") or card.get("status") or "prepared"),
                    "risk": card.get("risk"),
                    "created_at": card.get("created_at"),
                    "expires_at": card.get("expires_at"),
                    "decidable": bool(card.get("reviewable", True)),
                    "detail_path": f"/api/v1/ai/v2/draft-reviews/{card.get('plan_id')}",
                    "decide_path": f"/api/v1/ai/v2/draft-reviews/{card.get('plan_id')}/review",
                }
            )
        sources.append(
            {
                "source": "draft_review",
                "available": True,
                "count": len(drafts.get("items") or []),
                "truncated": bool(drafts.get("truncated")),
            }
        )

    # Soonest expiry first; no expiry sorts last. ISO strings sort
    # chronologically, which is all the ordering this view promises.
    items.sort(key=lambda item: (item["expires_at"] is None, item["expires_at"] or ""))
    return {"items": items, "sources": sources, "total_pending": len(items)}
