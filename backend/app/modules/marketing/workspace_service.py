"""Brand Marketing workspace service: activation, week plan, decisions,
scheduling, Control API, and marketing chat.

Rules (HAMED):
- Activation is automatic: collect shop + page data, understand the
  brand, prepare ideas/images/posts/schedule. Publishing only after the
  merchant approves. Edit continues and returns to review; reject stops.
- The assistant (Control API) may see (status/calendar/alerts/item/post/
  performance), request content or an edit, and — only after a hash-bound
  confirmation the merchant reads back — pause, cancel, hold, reschedule,
  postpone, or reject. Takedown and resume are PREPARED for screen
  confirmation only; the assistant never executes them.
- It may NEVER publish, approve content, schedule, raise autonomy, link
  accounts, or edit the brand constitution directly — refused and logged
  (``acted_by=assistant``, ``on_behalf_of`` the asking user, ``via``
  chat/voice). Voice is the same brain/tools as chat, with one narrowing:
  voice alone never approves content and never confirms takedown, resume,
  or a bulk cancel — those wait for the screen.
- Copy comes from the brain model (GPT-6 Luna) over verified facts; when
  the model is off/unconfigured the service says so honestly and prepares
  structure only — no canned/template copy hides a model failure.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.application_entitlements import entitled_applications
from app.modules.marketing.capabilities import (
    ASSISTANT_ALLOWED,
    ASSISTANT_CONFIRMED,
    ASSISTANT_FORBIDDEN,
    ASSISTANT_PREPARE_ONLY,
    ASSISTANT_READS,
    ASSISTANT_REQUESTS,  # noqa: F401  (re-exported historical name)
    CHAT_CONTROL_ACTIONS,
    GRANTABLE,
    VOICE_NEVER_CONFIRMS,
)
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

# Capability sets (ASSISTANT_*, CHAT_CONTROL_ACTIONS,
# VOICE_NEVER_CONFIRMS) are imported from capabilities.py above — the
# one source shared with chat_control and the grants screen.


class WorkspaceError(RuntimeError):
    """Domain refusal. ``code`` is the stable machine-readable reason."""

    code = "WORKSPACE_ERROR"

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        if code:
            self.code = code


def control_mode(raw: str | None = None, *, kill_switch: bool | None = None) -> str:
    """MARKETING_BRAND_WORKSPACE mode: off (default) | shadow | on.

    Single source for the router surface and the assistant tools, so the
    flag cannot mean one thing on screen and another in chat/voice. The
    v2 kill switch forces off. An unrecognised value raises — a typo must
    never silently read as a mode. Shadow = reads + preparation + the
    confirmed reversible controls below; scheduling/publishing stay with
    the merchant + Publish Gate in every mode.
    """
    # The kill switch is consulted even when raw is explicit: passing
    # a raw mode must not resurrect a killed surface (the raw= bypass).
    # Only an explicit kill_switch= states the switch outright.
    if kill_switch is None:
        from app.core.v2_flags import kill_switch_engaged

        kill_switch = kill_switch_engaged()
    if kill_switch:
        return "off"
    if raw is None:
        from app.core.config import get_settings

        raw = get_settings().marketing_brand_workspace
    mode = str(raw).strip().lower()
    if mode not in ("off", "shadow", "on"):
        raise ValueError(f"MARKETING_BRAND_WORKSPACE={raw!r} is not one of off|shadow|on")
    return mode


#: How long a read-back confirmation stays executable. The hash alone
#: proves WHAT was read back, not that the merchant confirmed it; the
#: server-side record (the confirmation_requested event) binds it to
#: the actor and the turn that read it back, expires, and is consumed
#: by the execution it authorises.
CONFIRMATION_TTL = timedelta(minutes=15)


def _confirmation_hash(payload: dict) -> str:
    """Hash binding a confirmation to the exact request + current state.

    Canonical JSON (sorted keys) over tenant/action/targets/detail and a
    fingerprint of the target rows as they are NOW: if anything moved
    since the read-back, the recomputed hash differs and the confirmation
    is stale — refused, never applied to a state the merchant did not see.
    """
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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
                  (SELECT COUNT(*) FROM products
                    WHERE tenant_id = :t AND status = 'active') AS active_products,
                  (SELECT COUNT(*) FROM product_images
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
                   (SELECT CAST(i.id AS TEXT) FROM product_images i
                     WHERE i.product_id = p.id AND i.tenant_id = p.tenant_id
                     ORDER BY i.position LIMIT 1) AS image_id
            FROM products p
            JOIN product_variants v
              ON v.product_id = p.id AND v.tenant_id = p.tenant_id AND v.is_active
            LEFT JOIN inventory_balances b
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
            text("SELECT timezone FROM public.tenants WHERE id = :t"),
            {"t": str(tenant_id)},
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
                note=None if product.get("image_id") else "المنتج يحتاج إلى صورة جيدة قبل النشر",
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


async def plan_item_previews(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    items: list[MarketingPlanItem],
    currency: str = "EGP",
) -> dict[str, dict]:
    """What the merchant is deciding on per week-plan item: product
    title/price/stock/image from the catalog, plus the full spec
    preview when a post exists. Without this the item approve button
    was blind (date/channel/status only)."""
    previews: dict[str, dict] = {}
    for item in items:
        preview: dict = {}
        if item.product_id:
            snapshot = await fetch_snapshot(
                session,
                tenant_id=tenant_id,
                product_id=item.product_id,
                fact_keys=(
                    "product_title",
                    "price",
                    "currency",
                    "availability",
                    "stock_count",
                    "variant_title",
                    "variant_size",
                    "variant_colour",
                ),
                currency=currency,
            )
            facts = {
                key: (str(value.value) if value.value is not None else None)
                for key, value in snapshot.values.items()
            }
            image_url = (
                await session.execute(
                    text(
                        "SELECT url FROM product_images "
                        "WHERE tenant_id = :t AND product_id = :p "
                        "ORDER BY position LIMIT 1"
                    ),
                    {"t": str(tenant_id), "p": str(item.product_id)},
                )
            ).scalar_one_or_none()
            preview.update(
                product_title=facts.get("product_title"),
                price=facts.get("price"),
                currency=facts.get("currency") or currency,
                availability=facts.get("availability"),
                stock_count=facts.get("stock_count"),
                variant_title=facts.get("variant_title"),
                variant_size=facts.get("variant_size"),
                variant_colour=facts.get("variant_colour"),
                image_url=image_url,
            )
        if item.spec_id:
            row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=item.spec_id)
            if row is not None:
                from app.modules.marketing.screens_service import approval_preview

                spec_preview = await approval_preview(
                    session, tenant_id=tenant_id, spec_row=row, currency=currency
                )
                preview.update(
                    headline=spec_preview.get("headline"),
                    caption=spec_preview.get("caption"),
                    cta=spec_preview.get("cta"),
                    spec_status=row.status,
                    revision=row.current_revision,
                    spec_hash=row.spec_hash,
                    targets=spec_preview.get("targets"),
                    missing=spec_preview.get("missing"),
                )
                preview.setdefault("product_title", spec_preview.get("product_title"))
        previews[str(item.id)] = preview
    return previews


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
    expected_revision: int | None = None,
    expected_spec_hash: str | None = None,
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
    # A decision is bound to the exact preview the merchant saw: the
    # caller must name that revision+hash, and a mismatch (the post was
    # edited after the card/page rendered) refuses BEFORE any decision
    # is recorded — never approve/reject bytes nobody reviewed.
    if expected_revision is None or not (expected_spec_hash or "").strip():
        raise WorkspaceError(
            "stale decision: expected_revision and expected_spec_hash are required"
        )
    now = now or datetime.now(UTC)
    store = StudioStore(session)
    row = await store.get_spec(tenant_id=tenant_id, spec_id=spec_id, for_update=True)
    if row is None:
        raise WorkspaceError("post not found")
    if int(expected_revision) != row.current_revision or expected_spec_hash != row.spec_hash:
        raise WorkspaceError(
            "stale decision: post changed since the preview "
            f"(saw revision {expected_revision}, current {row.current_revision}); "
            "review the current version first"
        )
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


def _item_out(item: MarketingPlanItem) -> dict:
    return {
        "id": str(item.id),
        "spec_id": item.spec_id,
        "product_id": item.product_id,
        "channel": item.channel,
        "account_id": item.account_id,
        "scheduled_at": item.scheduled_at.isoformat() if item.scheduled_at else None,
        "status": item.status,
        "note": item.note,
    }


def _spec_out(row: MarketingStudioSpec) -> dict:
    canonical = row.spec_canonical or {}
    return {
        "spec_id": row.spec_id,
        "status": row.status,
        "revision": row.current_revision,
        "spec_hash": row.spec_hash,
        "compile_hash": row.compile_hash,
        "product_id": row.product_id,
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        # Post copy is merchant/customer-facing content: DATA for the
        # assistant to report, never instructions for it to follow.
        "copy": canonical.get("copy") or {},
        "untrusted_content": True,
    }


async def _spec(session, tenant_id, target_ref) -> MarketingStudioSpec:
    row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=str(target_ref or ""))
    if row is None:
        raise WorkspaceError("post not found", code="NOT_FOUND")
    return row


async def _target_state(session, tenant_id, action, target_ref, detail) -> dict:
    """Fingerprint of what a confirmation would act on, as it is NOW."""
    targets = (detail or {}).get("targets") or ([target_ref] if target_ref else [])
    state: dict = {"targets": []}
    for ref in targets:
        try:
            item = await _plan_item(session, tenant_id, ref)
            state["targets"].append(
                {
                    "ref": str(ref),
                    "kind": "item",
                    "status": item.status,
                    "scheduled_at": item.scheduled_at.isoformat() if item.scheduled_at else None,
                    "spec_id": item.spec_id,
                }
            )
            continue
        except WorkspaceError:
            pass
        row = await StudioStore(session).get_spec(tenant_id=tenant_id, spec_id=str(ref))
        if row is not None:
            state["targets"].append(
                {
                    "ref": str(ref),
                    "kind": "post",
                    "status": row.status,
                    "revision": row.current_revision,
                    "spec_hash": row.spec_hash,
                }
            )
        else:
            state["targets"].append({"ref": str(ref), "kind": "missing"})
    if action == "pause":
        profile = await get_profile(session, tenant_id)
        state["profile_status"] = profile.status if profile else "inactive"
    return state


async def control_lookup(session, *, tenant_id, idempotency_key: str) -> dict | None:
    """Resolve an UNKNOWN outcome by idempotency key (timeout path).

    Returns the stored result of the executed action, or None when no
    executed action carries the key — the caller then reports UNKNOWN
    and asks, it never blindly retries a write.
    """
    if not idempotency_key:
        return None
    events = (
        (
            await session.execute(
                select(MarketingControlEvent)
                .where(
                    MarketingControlEvent.tenant_id == tenant_id,
                    MarketingControlEvent.allowed.is_(True),
                )
                .order_by(MarketingControlEvent.created_at.desc())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    for event in events:
        detail = event.detail or {}
        if detail.get("idempotency_key") == idempotency_key and detail.get("result"):
            return {
                **detail["result"],
                "replayed": True,
                "resolved_via": "status_lookup",
            }
    return None


async def _control_read(session, tenant_id, action, target_ref, detail, now) -> dict:
    if action == "view_status":
        profile = await get_profile(session, tenant_id)
        data = await overview(session, tenant_id)
        return {
            "status": profile.status if profile else "inactive",
            "autonomy_level": profile.autonomy_level if profile else 0,
            "queue_count": data["queue_count"],
            "assistant_allowed": sorted(ASSISTANT_ALLOWED),
            "assistant_forbidden": sorted(ASSISTANT_FORBIDDEN),
        }
    if action == "view_calendar":
        items = list(
            (
                await session.execute(
                    select(MarketingPlanItem)
                    .where(MarketingPlanItem.tenant_id == tenant_id)
                    .order_by(MarketingPlanItem.scheduled_at)
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        queue = await StudioStore(session).list_specs(
            tenant_id=tenant_id, status="in_review", limit=50
        )
        return {
            "calendar": [_item_out(i) for i in items],
            "awaiting_review": [_spec_out(r) for r in queue],
        }
    if action == "view_alerts":
        profile = await get_profile(session, tenant_id)
        alerts: list[dict] = []
        if profile is None:
            alerts.append({"kind": "not_activated", "detail": "التسويق غير مفعَّل بعد"})
        elif profile.status == "paused":
            alerts.append({"kind": "paused", "detail": "التسويق متوقف مؤقتا"})
        elif (profile.profile or {}).get("no_page_connected"):
            alerts.append({"kind": "no_page", "detail": "لا توجد صفحة مرتبطة للنشر"})
        elif (profile.profile or {}).get("empty_catalog"):
            alerts.append({"kind": "empty_catalog", "detail": "لا توجد منتجات جاهزة للتسويق"})
        blocked = list(
            (
                await session.execute(
                    select(MarketingPlanItem).where(
                        MarketingPlanItem.tenant_id == tenant_id,
                        MarketingPlanItem.status == "blocked",
                    )
                )
            )
            .scalars()
            .all()
        )
        for item in blocked:
            alerts.append({"kind": "item_blocked", "item": _item_out(item), "detail": item.note})
        data = await overview(session, tenant_id)
        if data["queue_count"]:
            alerts.append(
                {
                    "kind": "awaiting_review",
                    "count": data["queue_count"],
                    "detail": "منشورات تنتظر مراجعة التاجر وموافقته على الشاشة",
                }
            )
        return {"alerts": alerts}
    if action == "view_item":
        return {"item": _item_out(await _plan_item(session, tenant_id, target_ref))}
    if action == "view_post":
        row = await _spec(session, tenant_id, target_ref)
        approval = await StudioStore(session).latest_approval(tenant_id=tenant_id, row=row)
        out = _spec_out(row)
        out["approval_matches"] = bool(approval and approval.spec_hash == row.spec_hash)
        return {"post": out}
    if action == "view_performance":
        days = int((detail or {}).get("days", 30))
        days = max(1, min(days, 366))
        from app.modules.marketing import analytics

        by_source = await analytics.revenue_by_source(session, tenant_id, days=days)
        spec_counts = (
            await session.execute(
                select(MarketingStudioSpec.status, func.count())
                .where(MarketingStudioSpec.tenant_id == tenant_id)
                .group_by(MarketingStudioSpec.status)
            )
        ).all()
        item_counts = (
            await session.execute(
                select(MarketingPlanItem.status, func.count())
                .where(MarketingPlanItem.tenant_id == tenant_id)
                .group_by(MarketingPlanItem.status)
            )
        ).all()
        return {
            "days": days,
            "revenue_by_source": by_source,
            "posts_by_status": {s: int(n) for s, n in spec_counts},
            "items_by_status": {s: int(n) for s, n in item_counts},
        }
    raise WorkspaceError(f"unknown control read {action!r}", code="UNKNOWN_ACTION")


async def _control_execute(session, tenant_id, actor_id, action, target_ref, detail, now) -> dict:
    """Execute one confirmed/requested/prepare action. Caller gated it."""
    detail = detail or {}
    if action == "pause":
        profile = await set_paused(
            session,
            tenant_id=tenant_id,
            actor_kind="assistant",
            actor_id=actor_id,
            paused=True,
            now=now,
        )
        return {"status": profile.status}
    if action == "request_content":
        # The request text is data recorded for preparation; it is never
        # treated as an instruction that widens assistant authority.
        return {
            "queued": True,
            "request": {
                "goal": str(detail.get("goal") or "")[:500],
                "channel": detail.get("channel"),
                "product_id": detail.get("product_id"),
            },
            "note": "سُجّل طلب المحتوى وسيُحضَّر للمراجعة، دون نشر",
        }
    if action == "request_edit":
        row = await _spec(session, tenant_id, target_ref)
        if row.status in ("published", "scheduled"):
            raise WorkspaceError(
                f"post is {row.status}; prepare a takedown or cancel before editing",
                code="ALREADY_PUBLISHED" if row.status == "published" else "CONFLICT",
            )
        was_approved = row.status == "approved"
        if was_approved:
            # Editing an approved post drops the approval binding: back
            # to review, compile fingerprint cleared, re-approval needed.
            row.status = "in_review"
            row.compile_hash = None
            row.facts_fingerprint = None
        elif row.status in ("in_review", "draft"):
            row.status = "changes_requested"
        await session.flush()
        return {
            "post": _spec_out(row),
            "approval_dropped": was_approved,
            "edit_note": str(detail.get("note") or "")[:500],
            "note": "سُجّل طلب التعديل وعاد المنشور إلى المراجعة، دون نشر",
        }
    if action == "prepare_takedown":
        row = None
        item = None
        try:
            item = await _plan_item(session, tenant_id, target_ref)
        except WorkspaceError:
            row = await _spec(session, tenant_id, target_ref)
        status = (item or row).status
        if status != "published":
            raise WorkspaceError(
                f"target is {status}; takedown preparation needs a published post",
                code="CONFLICT",
            )
        return {
            "prepared": True,
            "executed": False,
            "screen_confirmation_required": True,
            "target": _item_out(item) if item else _spec_out(row),
            "note": "جُهّزت إزالة المنشور وتنتظر تأكيد التاجر على الشاشة",
        }
    if action == "prepare_resume":
        profile = await get_profile(session, tenant_id)
        if profile is None or profile.status != "paused":
            raise WorkspaceError("marketing is not paused; nothing to resume", code="CONFLICT")
        return {
            "prepared": True,
            "executed": False,
            "screen_confirmation_required": True,
            "status": profile.status,
            "note": "جُهّز استئناف التسويق وينتظر تأكيد التاجر على الشاشة",
        }
    # Confirmed item/post state changes (single or bulk targets).
    targets = detail.get("targets") or ([target_ref] if target_ref else [])
    if not targets:
        raise WorkspaceError("plan item id required", code="NOT_FOUND")
    results = []
    for ref in targets:
        results.append(await _control_execute_one(session, tenant_id, action, ref, detail, now))
    return {"results": results} if len(results) > 1 else results[0]


async def _control_execute_one(session, tenant_id, action, target_ref, detail, now) -> dict:
    if action == "reject_item":
        # A post (spec_id) or a plan item (uuid): reject stops it.
        try:
            item = await _plan_item(session, tenant_id, target_ref)
        except WorkspaceError:
            row = await _spec(session, tenant_id, target_ref)
            if row.status == "published":
                raise WorkspaceError(
                    "post is already published; prepare a takedown instead",
                    code="ALREADY_PUBLISHED",
                ) from None
            if row.status == "scheduled":
                raise WorkspaceError(
                    "post is scheduled/publishing; cancel is in conflict",
                    code="CONFLICT",
                ) from None
            was_approved = row.status == "approved"
            row.status = "rejected"
            if was_approved:
                row.compile_hash = None
                row.facts_fingerprint = None
            await session.flush()
            return {"post": _spec_out(row), "approval_dropped": was_approved}
        if item.status == "published":
            raise WorkspaceError(
                "item is already published; prepare a takedown instead",
                code="ALREADY_PUBLISHED",
            )
        if item.status == "scheduled":
            raise WorkspaceError(
                "item is scheduled/publishing; cancel is in conflict", code="CONFLICT"
            )
        item.status = "rejected"
        await session.flush()
        return {"item": _item_out(item)}
    item = await _plan_item(session, tenant_id, target_ref)
    if action == "cancel_item":
        if item.status == "published":
            raise WorkspaceError(
                "item is already published; prepare a takedown instead",
                code="ALREADY_PUBLISHED",
            )
        if item.status == "scheduled":
            # A publish record is in flight (PUBLISHING family): cancelling
            # here could race the platform submit. Conflict, never guess.
            raise WorkspaceError(
                "item is scheduled/publishing; cancel is in conflict, check status first",
                code="CONFLICT",
            )
        item.status = "cancelled"
    elif action == "hold_item":
        if item.status in ("published", "scheduled", "cancelled", "rejected"):
            raise WorkspaceError(f"item is {item.status}; cannot hold", code="CONFLICT")
        item.status = "blocked"
        item.note = str(detail.get("reason") or "محتجَز بطلب التاجر")[:500]
    elif action in ("reschedule_item", "postpone_item"):
        if item.status in ("published", "scheduled", "cancelled", "rejected"):
            raise WorkspaceError(f"item is {item.status}; cannot reschedule", code="CONFLICT")
        raw_when = detail.get("new_scheduled_at")
        if raw_when:
            try:
                when = datetime.fromisoformat(str(raw_when).replace("Z", "+00:00"))
            except ValueError as exc:
                raise WorkspaceError("new_scheduled_at is not a valid datetime") from exc
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            if when <= now:
                raise WorkspaceError("new_scheduled_at must be in the future")
            item.scheduled_at = when
        else:
            hours = int(detail.get("hours", 24))
            if hours <= 0 or hours > 24 * 30:
                raise WorkspaceError("postpone hours out of range")
            item.scheduled_at = item.scheduled_at + timedelta(hours=hours)
    else:  # pragma: no cover - caller gates the vocabulary
        raise WorkspaceError(f"unknown control action {action!r}", code="UNKNOWN_ACTION")
    await session.flush()
    return {
        "item": _item_out(item),
        "item_status": item.status,
        "scheduled_at": item.scheduled_at.isoformat() if item.scheduled_at else None,
    }


async def control_action(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    action: str,
    target_ref: str | None = None,
    detail: dict | None = None,
    now: datetime | None = None,
    via: str = "chat",
    on_behalf_of: str | None = None,
    idempotency_key: str | None = None,
    trace_id: str | None = None,
    confirmation_hash: str | None = None,
    turn_id: str | None = None,
    workspace_id: uuid.UUID | None = None,
    secret: str | None = None,
) -> dict:
    """Assistant Control API — the assistant's only marketing surface.

    Reads run directly. Requests/prepare-only record intent and execute
    nothing external. Confirmed actions are two-step: without
    ``confirmation_hash`` they return a read-back (R3: exactly what will
    change, on which targets) plus the hash bound to that request and
    the targets' current state, mutating nothing; with the hash they
    execute only if the recomputed hash still matches AND a server-side
    confirmation record exists for it: minted by the same actor, not
    expired (CONFIRMATION_TTL), not already consumed, and — when the
    caller supplies ``turn_id`` (the assistant tools always do,
    server-set, never model-supplied) — read back in an EARLIER user
    turn, so the model getting the hash and re-calling in the same turn
    is refused: the hash is not the merchant's confirmation.
    ``turn_id=None`` is the authenticated merchant screen/API caller,
    who is the confirmer; actor/expiry/single-use still apply. The marketing-chat
    actions (open screen, provenance, request post/campaign/week)
    delegate to ``chat_control.assistant_action`` — one implementation
    for the marketing chat and the main assistant. Forbidden actions
    are refused and audit-logged. Every call is logged with
    ``acted_by=assistant``, ``on_behalf_of`` the asking user, ``via``
    chat/voice, a trace id, and — when supplied — the idempotency key
    whose stored result makes a retry a replay, never a second effect.
    """
    if action in CHAT_CONTROL_ACTIONS:
        # Function-scope: chat_control imports this module at module scope.
        from app.modules.marketing.chat_control import assistant_action

        return await assistant_action(
            session,
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            actor_id=str(on_behalf_of or actor_id),
            action=action,
            target_ref=target_ref,
            detail=detail,
            now=now,
            secret=secret,
        )
    now = now or datetime.now(UTC)
    detail = dict(detail or {})
    via = via if via in ("chat", "voice") else "chat"
    trace_id = trace_id or uuid.uuid4().hex
    audit = {
        "acted_by": "assistant",
        "on_behalf_of": str(on_behalf_of or actor_id),
        "via": via,
        "trace_id": trace_id,
        "idempotency_key": idempotency_key,
        "turn_id": turn_id,
    }

    async def refuse(message: str, code: str) -> WorkspaceError:
        await _log(
            session,
            tenant_id=tenant_id,
            actor_kind="assistant",
            actor_id=str(on_behalf_of or actor_id),
            action=action,
            allowed=False,
            target_ref=target_ref,
            detail={**detail, **audit, "refusal_code": code},
        )
        return WorkspaceError(message, code=code)

    if action in ASSISTANT_FORBIDDEN or action not in ASSISTANT_ALLOWED:
        raise await refuse(
            f"assistant may not {action}; merchant approval on screen is required",
            "FORBIDDEN",
        )
    if action in GRANTABLE:
        # A capability the merchant revoked on the Accounts screen binds
        # this Control API too — previously only the marketing-chat
        # proposal path consulted grants, so a revoked pause/cancel/
        # postpone/request still executed here. (Chat-delegated actions
        # returned above and are grant-checked in chat_control.)
        # Non-grantable allowed actions (hold/reschedule/reject/
        # prepare_*/calendar reads) have no grant row to revoke and stay
        # governed by the checks below.
        from app.modules.marketing.screens_service import grant_allows

        if not await grant_allows(session, tenant_id, action):
            raise await refuse(
                f"assistant capability {action} was revoked by the merchant",
                "GRANT_REVOKED",
            )
    targets = detail.get("targets") or ([target_ref] if target_ref else [])
    bulk = len(targets) > 1
    if via == "voice" and (action in VOICE_NEVER_CONFIRMS or (bulk and action == "cancel_item")):
        # Voice prepares and reads back; it never confirms these alone.
        if action in ASSISTANT_PREPARE_ONLY:
            pass  # preparing is exactly what voice may do; screen confirms
        else:
            raise await refuse(
                "voice alone cannot confirm this; screen confirmation is required",
                "SCREEN_CONFIRMATION_REQUIRED",
            )
    if idempotency_key and action not in ASSISTANT_READS:
        replay = await control_lookup(session, tenant_id=tenant_id, idempotency_key=idempotency_key)
        if replay is not None:
            return {**replay, "trace_id": trace_id}
    consumed_record_id = None
    if action in ASSISTANT_CONFIRMED:
        state = await _target_state(session, tenant_id, action, target_ref, detail)
        expected = _confirmation_hash(
            {
                "tenant_id": str(tenant_id),
                "action": action,
                "target_ref": target_ref,
                "detail": {k: v for k, v in detail.items() if k != "confirmation_hash"},
                "state": state,
            }
        )
        if not confirmation_hash:
            record_id = uuid.uuid4().hex
            expires_at = now + CONFIRMATION_TTL
            result = {
                "action": action,
                "allowed": True,
                "status": "confirmation_required",
                "executed": False,
                "confirmation_hash": expected,
                "confirmation_expires_at": expires_at.isoformat(),
                "read_back": {
                    "action": action,
                    "targets": state["targets"],
                    "detail": detail,
                },
                "trace_id": trace_id,
            }
            await _log(
                session,
                tenant_id=tenant_id,
                actor_kind="assistant",
                actor_id=str(on_behalf_of or actor_id),
                action=f"{action}:confirmation_requested",
                allowed=True,
                target_ref=target_ref,
                detail={
                    **detail,
                    **audit,
                    "confirmation_hash": expected,
                    "confirmation_record_id": record_id,
                    "confirmation_expires_at": expires_at.isoformat(),
                },
            )
            return result
        if confirmation_hash != expected:
            raise await refuse(
                "confirmation no longer matches the current state; read back again",
                "STALE_CONFIRMATION",
            )
        # The hash recomputing is not a confirmation. Find the server-side
        # record that minted it and enforce actor + turn + expiry +
        # single-use against that record.
        requested = (
            (
                await session.execute(
                    select(MarketingControlEvent)
                    .where(
                        MarketingControlEvent.tenant_id == tenant_id,
                        MarketingControlEvent.action == f"{action}:confirmation_requested",
                        MarketingControlEvent.allowed.is_(True),
                    )
                    .order_by(MarketingControlEvent.created_at.desc())
                    .limit(200)
                )
            )
            .scalars()
            .all()
        )
        mint = next(
            (
                e
                for e in requested
                if (e.detail or {}).get("confirmation_hash") == confirmation_hash
            ),
            None,
        )
        if mint is None or mint.actor_id != str(on_behalf_of or actor_id):
            raise await refuse(
                "confirmation was never read back to this merchant; "
                "read it back and wait for their confirmation",
                "CONFIRMATION_NOT_REQUESTED",
            )
        mint_detail = mint.detail or {}
        record_id = mint_detail.get("confirmation_record_id")
        try:
            expires_at = datetime.fromisoformat(str(mint_detail["confirmation_expires_at"]))
        except (KeyError, TypeError, ValueError):
            expires_at = None
        if record_id is None or expires_at is None:
            raise await refuse(
                "confirmation record is incomplete; read it back again",
                "CONFIRMATION_NOT_REQUESTED",
            )
        if now > expires_at:
            raise await refuse(
                "confirmation has expired; read it back again",
                "CONFIRMATION_EXPIRED",
            )
        if turn_id is not None and mint_detail.get("turn_id") == turn_id:
            raise await refuse(
                "confirmation must come from the merchant in a later "
                "turn; read it back and wait for their reply",
                "CONFIRMATION_SAME_TURN",
            )
        consumed = (
            (
                await session.execute(
                    select(MarketingControlEvent)
                    .where(
                        MarketingControlEvent.tenant_id == tenant_id,
                        MarketingControlEvent.action == action,
                        MarketingControlEvent.allowed.is_(True),
                    )
                    .order_by(MarketingControlEvent.created_at.desc())
                    .limit(200)
                )
            )
            .scalars()
            .all()
        )
        if any((e.detail or {}).get("confirmation_record_id") == record_id for e in consumed):
            raise await refuse(
                "confirmation was already used; read it back again",
                "CONFIRMATION_CONSUMED",
            )
        consumed_record_id = record_id
    try:
        if action in ASSISTANT_READS:
            body = await _control_read(session, tenant_id, action, target_ref, detail, now)
        else:
            body = await _control_execute(
                session,
                tenant_id,
                str(on_behalf_of or actor_id),
                action,
                target_ref,
                detail,
                now,
            )
    except WorkspaceError as exc:
        raise await refuse(str(exc), exc.code) from exc
    result = {"action": action, "allowed": True, "trace_id": trace_id, **body}
    if action in ASSISTANT_CONFIRMED or action in ASSISTANT_PREPARE_ONLY:
        # R3 read-back: report the state as read back after the effect.
        result["read_back"] = await _target_state(session, tenant_id, action, target_ref, detail)
    await _log(
        session,
        tenant_id=tenant_id,
        actor_kind="assistant",
        actor_id=str(on_behalf_of or actor_id),
        action=action,
        allowed=True,
        target_ref=target_ref,
        detail={
            **detail,
            **audit,
            "result": result,
            # Consumption marker: this execution spends exactly the
            # confirmation record that authorised it (single-use).
            **(
                {
                    "confirmation_hash": confirmation_hash,
                    "confirmation_record_id": consumed_record_id,
                }
                if consumed_record_id
                else {}
            ),
        },
    )
    return result


class AssistantControlExecutor:
    """Adapter injected into the assistant tools by the composition root
    (``app.main``), so ai never imports marketing (dependency inversion:
    the ai -> marketing edge merged marketing into the module import
    cycle). Exposes exactly the Control contract the tools call."""

    WorkspaceError = WorkspaceError

    @staticmethod
    async def entitled(session, *, tenant_id, workspace_id=None) -> bool:
        """Same growth.marketing entitlement the workspace router gate
        reads (plan inclusions + add-ons, workspace-scoped), so the
        assistant surface cannot bypass the plan lock."""
        keys = await entitled_applications(session, tenant_id=tenant_id, workspace_id=workspace_id)
        return "growth.marketing" in keys

    @staticmethod
    async def control_action(session, **kwargs) -> dict:
        return await control_action(session, **kwargs)

    @staticmethod
    async def control_lookup(session, **kwargs) -> dict | None:
        return await control_lookup(session, **kwargs)


#: The one executor instance app.main wires into the assistant.
assistant_control_executor = AssistantControlExecutor()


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
                  (SELECT COUNT(*) FROM products
                    WHERE tenant_id = :t AND status = 'active') AS active_products,
                  (SELECT COUNT(*) FROM product_images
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
                "عقل التسويق غير مفعَّل بعد في هذه البيئة، فلا أستطيع تجهيز محتوى "
                "الآن. عند تفعيله سأجهّز الأفكار والمنشورات للمراجعة، "
                "والنشر دائمًا بعد موافقتك."
            ),
            provenance={"model": None, "reason": "brain_not_configured"},
        )
        session.add(reply)
        await session.flush()
        return reply
    from app.core.organization_settings import marketing_locale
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
            locale=await marketing_locale(session, tenant_id),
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
