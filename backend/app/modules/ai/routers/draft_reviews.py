"""L2 draft-review routes (FIHRIST v2 Phase 11, Team A).

The merchant screen surface for prepared L2 draft plans -- distinct
from the plan-approval decide surface (L3/L4, hash-bound approve/
reject) because L2 drafts take no approval by design. These routes
list/get drafts and record review-mark/dismiss only: no approval
record is minted, nothing executes, nothing queues.

Mounted always, live only behind ``AI_V2_DRAFT_REVIEW=shadow``
(default off): off answers 404 exactly like an unknown path, before
any store is touched. Reading cards (they carry operands) and acting
on them needs ``ai:approve`` plus the capability's own permission,
enforced in the service layer; cross-tenant / wrong-workspace /
wrong-branch / no-permission reads as not-found.

Contract (frontend team):
- ``GET /api/v1/ai/v2/draft-reviews?limit=50`` ->
  ``{items: [card], count, truncated: bool, executed: false}``
- ``GET /api/v1/ai/v2/draft-reviews/{plan_id}`` -> card (any
  non-approved status; dismissed/expired/superseded state is honest).
  Detail read of a live draft also re-checks drift (Phase 12): the
  current snapshot is re-read through the same per-capability reader
  prepare used and hash-compared with the stored snapshot, setting
  ``drift_checked``/``drift_detected``/``drift_checked_at``/
  ``drifted_scope_ids`` (ids only) or, on reader failure,
  ``drift_checked: false`` + ``drift_check_reason``. Read-only: the
  plan/operands/hash never change. The list is never rechecked
  (``drift_check_reason: detail_only`` -- the purchase reader scans
  the whole branch, the product reader is per-card).
- ``POST /api/v1/ai/v2/draft-reviews/{plan_id}/review`` and
  ``.../dismiss``, body ``{expected_changes_hash}`` -> card +
  ``{action, idempotent_replay, executed: false,
  execution_queued: false}``; the card carries ``task_id`` +
  ``task_status`` (``waiting_input`` while reviewable, ``cancelled``
  after dismiss, ``expired`` after the expired outcome, ``null`` for
  a legacy plan with no task row). Echo the card's ``changes_hash``
  verbatim. Replaying a review (same user) or a dismiss (anyone)
  returns the stored mark with ``idempotent_replay: true``; acting
  after expiry returns the idempotent ``action: "expired"`` outcome
  (200, no plan/audit write; the review task ends ``expired``).
  There is no approve/accept/apply verb, and the closed body schema
  refuses ``screen_confirmed`` -- channel is server-derived.
Errors use the unified envelope; codes: ``not_found`` 404 (also when
the surface is off), ``draft_hash_mismatch`` 409,
``draft_not_reviewable`` 409 (already terminal), ``validation_error``
400.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import ConflictError, DomainError, NotFoundError
from app.modules.ai.kernel import draft_review
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_review import DraftReviewError
from app.modules.ai.routers._deps import ApproveCtx
from app.modules.ai.routers.plan_approvals import PlanOut

router = APIRouter(prefix="/ai", tags=["ai"])


class _HashMismatchError(ConflictError):
    code = "draft_hash_mismatch"


class _NotReviewableError(ConflictError):
    code = "draft_not_reviewable"


class DraftReviewActionRequest(BaseModel):
    # Closed schema: identity/channel/now are server-derived; a
    # client sending them is refused (422), never silently honoured.
    model_config = ConfigDict(extra="forbid")

    expected_changes_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="changes_hash exactly as rendered on the card",
    )


class DraftReviewCardOut(BaseModel):
    plan_id: str
    tenant_id: str
    workspace_id: str
    task_id: str
    task_status: str | None = None
    capability: str
    risk: str
    approval_kind: str
    approval_status: str
    status: str
    state: str
    reviewable: bool
    is_expired: bool
    reviewed_by_user_id: str | None = None
    reviewed_at: str | None = None
    dismissed_by_user_id: str | None = None
    dismissed_at: str | None = None
    changes_hash: str
    prepared_at: str
    operands_as_of: str
    drift_checked: bool
    drift_detected: bool | None = None
    drift_checked_at: str | None = None
    drifted_scope_ids: list[str] = []
    drift_check_reason: str | None = None
    prepare_era: str
    draft_only: bool
    apply_available: bool
    amount_minor_total: int | None = None
    quantity_total: int | None = None
    created_at: str
    expires_at: str
    currency: str | None = None
    executed: bool
    execution_queued: bool
    plan: PlanOut


class DraftReviewListOut(BaseModel):
    items: list[DraftReviewCardOut]
    count: int
    truncated: bool
    executed: bool


class DraftReviewActionOut(DraftReviewCardOut):
    action: str
    idempotent_replay: bool


def _reviewer(ctx: Any) -> Decider:
    return Decider(
        tenant_id=str(ctx.tenant_id),
        user_id=str(ctx.user.id),
        permissions=frozenset(ctx.permission_codes),
        role_code=ctx.role_code,
        workspace_id=str(ctx.workspace_id) if ctx.workspace_id else None,
        branch_id=str(ctx.location_id) if getattr(ctx, "location_id", None) else None,
        currency=getattr(ctx, "currency", None),
    )


def _store_or_404(ctx: Any) -> Any:
    """Flag shadow or the surface does not exist (404)."""
    try:
        return draft_review.build_store(ctx.session)
    except DraftReviewError:
        raise NotFoundError("draft plan not found") from None


def _map_error(exc: DraftReviewError) -> DomainError:
    if exc.code in ("not_found", "draft_review_off"):
        return NotFoundError("draft plan not found")
    if exc.code == "hash_mismatch":
        return _HashMismatchError("the draft changed since the card was shown; re-open the card")
    return _NotReviewableError(str(exc))


@router.get("/v2/draft-reviews", response_model=DraftReviewListOut)
async def list_draft_reviews(
    ctx: ApproveCtx,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    store = _store_or_404(ctx)
    return await draft_review.list_drafts(store, _reviewer(ctx), limit=limit)


@router.get("/v2/draft-reviews/{plan_id}", response_model=DraftReviewCardOut)
async def get_draft_review(plan_id: uuid.UUID, ctx: ApproveCtx) -> dict[str, Any]:
    store = _store_or_404(ctx)
    # Flag gate already passed in _store_or_404: off/kill 404s before
    # any store or drift reader is touched.
    from app.modules.ai.draft_drift import build_drift_checker

    card = await draft_review.get_draft(
        store, _reviewer(ctx), str(plan_id), drift_checker=build_drift_checker(ctx.session)
    )
    if card is None:
        raise NotFoundError("draft plan not found")
    return card


@router.post("/v2/draft-reviews/{plan_id}/review", response_model=DraftReviewActionOut)
async def review_draft_plan(
    plan_id: uuid.UUID, body: DraftReviewActionRequest, ctx: ApproveCtx
) -> dict[str, Any]:
    store = _store_or_404(ctx)
    try:
        return await draft_review.review_draft(
            store,
            _reviewer(ctx),
            str(plan_id),
            expected_changes_hash=body.expected_changes_hash,
        )
    except DraftReviewError as exc:
        raise _map_error(exc) from None


@router.post("/v2/draft-reviews/{plan_id}/dismiss", response_model=DraftReviewActionOut)
async def dismiss_draft_plan(
    plan_id: uuid.UUID, body: DraftReviewActionRequest, ctx: ApproveCtx
) -> dict[str, Any]:
    store = _store_or_404(ctx)
    try:
        return await draft_review.dismiss_draft(
            store,
            _reviewer(ctx),
            str(plan_id),
            expected_changes_hash=body.expected_changes_hash,
        )
    except DraftReviewError as exc:
        raise _map_error(exc) from None
