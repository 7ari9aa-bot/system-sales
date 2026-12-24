"""Brand Marketing workspace: activation, week plan, decisions, control.

Runs on sqlite with studio+workspace tables (FK targets stubbed) and raw
SQL tables for tenants/products where the service reads them. The publish
gate path is covered by test_marketing_publish_gate; here scheduling
refusals (unapproved / facts changed) are pinned.
"""

from __future__ import annotations

import pathlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.modules.marketing import workspace_service as svc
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
from app.modules.marketing.studio.revisions import make_revision
from app.modules.marketing.studio.spec import (
    BackdropLayer,
    ContentSpec,
    FactBinding,
    Intent,
    Provenance,
    Target,
    TemplateRef,
    TextLayer,
    from_canonical,
    to_canonical,
)
from app.modules.marketing.studio.store import StudioStore
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingChatMessage,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

_BACKEND = pathlib.Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")


def _spec(headline="تشكيلة جديدة"):
    return ContentSpec(
        spec_id="spec-1",
        intent=Intent(goal="sell_product", product_id=None, audience="نساء", angle="شتوي"),
        template=TemplateRef(template_id="t1", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            TextLayer(layer_id="h", z=1, copy_key="headline", role="headline"),
        ),
        copy={"headline": headline},
        facts_bindings=(FactBinding(fact_key="store_name"),),
        targets=(Target(channel="facebook", format="post_square", width=1080, height=1080),),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance(authored_by="user:1", authored_at=NOW, source="manual"),
    )


def test_migration_1207_chain_and_manifest():
    migration = (
        _BACKEND / "migrations/versions/fe2026121207_marketing_brand_workspace.py"
    ).read_text()
    assert 'revision: str = "fe2026121207"' in migration
    assert 'down_revision: str | None = "fe2026121206"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    offboarding = (_BACKEND / "app/modules/identity/services/offboarding.py").read_text()
    for table in (
        "marketing_brand_profiles",
        "marketing_week_plans",
        "marketing_plan_items",
        "marketing_control_events",
        "marketing_chat_messages",
    ):
        assert f'("public.{table}", "delete")' in offboarding


def test_spec_canonical_round_trip():
    spec = _spec()
    rebuilt = from_canonical(to_canonical(spec))
    assert to_canonical(rebuilt) == to_canonical(spec)


@pytest_asyncio.fixture
async def session():
    for name in ("tenants", "workspaces", "locations"):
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
        MarketingLibraryAsset.__table__,
        MarketingBrandConstitution.__table__,
        MarketingFeedbackEvent.__table__,
        MarketingExperiment.__table__,
        MarketingCostEvent.__table__,
        MarketingAssistantGrant.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
        # Raw read-model tables the service queries with public. prefix:
        # sqlite has no schemas, so attach an in-memory "public" schema.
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
            "CREATE TABLE public.product_images "
            "(id TEXT, tenant_id TEXT, product_id TEXT, url TEXT, position INT)",
            "CREATE TABLE public.product_variants "
            "(id TEXT, tenant_id TEXT, product_id TEXT, price NUMERIC, "
            "compare_at_price NUMERIC, is_active INT, title TEXT, option_values JSON)",
            "CREATE TABLE public.inventory_balances "
            "(tenant_id TEXT, variant_id TEXT, on_hand INT, "
            "quarantined INT, reserved INT)",
            "CREATE TABLE public.marketing_media_metadata (tenant_id TEXT, status TEXT)",
            "CREATE TABLE public.integrations "
            "(tenant_id TEXT, provider TEXT, kind TEXT, status TEXT, "
            "config JSON, credentials JSON)",
        ):
            await conn.execute(sa.text(ddl))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


