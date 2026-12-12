"""Brand Marketing workspace service: activation, week plan, decisions,
scheduling, Control API, and marketing chat.

Rules (HAMED):
- Activation is automatic: collect shop + page data, understand the
  brand, prepare ideas/images/posts/schedule. Publishing only after the
  merchant approves. Edit continues and returns to review; reject stops.
- The assistant (Control API) may see, request, pause, cancel, postpone.
  It may NEVER publish, approve, or raise autonomy — refused and logged.
- Copy comes from the brain model (Sonnet 5.5) over verified facts; when
  the model is off/unconfigured the service says so honestly and prepares
  structure only — no canned/template copy hides a model failure.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing.fact_provider import fetch_snapshot, load_channel_account
from app.modules.marketing.studio.compiler import compile_spec
from app.modules.marketing.studio.facts import FactsBlocked, FactsHoldAndAsk
from app.modules.marketing.studio.models import MarketingStudioSpec
from app.modules.marketing.studio.revisions import make_revision
from app.modules.marketing.studio.spec import ContentSpec, SpecError, from_canonical
from app.modules.marketing.studio.store import StudioStore
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

ASSISTANT_ALLOWED = frozenset(
    {
        "view_status",
        "view_performance",
        "open_screen",
        "explain_provenance",
        "request_content",
        "request_post",
        "request_campaign",
        "request_week",
        "pause",
        "cancel_item",
        "postpone_item",
    }
)
# R4 screen-only + FIHRIST data edits + spec patch/confirm: never the assistant.
ASSISTANT_FORBIDDEN = frozenset(
    {
        "approve",
        "reject",
        "publish",
        "upgrade_autonomy",
        "schedule",
        "link_account",
        "spec_patch",
        "confirm",
        "edit_product",
        "update_product",
        "update_price",
        "update_stock",
        "edit_inventory",
        "edit_order",
        "edit_customer",
        "edit_settings",
    }
)


class WorkspaceError(RuntimeError):
    pass


async def _log(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_kind: str,
    actor_id: str,
    action: str,
    allowed: bool,
    target_ref: str | None = None,
    detail: dict | None = None,
) -> None:
    session.add(
        MarketingControlEvent(
            tenant_id=tenant_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            action=action,
            target_ref=target_ref,
            allowed=allowed,
            detail=detail or {},
        )
    )
    await session.flush()


async def get_profile(session: AsyncSession, tenant_id: uuid.UUID) -> MarketingBrandProfile | None:
    result = await session.execute(
        select(MarketingBrandProfile)
        .where(MarketingBrandProfile.tenant_id == tenant_id)
        .order_by(MarketingBrandProfile.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def activate(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    now: datetime | None = None,
) -> MarketingBrandProfile:
    """Automatic activation: gather shop + page facts into a brand profile.

    Honest about emptiness: an empty catalog / no connected page is
    recorded as such (activation still completes; the plan will say what
    is missing instead of inventing products or a page).
    """
    now = now or datetime.now(UTC)
    profile = await get_profile(session, tenant_id)
    if profile is None:
        profile = MarketingBrandProfile(
            tenant_id=tenant_id, workspace_id=workspace_id, status="activating"
        )
        session.add(profile)
        await session.flush()
    store_name = (
        await session.execute(
            text("SELECT name FROM public.tenants WHERE id = :t"), {"t": str(tenant_id)}
        )
    ).scalar_one_or_none()
    counts = (
        (
            await session.execute(
                text(
                    """
                SELECT
                  (SELECT COUNT(*) FROM public.products
                    WHERE tenant_id = :t AND status = 'active') AS active_products,
                  (SELECT COUNT(*) FROM public.product_images
                    WHERE tenant_id = :t) AS images,
                  (SELECT COUNT(*) FROM public.marketing_media_metadata
                    WHERE tenant_id = :t AND status = 'ok') AS measured_ok
                """
                ),
                {"t": str(tenant_id)},
            )
        )
        .mappings()
        .first()
    )
    pages = {}
    for platform in ("facebook", "instagram"):
        channel = await load_channel_account(session, tenant_id=tenant_id, platform=platform)
        if channel:
            pages[platform] = {
                "status": channel["status"],
                "account_id": channel["account_id"],
                "display_name": channel["display_name"],
            }
    profile.store_name = store_name
    profile.profile = {
        "active_products": int(counts["active_products"] or 0),
        "images": int(counts["images"] or 0),
        "measured_ok_images": int(counts["measured_ok"] or 0),
        "pages": pages,
        "empty_catalog": int(counts["active_products"] or 0) == 0,
        "no_page_connected": not pages,
        "collected_at": now.isoformat(),
    }
    profile.status = "active"
    profile.activated_at = now
    profile.paused_at = None
    await session.flush()
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="activate",
        allowed=True,
        detail={"empty_catalog": profile.profile["empty_catalog"]},
    )
    return profile


async def set_paused(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_kind: str,
    actor_id: str,
    paused: bool,
    now: datetime | None = None,
) -> MarketingBrandProfile:
    profile = await get_profile(session, tenant_id)
    if profile is None:
        raise WorkspaceError("marketing is not activated yet")
    now = now or datetime.now(UTC)
    profile.status = "paused" if paused else "active"
    profile.paused_at = now if paused else None
    await session.flush()
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action="pause" if paused else "resume",
        allowed=True,
    )
    return profile


async def ready_products(
    session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 7
) -> list[dict]:
    """Active, in-stock products with an image — plan candidates, facts only."""
    result = await session.execute(
        text(
            """
            SELECT CAST(p.id AS TEXT) AS product_id, p.title,
                   MIN(v.price) AS price,
                   COALESCE(SUM(CASE
                     WHEN b.on_hand - b.quarantined - b.reserved > 0
                     THEN b.on_hand - b.quarantined - b.reserved
                     ELSE 0 END), 0)
                       AS sellable,
                   (SELECT CAST(i.id AS TEXT) FROM public.product_images i
                     WHERE i.product_id = p.id AND i.tenant_id = p.tenant_id
                     ORDER BY i.position LIMIT 1) AS image_id
            FROM public.products p
            JOIN public.product_variants v
              ON v.product_id = p.id AND v.tenant_id = p.tenant_id AND v.is_active
            LEFT JOIN public.inventory_balances b
              ON b.variant_id = v.id AND b.tenant_id = p.tenant_id
            WHERE p.tenant_id = :t AND p.status = 'active'
            GROUP BY p.id, p.title
            HAVING COALESCE(SUM(CASE
              WHEN b.on_hand - b.quarantined - b.reserved > 0
              THEN b.on_hand - b.quarantined - b.reserved
              ELSE 0 END), 0) > 0
            ORDER BY sellable DESC, p.title
            LIMIT :limit
            """
        ),
        {"t": str(tenant_id), "limit": limit},
    )
    return [dict(row) for row in result.mappings().all()]


async def build_week_plan(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    now: datetime | None = None,
    channel: str = "facebook",
) -> MarketingWeekPlan:
    """One item per ready product across the coming week, in review.

    Items carry product/channel/time only; the post itself is drafted by
    the brain into a studio spec and approved separately. An empty
    catalog yields an empty plan that says why — never invented posts.
    """
    now = now or datetime.now(UTC)
    profile = await get_profile(session, tenant_id)
    if profile is None or profile.status == "inactive":
        raise WorkspaceError("activate marketing before building a week plan")
    if profile.status == "paused":
        raise WorkspaceError("marketing is paused")
    # 10:00 in the STORE's timezone (tenants.timezone), not 10:00 UTC:
    # a Cairo shop's plan used to land at 12:00/13:00 local. Unset zone
    # falls back through the core reporting chain (caller -> tenant ->
    # deployment -> UTC), NOT shop_timezone's country-profile chain.
    from zoneinfo import ZoneInfo

    from app.core.shop_timezone import resolve_timezone

    tenant_tz = (
        await session.execute(
            text("SELECT timezone FROM public.tenants WHERE id = :t"), {"t": str(tenant_id)}
        )
    ).scalar_one_or_none()
    zone = ZoneInfo(str(resolve_timezone(tenant_timezone=tenant_tz)))
    local_tomorrow = (now.astimezone(zone) + timedelta(days=1)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    week_start = local_tomorrow.astimezone(UTC)
    # Idempotent build: a retry/double-click returns the existing
    # in-review/approved plan for this week instead of stacking a
    # second plan with duplicate items.
    existing = (
        await session.execute(
            select(MarketingWeekPlan)
            .where(
                MarketingWeekPlan.tenant_id == tenant_id,
                MarketingWeekPlan.week_start == week_start,
                MarketingWeekPlan.status.in_(("in_review", "approved")),
            )
            .order_by(MarketingWeekPlan.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    plan = MarketingWeekPlan(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        week_start=week_start,
        status="in_review",
    )
    session.add(plan)
    await session.flush()
    page = (profile.profile.get("pages") or {}).get(channel) or {}
    products = await ready_products(session, tenant_id)
    for index, product in enumerate(products):
        session.add(
            MarketingPlanItem(
                tenant_id=tenant_id,
                plan_id=plan.id,
                product_id=product["product_id"],
                channel=channel,
                account_id=page.get("account_id") or None,
                # Each day at 10:00 store-local (DST-safe), as UTC.
                scheduled_at=(local_tomorrow + timedelta(days=index)).astimezone(UTC),
                status="planned",
                note=None if product.get("image_id") else "المنتج محتاج صورة كويسة قبل النشر",
            )
        )
    await session.flush()
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="build_week_plan",
        allowed=True,
        target_ref=str(plan.id),
        detail={
            "items": len(products),
            "empty_catalog": not products,
            "timezone": str(zone),
        },
    )
    return plan


async def decide_week_plan(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    plan_id: uuid.UUID,
    decision: str,
    actor_id: str,
    now: datetime | None = None,
    item_decisions: dict[str, str] | None = None,
) -> MarketingWeekPlan:
    """Merchant week decision, per item — never blind all-or-nothing.

    Approving the week approves the PLAN; each item still needs its
    own decision (``item_decisions``: item_id -> approved|rejected)
    and every post still needs its own hash-bound spec approval
    before scheduling. Items the merchant did not decide stay
    ``planned`` and the plan stays ``in_review`` until none are left
    undecided, so a partial review is a real state, not a forced
    yes/no on seven posts at once.
    """
    if decision not in ("approved", "rejected"):
        raise WorkspaceError(f"unknown week decision {decision!r}")
    plan = (
        await session.execute(
            select(MarketingWeekPlan).where(
                MarketingWeekPlan.tenant_id == tenant_id,
                MarketingWeekPlan.id == plan_id,
            )
        )
    ).scalar_one_or_none()
    if plan is None:
        raise WorkspaceError("week plan not found")
    if plan.status != "in_review":
        raise WorkspaceError(f"week plan is {plan.status}, not in review")
    now = now or datetime.now(UTC)
    items = list(
        (
            await session.execute(
                select(MarketingPlanItem).where(
                    MarketingPlanItem.tenant_id == tenant_id,
                    MarketingPlanItem.plan_id == plan.id,
                )
            )
        )
        .scalars()
        .all()
    )
    decided = item_decisions or {}
    if decision == "approved":
        # An empty plan, or a plan with no connected account on any
        # item, cannot be approved into a publishable week (eval P1).
        # Rejection stays allowed: stopping needs no account.
        if not items:
            raise WorkspaceError("week plan is empty; add ready products before approving")
        if not any(item.account_id for item in items):
            raise WorkspaceError(
                "week plan has no connected account; connect a page before approving"
            )
        for item in items:
            if decided.get(str(item.id)) == "approved" and not item.account_id:
                raise WorkspaceError("plan item has no connected account; cannot approve it")
    known = {str(item.id) for item in items}
    unknown = set(decided) - known
    if unknown:
        raise WorkspaceError(f"item_decisions for unknown items: {sorted(unknown)}")
    for item in items:
        item_decision = decided.get(str(item.id))
        if item_decision is None:
            continue
        if item_decision not in ("approved", "rejected"):
            raise WorkspaceError(f"unknown item decision {item_decision!r}")
        if item.status == "planned":
            item.status = item_decision
    undecided = [item for item in items if item.status == "planned"]
    if undecided and decided:
        # Partial review: plan stays open for the rest.
        await session.flush()
        await _log(
            session,
            tenant_id=tenant_id,
            actor_kind="merchant",
            actor_id=actor_id,
            action="week_plan_partial_decision",
            allowed=True,
            target_ref=str(plan.id),
            detail={"decided": len(decided), "undecided": len(undecided)},
        )
        return plan
    if undecided and not decided and decision == "approved":
        # Week-level approval with no item decisions approves the
        # plan only; items are NOT blind-approved with it.
        plan.status = "approved"
    elif undecided and not decided:
        # Explicit whole-week rejection is a stop decision: planned
        # items are rejected with the plan.
        for item in undecided:
            item.status = "rejected"
        plan.status = "rejected"
    elif not items:
        plan.status = decision
    else:
        plan.status = "approved" if any(item.status == "approved" for item in items) else "rejected"
    plan.approved_by = actor_id if plan.status == "approved" else None
    plan.approved_at = now if plan.status == "approved" else None
    await session.flush()
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action=f"week_plan_{plan.status}",
        allowed=True,
        target_ref=str(plan.id),
        detail={"item_decisions": len(decided)},
    )
    return plan


async def decide_spec(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    spec_id: str,
    decision: str,
    actor_id: str,
    reason: str | None = None,
    currency: str = "EGP",
    now: datetime | None = None,
) -> MarketingStudioSpec:
    """Merchant decision on one post. Approval recompiles against current
    catalog facts first — approving stale facts is refused."""
    if decision not in ("approved", "rejected", "changes_requested"):
        raise WorkspaceError(f"unknown decision {decision!r}")
    if decision == "changes_requested" and not (reason or "").strip():
        # "Edit and come back" without a reason gives the brain nothing
        # to change and the merchant no record of why (eval P1).
        raise WorkspaceError("changes_requested needs a reason")
    now = now or datetime.now(UTC)
    store = StudioStore(session)
    row = await store.get_spec(tenant_id=tenant_id, spec_id=spec_id, for_update=True)
    if row is None:
        raise WorkspaceError("post not found")
    if row.status not in ("in_review", "changes_requested", "draft"):
        raise WorkspaceError(f"post is {row.status}; decision no longer open")
    approval = None
    if decision == "approved":
        spec = from_canonical(row.spec_canonical)
        snapshot = await fetch_snapshot(
            session,
            tenant_id=tenant_id,
            product_id=spec.intent.product_id,
            fact_keys=tuple(sorted({b.fact_key for b in spec.facts_bindings})),
            currency=currency,
            now=now,
        )
        from app.modules.marketing.fact_provider import SnapshotFactsProvider
        from app.modules.marketing.studio.approval import approve as _approve

        try:
            compiled = compile_spec(
                spec,
                tenant_id=str(tenant_id),
                provider=SnapshotFactsProvider(snapshot),
                now=now,
            )
        except (FactsBlocked, FactsHoldAndAsk, SpecError) as exc:
            raise WorkspaceError(f"facts block approval: {exc}") from exc
        artifacts = await _stored_artifacts(session, tenant_id, row)
        if not artifacts:
            raise WorkspaceError("post has no rendered artifact yet; render before approval")
        approval = _approve(compiled, artifacts, approved_by=actor_id, approved_at=now)
        await store.record_compile(tenant_id=tenant_id, row=row, compiled=compiled, artifacts=())
    await store.record_decision(
        tenant_id=tenant_id,
        row=row,
        decision=decision,
        decided_by=actor_id,
        decided_at=now,
        approval=approval,
        reason=reason,
    )
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action=f"spec_{decision}",
        allowed=True,
        target_ref=spec_id,
        detail={"reason": reason} if reason else {},
    )
    # Feedback Ledger (Brand Brain): same transaction as the decision.
    from app.modules.marketing.screens_models import MarketingFeedbackEvent

    session.add(
        MarketingFeedbackEvent(
            tenant_id=tenant_id,
            spec_id=spec_id,
            kind=decision,
            reason=reason,
            actor_kind="merchant",
            actor_id=actor_id,
            detail={"revision": row.current_revision},
        )
    )
    await session.flush()
    return row


async def _stored_artifacts(session, tenant_id, row):
    from app.modules.marketing.studio.models import MarketingStudioArtifact
    from app.modules.marketing.studio.render import RenderedArtifact

    result = await session.execute(
        select(MarketingStudioArtifact).where(
            MarketingStudioArtifact.tenant_id == tenant_id,
            MarketingStudioArtifact.spec_row_id == row.id,
            MarketingStudioArtifact.revision_number == row.current_revision,
        )
    )
    return tuple(
        RenderedArtifact(
            target_format=a.target_format,
            channel=a.channel,
            width=a.width,
            height=a.height,
            png_bytes=b"",
            artifact_hash=a.artifact_hash,
            renderer_version=a.renderer_version,
        )
        for a in result.scalars().all()
    )


async def edit_spec(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    spec_id: str,
    edited: ContentSpec,
    actor_id: str,
    now: datetime | None = None,
) -> MarketingStudioSpec:
    """Edit = new revision, back to review. Prior approval binding dies."""
    now = now or datetime.now(UTC)
    if edited.spec_id != spec_id:
        raise WorkspaceError("edit cannot switch spec_id")
    store = StudioStore(session)
    row = await store.get_spec(tenant_id=tenant_id, spec_id=spec_id, for_update=True)
    if row is None:
        raise WorkspaceError("post not found")
    if row.status in ("published", "scheduled"):
        raise WorkspaceError(f"post is {row.status}; cancel before editing")
    parent_spec = from_canonical(row.spec_canonical)
    from app.modules.marketing.studio.revisions import Revision, SpecDiff

    parent = Revision(
        spec_id=spec_id,
        revision_number=row.current_revision,
        parent_revision_hash=None,
        spec_hash=row.spec_hash,
        author=actor_id,
        created_at=now,
        diff_from_parent=SpecDiff(entries=()),
    )
    revision = make_revision(
        edited, author=actor_id, created_at=now, parent=parent, parent_spec=parent_spec
    )
    row = await store.save_revision(
        tenant_id=tenant_id, row=row, spec=edited, revision=revision, status="in_review"
    )
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="spec_edit",
        allowed=True,
        target_ref=spec_id,
        detail={"revision": revision.revision_number},
    )
    return row


async def control_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    action: str,
    target_ref: str | None = None,
    detail: dict | None = None,
    now: datetime | None = None,
    workspace_id: uuid.UUID | None = None,
    secret: str | None = None,
) -> dict:
    """Assistant Control API — delegates to chat_control, the one surface
    shared by the marketing chat and the main assistant (chat + voice).

    Read/request/open-screen execute; pause/cancel/postpone only propose
    and need a hash-bound merchant confirmation; approve/publish/schedule/
    upgrade_autonomy/link_account/data edits are refused and logged.
    """
    from app.modules.marketing.chat_control import assistant_action

    return await assistant_action(
        session,
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        actor_id=actor_id,
        action=action,
        target_ref=target_ref,
        detail=detail,
        now=now,
        secret=secret,
    )


async def _plan_item(session, tenant_id, target_ref) -> MarketingPlanItem:
    try:
        item_id = uuid.UUID(str(target_ref))
    except (ValueError, TypeError) as exc:
        raise WorkspaceError("plan item id required") from exc
    item = (
        await session.execute(
            select(MarketingPlanItem).where(
                MarketingPlanItem.tenant_id == tenant_id,
                MarketingPlanItem.id == item_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise WorkspaceError("plan item not found")
    return item


async def overview(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    profile = await get_profile(session, tenant_id)
    queue = (
        await session.execute(
            select(func.count())
            .select_from(MarketingStudioSpec)
            .where(
                MarketingStudioSpec.tenant_id == tenant_id,
                MarketingStudioSpec.status == "in_review",
            )
        )
    ).scalar_one()
    plan = (
        await session.execute(
            select(MarketingWeekPlan)
            .where(MarketingWeekPlan.tenant_id == tenant_id)
            .order_by(MarketingWeekPlan.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    items: list[MarketingPlanItem] = []
    if plan is not None:
        items = list(
            (
                await session.execute(
                    select(MarketingPlanItem)
                    .where(
                        MarketingPlanItem.tenant_id == tenant_id,
                        MarketingPlanItem.plan_id == plan.id,
                    )
                    .order_by(MarketingPlanItem.scheduled_at)
                )
            )
            .scalars()
            .all()
        )
    # Live readiness, recomputed now: the activation-time profile goes
    # stale the moment the merchant adds a product or connects a page,
    # and the empty states must clear without re-activation (eval P1).
    counts = (
        (
            await session.execute(
                text(
                    """
                SELECT
                  (SELECT COUNT(*) FROM public.products
                    WHERE tenant_id = :t AND status = 'active') AS active_products,
                  (SELECT COUNT(*) FROM public.product_images
                    WHERE tenant_id = :t) AS images
                """
                ),
                {"t": str(tenant_id)},
            )
        )
        .mappings()
        .first()
    )
    pages = {}
    for platform in ("facebook", "instagram"):
        channel = await load_channel_account(session, tenant_id=tenant_id, platform=platform)
        if channel and channel["status"] in ("active", "connected") and channel["account_id"]:
            pages[platform] = {
                "status": channel["status"],
                "account_id": channel["account_id"],
                "display_name": channel["display_name"],
            }
    readiness = {
        "active_products": int(counts["active_products"] or 0),
        "images": int(counts["images"] or 0),
        "pages": pages,
        "empty_catalog": int(counts["active_products"] or 0) == 0,
        "no_page_connected": not pages,
    }
    return {
        "profile": profile,
        "queue_count": int(queue),
        "plan": plan,
        "items": items,
        "readiness": readiness,
    }


async def chat(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    user_id: uuid.UUID,
    message: str,
    brain=None,
) -> MarketingChatMessage:
    """Marketing chat: merchant message in, brain reply out (or honest
    unavailable). The chat can request/prepare; it cannot approve/publish —
    that boundary is in the service, not the prompt."""
    session.add(MarketingChatMessage(tenant_id=tenant_id, role="merchant", body=message))
    await session.flush()
    if brain is None:
        reply = MarketingChatMessage(
            tenant_id=tenant_id,
            role="assistant",
            body=(
                "عقل التسويق مش مفعّل لسه في البيئة دي، فمش هقدر أجهز محتوى "
                "دلوقتي. أول ما يتفعّل هجهز الأفكار والبوستات للمراجعة، "
                "والنشر دايما بعد موافقتك."
            ),
            provenance={"model": None, "reason": "brain_not_configured"},
        )
        session.add(reply)
        await session.flush()
        return reply
    from app.modules.marketing.models.contracts import (
        BrainRequest,
        CallContext,
        UntrustedContent,
        VerifiedFact,
    )

    profile = await get_profile(session, tenant_id)
    facts = (
        VerifiedFact(
            fact_id="store",
            text=f"store={profile.store_name if profile else ''} "
            f"status={profile.status if profile else 'inactive'}",
        ),
    )
    draft = await brain.draft(
        BrainRequest(
            context=CallContext(
                tenant_id=tenant_id,
                workspace_id=workspace_id or tenant_id,
                user_id=user_id,
            ),
            goal=message,
            facts=facts,
            untrusted=(UntrustedContent(source="merchant_chat", text=message),),
        )
    )
    reply = MarketingChatMessage(
        tenant_id=tenant_id,
        role="assistant",
        body=f"{draft.headline}\n{draft.body}\n{draft.cta}".strip(),
        provenance={
            "model": draft.provenance.model_id,
            "pin": draft.provenance.model_pin,
            "request_id": str(draft.provenance.request_id),
        },
    )
    session.add(reply)
    await session.flush()
    return reply


async def schedule_approved_spec(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    spec_id: str,
    platform: str,
    account_id: str,
    scheduled_at: datetime,
    actor_id: str,
    approved_by: uuid.UUID | None = None,
    currency: str = "EGP",
    now: datetime | None = None,
    gate=None,
):
    """Merchant schedules an APPROVED post through the Publish Gate.

    Refuses unless: spec approved, approval hashes still match a fresh
    compile against current facts, artifacts have storage refs, and the
    gate flag is on/shadow (gate itself enforces). Idempotency key is
    derived from spec+revision+account+time, so a retry cannot double-post.
    """
    now = now or datetime.now(UTC)
    store = StudioStore(session)
    row = await store.get_spec(tenant_id=tenant_id, spec_id=spec_id, for_update=True)
    if row is None:
        raise WorkspaceError("post not found")
    if row.status != "approved":
        raise WorkspaceError(f"post is {row.status}; only approved posts schedule")
    approval = await store.latest_approval(tenant_id=tenant_id, row=row)
    if approval is None or approval.spec_hash != row.spec_hash:
        raise WorkspaceError("approval no longer matches the post; re-approve")
    if approval.valid_until and now > approval.valid_until:
        raise WorkspaceError("approval expired; re-approve")
    if approval.valid_until and scheduled_at > approval.valid_until:
        # Scheduling beyond the approval window would publish after
        # the merchant's approval expired (gate window is anchored
        # to scheduled_at, not to the approval).
        raise WorkspaceError("scheduled time is after the approval expires; re-approve")
    channel = await load_channel_account(session, tenant_id=tenant_id, platform=platform)
    if (
        not channel
        or channel["status"] not in ("active", "connected")
        or channel["account_id"] != account_id
    ):
        raise WorkspaceError(
            "account is not the connected account for this platform; "
            "scheduling to an unconnected account is refused"
        )
    spec = from_canonical(row.spec_canonical)
    snapshot = await fetch_snapshot(
        session,
        tenant_id=tenant_id,
        product_id=spec.intent.product_id,
        fact_keys=tuple(sorted({b.fact_key for b in spec.facts_bindings})),
        currency=currency,
        now=now,
    )
    from app.modules.marketing.fact_provider import SnapshotFactsProvider

    try:
        compiled = compile_spec(
            spec,
            tenant_id=str(tenant_id),
            provider=SnapshotFactsProvider(snapshot),
            now=now,
        )
    except (FactsBlocked, FactsHoldAndAsk, SpecError) as exc:
        raise WorkspaceError(f"facts block scheduling: {exc}") from exc
    if compiled.compile_hash != approval.compile_hash:
        raise WorkspaceError(
            "catalog facts changed since approval (price/availability); re-approve"
        )
    from app.modules.marketing.studio.models import MarketingStudioArtifact

    # The target for THIS platform, not targets[0] by accident.
    target = next((t for t in compiled.targets if t.channel == platform), None)
    if target is None:
        raise WorkspaceError(f"post has no {platform} target to schedule")
    artifacts = list(
        (
            await session.execute(
                select(MarketingStudioArtifact)
                .where(
                    MarketingStudioArtifact.tenant_id == tenant_id,
                    MarketingStudioArtifact.spec_row_id == row.id,
                    MarketingStudioArtifact.revision_number == row.current_revision,
                    MarketingStudioArtifact.channel == platform,
                )
                # Carousel slide order survives rendering via position.
                .order_by(
                    MarketingStudioArtifact.position,
                    MarketingStudioArtifact.created_at,
                )
            )
        )
        .scalars()
        .all()
    )
    # Only artifacts whose hash the merchant actually approved may
    # publish. A re-render after approval (same revision, new bytes /
    # storage ref) must not ride the old approval.
    approved_hashes = set(approval.artifact_hashes or [])
    approved_artifacts = [a for a in artifacts if a.artifact_hash in approved_hashes]
    if not approved_artifacts:
        raise WorkspaceError(
            "no approved artifact for this platform; the rendered bytes "
            "changed since approval or were never approved for it"
        )
    if any(not a.storage_ref for a in approved_artifacts):
        raise WorkspaceError("approved artifact has no storage ref to publish")
    media_urls = tuple(a.storage_ref for a in approved_artifacts)
    if target.media_format == "carousel" and len(media_urls) != len(target.slides):
        raise WorkspaceError(
            f"carousel needs {len(target.slides)} rendered slides, "
            f"found {len(media_urls)} approved with storage refs"
        )
    # Exactly the caption the merchant previewed (author order,
    # compiled late-bound); empty for story by platform contract.
    caption = target.caption
    from decimal import Decimal

    from app.modules.marketing.publishing.contracts import (
        FactSnapshot,
        PublishIntent,
        approval_hash,
    )

    price_value = snapshot.values.get("price")
    stock_value = snapshot.values.get("stock_count")
    facts = FactSnapshot(
        product_refs=(spec.intent.product_id,) if spec.intent.product_id else (),
        price=(
            format(Decimal(str(price_value.value)).quantize(Decimal("0.01")), "f")
            if price_value and price_value.value is not None
            else None
        ),
        currency=currency,
        available=bool(stock_value and int(stock_value.value or 0) > 0),
        quantity=int(stock_value.value) if stock_value and stock_value.value is not None else None,
    )
    intent = PublishIntent(
        tenant_id=tenant_id,
        platform=platform,
        account_id=account_id,
        caption=caption,
        media_urls=media_urls,
        facts=facts,
        approval_hash=approval_hash(
            platform=platform,
            account_id=account_id,
            caption=caption,
            media_urls=media_urls,
            link=None,
            scheduled_at=scheduled_at,
            facts=facts,
            media_format=target.media_format,
        ),
        media_format=target.media_format,
        scheduled_at=scheduled_at,
        idempotency_key=(
            f"studio:{spec_id}:r{row.current_revision}:{platform}:"
            f"{account_id}:{scheduled_at.isoformat()}"
        ),
        approved_by=approved_by,
        approved_at=approval.decided_at,
    )
    if gate is None:
        from app.modules.marketing.fact_provider import PublishFactProvider
        from app.modules.marketing.publishing.adapters import default_adapters
        from app.modules.marketing.publishing.effects import DbEffectRecorder
        from app.modules.marketing.publishing.gate import PublishGate
        from app.modules.marketing.publishing.store import DbPublishStore

        gate = PublishGate(
            DbPublishStore(session),
            default_adapters(),
            PublishFactProvider(session, currency=currency),
            DbEffectRecorder(session),
        )
    record = await gate.schedule(intent, now=now)
    if record.status.value in ("cancelled", "expired", "failed"):
        # Idempotent replay of a dead record: marking the spec
        # "scheduled" would claim a publish that will never happen.
        raise WorkspaceError(
            f"existing publish record is {record.status.value}; "
            "choose a new time or re-approve instead of replaying it"
        )
    row.status = "scheduled"
    await session.flush()
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="spec_schedule",
        allowed=True,
        target_ref=spec_id,
        detail={"publish_record_id": str(record.id), "platform": platform},
    )
    return record
