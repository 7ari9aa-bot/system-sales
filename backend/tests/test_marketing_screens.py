"""Brand Marketing screens + eval fixes: library, brand brain,
insights, accounts/grants/autonomy, approval preview, plan refusals.

Sqlite with screens+studio+workspace tables and raw public read-model
tables, same pattern as test_marketing_workspace.
"""

from __future__ import annotations

import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.modules.marketing import chat_control as cc
from app.modules.marketing import screens_service as screens
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.publishing.models import MarketingPublishRecord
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
    ProductLayer,
    Provenance,
    Target,
    TemplateRef,
    TextLayer,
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
PRODUCT = uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
IMAGE = uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
SHA = "a" * 64


def test_migration_1213_chain_rls_manifest():
    migration = (_BACKEND / "migrations/versions/fe2026121213_marketing_screens.py").read_text()
    assert 'revision: str = "fe2026121213"' in migration
    assert 'down_revision: str | None = "fe2026121212"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    offboarding = (_BACKEND / "app/modules/identity/services/offboarding.py").read_text()
    for table in (
        "marketing_library_assets",
        "marketing_brand_constitutions",
        "marketing_feedback_events",
        "marketing_experiments",
        "marketing_cost_events",
        "marketing_assistant_grants",
    ):
        assert f'("public.{table}", "delete")' in offboarding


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
            "CREATE TABLE public.product_variants (id TEXT, tenant_id TEXT, "
            "product_id TEXT, price NUMERIC, compare_at_price NUMERIC, is_active INT, "
            "title TEXT, option_values JSON)",
            "CREATE TABLE public.inventory_balances (tenant_id TEXT, variant_id TEXT, "
            "on_hand INT, quarantined INT, reserved INT)",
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


async def _seed_product(session):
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
            "INSERT INTO public.product_variants VALUES ('v1', :t, :p, 450, 600, 1, NULL, NULL)"
        ),
        {"t": str(TENANT), "p": str(PRODUCT)},
    )
    await session.execute(
        sa.text("INSERT INTO public.inventory_balances VALUES (:t, 'v1', 35, 0, 0)"),
        {"t": str(TENANT)},
    )
    await session.execute(
        sa.text(
            "INSERT INTO public.marketing_media_metadata VALUES "
            "('m1', :t, :i, :p, 'ok', 'good', 1080, 1350, :sha, '[]')"
        ),
        {"t": str(TENANT), "i": str(IMAGE), "p": str(PRODUCT), "sha": SHA},
    )
    await session.flush()


def _spec():
    return ContentSpec(
        spec_id="spec-1",
        intent=Intent(goal="sell_product", product_id=str(PRODUCT), audience="نساء", angle="صيفي"),
        template=TemplateRef(template_id="t1", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            ProductLayer(
                layer_id="p", z=1, product_id=str(PRODUCT), image_id=str(IMAGE), image_sha256=SHA
            ),
            TextLayer(layer_id="h", z=2, copy_key="headline", role="headline"),
        ),
        copy={"headline": "فستان صيفي", "body": "قطن خفيف", "cta": "اطلبي دلوقتي"},
        caption_copy_keys=("headline", "body", "cta"),
        facts_bindings=(FactBinding(fact_key="price"),),
        targets=(Target(channel="facebook", format="post_square", width=1080, height=1080),),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance(
            authored_by="assistant:brain",
            authored_at=NOW,
            source="assistant",
            backdrop_generated=True,
        ),
    )


