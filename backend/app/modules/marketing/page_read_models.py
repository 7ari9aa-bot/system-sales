"""Read models for the independent Brand Marketing pages (slice D).

Scheduling calendar/list, campaigns (read-only grouping over week plans
and their content — no campaign entity, no ads-campaign reuse),
channels/tools status, and the settings read contract. Library and
insights filters live in ``screens_service`` beside their existing
read models.

Everything here is a read: no function writes, schedules, publishes, or
links anything. Shadow honesty is part of the payload, not UI copy the
frontend has to guess: ``can_schedule_real`` / ``can_publish_now`` are
only true when the workspace mode AND the publish gate are both ``on``
(and, per channel, an account is actually connected), blockers are
named, autonomy is labelled inert while nothing consumes it, and
absent measurements stay null. Apparel/plan gating stays at the router
(``_require_surface`` + the ``growth.marketing`` entitlement), exactly
like the existing workspace/screens routes.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing import screens_service as screens
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.capabilities import ASSISTANT_ALLOWED, ASSISTANT_FORBIDDEN, GRANTABLE
from app.modules.marketing.models.contracts import ModelRole
from app.modules.marketing.models.registry import role_enabled
from app.modules.marketing.publishing.flags import publish_gate_mode
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.publishing.platform_specs import MEDIA_FORMATS, format_spec
from app.modules.marketing.screens_service import ScreensError
from app.modules.marketing.studio.models import MarketingStudioSpec
from app.modules.marketing.workspace_models import MarketingPlanItem, MarketingWeekPlan

CHANNELS = ("facebook", "instagram")
PLAN_ITEM_STATUSES = (
    "planned",
    "approved",
    "rejected",
    "scheduled",
    "published",
    "cancelled",
    "blocked",
)
PLAN_STATUSES = ("draft", "in_review", "approved", "rejected", "superseded")
MAX_RANGE_DAYS = 93
MAX_LIMIT = 200
LINK_ROUTE = "/settings/channels"


def _aware(value: datetime | None) -> datetime | None:
    """Naive input is read as UTC (documented on the routes); aware
    input is normalised to UTC so range comparisons never mix zones."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _range(
    date_from: datetime | None,
    date_to: datetime | None,
    *,
    now: datetime,
    default_before_days: int,
    default_after_days: int,
) -> tuple[datetime, datetime]:
    start = _aware(date_from) or (now - timedelta(days=default_before_days))
    end = _aware(date_to) or (now + timedelta(days=default_after_days))
    if end <= start:
        raise ScreensError("date range end must be after its start")
    if end - start > timedelta(days=MAX_RANGE_DAYS):
        raise ScreensError(f"date range is wider than {MAX_RANGE_DAYS} days")
    return start, end


def _page(limit: int, offset: int) -> tuple[int, int]:
    if limit < 1 or limit > MAX_LIMIT:
        raise ScreensError(f"limit must be between 1 and {MAX_LIMIT}")
    if offset < 0:
        raise ScreensError("offset must not be negative")
    return limit, offset


def _channel(channel: str | None) -> str | None:
    if channel is None:
        return None
    channel = channel.strip().lower()
    if channel not in CHANNELS:
        raise ScreensError(f"unknown channel {channel!r}; brand marketing is facebook/instagram")
    return channel


async def _store_zone(session: AsyncSession, tenant_id: uuid.UUID) -> ZoneInfo:
    """The store timezone week plans are built in (tenants.timezone
    through the core reporting fallback chain), echoed so the calendar
    page renders the same wall clock the plan was made in."""
    from app.core.shop_timezone import resolve_timezone

    tenant_tz = (
        await session.execute(
            text("SELECT timezone FROM public.tenants WHERE id = :t"), {"t": str(tenant_id)}
        )
    ).scalar_one_or_none()
    return ZoneInfo(str(resolve_timezone(tenant_timezone=tenant_tz)))


def flag_summary() -> dict:
    """Every Brand Marketing flag, as the read models see it now.

    Model roles report their registry state; a role that is on in env
    still makes no live call from any read model here.
    """
    from app.core.config import get_settings

    settings = get_settings()
    return {
        "workspace_mode": svc.control_mode(),
        "publish_gate": publish_gate_mode().value,
        "media_readiness": str(settings.marketing_media_readiness).strip().lower(),
        "catalog_events_enabled": bool(settings.marketing_catalog_events_enabled),
        "activation": str(settings.marketing_activation).strip().lower(),
        "models": {role.value: ("on" if role_enabled(role) else "off") for role in ModelRole},
    }


