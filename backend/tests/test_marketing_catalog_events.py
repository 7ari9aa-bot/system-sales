"""Brand Marketing catalog events: producers stage, consumer batches.

Two layers, both behind ``marketing_catalog_events_enabled`` (default off):

- Producers (catalog/pricing/inventory services) stage outbox events in the
  mutation's own transaction. Tested with a fake session + captured
  ``add_outbox_event`` calls: the staging decision (flag, real-change-only)
  is what these tests pin; the writer/outbox/relay are covered by their own
  suites and by the consumer tests below using the real writer.
- Consumer (marketing/catalog_event_consumer) dedupes, debounces and batches
  on a real (sqlite) database with the real outbox writer: a 200-product
  import is ONE batch and ONE ``marketing.catalog_batch.ready``.

Postgres-only behaviour (RLS, partial-index race, relay fan-out SQL) is not
exercised here — that needs the CI database.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db import Base
from app.core.events.schemas import DOMAIN_EVENT_TYPES, build_envelope
from app.modules.marketing import catalog_event_consumer as consumer
from app.modules.marketing.catalog_event_models import (
    MarketingCatalogBatch,
    MarketingCatalogBatchEvent,
)

TENANT = uuid.uuid4()


@pytest.fixture
def flag_on(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "marketing_catalog_events_enabled", True)
    return settings


@pytest.fixture
def staged(monkeypatch):
    """Capture add_outbox_event calls instead of writing rows."""
    calls: list[dict] = []

    async def fake_add(session, **kwargs):
        calls.append(kwargs)
        return kwargs

    monkeypatch.setattr("app.core.events.writer.add_outbox_event", fake_add)
    return calls


class _Result:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value

    def scalars(self):
        return self

    def first(self):
        return self._value

    def all(self):
        return [] if self._value is None else [self._value]


class FakeSession:
    """Just enough AsyncSession for the producer services under test."""

    def __init__(self, results=(), get_result=None):
        self._results = list(results)
        self._get_result = get_result
        self.added: list = []

    async def execute(self, stmt, params=None):
        return _Result(self._results.pop(0) if self._results else None)

    async def get(self, model, pk):
        return self._get_result

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()

    async def delete(self, obj):  # pragma: no cover - unused here
        pass

    @asynccontextmanager
    async def begin_nested(self):
        yield


# --------------------------------------------------------------------- flag


def test_flag_defaults_off():
    assert get_settings().marketing_catalog_events_enabled is False


def test_event_types_registered_with_fairness_tier():
    from app.core.fairness import DOMAIN_PRIORITIES

    for event_type in (
        "catalog.product.created",
        "catalog.product.updated",
        "catalog.product.media_added",
        "pricing.price_changed",
        "inventory.stock_changed",
        "offers.started",
        "offers.ended",
        "marketing.catalog_batch.flush",
        "marketing.catalog_batch.ready",
    ):
        assert event_type in DOMAIN_EVENT_TYPES
        assert event_type in DOMAIN_PRIORITIES


# ---------------------------------------------------------------- producers


async def test_create_product_stages_created_only_when_flag_on(flag_on, staged, monkeypatch):
    from app.modules.catalog.services.products import ProductServiceMixin
    from app.modules.settings import service as settings_service

    class _Settings:
        def __init__(self, session, tenant_id):
            pass

        async def value(self, key):
            return None

    monkeypatch.setattr(settings_service, "SettingsService", _Settings)
    session = FakeSession(results=[None])  # no slug duplicate
    product = await ProductServiceMixin.create_product(
        session, TENANT, title="قميص", slug="shirt-1"
    )
    assert [c["event_type"] for c in staged] == ["catalog.product.created"]
    assert staged[0]["aggregate_id"] == product.id
    assert staged[0]["payload"]["slug"] == "shirt-1"


async def test_create_product_stages_nothing_when_flag_off(staged, monkeypatch):
    from app.modules.catalog.services.products import ProductServiceMixin
    from app.modules.settings import service as settings_service

    class _Settings:
        def __init__(self, session, tenant_id):
            pass

        async def value(self, key):
            return None

    monkeypatch.setattr(settings_service, "SettingsService", _Settings)
    assert get_settings().marketing_catalog_events_enabled is False
    await ProductServiceMixin.create_product(
        FakeSession(results=[None]), TENANT, title="قميص", slug="shirt-2"
    )
    assert staged == []


async def test_update_product_noop_stages_nothing_real_change_stages(flag_on, staged):
    from app.modules.catalog.models import Product
    from app.modules.catalog.services.products import ProductServiceMixin

    product = Product(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        title="قميص",
        slug="s1",
        status="draft",
        attributes={},
    )
    # No-op PATCH: same title re-sent.
    await ProductServiceMixin.update_product(
        FakeSession(results=[product]), TENANT, product.id, title="قميص"
    )
    assert staged == []
    # Real change: status flip.
    await ProductServiceMixin.update_product(
        FakeSession(results=[product]), TENANT, product.id, status="active"
    )
    assert [c["event_type"] for c in staged] == ["catalog.product.updated"]
    assert staged[0]["payload"]["changed_fields"] == ["status"]
    assert staged[0]["payload"]["previous_status"] == "draft"


async def test_add_image_stages_media_added(flag_on, staged):
    from app.modules.catalog.models import Product
    from app.modules.catalog.services.taxonomy import TaxonomyServiceMixin

    product = Product(id=uuid.uuid4(), tenant_id=TENANT, title="t", slug="s", attributes={})
    session = FakeSession(results=[product, 0, None])  # product, count, max position
    image = await TaxonomyServiceMixin.add_image(
        session, TENANT, product.id, url="s3://bucket/a.jpg"
    )
    assert [c["event_type"] for c in staged] == ["catalog.product.media_added"]
    assert staged[0]["payload"]["image_id"] == str(image.id)


async def test_update_variant_price_change_stages_price_changed(flag_on, staged, monkeypatch):
    from app.modules.catalog.models import ProductVariant
    from app.modules.catalog.services.variants import VariantServiceMixin

    async def no_sync(*args, **kwargs):
        return None

    from app.modules.catalog.services import CatalogService

    monkeypatch.setattr(CatalogService, "_sync_variant_option_links", staticmethod(no_sync))
    variant = ProductVariant(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        product_id=uuid.uuid4(),
        price=Decimal("100"),
        option_values={},
    )
    await VariantServiceMixin.update_variant(
        FakeSession(results=[variant]), TENANT, variant.id, price=Decimal("100")
    )
    assert staged == []  # same price: no event
    await VariantServiceMixin.update_variant(
        FakeSession(results=[variant]), TENANT, variant.id, price=Decimal("80")
    )
    assert [c["event_type"] for c in staged] == ["pricing.price_changed"]
    assert staged[0]["payload"]["old_price"] == Decimal("100")
    assert staged[0]["payload"]["new_price"] == Decimal("80")


async def test_set_variant_price_tier_stages(flag_on, staged, monkeypatch):
    from app.modules.catalog.models import ProductVariant
    from app.modules.catalog.services.variants import VariantServiceMixin

    async def fake_currency(session, tenant_id):
        return "EGP"

    monkeypatch.setattr("app.core.tenancy.resolve_tenant_currency", fake_currency)
    variant = ProductVariant(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        product_id=uuid.uuid4(),
        price=Decimal("100"),
        option_values={},
    )
    # get_variant, then no existing tier row.
    await VariantServiceMixin.set_variant_price(
        FakeSession(results=[variant, None]), TENANT, variant.id, Decimal("90")
    )
    assert [c["event_type"] for c in staged] == ["pricing.price_changed"]
    assert staged[0]["payload"]["source"] == "price_tier"
    assert staged[0]["payload"]["old_price"] is None


async def test_price_list_item_stages_price_changed(flag_on, staged):
    from app.modules.pricing.models import PriceList
    from app.modules.pricing.service import PricingService

    price_list = PriceList(id=uuid.uuid4(), tenant_id=TENANT, name="جملة", code="WHOLESALE")
    variant_id, product_id = uuid.uuid4(), uuid.uuid4()
    # list_items query -> no row; product lookup SQL -> product_id
    session = FakeSession(results=[None, product_id], get_result=price_list)
    service = PricingService(session, TENANT)
    await service.set_item(list_id=price_list.id, variant_id=variant_id, unit_price="75")
    assert [c["event_type"] for c in staged] == ["pricing.price_changed"]
    assert staged[0]["payload"]["source"] == "price_list"
    assert staged[0]["payload"]["product_id"] == str(product_id)


async def test_offer_lifecycle_events(flag_on, staged):
    from datetime import date
    from datetime import timedelta as td

    from app.modules.pricing.service import PricingService

    # Live on create -> offers.started
    service = PricingService(FakeSession(), TENANT)
    rule = await service.create_discount_rule(name="خصم", kind="percent", value="10")
    assert [c["event_type"] for c in staged] == ["offers.started"]
    assert staged[0]["payload"]["trigger"] == "created"

    # Future window: created but not live -> nothing.
    staged.clear()
    future = PricingService(FakeSession(), TENANT)
    await future.create_discount_rule(
        name="قادم", kind="percent", value="10", starts_on=date.today() + td(days=7)
    )
    assert staged == []

    # Archiving a live offer -> offers.ended; re-activating -> started again.
    rule.status = "active"
    archiver = PricingService(FakeSession(get_result=rule), TENANT)
    await archiver.set_rule_status(rule.id, "archived")
    assert [c["event_type"] for c in staged] == ["offers.ended"]
    staged.clear()
    activator = PricingService(FakeSession(get_result=rule), TENANT)
    await activator.set_rule_status(rule.id, "active")
    assert [c["event_type"] for c in staged] == ["offers.started"]
    assert staged[0]["payload"]["trigger"] == "activated"


async def test_stock_movement_append_stages_stock_changed(flag_on, staged):
    from app.modules.inventory.services.movements import MovementServiceMixin

    variant_id, warehouse_id, product_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    session = FakeSession(results=[product_id])  # product lookup SQL
    await MovementServiceMixin._append(
        session,
        TENANT,
        variant_id,
        warehouse_id,
        direction="in",
        quantity=50,
        reason="purchase",
        balance_after=50,
    )
    assert [c["event_type"] for c in staged] == ["inventory.stock_changed"]
    assert staged[0]["payload"]["balance_after"] == 50
    assert staged[0]["payload"]["product_id"] == str(product_id)


async def test_stock_movement_stages_nothing_when_flag_off(staged):
    from app.modules.inventory.services.movements import MovementServiceMixin

    assert get_settings().marketing_catalog_events_enabled is False
    await MovementServiceMixin._append(
        FakeSession(),
        TENANT,
        uuid.uuid4(),
        uuid.uuid4(),
        direction="out",
        quantity=1,
        reason="sale",
        balance_after=9,
    )
    assert staged == []


# ----------------------------------------------------------------- consumer


@pytest.fixture
async def db():
    for name in ("tenants", "workspaces", "locations"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    MarketingCatalogBatch.__table__,
                    MarketingCatalogBatchEvent.__table__,
                ],
            )
        )
        # outbox_events DDL by hand: the ORM type is JSONB (Postgres), the
        # writer's inserts are dialect-plain and work against JSON columns.
        await conn.execute(
            sa.text(
                "CREATE TABLE outbox_events ("
                "id CHAR(32) PRIMARY KEY, aggregate_type VARCHAR(63), "
                "aggregate_id CHAR(32), stream VARCHAR(127), payload JSON, "
                "meta JSON, status VARCHAR(15), attempts INTEGER, "
                "last_error TEXT, not_before DATETIME, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "published_at DATETIME)"
            )
        )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


def _envelope(event_type="catalog.product.created", product_id=None, outbox_id=None, **kw):
    product_id = product_id or uuid.uuid4()
    envelope = build_envelope(
        event_type,
        tenant_id=kw.pop("tenant_id", TENANT),
        workspace_id=kw.pop("workspace_id", None),
        aggregate_type="product",
        aggregate_id=product_id,
        payload={"product_id": str(product_id), **kw.pop("payload", {})},
        producer="catalog",
    )
    envelope.meta["outbox_id"] = str(outbox_id or uuid.uuid4())
    return envelope


async def _outbox_types(session) -> list[str]:
    rows = (
        (await session.execute(sa.text("SELECT payload FROM outbox_events ORDER BY rowid")))
        .scalars()
        .all()
    )
    import json

    return [
        json.loads(row)["event_type"] if isinstance(row, str) else row["event_type"] for row in rows
    ]


async def test_import_of_200_products_is_one_batch_one_ready(db, flag_on):
    now = datetime.now(UTC)
    async with db() as session:
        async with session.begin():
            for i in range(200):
                outcome = await consumer.ingest_catalog_event(
                    session, _envelope(), now=now + timedelta(seconds=i)
                )
                assert outcome == "batched"
    async with db() as session:
        batches = (await session.execute(sa.select(MarketingCatalogBatch))).scalars().all()
        assert len(batches) == 1
        assert batches[0].event_count == 200
        assert batches[0].status == "collecting"
        # Exactly one flush trigger staged for the whole burst.
        assert await _outbox_types(session) == ["marketing.catalog_batch.flush"]
        batch_id = batches[0].id

    # Flush before the quiet window ends: deferred, re-staged, not ready.
    async with db() as session:
        async with session.begin():
            outcome = await consumer.flush_catalog_batch(
                session, TENANT, batch_id, now=now + timedelta(seconds=200)
            )
            assert outcome == "deferred"
    # After quiet: ready, exactly one ready event with the full summary.
    async with db() as session:
        async with session.begin():
            outcome = await consumer.flush_catalog_batch(
                session, TENANT, batch_id, now=now + timedelta(seconds=400)
            )
            assert outcome == "ready"
    async with db() as session:
        batch = await session.get(MarketingCatalogBatch, batch_id)
        assert batch.status == "ready"
        assert batch.summary["event_count"] == 200
        assert batch.summary["counts_by_type"] == {"catalog.product.created": 200}
        assert len(batch.summary["product_ids"]) == 200
        types = await _outbox_types(session)
        assert types.count("marketing.catalog_batch.ready") == 1
    # A stale second flush trigger is a no-op, never a second initiative.
    async with db() as session:
        async with session.begin():
            assert (
                await consumer.flush_catalog_batch(
                    session, TENANT, batch_id, now=now + timedelta(seconds=500)
                )
                == "gone"
            )


async def test_redelivery_is_deduped_even_after_flush(db, flag_on):
    now = datetime.now(UTC)
    envelope = _envelope()
    async with db() as session:
        async with session.begin():
            assert await consumer.ingest_catalog_event(session, envelope, now=now) == "batched"
            assert await consumer.ingest_catalog_event(session, envelope, now=now) == "duplicate"
    async with db() as session:
        batches = (await session.execute(sa.select(MarketingCatalogBatch))).scalars().all()
        assert len(batches) == 1 and batches[0].event_count == 1
        batch_id = batches[0].id
    async with db() as session:
        async with session.begin():
            await consumer.flush_catalog_batch(
                session, TENANT, batch_id, now=now + timedelta(seconds=1000)
            )
    # Same outbox id redelivered after the batch flushed: still duplicate,
    # and it must not open a new window.
    async with db() as session:
        async with session.begin():
            outcome = await consumer.ingest_catalog_event(
                session, envelope, now=now + timedelta(seconds=1100)
            )
            assert outcome == "duplicate"
    async with db() as session:
        batches = (await session.execute(sa.select(MarketingCatalogBatch))).scalars().all()
        assert len(batches) == 1


async def test_mixed_burst_summary_and_tenant_workspace_isolation(db, flag_on):
    now = datetime.now(UTC)
    workspace = uuid.uuid4()
    other_tenant = uuid.uuid4()
    async with db() as session:
        async with session.begin():
            await consumer.ingest_catalog_event(session, _envelope(), now=now)
            await consumer.ingest_catalog_event(
                session,
                _envelope(
                    "pricing.price_changed",
                    payload={"variant_id": str(uuid.uuid4()), "new_price": Decimal("80")},
                ),
                now=now,
            )
            await consumer.ingest_catalog_event(session, _envelope(workspace_id=workspace), now=now)
            await consumer.ingest_catalog_event(session, _envelope(tenant_id=other_tenant), now=now)
            # Non-catalog types are ignored, not batched.
            ignored = build_envelope(
                "order.created",
                tenant_id=TENANT,
                aggregate_type="order",
                aggregate_id=uuid.uuid4(),
                payload={},
            )
            assert await consumer.ingest_catalog_event(session, ignored, now=now) == "ignored"
    async with db() as session:
        batches = (await session.execute(sa.select(MarketingCatalogBatch))).scalars().all()
        assert len(batches) == 3  # tenant-wide, workspace, other tenant
        main = [b for b in batches if b.tenant_id == TENANT and b.workspace_id is None]
        assert len(main) == 1 and main[0].event_count == 2
        events = (
            (
                await session.execute(
                    sa.select(MarketingCatalogBatchEvent).where(
                        MarketingCatalogBatchEvent.batch_id == main[0].id
                    )
                )
            )
            .scalars()
            .all()
        )
        price_event = [e for e in events if e.event_type == "pricing.price_changed"][0]
        # Decimal money survives as its exact string, never a float.
        assert price_event.payload["new_price"] == "80"


async def test_max_window_caps_a_never_quiet_shop(db, flag_on, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "marketing_catalog_batch_quiet_seconds", 120)
    monkeypatch.setattr(settings, "marketing_catalog_batch_max_seconds", 300)
    now = datetime.now(UTC)
    async with db() as session:
        async with session.begin():
            # Events every 60s: never quiet for 120s, window must still cap.
            for i in range(6):
                await consumer.ingest_catalog_event(
                    session, _envelope(), now=now + timedelta(seconds=60 * i)
                )
    async with db() as session:
        batches = (
            (
                await session.execute(
                    sa.select(MarketingCatalogBatch).order_by(MarketingCatalogBatch.created_at)
                )
            )
            .scalars()
            .all()
        )
        # The t=300 event lands exactly at the cap: the first window
        # finalizes (5 events, never quiet) and a new window opens.
        assert [b.status for b in batches] == ["ready", "collecting"]
        assert batches[0].event_count == 5
        assert batches[0].summary["event_count"] == 5


async def test_overdue_window_finalizes_inline_on_next_event(db, flag_on):
    now = datetime.now(UTC)
    async with db() as session:
        async with session.begin():
            await consumer.ingest_catalog_event(session, _envelope(), now=now)
    # Flush trigger lost; next event arrives long after flush_after.
    async with db() as session:
        async with session.begin():
            outcome = await consumer.ingest_catalog_event(
                session, _envelope(), now=now + timedelta(hours=2)
            )
            assert outcome == "batched"
    async with db() as session:
        batches = (
            (
                await session.execute(
                    sa.select(MarketingCatalogBatch).order_by(MarketingCatalogBatch.created_at)
                )
            )
            .scalars()
            .all()
        )
        assert [b.status for b in batches] == ["ready", "collecting"]
        types = await _outbox_types(session)
        assert types.count("marketing.catalog_batch.ready") == 1


async def test_worker_acks_and_skips_when_flag_off():
    from app.workers.marketing_catalog_worker import MarketingCatalogWorker

    assert get_settings().marketing_catalog_events_enabled is False
    worker = MarketingCatalogWorker.__new__(MarketingCatalogWorker)
    # No DB/bus touched: handle returns before any session is opened.
    await worker.handle(object())  # type: ignore[arg-type]