@pytest.mark.asyncio
async def test_library_originals_templates_and_registered_rights(session):
    await _seed_product(session)
    store = StudioStore(session)
    spec = _spec()
    revision = make_revision(spec, author="u1", created_at=NOW, parent=None, parent_spec=None)
    await store.save_new_spec(tenant_id=TENANT, workspace_id=None, spec=spec, revision=revision)
    asset = await screens.register_asset(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_id="u1",
        kind="generated",
        title="خلفية كافيه",
        storage_ref="s3://bg/1.png",
    )
    assert asset["check_status"] == "unchecked"  # registration != measurement
    assert asset["rights_status"] == "unknown"
    updated = await screens.update_asset_rights(
        session,
        tenant_id=TENANT,
        actor_id="u1",
        asset_id=uuid.UUID(asset["id"]),
        rights_status="owned",
    )
    assert updated["rights_status"] == "owned"
    data = await screens.library(session, TENANT)
    original = next(a for a in data["assets"] if a["kind"] == "original")
    assert original["check_status"] == "ok" and original["usage_count"] == 1
    assert data["templates"][0]["title"] == "t1"
    assert data["counts"]["generated"] == 1


@pytest.mark.asyncio
async def test_brand_brain_versions_inferred_golden_feedback(session):
    v1 = await screens.save_constitution(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_id="u1",
        entries=[
            {"layer": "constitution", "text": "ما نعلنش خصم وهمي"},
            {"layer": "voice", "text": "نبرة مرحة", "source": "inferred", "id": "inf-1"},
        ],
    )
    assert v1["version"] == 1
    brain = await screens.brand_brain(session, TENANT)
    assert [e["id"] for e in brain["unconfirmed_inferred"]] == ["inf-1"]
    v2 = await screens.confirm_inferred(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_id="u1",
        entry_id="inf-1",
        accept=True,
    )
    assert v2["version"] == 2
    assert all(e["confirmed"] for e in v2["layers"])
    v3 = await screens.add_golden_case(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_id="u1",
        title="فستان 450",
        expected="السعر 450 والألوان منفصلة",
    )
    assert v3["golden_set"][0]["title"] == "فستان 450"
    brain = await screens.brand_brain(session, TENANT)
    assert [v["status"] for v in brain["versions"]] == [
        "active",
        "superseded",
        "superseded",
    ]


@pytest.mark.asyncio
async def test_insights_honest_cost_trust_and_experiments(session):
    data = await screens.insights(session, TENANT)
    assert data["empty"] is True
    assert data["cost"]["cost_per_accepted_post_usd"] is None
    assert data["cost"]["note"]  # honest absence, no invented number
    exp = await screens.create_experiment(
        session,
        tenant_id=TENANT,
        workspace_id=None,
        actor_id="u1",
        name="عنوان قصير",
        hypothesis="العنوان القصير يبيع أكتر",
        metric="طلبات",
    )
    with pytest.raises(screens.ScreensError):
        await screens.update_experiment(
            session,
            tenant_id=TENANT,
            actor_id="u1",
            experiment_id=uuid.UUID(exp["id"]),
            status="done",
        )
    await screens.record_cost_event(
        session,
        tenant_id=TENANT,
        role="brain",
        model_id="m",
        cost_usd=Decimal("0.20"),
        price_verification="official",
    )
    await screens.record_cost_event(
        session,
        tenant_id=TENANT,
        role="product_cutout",
        model_id=None,
        cost_usd=None,
    )
    data = await screens.insights(session, TENANT)
    assert data["cost"]["unpriced_calls"] == 1
    assert data["cost"]["cost_per_accepted_post_usd"] is None  # 0 accepted