def _scheduling_blockers(mode: str, gate: str) -> list[str]:
    blockers = []
    if mode == "shadow":
        blockers.append("workspace_shadow")
    elif mode != "on":
        blockers.append("workspace_off")
    if gate == "shadow":
        blockers.append("publish_gate_shadow")
    elif gate != "on":
        blockers.append("publish_gate_off")
    return blockers


# --- Scheduling calendar/list ------------------------------------------------


def _item_out(item: MarketingPlanItem, *, zone: ZoneInfo, mode: str) -> dict:
    scheduled = item.scheduled_at
    if scheduled.tzinfo is None:  # sqlite round-trip drops the zone
        scheduled = scheduled.replace(tzinfo=UTC)
    if item.publish_record_id is not None:
        state = "linked_publish_record"
    elif item.status in ("scheduled", "published"):
        state = item.status
    elif mode == "shadow":
        # The honest shadow distinction: a planned time exists, nothing
        # is scheduled with any platform, nothing will fire.
        state = "planned_not_scheduled_shadow"
    else:
        state = "planned_not_scheduled"
    return {
        "id": str(item.id),
        "plan_id": str(item.plan_id),
        "spec_id": item.spec_id,
        "product_id": item.product_id,
        "channel": item.channel,
        "account_id": item.account_id,
        "scheduled_at": scheduled.astimezone(UTC).isoformat(),
        "scheduled_at_local": scheduled.astimezone(zone).isoformat(),
        "status": item.status,
        "scheduling_state": state,
        "publish_record_id": str(item.publish_record_id) if item.publish_record_id else None,
        "note": item.note,
    }


