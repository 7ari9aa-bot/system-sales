"""Brand Marketing screens API: Library, Brand Brain, Insights,
Accounts/settings. Same flag surface as the workspace router
(MARKETING_BRAND_WORKSPACE off -> 404). Reads need a tenant member;
writes need marketing:write — a view-only member can look, not act.
Errors answer with an Arabic message + stable code, never raw English
detail for the merchant UI to echo.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field

from app.modules.marketing import page_read_models as pages
from app.modules.marketing import screens_service as screens
from app.modules.marketing.routers.schemas_out import (
    AccountsOut,
    AssetOut,
    AutonomyOut,
    BrandBrainOut,
    CampaignDetailOut,
    CampaignsOut,
    ChannelsToolsOut,
    ConstitutionOut,
    ExperimentOut,
    FeedbackOut,
    GrantOut,
    InsightsOut,
    LibraryOut,
    SchedulingOut,
    SettingsOut,
)
from app.modules.marketing.routers.workspace import _err, _require_surface

from ._deps import TenantCtxDep, WriteCtx, router


class AssetIn(BaseModel):
    kind: str
    title: str = Field(min_length=1, max_length=255)
    storage_ref: str = Field(min_length=1, max_length=2000)
    rights_status: str = "unknown"
    rights_note: str | None = None
    sha256: str | None = Field(default=None, max_length=64)
    product_id: str | None = None


class AssetRightsIn(BaseModel):
    rights_status: str
    rights_note: str | None = None
    check_status: str | None = None


class ConstitutionIn(BaseModel):
    entries: list[dict] = Field(default_factory=list, max_length=200)
    golden_set: list[dict] | None = None
    activate: bool = True


class ConfirmInferredIn(BaseModel):
    entry_id: str
    accept: bool = True


class GoldenIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    expected: str = Field(min_length=1, max_length=2000)
    spec_id: str | None = None


class FeedbackIn(BaseModel):
    kind: str = Field(max_length=31)
    spec_id: str | None = None
    reason: str | None = Field(default=None, max_length=2000)


class ExperimentIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    hypothesis: str = Field(min_length=1, max_length=2000)
    metric: str = Field(min_length=1, max_length=127)


class ExperimentUpdateIn(BaseModel):
    status: str
    result: dict | None = None


class GrantIn(BaseModel):
    capability: str
    granted: bool


class AutonomyIn(BaseModel):
    level: int
    step_up_confirmed: bool = False


@router.get("/marketing/workspace/library", response_model=LibraryOut)
async def get_library(
    ctx: TenantCtxDep,
    q: str | None = None,
    kind: str | None = None,
    rights_status: str | None = None,
    check_status: str | None = None,
    product_id: str | None = None,
    channel: str | None = None,
    sort: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    await _require_surface(ctx)
    try:
        return await screens.library(
            ctx.session,
            ctx.tenant_id,
            limit=limit,
            offset=offset,
            q=q,
            kind=kind,
            rights_status=rights_status,
            check_status=check_status,
            product_id=product_id,
            channel=channel,
            sort=sort,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/library/assets", response_model=AssetOut)
async def register_asset(ctx: WriteCtx, body: AssetIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.register_asset(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            **body.model_dump(),
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/library/assets/{asset_id}/rights", response_model=AssetOut)
async def update_asset_rights(ctx: WriteCtx, asset_id: uuid.UUID, body: AssetRightsIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.update_asset_rights(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            asset_id=asset_id,
            **body.model_dump(),
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.get("/marketing/workspace/brand-brain", response_model=BrandBrainOut)
async def get_brand_brain(ctx: TenantCtxDep):
    await _require_surface(ctx)
    return await screens.brand_brain(ctx.session, ctx.tenant_id)


@router.post("/marketing/workspace/brand-brain/constitution", response_model=ConstitutionOut)
async def save_constitution(ctx: WriteCtx, body: ConstitutionIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.save_constitution(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            entries=body.entries,
            golden_set=body.golden_set,
            activate=body.activate,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/brand-brain/confirm-inferred", response_model=ConstitutionOut)
async def confirm_inferred(ctx: WriteCtx, body: ConfirmInferredIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.confirm_inferred(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            entry_id=body.entry_id,
            accept=body.accept,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/brand-brain/golden", response_model=ConstitutionOut)
async def add_golden(ctx: WriteCtx, body: GoldenIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.add_golden_case(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            **body.model_dump(),
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/brand-brain/feedback", response_model=FeedbackOut)
async def add_feedback(ctx: WriteCtx, body: FeedbackIn):
    await _require_surface(ctx, write=True)
    event = await screens.record_feedback(
        ctx.session,
        tenant_id=ctx.tenant_id,
        actor_kind="merchant",
        actor_id=str(ctx.user.id),
        kind=body.kind,
        spec_id=body.spec_id,
        reason=body.reason,
    )
    return screens._feedback_out(event)


@router.get("/marketing/workspace/insights", response_model=InsightsOut)
async def get_insights(
    ctx: TenantCtxDep,
    date_from: Annotated[datetime | None, Query(alias="from")] = None,
    date_to: Annotated[datetime | None, Query(alias="to")] = None,
    channel: str | None = None,
    campaign_id: uuid.UUID | None = None,
):
    await _require_surface(ctx)
    try:
        return await screens.insights(
            ctx.session,
            ctx.tenant_id,
            date_from=date_from,
            date_to=date_to,
            channel=channel,
            campaign_id=campaign_id,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/insights/experiments", response_model=ExperimentOut)
async def create_experiment(ctx: WriteCtx, body: ExperimentIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.create_experiment(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            **body.model_dump(),
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post(
    "/marketing/workspace/insights/experiments/{experiment_id}",
    response_model=ExperimentOut,
)
async def update_experiment(ctx: WriteCtx, experiment_id: uuid.UUID, body: ExperimentUpdateIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.update_experiment(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            experiment_id=experiment_id,
            status=body.status,
            result=body.result,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.get("/marketing/workspace/accounts", response_model=AccountsOut)
async def get_accounts(ctx: TenantCtxDep):
    await _require_surface(ctx)
    return await screens.accounts(ctx.session, ctx.tenant_id)


@router.post("/marketing/workspace/accounts/assistant-grants", response_model=GrantOut)
async def set_grant(ctx: WriteCtx, body: GrantIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.set_grant(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            capability=body.capability,
            granted=body.granted,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.post("/marketing/workspace/accounts/autonomy", response_model=AutonomyOut)
async def set_autonomy(ctx: WriteCtx, body: AutonomyIn):
    await _require_surface(ctx, write=True)
    try:
        return await screens.set_autonomy(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            level=body.level,
            step_up_confirmed=body.step_up_confirmed,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


# --- Independent page read models (slice D) ---------------------------------
# Scheduling, campaigns, channels/tools, settings. Reads only, same
# apparel/plan/flag surface as every route above; nothing here
# schedules, publishes, links, or changes autonomy/grants.


@router.get("/marketing/workspace/scheduling", response_model=SchedulingOut)
async def get_scheduling(
    ctx: TenantCtxDep,
    date_from: Annotated[datetime | None, Query(alias="from")] = None,
    date_to: Annotated[datetime | None, Query(alias="to")] = None,
    channel: str | None = None,
    status: str | None = None,
    publish_status: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    await _require_surface(ctx)
    try:
        return await pages.scheduling(
            ctx.session,
            ctx.tenant_id,
            date_from=date_from,
            date_to=date_to,
            channel=channel,
            status=status,
            publish_status=publish_status,
            limit=limit,
            offset=offset,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.get("/marketing/workspace/campaigns", response_model=CampaignsOut)
async def get_campaigns(
    ctx: TenantCtxDep,
    status: str | None = None,
    channel: str | None = None,
    date_from: Annotated[datetime | None, Query(alias="from")] = None,
    date_to: Annotated[datetime | None, Query(alias="to")] = None,
    limit: int = 50,
    offset: int = 0,
):
    await _require_surface(ctx)
    try:
        return await pages.campaigns(
            ctx.session,
            ctx.tenant_id,
            status=status,
            channel=channel,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.get(
    "/marketing/workspace/campaigns/{campaign_id}",
    response_model=CampaignDetailOut,
)
async def get_campaign(ctx: TenantCtxDep, campaign_id: uuid.UUID):
    await _require_surface(ctx)
    try:
        return await pages.campaign_detail(ctx.session, ctx.tenant_id, campaign_id)
    except screens.ScreensError as exc:
        raise _err(exc) from exc


@router.get("/marketing/workspace/channels-tools", response_model=ChannelsToolsOut)
async def get_channels_tools(ctx: TenantCtxDep):
    await _require_surface(ctx)
    return await pages.channels_tools(ctx.session, ctx.tenant_id)


@router.get("/marketing/workspace/settings", response_model=SettingsOut)
async def get_settings(ctx: TenantCtxDep):
    await _require_surface(ctx)
    return await pages.settings_read(ctx.session, ctx.tenant_id)
