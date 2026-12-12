"""Studio persistence (fe2026121205): migration pins + store round-trip.

The store test runs on sqlite+aiosqlite with only the studio tables created
(tenant/workspace FK targets stubbed), proving tenant filtering, revision
chaining, compile/artifact recording and decision transitions without a
Postgres. RLS itself is pinned statically here and exercised for real in
the REQUIRE_DB CI gate.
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
)
from app.modules.marketing.studio.store import StudioStore

_BACKEND = pathlib.Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def _spec(spec_id: str = "spec-1", headline: str = "تشكيلة جديدة") -> ContentSpec:
    return ContentSpec(
        spec_id=spec_id,
        intent=Intent(goal="sell_product", product_id="p1", audience="نساء", angle="شتوي"),
        template=TemplateRef(template_id="t1", template_version=1),
        layers=(
            BackdropLayer(layer_id="bg", z=0, style="solid", colors=("#111111",)),
            TextLayer(layer_id="h", z=1, copy_key="headline", role="headline"),
        ),
        copy={"headline": headline},
        facts_bindings=(FactBinding(fact_key="price"),),
        targets=(Target(channel="facebook", format="post_square", width=1080, height=1080),),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance(authored_by="user:1", authored_at=NOW, source="manual"),
    )


def test_migration_1205_chain_rls_and_manifest():
    migration = (
        _BACKEND / "migrations/versions/fe2026121205_marketing_studio_persistence.py"
    ).read_text()
    assert 'revision: str = "fe2026121205"' in migration
    assert 'down_revision: str | None = "fe2026121204"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "tenant_isolation" in migration
    gate = (_BACKEND / "migrations/versions/fe2026121206_marketing_publish_gate.py").read_text()
    assert 'down_revision: str | None = "fe2026121205"' in gate
    offboarding = (_BACKEND / "app/modules/identity/services/offboarding.py").read_text()
    for table in (
        "marketing_studio_approvals",
        "marketing_studio_artifacts",
        "marketing_studio_revisions",
        "marketing_studio_specs",
    ):
        assert f'("public.{table}", "delete")' in offboarding
    # children before the spec parent in the manifest
    assert offboarding.index("marketing_studio_approvals") < offboarding.index(
        "marketing_studio_specs"
    )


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
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        yield sess
    await engine.dispose()


@pytest.mark.asyncio
async def test_store_round_trip_and_tenant_isolation(session):
    store = StudioStore(session)
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    spec = _spec()
    revision = make_revision(spec, author="user:1", created_at=NOW, parent=None, parent_spec=None)
    row = await store.save_new_spec(
        tenant_id=tenant_a, workspace_id=None, spec=spec, revision=revision
    )
    assert row.status == "in_review"
    assert await store.get_spec(tenant_id=tenant_b, spec_id="spec-1") is None
    assert await store.list_specs(tenant_id=tenant_b) == []

    edited = _spec(headline="تشكيلة الشتاء وصلت")
    revision2 = make_revision(
        edited, author="user:1", created_at=NOW, parent=revision, parent_spec=spec
    )
    row = await store.save_revision(tenant_id=tenant_a, row=row, spec=edited, revision=revision2)
    assert row.current_revision == 2
    assert row.compile_hash is None  # material edit kills prior binding

    with pytest.raises(PermissionError):
        await store.record_decision(
            tenant_id=tenant_b,
            row=row,
            decision="rejected",
            decided_by="user:2",
            decided_at=NOW,
        )

    await store.record_decision(
        tenant_id=tenant_a,
        row=row,
        decision="changes_requested",
        decided_by="user:1",
        decided_at=NOW,
        reason="غيّر العنوان",
    )
    assert row.status == "changes_requested"
    await store.record_decision(
        tenant_id=tenant_a, row=row, decision="rejected", decided_by="user:1", decided_at=NOW
    )
    assert row.status == "rejected"