@pytest.mark.asyncio
async def test_accounts_grants_revoked_and_autonomy_step_up(session):
    await svc.activate(session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW)
    data = await screens.accounts(session, TENANT)
    assert data["autonomy"]["code"] == "A0"
    assert all(not c["connected"] for c in data["channels"])
    with pytest.raises(screens.ScreensError):
        await screens.set_grant(
            session,
            tenant_id=TENANT,
            actor_id="u1",
            capability="approve",
            granted=True,
        )
    await screens.set_grant(
        session,
        tenant_id=TENANT,
        actor_id="u1",
        capability="pause",
        granted=False,
    )
    # Revoked grant refuses the assistant and logs with its identity.
    with pytest.raises(cc.ChatControlError):
        await cc.assistant_action(
            session,
            tenant_id=TENANT,
            actor_id="assistant-1",
            action="pause",
        )
    trust = (await screens.insights(session, TENANT))["trust_ledger"]
    assert any(t["actor_kind"] == "assistant" and not t["allowed"] for t in trust)
    with pytest.raises(screens.ScreensError):
        await screens.set_autonomy(
            session,
            tenant_id=TENANT,
            actor_id="u1",
            level=2,
            step_up_confirmed=True,
        )  # one step only
    with pytest.raises(screens.ScreensError):
        await screens.set_autonomy(
            session,
            tenant_id=TENANT,
            actor_id="u1",
            level=1,
            step_up_confirmed=False,
        )  # step-up required
    upgraded = await screens.set_autonomy(
        session,
        tenant_id=TENANT,
        actor_id="u1",
        level=1,
        step_up_confirmed=True,
    )
    assert upgraded["code"] == "A1"
    # Assistant can never upgrade autonomy.
    with pytest.raises(cc.ChatControlError):
        await cc.assistant_action(
            session,
            tenant_id=TENANT,
            actor_id="assistant-1",
            action="upgrade_autonomy",
        )


@pytest.mark.asyncio
async def test_approval_preview_full_and_decision_feedback(session):
    await _seed_product(session)
    store = StudioStore(session)
    spec = _spec()
    revision = make_revision(spec, author="u1", created_at=NOW, parent=None, parent_spec=None)
    row = await store.save_new_spec(
        tenant_id=TENANT, workspace_id=None, spec=spec, revision=revision
    )
    preview = await screens.approval_preview(session, tenant_id=TENANT, spec_row=row, now=NOW)
    assert preview["price"] == "450"
    assert preview["stock_count"] == "35"
    assert preview["cta"] == "اطلبي دلوقتي"
    assert preview["caption"] == "فستان صيفي\nقطن خفيف\nاطلبي دلوقتي"
    assert "account" in preview["missing"] and "image" in preview["missing"]
    # changes_requested without a reason is refused; with one it lands
    # in the Feedback Ledger with merchant identity.
    with pytest.raises(svc.WorkspaceError, match="reason"):
        await svc.decide_spec(
            session,
            tenant_id=TENANT,
            spec_id="spec-1",
            decision="changes_requested",
            actor_id="u1",
            expected_revision=row.current_revision,
            expected_spec_hash=row.spec_hash,
            now=NOW,
        )
    await svc.decide_spec(
        session,
        tenant_id=TENANT,
        spec_id="spec-1",
        decision="changes_requested",
        actor_id="u1",
        reason="العنوان طويل",
        expected_revision=row.current_revision,
        expected_spec_hash=row.spec_hash,
        now=NOW,
    )
    brain = await screens.brand_brain(session, TENANT)
    entry = brain["feedback_ledger"][0]
    assert entry["kind"] == "changes_requested"
    assert entry["reason"] == "العنوان طويل"
    assert entry["actor_kind"] == "merchant"


@pytest.mark.asyncio
async def test_readiness_updates_after_product_and_page(session):
    await svc.activate(session, tenant_id=TENANT, workspace_id=None, actor_id="u1", now=NOW)
    data = await svc.overview(session, TENANT)
    assert data["readiness"]["empty_catalog"] is True
    assert data["readiness"]["no_page_connected"] is True
    await _seed_product(session)
    await session.execute(
        sa.text(
            "INSERT INTO public.integrations VALUES "
            "(:t, 'facebook', 'channel', 'connected', "
            "'{\"account_id\": \"page-1\"}', '{}')"
        ),
        {"t": str(TENANT)},
    )
    await session.flush()
    data = await svc.overview(session, TENANT)
    assert data["readiness"]["empty_catalog"] is False
    assert data["readiness"]["no_page_connected"] is False