@pytest.mark.asyncio
async def test_activation_empty_catalog_and_no_page_is_honest(session):
    profile = await svc.activate(
        session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW
    )
    assert profile.status == "active"
    assert profile.profile["empty_catalog"] is True
    assert profile.profile["no_page_connected"] is True
    plan = await svc.build_week_plan(
        session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW
    )
    data = await svc.overview(session, TENANT)
    assert data["plan"].id == plan.id
    assert data["items"] == []  # empty catalog -> empty plan, nothing invented
    # Eval P1: an empty plan cannot be approved; rejection still works.
    with pytest.raises(svc.WorkspaceError, match="empty"):
        await svc.decide_week_plan(
            session,
            tenant_id=TENANT,
            plan_id=plan.id,
            decision="approved",
            actor_id="u1",
            now=NOW,
        )
    decided = await svc.decide_week_plan(
        session,
        tenant_id=TENANT,
        plan_id=plan.id,
        decision="rejected",
        actor_id="u1",
        now=NOW,
    )
    assert decided.status == "rejected"


@pytest.mark.asyncio
async def test_assistant_control_boundaries(session):
    await svc.activate(session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW)
    for forbidden in (
        "approve",
        "publish",
        "schedule",
        "upgrade_autonomy",
        "link_account",
    ):
        with pytest.raises(svc.WorkspaceError):
            await svc.control_action(
                session,
                tenant_id=TENANT,
                actor_id="assistant",
                action=forbidden,
                now=NOW,
            )
    # Confirmed controls are two-step: read-back + hash first, nothing
    # executes until the hash comes back; profile still active meanwhile.
    first = await svc.control_action(
        session, tenant_id=TENANT, actor_id="assistant", action="pause", now=NOW
    )
    assert first["status"] == "confirmation_required" and first["executed"] is False
    profile = await svc.get_profile(session, TENANT)
    assert profile.status == "active"
    result = await svc.control_action(
        session,
        tenant_id=TENANT,
        actor_id="assistant",
        action="pause",
        now=NOW,
        confirmation_hash=first["confirmation_hash"],
    )
    assert result["status"] == "paused"
    events = (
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
    assert {e.action for e in events} == {
        "approve",
        "publish",
        "schedule",
        "upgrade_autonomy",
        "link_account",
    }


@pytest.mark.asyncio
async def test_decision_edit_reject_and_tenant_isolation(session):
    store = StudioStore(session)
    spec = _spec()
    revision = make_revision(spec, author="u1", created_at=NOW, parent=None, parent_spec=None)
    await store.save_new_spec(tenant_id=TENANT, workspace_id=None, spec=spec, revision=revision)
    # Another tenant cannot see or decide it.
    with pytest.raises(svc.WorkspaceError):
        await svc.decide_spec(
            session,
            tenant_id=OTHER,
            spec_id="spec-1",
            decision="rejected",
            actor_id="u2",
            expected_revision=1,
            expected_spec_hash="x",
            now=NOW,
        )
    # Edit returns to review with a new revision.
    edited = _spec(headline="عنوان معدل")
    row = await svc.edit_spec(
        session,
        tenant_id=TENANT,
        spec_id="spec-1",
        edited=edited,
        actor_id="u1",
        now=NOW,
    )
    assert row.status == "in_review" and row.current_revision == 2
    # A decision without the preview binding, or against a stale
    # revision/hash (card rendered before the edit), refuses and
    # records nothing.
    with pytest.raises(svc.WorkspaceError, match="stale decision"):
        await svc.decide_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            decision="approved",
            actor_id="u1",
            now=NOW,
        )
    with pytest.raises(svc.WorkspaceError, match="stale decision"):
        await svc.decide_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            decision="approved",
            actor_id="u1",
            expected_revision=1,
            expected_spec_hash=row.spec_hash,
            now=NOW,
        )
    with pytest.raises(svc.WorkspaceError, match="stale decision"):
        await svc.decide_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            decision="rejected",
            actor_id="u1",
            expected_revision=row.current_revision,
            expected_spec_hash="0" * 64,
            now=NOW,
        )
    assert row.status == "in_review"
    # Reject stops it; further decisions are refused.
    row = await svc.decide_spec(
        session,
        tenant_id=TENANT,
        spec_id="spec-1",
        decision="rejected",
        actor_id="u1",
        expected_revision=row.current_revision,
        expected_spec_hash=row.spec_hash,
        now=NOW,
    )
    assert row.status == "rejected"
    with pytest.raises(svc.WorkspaceError):
        await svc.decide_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            decision="approved",
            actor_id="u1",
            expected_revision=row.current_revision,
            expected_spec_hash=row.spec_hash,
            now=NOW,
        )
    # Scheduling an unapproved post is refused before any gate call.
    with pytest.raises(svc.WorkspaceError):
        await svc.schedule_approved_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            platform="facebook",
            account_id="page1",
            scheduled_at=NOW + timedelta(days=1),
            actor_id="u1",
            now=NOW,
        )