async def scheduling(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    channel: str | None = None,
    status: str | None = None,
    publish_status: str | None = None,
    limit: int = 100,
    offset: int = 0,
    now: datetime | None = None,
) -> dict:
    """Calendar/list read: plan items + publish records in a range,
    approved content still awaiting a real schedule, overlapping week
    plans, duplicate-slot conflicts, and the shadow truth about
    whether anything here can actually be scheduled."""
    now = _aware(now) or datetime.now(UTC)
    start, end = _range(date_from, date_to, now=now, default_before_days=7, default_after_days=28)
    limit, offset = _page(limit, offset)
    channel = _channel(channel)
    if status is not None and status not in PLAN_ITEM_STATUSES:
        raise ScreensError(f"unknown plan item status {status!r}")
    mode = svc.control_mode()
    gate = publish_gate_mode().value
    blockers = _scheduling_blockers(mode, gate)
    zone = await _store_zone(session, tenant_id)

    base = [
        MarketingPlanItem.tenant_id == tenant_id,
        MarketingPlanItem.scheduled_at >= start,
        MarketingPlanItem.scheduled_at < end,
    ]
    if channel:
        base.append(MarketingPlanItem.channel == channel)
    counts_rows = (
        await session.execute(
            select(MarketingPlanItem.status, MarketingPlanItem.channel, func.count())
            .where(*base)
            .group_by(MarketingPlanItem.status, MarketingPlanItem.channel)
        )
    ).all()
    status_counts: Counter = Counter()
    channel_counts: Counter = Counter()
    for item_status, item_channel, n in counts_rows:
        status_counts[item_status] += int(n)
        channel_counts[item_channel] += int(n)

    item_where = list(base)
    if status:
        item_where.append(MarketingPlanItem.status == status)
    total = int(
        (
            await session.execute(
                select(func.count()).select_from(MarketingPlanItem).where(*item_where)
            )
        ).scalar_one()
    )
    items = list(
        (
            await session.execute(
                select(MarketingPlanItem)
                .where(*item_where)
                .order_by(MarketingPlanItem.scheduled_at, MarketingPlanItem.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )

    # Duplicate slots over the whole range (not just the page):
    # same channel + same planned instant, live items only.
    slot_rows = (
        await session.execute(
            select(MarketingPlanItem.channel, MarketingPlanItem.scheduled_at, func.count())
            .where(
                *base,
                MarketingPlanItem.status.not_in(("cancelled", "rejected")),
            )
            .group_by(MarketingPlanItem.channel, MarketingPlanItem.scheduled_at)
            .having(func.count() > 1)
            .order_by(MarketingPlanItem.scheduled_at)
            .limit(50)
        )
    ).all()
    conflicts = [
        {
            "channel": slot_channel,
            "scheduled_at": _aware(slot_at).isoformat(),
            "scheduled_at_local": _aware(slot_at).astimezone(zone).isoformat(),
            "item_count": int(n),
        }
        for slot_channel, slot_at, n in slot_rows
    ]

    record_where = [
        MarketingPublishRecord.tenant_id == tenant_id,
        MarketingPublishRecord.scheduled_at >= start,
        MarketingPublishRecord.scheduled_at < end,
    ]
    if channel:
        record_where.append(MarketingPublishRecord.platform == channel)
    if publish_status:
        record_where.append(MarketingPublishRecord.status == publish_status)
    records = list(
        (
            await session.execute(
                select(MarketingPublishRecord)
                .where(*record_where)
                .order_by(MarketingPublishRecord.scheduled_at, MarketingPublishRecord.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    records_total = int(
        (
            await session.execute(
                select(func.count()).select_from(MarketingPublishRecord).where(*record_where)
            )
        ).scalar_one()
    )

    # Approved and still awaiting a real schedule — regardless of the
    # calendar range, because a past-due approved item must not vanish
    # from the page just because the merchant scrolled forward. In
    # shadow nothing here is retroactively executed when mode changes;
    # scheduling stays a fresh merchant decision through the gate.
    awaiting_where = [
        MarketingPlanItem.tenant_id == tenant_id,
        MarketingPlanItem.status == "approved",
        MarketingPlanItem.publish_record_id.is_(None),
    ]
    if channel:
        awaiting_where.append(MarketingPlanItem.channel == channel)
    awaiting_total = int(
        (
            await session.execute(
                select(func.count()).select_from(MarketingPlanItem).where(*awaiting_where)
            )
        ).scalar_one()
    )
    awaiting_items = list(
        (
            await session.execute(
                select(MarketingPlanItem)
                .where(*awaiting_where)
                .order_by(MarketingPlanItem.scheduled_at, MarketingPlanItem.id)
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    scheduled_spec_ids = select(MarketingPlanItem.spec_id).where(
        MarketingPlanItem.tenant_id == tenant_id,
        MarketingPlanItem.spec_id.is_not(None),
        MarketingPlanItem.status.in_(("scheduled", "published")),
    )
    approved_specs = list(
        (
            await session.execute(
                select(MarketingStudioSpec)
                .where(
                    MarketingStudioSpec.tenant_id == tenant_id,
                    MarketingStudioSpec.status == "approved",
                    MarketingStudioSpec.spec_id.not_in(scheduled_spec_ids),
                )
                .order_by(MarketingStudioSpec.updated_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )

    plans = list(
        (
            await session.execute(
                select(MarketingWeekPlan)
                .where(
                    MarketingWeekPlan.tenant_id == tenant_id,
                    MarketingWeekPlan.week_start < end,
                    MarketingWeekPlan.week_start >= start - timedelta(days=7),
                )
                .order_by(MarketingWeekPlan.week_start)
            )
        )
        .scalars()
        .all()
    )
    week_plans = [
        {
            "id": str(plan.id),
            "week_start": _aware(plan.week_start).isoformat(),
            "week_start_local": _aware(plan.week_start).astimezone(zone).isoformat(),
            "status": plan.status,
        }
        for plan in plans
        if _aware(plan.week_start) + timedelta(days=7) > start
    ]

    return {
        "mode": mode,
        "publish_gate": gate,
        "timezone": str(zone),
        "range": {"from": start.isoformat(), "to": end.isoformat()},
        "filters": {
            "channel": channel,
            "status": status,
            "publish_status": publish_status,
        },
        "can_schedule_real": not blockers,
        "schedule_blockers": blockers,
        "schedule_note": (
            "المواعيد دي خطة معدة للمراجعة؛ في وضع الظل مفيش جدولة حقيقية "
            "ولا نشر هيحصل من المواعيد دي."
            if mode == "shadow"
            else "الجدولة الحقيقية بتعدي على موافقة التاجر وبوابة النشر."
        ),
        "items": [_item_out(item, zone=zone, mode=mode) for item in items],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "status_counts": dict(status_counts),
        "channel_counts": dict(channel_counts),
        "conflicts": conflicts,
        "publish_records": [screens._publish_out(record) for record in records],
        "publish_records_total": records_total,
        "awaiting_schedule": {
            "items": [_item_out(item, zone=zone, mode=mode) for item in awaiting_items],
            "items_total": awaiting_total,
            "approved_specs": [
                {
                    "spec_id": row.spec_id,
                    "status": row.status,
                    "product_id": row.product_id,
                    "revision": row.current_revision,
                    "updated_at": _aware(row.updated_at).isoformat() if row.updated_at else None,
                }
                for row in approved_specs
            ],
        },
        "week_plans": week_plans,
        "empty": total == 0 and records_total == 0 and awaiting_total == 0,
    }


# --- Campaigns (read-only grouping) ------------------------------------------


async def _campaign_summary(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    plan: MarketingWeekPlan,
    *,
    zone: ZoneInfo,
    mode: str,
) -> dict:
    items = list(
        (
            await session.execute(
                select(MarketingPlanItem)
                .where(
                    MarketingPlanItem.tenant_id == tenant_id,
                    MarketingPlanItem.plan_id == plan.id,
                )
                .order_by(MarketingPlanItem.scheduled_at, MarketingPlanItem.id)
            )
        )
        .scalars()
        .all()
    )
    spec_ids = sorted({item.spec_id for item in items if item.spec_id})
    specs = []
    if spec_ids:
        specs = list(
            (
                await session.execute(
                    select(MarketingStudioSpec).where(
                        MarketingStudioSpec.tenant_id == tenant_id,
                        MarketingStudioSpec.spec_id.in_(spec_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
    record_ids = [item.publish_record_id for item in items if item.publish_record_id]
    records = []
    if record_ids:
        records = list(
            (
                await session.execute(
                    select(MarketingPublishRecord).where(
                        MarketingPublishRecord.tenant_id == tenant_id,
                        MarketingPublishRecord.id.in_(record_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
    week_start = _aware(plan.week_start)
    period_end = max(
        (_aware(item.scheduled_at) for item in items),
        default=week_start + timedelta(days=7),
    )
    return {
        "id": str(plan.id),
        "kind": "week_plan",
        "title_ar": f"خطة أسبوع {week_start.astimezone(zone).date().isoformat()}",
        "status": plan.status,
        "week_start": week_start.isoformat(),
        "week_start_local": week_start.astimezone(zone).isoformat(),
        "period_end": period_end.isoformat(),
        "approved_at": _aware(plan.approved_at).isoformat() if plan.approved_at else None,
        "channels": sorted({item.channel for item in items}),
        "item_count": len(items),
        "item_counts": dict(Counter(item.status for item in items)),
        "content_count": len(specs),
        "content_counts": dict(Counter(row.status for row in specs)),
        "awaiting_review": sum(
            1 for row in specs if row.status in ("in_review", "changes_requested")
        ),
        "approved_items": sum(1 for item in items if item.status == "approved"),
        "publish_counts": dict(Counter(record.status for record in records)),
        "read_only": True,
        "can_start": False,
        "can_pause": False,
        "can_schedule": False,
        "can_publish": False,
        "read_only_reason": (
            "الحملات هنا تجميع قراءة فقط لخطط الأسبوع والمحتوى؛ "
            "مفيش تشغيل أو إيقاف أو جدولة أو نشر من الصفحة دي"
            + (" في وضع الظل." if mode == "shadow" else ".")
        ),
        "_items": items,
        "_specs": specs,
        "_records": records,
    }


def _public_campaign(summary: dict) -> dict:
    return {key: value for key, value in summary.items() if not key.startswith("_")}


async def campaigns(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    status: str | None = None,
    channel: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Campaigns v1: each week plan is one read-only campaign grouping
    over its plan items and linked content. Content in no plan is
    reported as an ungrouped summary, never dressed up as a campaign.
    The legacy ads/attribution campaigns are a different product and
    are not read here."""
    limit, offset = _page(limit, offset)
    if limit > 50:  # per-plan summary queries; keep the page bounded
        raise ScreensError("limit must be between 1 and 50")
    channel = _channel(channel)
    if status is not None and status not in PLAN_STATUSES:
        raise ScreensError(f"unknown week plan status {status!r}")
    start, end = _aware(date_from), _aware(date_to)
    if start and end and end <= start:
        raise ScreensError("date range end must be after its start")
    mode = svc.control_mode()
    zone = await _store_zone(session, tenant_id)

    where = [MarketingWeekPlan.tenant_id == tenant_id]
    if status:
        where.append(MarketingWeekPlan.status == status)
    if start:
        where.append(MarketingWeekPlan.week_start >= start)
    if end:
        where.append(MarketingWeekPlan.week_start < end)
    if channel:
        where.append(
            MarketingWeekPlan.id.in_(
                select(MarketingPlanItem.plan_id).where(
                    MarketingPlanItem.tenant_id == tenant_id,
                    MarketingPlanItem.channel == channel,
                )
            )
        )
    total = int(
        (
            await session.execute(select(func.count()).select_from(MarketingWeekPlan).where(*where))
        ).scalar_one()
    )
    plans = list(
        (
            await session.execute(
                select(MarketingWeekPlan)
                .where(*where)
                .order_by(MarketingWeekPlan.week_start.desc(), MarketingWeekPlan.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    summaries = [
        _public_campaign(await _campaign_summary(session, tenant_id, plan, zone=zone, mode=mode))
        for plan in plans
    ]

    grouped_spec_ids = select(MarketingPlanItem.spec_id).where(
        MarketingPlanItem.tenant_id == tenant_id,
        MarketingPlanItem.spec_id.is_not(None),
    )
    ungrouped_rows = (
        await session.execute(
            select(MarketingStudioSpec.status, func.count())
            .where(
                MarketingStudioSpec.tenant_id == tenant_id,
                MarketingStudioSpec.spec_id.not_in(grouped_spec_ids),
            )
            .group_by(MarketingStudioSpec.status)
        )
    ).all()
    ungrouped_counts = {row_status: int(n) for row_status, n in ungrouped_rows}

    return {
        "mode": mode,
        "timezone": str(zone),
        "filters": {
            "status": status,
            "channel": channel,
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
        },
        "campaigns": summaries,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(summaries) < total,
        "ungrouped_content": {
            "total": sum(ungrouped_counts.values()),
            "content_counts": ungrouped_counts,
            "note": "محتوى مش مربوط بأي خطة أسبوع؛ معروض كملخص مش كحملة.",
        },
        "read_only": True,
        "empty": total == 0 and not ungrouped_counts,
    }


async def campaign_detail(
    session: AsyncSession, tenant_id: uuid.UUID, campaign_id: uuid.UUID
) -> dict:
    plan = (
        await session.execute(
            select(MarketingWeekPlan).where(
                MarketingWeekPlan.tenant_id == tenant_id,
                MarketingWeekPlan.id == campaign_id,
            )
        )
    ).scalar_one_or_none()
    if plan is None:
        raise ScreensError("campaign not found")
    mode = svc.control_mode()
    zone = await _store_zone(session, tenant_id)
    summary = await _campaign_summary(session, tenant_id, plan, zone=zone, mode=mode)
    return {
        "mode": mode,
        "timezone": str(zone),
        "campaign": _public_campaign(summary),
        "items": [_item_out(item, zone=zone, mode=mode) for item in summary["_items"]],
        "content": [
            {
                "spec_id": row.spec_id,
                "status": row.status,
                "product_id": row.product_id,
                "revision": row.current_revision,
                "updated_at": _aware(row.updated_at).isoformat() if row.updated_at else None,
            }
            for row in summary["_specs"]
        ],
        "publish_records": [screens._publish_out(record) for record in summary["_records"]],
    }


# --- Channels / tools ----------------------------------------------------------


def _formats_for(platform: str) -> tuple[list[dict], list[str]]:
    supported, unsupported = [], []
    for media_format in MEDIA_FORMATS:
        spec = format_spec(platform, media_format)
        if spec is None:
            unsupported.append(media_format)
            continue
        supported.append(
            {
                "media_format": spec.media_format,
                "min_media": spec.min_media,
                "max_media": spec.max_media,
                "caption_required": spec.caption_required,
                "caption_max_chars": spec.caption_max_chars,
                "hashtags_max": spec.hashtags_max,
                "mentions_max": spec.mentions_max,
                "link_allowed": spec.link_allowed,
                "expires_after_hours": spec.expires_after_hours,
            }
        )
    return supported, unsupported


async def channels_tools(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """Facebook + Instagram only, stated explicitly. Connection state
    from the real channel accounts; publish capability factored through
    mode + gate (never ``connected`` alone); linking stays in global
    channel settings — this page and the assistant cannot link."""
    accounts = await screens.accounts(session, tenant_id)
    flags = flag_summary()
    channels = []
    for channel in accounts["channels"]:
        supported, unsupported = _formats_for(channel["platform"])
        channels.append(
            {
                **channel,
                "supported_formats": supported,
                "unsupported_formats": unsupported,
                "link_route": LINK_ROUTE,
                "assistant_can_link": False,
            }
        )

    def tool(tool_id, label_ar, *, available, state, reason_ar, route=None):
        return {
            "id": tool_id,
            "label_ar": label_ar,
            "available": available,
            "state": state,
            "reason_ar": reason_ar,
            "route": route,
        }

    shadow = flags["workspace_mode"] == "shadow"
    models_on = [role for role, state in flags["models"].items() if state == "on"]
    tools = [
        tool(
            "review_content",
            "مراجعة المحتوى والموافقة من الشاشة",
            available=True,
            state="available",
            reason_ar="قرار التاجر من كارت المراجعة هو بوابة أي خطوة بعد كده.",
            route="/brand-marketing/review",
        ),
        tool(
            "week_plan",
            "خطة الأسبوع",
            available=True,
            state="available",
            reason_ar="تحضير ومراجعة؛ الموافقة على الخطة مش موافقة على بوست.",
            route="/brand-marketing/scheduling",
        ),
        tool(
            "scheduling_read",
            "الجدولة (قراءة)",
            available=True,
            state="shadow_only" if shadow else "available",
            reason_ar=(
                "المواعيد خطة معدة؛ مفيش جدولة حقيقية في وضع الظل."
                if shadow
                else "الجدولة الحقيقية من موافقة التاجر وبوابة النشر."
            ),
            route="/brand-marketing/scheduling",
        ),
        tool(
            "campaigns_read",
            "الحملات (قراءة)",
            available=True,
            state="available",
            reason_ar="تجميع قراءة فقط لخطط الأسبوع والمحتوى.",
            route="/brand-marketing/campaigns",
        ),
        tool(
            "library_read",
            "المكتبة",
            available=True,
            state="available",
            reason_ar="أصول حقيقية بحقوقها وحالة فحصها؛ الرفع مش متاح من هنا.",
            route="/brand-marketing/library",
        ),
        tool(
            "insights_read",
            "الرؤى",
            available=True,
            state="available",
            reason_ar="أرقام من سجلات التسويق؛ أداء المنصة لسه ما اتقاسش.",
            route="/brand-marketing/insights",
        ),
        tool(
            "real_schedule",
            "جدولة حقيقية",
            available=not _scheduling_blockers(flags["workspace_mode"], flags["publish_gate"]),
            state="available"
            if not _scheduling_blockers(flags["workspace_mode"], flags["publish_gate"])
            else "unavailable",
            reason_ar="الجدولة الحقيقية مقفولة لحد ما وضع العمل وبوابة النشر يبقوا شغالين.",
        ),
        tool(
            "publish",
            "النشر",
            available=any(c["can_publish_now"] for c in channels),
            state="available" if any(c["can_publish_now"] for c in channels) else "unavailable",
            reason_ar="النشر بيعدي على موافقة التاجر وبوابة النشر وحساب مربوط.",
        ),
        tool(
            "link_account",
            "ربط حساب",
            available=False,
            state="unavailable",
            reason_ar="الربط من إعدادات القنوات العامة بس؛ لا الصفحة دي ولا المساعد بيربطوا.",
            route=LINK_ROUTE,
        ),
        tool(
            "autonomy_execution",
            "تشغيل الاستقلالية",
            available=False,
            state="unavailable",
            reason_ar="مستوى الاستقلالية محفوظ كتفضيل ولسه مالوش تنفيذ فعلي.",
            route="/brand-marketing/settings",
        ),
        tool(
            "model_generation",
            "توليد بالموديل",
            available=bool(models_on),
            state="available" if models_on else "unavailable",
            reason_ar=(
                "أدوار الموديل الشغالة: " + "، ".join(models_on)
                if models_on
                else "كل أدوار الموديل مقفولة؛ مفيش توليد ولا نصوص جاهزة بديلة."
            ),
        ),
        tool(
            "media_readiness",
            "قياس جاهزية الصور",
            available=flags["media_readiness"] != "off",
            state="available" if flags["media_readiness"] != "off" else "unavailable",
            reason_ar=f"حالة علم جاهزية الوسائط: {flags['media_readiness']}.",
        ),
        tool(
            "catalog_events",
            "أحداث الكتالوج",
            available=flags["catalog_events_enabled"],
            state="available" if flags["catalog_events_enabled"] else "unavailable",
            reason_ar="أحداث الكتالوج "
            + ("شغالة." if flags["catalog_events_enabled"] else "مقفولة."),
        ),
    ]
    return {
        "mode": flags["workspace_mode"],
        "flags": flags,
        "channels": channels,
        "excluded_channels": [
            {
                "platform": platform,
                "state": "not_in_brand_marketing",
                "reason_ar": "مش ضمن تسويق البراند حاليا؛ فيسبوك وإنستجرام بس.",
            }
            for platform in ("whatsapp", "tiktok")
        ],
        "tools": tools,
        "link_route": LINK_ROUTE,
        "assistant_can_link": False,
        "assistant_can_publish": False,
        "assistant_can_schedule": False,
    }


# --- Settings read contract ----------------------------------------------------


async def settings_read(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """Settings page read: autonomy + grants (moved from accounts),
    honest inert labelling, flag state, channel summary, and the
    existing screen-only write routes. No new write surface: autonomy
    and grants keep their merchant-screen POST endpoints, and the
    assistant/chat can neither change them nor link accounts."""
    accounts = await screens.accounts(session, tenant_id)
    flags = flag_summary()
    grants = accounts["assistant_grants"]
    return {
        "mode": flags["workspace_mode"],
        "flags": flags,
        "profile_status": accounts["profile_status"],
        "store_name": accounts["store_name"],
        "autonomy": {
            **accounts["autonomy"],
            # Nothing consumes autonomy_level yet: it is a stored
            # merchant preference with zero behaviour, in shadow and
            # beyond, until a separately approved activation.
            "effective": False,
            "inert_reason_ar": (
                "المستوى ده محفوظ كتفضيل ولسه مالوش تنفيذ فعلي؛ كل بوست بيعدي على موافقتك."
            ),
            "screen_only": True,
            "assistant_can_change": False,
            "write_route": "POST /marketing/workspace/accounts/autonomy",
        },
        "assistant_grants": grants,
        "grants": [
            {"capability": capability, "granted": grants[capability], "grantable": True}
            for capability in GRANTABLE
        ],
        "grantable_capabilities": list(GRANTABLE),
        "assistant_allowed": sorted(ASSISTANT_ALLOWED),
        "assistant_forbidden": sorted(ASSISTANT_FORBIDDEN),
        "grants_write_route": "POST /marketing/workspace/accounts/assistant-grants",
        "channels": [
            {
                "platform": channel["platform"],
                "connected": channel["connected"],
                "status": channel["status"],
                "display_name": channel["display_name"],
                "can_publish_now": channel["can_publish_now"],
                "publish_blockers": channel["publish_blockers"],
            }
            for channel in accounts["channels"]
        ],
        "linking": {
            "route": LINK_ROUTE,
            "screen_only": True,
            "assistant_can_link": False,
            "note_ar": "ربط الحسابات من إعدادات القنوات العامة بس.",
        },
        "merchant_screen_only": [
            "approve",
            "publish",
            "schedule",
            "upgrade_autonomy",
            "link_account",
        ],
    }
