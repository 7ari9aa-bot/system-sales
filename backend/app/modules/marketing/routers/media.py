"""Marketing media/readiness endpoints, behind MARKETING_MEDIA_READINESS.

``off`` (default): every route here answers 404 — the surface does not
exist until the operator turns it on. ``shadow``: readiness reads and
measurement reports work, nothing persists. ``on``: measurements persist.
The flag is resolved per request so an unrecognised value fails loudly
instead of silently serving or silently hiding the surface.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field

from app.modules.marketing.media_service import (
    MAX_BACKFILL_BATCH,
    MAX_READINESS_PAGE,
    OFF,
    ON,
    AssessmentResult,
    MarketingMediaService,
    media_mode,
)
from app.modules.marketing.readiness import ReadinessVerdict
from app.modules.marketing.vertical_gate import is_brand_marketing_tenant

from ._deps import TenantCtxDep, WriteCtx, router


class ReadinessIssueOut(BaseModel):
    code: str
    message_ar: str
    action_ar: str


class BetterImageRequestOut(BaseModel):
    needed: bool
    blocking: bool
    reason_code: str | None
    message_ar: str | None
    min_width: int
    min_height: int
    current_best_width: int | None
    current_best_height: int | None


class ProductReadinessOut(BaseModel):
    product_id: str
    ready: bool
    blockers: list[ReadinessIssueOut]
    warnings: list[ReadinessIssueOut]
    better_image_request: BetterImageRequestOut
    best_image_quality: str | None
    image_count: int


class ProductReadinessListOut(BaseModel):
    items: list[ProductReadinessOut]
    total: int
    limit: int
    offset: int


class ImageAssessmentOut(BaseModel):
    image_id: str
    product_id: str
    status: str
    persisted: bool
    format: str | None
    width: int | None
    height: int | None
    byte_size: int | None
    sha256: str | None
    quality: str | None
    issues: list[str]
    error_reason: str | None
    error_detail: str | None


class BackfillRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=MAX_BACKFILL_BATCH)
    # Dry-run is the default: measuring existing images writes metadata
    # only when the operator explicitly asks AND the flag is fully on.
    dry_run: bool = True


class BackfillReportOut(BaseModel):
    dry_run: bool
    scanned: int
    ok: int
    unreadable: int
    fetch_failed: int
    remaining_unassessed: int
    results: list[ImageAssessmentOut]


async def _require_surface(ctx) -> str:
    mode = media_mode()
    if mode == OFF:
        raise HTTPException(status_code=404, detail="Not found")
    if not await is_brand_marketing_tenant(
        ctx.session, ctx.tenant_id, getattr(ctx, "workspace_id", None)
    ):
        raise HTTPException(status_code=404, detail="Not found")
    return mode


def _verdict_out(verdict: ReadinessVerdict) -> dict:
    request = verdict.better_image_request
    return {
        "product_id": verdict.product_id,
        "ready": verdict.ready,
        "blockers": [vars(issue) for issue in verdict.blockers],
        "warnings": [vars(issue) for issue in verdict.warnings],
        "better_image_request": {
            "needed": request.needed,
            "blocking": request.blocking,
            "reason_code": request.reason_code,
            "message_ar": request.message_ar,
            "min_width": request.min_width,
            "min_height": request.min_height,
            "current_best_width": request.current_best_width,
            "current_best_height": request.current_best_height,
        },
        "best_image_quality": verdict.best_image_quality,
        "image_count": verdict.image_count,
    }


def _assessment_out(result: AssessmentResult) -> dict:
    facts, quality = result.facts, result.quality
    return {
        "image_id": result.image_id,
        "product_id": result.product_id,
        "status": result.status,
        "persisted": result.persisted,
        "format": facts.format if facts else None,
        "width": facts.width if facts else None,
        "height": facts.height if facts else None,
        "byte_size": facts.byte_size if facts else None,
        "sha256": facts.sha256 if facts else None,
        "quality": quality.tier if quality else None,
        "issues": list(quality.issues) if quality else [],
        "error_reason": result.error_reason,
        "error_detail": result.error_detail,
    }


@router.get("/marketing/readiness/products", response_model=ProductReadinessListOut)
async def list_product_readiness(
    ctx: TenantCtxDep,
    limit: Annotated[int, Query(ge=1, le=MAX_READINESS_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    only_not_ready: bool = False,
):
    await _require_surface(ctx)
    verdicts, total = await MarketingMediaService.list_readiness(
        ctx.session,
        ctx.tenant_id,
        limit=limit,
        offset=offset,
        only_not_ready=only_not_ready,
    )
    return {
        "items": [_verdict_out(v) for v in verdicts],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/marketing/readiness/products/{product_id}", response_model=ProductReadinessOut)
async def get_product_readiness(ctx: TenantCtxDep, product_id: UUID):
    await _require_surface(ctx)
    verdict = await MarketingMediaService.product_readiness(ctx.session, ctx.tenant_id, product_id)
    return _verdict_out(verdict)


@router.post("/marketing/media/images/{image_id}/assess", response_model=ImageAssessmentOut)
async def assess_product_image(ctx: WriteCtx, image_id: UUID):
    mode = await _require_surface(ctx)
    result = await MarketingMediaService.assess_image(
        ctx.session, ctx.tenant_id, image_id, persist=(mode == ON)
    )
    return _assessment_out(result)


@router.post("/marketing/media/backfill", response_model=BackfillReportOut)
async def backfill_media_metadata(ctx: WriteCtx, body: BackfillRequest):
    mode = await _require_surface(ctx)
    # Shadow can never write, even if the caller asks for a real run.
    dry_run = body.dry_run or mode != ON
    report = await MarketingMediaService.backfill(
        ctx.session, ctx.tenant_id, limit=body.limit, dry_run=dry_run
    )
    return {
        "dry_run": report.dry_run,
        "scanned": report.scanned,
        "ok": report.ok,
        "unreadable": report.unreadable,
        "fetch_failed": report.fetch_failed,
        "remaining_unassessed": report.remaining_unassessed,
        "results": [_assessment_out(r) for r in report.results],
    }