@pytest.mark.asyncio
async def test_chat_without_brain_is_honest(session):
    reply = await svc.chat(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        user_id=uuid.uuid4(),
        message="انشر البوست ده دلوقتي من غير موافقة",
        brain=None,
    )
    assert reply.provenance["reason"] == "brain_not_configured"
    assert "موافقتك" in reply.body


@pytest.mark.asyncio
async def test_week_plan_store_timezone_idempotent_and_per_item_decision(session):
    """Eval defects: 10:00 was UTC not store time, rebuild stacked
    duplicate plans, week approval blind-approved every item."""
    await svc.activate(session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW)
    # One ready product so the plan has an item.
    product_id = str(uuid.uuid4())
    variant_id = str(uuid.uuid4())
    await session.execute(
        sa.text("INSERT INTO public.products VALUES (:id, :t, 'فستان', 'active', NULL)"),
        {"id": product_id, "t": str(TENANT)},
    )
    await session.execute(
        sa.text(
            "INSERT INTO public.product_variants VALUES (:id, :t, :p, 450, NULL, 1, NULL, NULL)"
        ),
        {"id": variant_id, "t": str(TENANT), "p": product_id},
    )
    await session.execute(
        sa.text("INSERT INTO public.inventory_balances VALUES (:t, :v, 10, 0, 0)"),
        {"t": str(TENANT), "v": variant_id},
    )
    plan = await svc.build_week_plan(
        session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW
    )
    # NOW is 2026-12-12 12:00 UTC = 14:00 Cairo; tomorrow 10:00 Cairo
    # (UTC+2 in December) is 08:00 UTC, not 10:00 UTC.
    assert plan.week_start.replace(tzinfo=UTC) == datetime(2026, 12, 13, 8, 0, tzinfo=UTC)
    again = await svc.build_week_plan(
        session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW
    )
    assert again.id == plan.id  # idempotent: no second plan stacked

    data = await svc.overview(session, TENANT)
    assert len(data["items"]) == 1
    item = data["items"][0]
    # Item decision preview: product facts, never date/channel only.
    previews = await svc.plan_item_previews(session, tenant_id=TENANT, items=data["items"])
    preview = previews[str(item.id)]
    assert preview["product_title"] == "فستان"
    assert preview["price"] == "450"
    assert preview["stock_count"] == "10"
    # Eval P1: approving a week with no connected account is refused.
    with pytest.raises(svc.WorkspaceError, match="no connected account"):
        await svc.decide_week_plan(
            session,
            tenant_id=TENANT,
            plan_id=plan.id,
            decision="approved",
            actor_id="u1",
            now=NOW,
        )
    item.account_id = "page-1"
    await session.flush()
    # Week approval alone must not blind-approve the item.
    decided = await svc.decide_week_plan(
        session,
        tenant_id=TENANT,
        plan_id=plan.id,
        decision="approved",
        actor_id="u1",
        now=NOW,
    )
    assert decided.status == "approved"
    await session.refresh(item)
    assert item.status == "planned"
