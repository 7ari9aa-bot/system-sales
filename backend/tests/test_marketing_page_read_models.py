"""Brand Marketing page read models (slice D): scheduling calendar/list,
campaigns read-only grouping, library search/filter/pagination,
channels/tools + settings honesty, insights filters, and the unified
assistant capability source.

Sqlite with the marketing tables + raw public read-model tables, same
pattern as test_marketing_screens. Shadow env throughout unless a test
says otherwise: nothing here may schedule, publish, link, or write.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db import Base
from app.modules.marketing import capabilities as caps
from app.modules.marketing import chat_control as cc
from app.modules.marketing import page_read_models as pages
from app.modules.marketing import screens_service as screens
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.routers import screens as screens_router
from app.modules.marketing.screens_models import (
    MarketingAssistantGrant,
    MarketingBrandConstitution,
    MarketingCostEvent,
    MarketingExperiment,
    MarketingFeedbackEvent,
    MarketingLibraryAsset,
)
from app.modules.marketing.studio.models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
PRODUCT = uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
IMAGE = uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
SHA = "a" * 64


@pytest.fixture(autouse=True)
def shadow_env(monkeypatch):
    monkeypatch.setenv("MARKETING_BRAND_WORKSPACE", "shadow")
    monkeypatch.setenv("MARKETING_PUBLISH_GATE", "off")
    monkeypatch.setenv("MARKETING_MEDIA_READINESS", "off")
    monkeypatch.setenv("MARKETING_CATALOG_EVENTS_ENABLED", "false")
    for role in ("BRAIN", "CRITIC", "BACKGROUND_IMAGE", "PRODUCT_CUTOUT", "ARABIC_OCR"):
        monkeypatch.delenv(f"MARKETING_MODEL_{role}", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def session():
    for name in ("tenants", "workspaces", "locations", "users"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    engine = create_async_engine("sqlite+aiosqlite://")
    tables = [
        MarketingStudioSpec.__table__,
        MarketingStudioRevision.__table__,
        MarketingStudioArtifact.__table__,
        MarketingStudioApproval.__table__,
        MarketingBrandProfile.__table__,
        MarketingWeekPlan.__table__,
        MarketingPlanItem.__table__,
        MarketingControlEvent.__table__,
        MarketingChatMessage.__table__,
        MarketingPublishRecord.__table__,
        MarketingLibraryAsset.__table__,
        MarketingBrandConstitution.__table__,
        MarketingFeedbackEvent.__table__,
        MarketingExperiment.__table__,
        MarketingCostEvent.__table__,
        MarketingAssistantGrant.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
        await conn.execute(sa.text("ATTACH DATABASE ':memory:' AS public"))
        await conn.execute(
            sa.text("CREATE TABLE public.tenants (id TEXT PRIMARY KEY, name TEXT, timezone TEXT)")
        )
        await conn.execute(
            sa.text("INSERT INTO public.tenants VALUES (:id, 'Funny Baby', 'Africa/Cairo')"),
            {"id": str(TENANT)},
        )
        for ddl in (
            "CREATE TABLE public.products (id TEXT, tenant_id TEXT, title TEXT, status TEXT, "
            "category_id TEXT)",
            "CREATE TABLE public.discount_rules (id TEXT, tenant_id TEXT, kind TEXT, "
            "value NUMERIC, code TEXT, requires_code INT, ends_on DATE, starts_on DATE, "
            "status TEXT, scope TEXT, target_id TEXT, segment_id TEXT, warehouse_id TEXT, "
            "priority INT)",
            "CREATE TABLE public.product_images (id TEXT, tenant_id TEXT, "
            "product_id TEXT, url TEXT, alt TEXT, position INT)",
            "CREATE TABLE public.marketing_media_metadata (id TEXT, tenant_id TEXT, "
            "product_image_id TEXT, product_id TEXT, status TEXT, quality TEXT, "
            "width INT, height INT, sha256 TEXT, issues JSON)",
            "CREATE TABLE public.integrations (tenant_id TEXT, provider TEXT, "
            "kind TEXT, status TEXT, config JSON, credentials JSON)",
        ):
            await conn.execute(sa.text(ddl))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


def _spec_row(spec_id: str, status: str, *, template: bool = False) -> MarketingStudioSpec:
    return MarketingStudioSpec(
        tenant_id=TENANT,
        spec_id=spec_id,
        status=status,
        current_revision=1,
        spec_canonical=(
            {"template": {"template_id": "t1", "template_version": 1}, "layers": []}
            if template
            else {"layers": []}
        ),
        spec_hash=SHA,
        valid_until=NOW + timedelta(days=30),
        authored_by="assistant:brain",
    )


def _record(platform: str, status: str, when: datetime, key: str) -> MarketingPublishRecord:
    return MarketingPublishRecord(
        tenant_id=TENANT,
        platform=platform,
        account_id="acct-1",
        idempotency_key=key,
        request_fingerprint=SHA,
        content_hash=SHA,
        media_format="feed",
        caption="فستان صيفي",
        approval_hash=SHA,
        scheduled_at=when,
        expires_at=when + timedelta(days=2),
        status=status,
    )


async def _seed(session):
    session.add(
        MarketingBrandProfile(
            tenant_id=TENANT,
            status="active",
            store_name="Funny Baby",
            profile={},
            autonomy_level=1,
        )
    )
    plan1 = MarketingWeekPlan(
        tenant_id=TENANT, week_start=datetime(2026, 12, 14, 8, tzinfo=UTC), status="approved"
    )
    plan2 = MarketingWeekPlan(
        tenant_id=TENANT, week_start=datetime(2026, 12, 21, 8, tzinfo=UTC), status="in_review"
    )
    other_plan = MarketingWeekPlan(
        tenant_id=OTHER, week_start=datetime(2026, 12, 14, 8, tzinfo=UTC), status="approved"
    )
    session.add_all([plan1, plan2, other_plan])
    await session.flush()
    slot = datetime(2026, 12, 15, 8, tzinfo=UTC)
    session.add_all(
        [
            MarketingPlanItem(
                tenant_id=TENANT,
                plan_id=plan1.id,
                spec_id="spec-1",
                product_id=str(PRODUCT),
                channel="facebook",
                scheduled_at=slot,
                status="planned",
            ),
            MarketingPlanItem(
                tenant_id=TENANT,
                plan_id=plan1.id,
                spec_id="spec-2",
                product_id=str(PRODUCT),
                channel="facebook",
                scheduled_at=slot,
                status="approved",
            ),
            MarketingPlanItem(
                tenant_id=TENANT,
                plan_id=plan1.id,
                channel="instagram",
                scheduled_at=datetime(2026, 12, 16, 8, tzinfo=UTC),
                status="approved",
            ),
            MarketingPlanItem(
                tenant_id=TENANT,
                plan_id=plan1.id,
                channel="facebook",
                scheduled_at=datetime(2026, 12, 20, 8, tzinfo=UTC),
                status="cancelled",
            ),
            MarketingPlanItem(
                tenant_id=TENANT,
                plan_id=plan2.id,
                channel="instagram",
                scheduled_at=datetime(2026, 12, 22, 8, tzinfo=UTC),
                status="planned",
            ),
            MarketingPlanItem(
                tenant_id=OTHER,
                plan_id=other_plan.id,
                channel="facebook",
                scheduled_at=slot,
                status="approved",
            ),
        ]
    )
    spec1 = _spec_row("spec-1", "in_review", template=True)
    session.add_all(
        [
            spec1,
            _spec_row("spec-2", "approved"),
            _spec_row("spec-3", "draft"),
            _spec_row("spec-4", "approved"),
        ]
    )
    await session.flush()
    session.add(
        MarketingStudioArtifact(
            tenant_id=TENANT,
            spec_row_id=spec1.id,
            revision_number=1,
            channel="facebook",
            target_format="feed",
            width=1080,
            height=1080,
            artifact_hash=SHA,
            renderer_version="r1",
            storage_ref="https://cdn.example/render.png",
        )
    )
    session.add_all(
        [
            _record("facebook", "scheduled", datetime(2026, 12, 15, 9, tzinfo=UTC), "k1"),
            _record("instagram", "published", datetime(2026, 12, 10, 9, tzinfo=UTC), "k2"),
        ]
    )
    session.add_all(
        [
            MarketingLibraryAsset(
                tenant_id=TENANT,
                kind="generated",
                title="خلفية كافيه",
                storage_ref="s3://bg/1.png",
                rights_status="unknown",
                check_status="unchecked",
                created_by="u1",
            ),
            MarketingLibraryAsset(
                tenant_id=TENANT,
                kind="original",
                title="صورة المحل",
                storage_ref="s3://orig/1.png",
                product_id=str(PRODUCT),
                rights_status="owned",
                check_status="ok",
                created_by="u1",
            ),
        ]
    )
    await session.execute(
        sa.text("INSERT INTO public.products VALUES (:id, :t, 'فستان صيفي', 'active', NULL)"),
        {"id": str(PRODUCT), "t": str(TENANT)},
    )
    await session.execute(
        sa.text(
            "INSERT INTO public.product_images VALUES "
            "(:id, :t, :p, 'https://cdn.example/dress.jpg', 'فستان', 0)"
        ),
        {"id": str(IMAGE), "t": str(TENANT), "p": str(PRODUCT)},
    )
    await session.execute(
        sa.text(
            "INSERT INTO public.integrations VALUES "
            "(:t, 'facebook', 'channel', 'active', :cfg, '{}')"
        ),
        {
            "t": str(TENANT),
            "cfg": '{"account_id": "page-1", "_connection": {"display_name": "Funny Baby"}}',
        },
    )
    await session.flush()
    return plan1, plan2


# --- capabilities: one source -------------------------------------------------


def test_capabilities_single_source_and_boundary():
    assert svc.ASSISTANT_ALLOWED is caps.ASSISTANT_ALLOWED
    assert svc.ASSISTANT_FORBIDDEN is caps.ASSISTANT_FORBIDDEN
    assert cc.ASSISTANT_ALLOWED is caps.CHAT_ASSISTANT_ALLOWED
    assert cc.ASSISTANT_FORBIDDEN is caps.ASSISTANT_FORBIDDEN
    assert screens.GRANTABLE is caps.GRANTABLE
    # Chat surface is a subset of the Control API surface, never wider.
    assert caps.CHAT_ASSISTANT_ALLOWED <= caps.ASSISTANT_ALLOWED
    assert caps.CHAT_PROPOSAL_ALLOWED - {"spec_patch"} <= caps.ASSISTANT_ALLOWED
    # The merchant-screen decisions are forbidden on every surface and
    # can never be granted to the assistant.
    for action in ("approve", "publish", "schedule", "upgrade_autonomy", "link_account"):
        assert action in caps.ASSISTANT_FORBIDDEN
        assert action not in caps.ASSISTANT_ALLOWED
        assert action not in caps.CHAT_ASSISTANT_ALLOWED
        assert action not in caps.GRANTABLE
    assert not (caps.ASSISTANT_ALLOWED & caps.ASSISTANT_FORBIDDEN)
    assert set(caps.GRANTABLE) <= caps.ASSISTANT_ALLOWED
    assert not (set(caps.GRANTABLE) & caps.ASSISTANT_FORBIDDEN)


@pytest.mark.asyncio
async def test_chat_assistant_forbidden_actions_refused_and_logged(session):
    await _seed(session)
    for action in (
        "approve",
        "approve_content",
        "publish",
        "schedule",
        "upgrade_autonomy",
        "link_account",
        "connect_account",
        "edit_constitution",
        "takedown",
        "resume",
    ):
        with pytest.raises(cc.ChatControlError):
            await cc.assistant_action(
                session, tenant_id=TENANT, actor_id="assistant-1", action=action
            )
    events = list(
        (
            await session.execute(
                sa.select(MarketingControlEvent).where(
                    MarketingControlEvent.tenant_id == TENANT,
                    MarketingControlEvent.allowed.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    assert {e.action for e in events} >= {"approve", "publish", "schedule", "link_account"}


# --- scheduling ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_scheduling_shadow_calendar_filters_conflicts_awaiting(session):
    plan1, _ = await _seed(session)
    data = await pages.scheduling(
        session,
        TENANT,
        date_from=datetime(2026, 12, 14, tzinfo=UTC),
        date_to=datetime(2026, 12, 21, tzinfo=UTC),
        now=NOW,
    )
    assert data["mode"] == "shadow"
    assert data["can_schedule_real"] is False
    assert data["schedule_blockers"] == ["workspace_shadow", "publish_gate_off"]
    assert data["timezone"] == "Africa/Cairo"
    assert data["total"] == 4  # other tenant's item never counted
    assert data["status_counts"] == {"planned": 1, "approved": 2, "cancelled": 1}
    assert data["channel_counts"] == {"facebook": 3, "instagram": 1}
    first = data["items"][0]
    assert first["scheduling_state"] == "planned_not_scheduled_shadow"
    assert first["scheduled_at_local"].startswith("2026-12-15T10:00")  # Cairo wall clock
    assert len(data["conflicts"]) == 1
    assert data["conflicts"][0]["item_count"] == 2
    assert data["publish_records_total"] == 1
    assert data["awaiting_schedule"]["items_total"] == 2
    # spec-2 (approved item awaiting) and spec-4 (approved, no item).
    assert {s["spec_id"] for s in data["awaiting_schedule"]["approved_specs"]} == {
        "spec-2",
        "spec-4",
    }
    assert [p["id"] for p in data["week_plans"]] == [str(plan1.id)]

    fb = await pages.scheduling(
        session,
        TENANT,
        channel="facebook",
        status="approved",
        date_from=datetime(2026, 12, 14, tzinfo=UTC),
        date_to=datetime(2026, 12, 21, tzinfo=UTC),
        now=NOW,
    )
    assert fb["total"] == 1 and fb["items"][0]["spec_id"] == "spec-2"
    page = await pages.scheduling(
        session,
        TENANT,
        limit=2,
        offset=2,
        date_from=datetime(2026, 12, 14, tzinfo=UTC),
        date_to=datetime(2026, 12, 21, tzinfo=UTC),
        now=NOW,
    )
    assert len(page["items"]) == 2 and page["has_more"] is False

    with pytest.raises(screens.ScreensError):
        await pages.scheduling(session, TENANT, channel="whatsapp", now=NOW)
    with pytest.raises(screens.ScreensError):
        await pages.scheduling(
            session,
            TENANT,
            date_from=datetime(2026, 12, 21, tzinfo=UTC),
            date_to=datetime(2026, 12, 14, tzinfo=UTC),
            now=NOW,
        )
    with pytest.raises(screens.ScreensError):
        await pages.scheduling(session, TENANT, status="bogus", now=NOW)


# --- campaigns -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_campaigns_read_only_grouping_and_detail(session):
    plan1, plan2 = await _seed(session)
    data = await pages.campaigns(session, TENANT)
    assert data["read_only"] is True and data["total"] == 2
    by_id = {c["id"]: c for c in data["campaigns"]}
    first = by_id[str(plan1.id)]
    assert first["kind"] == "week_plan"
    assert first["item_count"] == 4
    assert first["content_counts"] == {"in_review": 1, "approved": 1}
    assert first["awaiting_review"] == 1 and first["approved_items"] == 2
    assert first["channels"] == ["facebook", "instagram"]
    assert first["can_start"] is first["can_pause"] is False
    assert first["can_schedule"] is first["can_publish"] is False
    assert data["ungrouped_content"]["total"] == 2
    assert data["ungrouped_content"]["content_counts"] == {"draft": 1, "approved": 1}

    ig = await pages.campaigns(session, TENANT, channel="instagram", status="in_review")
    assert [c["id"] for c in ig["campaigns"]] == [str(plan2.id)]

    detail = await pages.campaign_detail(session, TENANT, plan1.id)
    assert len(detail["items"]) == 4
    assert {c["spec_id"] for c in detail["content"]} == {"spec-1", "spec-2"}
    with pytest.raises(screens.ScreensError):
        await pages.campaign_detail(session, TENANT, uuid.uuid4())
    with pytest.raises(screens.ScreensError):
        await pages.campaign_detail(session, OTHER, plan1.id)  # tenant isolation


# --- library -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_library_search_filter_pagination(session):
    await _seed(session)
    data = await screens.library(session, TENANT)
    assert data["total"] == 5  # original + rendered + 2 registered + template
    assert data["counts"] == {"original": 2, "generated": 1, "rendered": 1, "template": 1}
    assert data["has_any"] is True and data["empty"] is False
    assert data["templates"][0]["title"] == "t1"

    found = await screens.library(session, TENANT, q="كافيه")
    assert [a["title"] for a in found["items"]] == ["خلفية كافيه"]
    none = await screens.library(session, TENANT, q="مش موجود")
    assert none["total"] == 0 and none["has_any"] is True and none["empty"] is False

    by_kind = await screens.library(session, TENANT, kind="original")
    assert by_kind["total"] == 2
    by_rights = await screens.library(session, TENANT, rights_status="unknown")
    assert [a["kind"] for a in by_rights["items"]] == ["generated"]
    by_check = await screens.library(session, TENANT, check_status="unchecked")
    # Generated asset + the product photo with no measured metadata.
    assert by_check["total"] == 2
    by_product = await screens.library(session, TENANT, product_id=str(PRODUCT))
    assert by_product["total"] == 2
    by_channel = await screens.library(session, TENANT, channel="facebook")
    assert [a["kind"] for a in by_channel["items"]] == ["rendered"]

    page1 = await screens.library(session, TENANT, limit=2, offset=0, sort="title")
    page2 = await screens.library(session, TENANT, limit=2, offset=2, sort="title")
    assert page1["has_more"] is True and len(page2["items"]) == 2
    assert {a["id"] for a in page1["items"]}.isdisjoint(a["id"] for a in page2["items"])

    with pytest.raises(screens.ScreensError):
        await screens.library(session, TENANT, kind="video")
    with pytest.raises(screens.ScreensError):
        await screens.library(session, TENANT, limit=0)


# --- channels/tools + settings ---------------------------------------------------


@pytest.mark.asyncio
async def test_channels_tools_shadow_honesty(session):
    await _seed(session)
    data = await pages.channels_tools(session, TENANT)
    fb, ig = data["channels"]
    assert fb["platform"] == "facebook" and fb["connected"] is True
    # Connected is not publishable in shadow with the gate off.
    assert fb["can_publish"] is False and fb["can_publish_now"] is False
    assert fb["publish_blockers"] == ["workspace_shadow", "publish_gate_off"]
    assert fb["unsupported_formats"] == ["carousel", "story"]
    assert ig["connected"] is False
    assert {f["media_format"] for f in ig["supported_formats"]} == {
        "feed",
        "carousel",
        "story",
    }
    story = next(f for f in ig["supported_formats"] if f["media_format"] == "story")
    assert story["caption_max_chars"] is None  # no caption field exists
    assert {c["platform"] for c in data["excluded_channels"]} == {"whatsapp", "tiktok"}
    assert data["flags"]["models"] == {
        "brain": "off",
        "critic": "off",
        "background_image": "off",
        "product_cutout": "off",
        "arabic_ocr": "off",
    }
    assert data["flags"]["catalog_events_enabled"] is False
    tools = {t["id"]: t for t in data["tools"]}
    for tool_id in (
        "real_schedule",
        "publish",
        "link_account",
        "autonomy_execution",
        "model_generation",
    ):
        assert tools[tool_id]["available"] is False, tool_id
    assert tools["scheduling_read"]["state"] == "shadow_only"
    assert data["assistant_can_link"] is False
    assert data["assistant_can_publish"] is False
    assert data["assistant_can_schedule"] is False


@pytest.mark.asyncio
async def test_accounts_can_publish_only_when_every_gate_on(session, monkeypatch):
    await _seed(session)
    shadow = await screens.accounts(session, TENANT)
    assert shadow["channels"][0]["can_publish_now"] is False
    monkeypatch.setenv("MARKETING_BRAND_WORKSPACE", "on")
    monkeypatch.setenv("MARKETING_PUBLISH_GATE", "on")
    get_settings.cache_clear()
    live = await screens.accounts(session, TENANT)
    assert live["channels"][0]["can_publish_now"] is True
    assert live["channels"][0]["publish_blockers"] == []
    assert live["channels"][1]["can_publish_now"] is False  # instagram not connected


@pytest.mark.asyncio
async def test_settings_read_inert_autonomy_and_grants(session):
    await _seed(session)
    await screens.set_grant(
        session, tenant_id=TENANT, actor_id="u1", capability="pause", granted=False
    )
    data = await pages.settings_read(session, TENANT)
    assert data["mode"] == "shadow"
    assert data["autonomy"]["level"] == 1
    assert data["autonomy"]["effective"] is False
    assert data["autonomy"]["screen_only"] is True
    assert data["autonomy"]["assistant_can_change"] is False
    grants = {g["capability"]: g["granted"] for g in data["grants"]}
    assert grants["pause"] is False and grants["view_status"] is True
    assert set(data["grantable_capabilities"]) == set(caps.GRANTABLE)
    for action in ("approve", "publish", "schedule", "upgrade_autonomy", "link_account"):
        assert action in data["assistant_forbidden"]
        assert action not in data["assistant_allowed"]
    assert data["linking"] == {
        "route": "/settings/channels",
        "screen_only": True,
        "assistant_can_link": False,
        "note_ar": data["linking"]["note_ar"],
    }
    assert data["channels"][0]["can_publish_now"] is False


# --- insights filters ------------------------------------------------------------


@pytest.mark.asyncio
async def test_insights_filters_and_null_honesty(session):
    plan1, _ = await _seed(session)
    data = await screens.insights(session, TENANT)
    assert data["publish_counts"] == {"scheduled": 1, "published": 1}
    assert data["platform_metrics"]["measured"] is False
    assert data["platform_metrics"]["reach"] is None
    assert data["cost"]["cost_per_accepted_post_usd"] is None

    ranged = await screens.insights(
        session,
        TENANT,
        date_from=datetime(2026, 12, 14, tzinfo=UTC),
        date_to=datetime(2026, 12, 21, tzinfo=UTC),
    )
    assert ranged["publish_counts"] == {"scheduled": 1}
    assert ranged["plan_item_counts"] == {"planned": 1, "approved": 2, "cancelled": 1}

    by_channel = await screens.insights(session, TENANT, channel="instagram")
    assert by_channel["publish_counts"] == {"published": 1}
    assert by_channel["plan_item_counts"] == {"approved": 1, "planned": 1}
    # Unattributable under a channel filter: null, never invented zero.
    assert by_channel["refused_actions"] is None
    assert by_channel["cost"]["accepted_posts"] is None
    assert by_channel["cost"]["total_cost_usd"] is None
    assert by_channel["filter_notes"]

    by_campaign = await screens.insights(session, TENANT, campaign_id=plan1.id)
    assert by_campaign["plan_item_counts"] == {"planned": 1, "approved": 2, "cancelled": 1}
    assert by_campaign["publish_counts"] == {}  # no linked publish records yet
    assert by_campaign["refused_actions"] is None

    with pytest.raises(screens.ScreensError):
        await screens.insights(session, TENANT, campaign_id=uuid.uuid4())
    with pytest.raises(screens.ScreensError):
        await screens.insights(session, TENANT, channel="whatsapp")


# --- routes ----------------------------------------------------------------------


def test_page_routes_registered_read_only():
    routes = {
        (route.path, method)
        for route in screens_router.router.routes
        for method in getattr(route, "methods", set())
    }
    for path in (
        "/marketing/workspace/scheduling",
        "/marketing/workspace/campaigns",
        "/marketing/workspace/campaigns/{campaign_id}",
        "/marketing/workspace/channels-tools",
        "/marketing/workspace/settings",
    ):
        assert (path, "GET") in routes
        assert (path, "POST") not in routes


@pytest.mark.asyncio
async def test_page_route_flag_off_is_404(monkeypatch):
    monkeypatch.setenv("MARKETING_BRAND_WORKSPACE", "off")
    get_settings.cache_clear()
    ctx = SimpleNamespace(session=None, tenant_id=TENANT, workspace_id=None)
    with pytest.raises(Exception) as excinfo:
        await screens_router.get_scheduling(ctx)
    assert getattr(excinfo.value, "status_code", None) == 404
