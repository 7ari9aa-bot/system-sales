"""Instagram carousel/story + deep automatic-event opportunities.

Covers: platform format specs (limits), Spec/Compiler carousel slide
order + story no-caption + author-order caption (preview == scheduled),
Publish Gate carousel/story through a fake adapter (no platform call),
adapter routing to the existing gateway client, opportunity
coalescing/readiness/weekly-cap/inventory, approval invalidation, and
the consumer end-to-end on sqlite (bulk import, price change,
stock-out). Postgres RLS / live Meta behaviour is NOT exercised here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.core.events.schemas import build_envelope
from app.modules.marketing import catalog_event_consumer as consumer
from app.modules.marketing.catalog_event_models import (
    MarketingCatalogBatch,
    MarketingCatalogBatchEvent,
)
from app.modules.marketing.opportunities import (
    apply_readiness,
    classify_batch,
    invalidation_signals,
    plan_weekly_selection,
)
from app.modules.marketing.publishing.adapters import InstagramPublishAdapter
from app.modules.marketing.publishing.contracts import (
    AccountSnapshot,
    CurrentState,
    FactSnapshot,
    ProviderOutcomeUnknown,
    ProviderPost,
    ProviderReceipt,
    PublishIntent,
    approval_hash,
)
from app.modules.marketing.publishing.effects import InMemoryEffectRecorder
from app.modules.marketing.publishing.flags import PublishGateMode
from app.modules.marketing.publishing.gate import PublishGate
from app.modules.marketing.publishing.platform_specs import validate_format
from app.modules.marketing.publishing.states import PublishStatus
from app.modules.marketing.publishing.store import InMemoryPublishStore
from app.modules.marketing.studio.compiler import compile_spec
from app.modules.marketing.studio.facts import FactsSnapshot, FactValue
from app.modules.marketing.studio.spec import (
    CarouselSlide,
    ContentSpec,
    FactBinding,
    Intent,
    ProductLayer,
    Provenance,
    SpecError,
    Target,
    TemplateRef,
    TextLayer,
    from_canonical,
    to_canonical,
)

TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
PIN = "a" * 64


# ---------------------------------------------------------- platform specs
def test_platform_limits():
    base = dict(platform="instagram", caption="كابشن", media_urls=("https://x/1.jpg",))
    assert validate_format(media_format="feed", **base) == ()
    assert "too_few_media" in validate_format(media_format="carousel", **base)
    assert "too_many_media" in validate_format(
        media_format="carousel",
        platform="instagram",
        caption="c",
        media_urls=tuple(f"https://x/{i}.jpg" for i in range(11)),
    )
    assert "caption_not_supported" in validate_format(media_format="story", **base)
    assert (
        validate_format(
            media_format="story", platform="instagram", caption="", media_urls=("https://x/1.jpg",)
        )
        == ()
    )
    assert "caption_too_long" in validate_format(
        media_format="feed",
        platform="instagram",
        caption="x" * 2201,
        media_urls=("https://x/1.jpg",),
    )
    assert "too_many_hashtags" in validate_format(
        media_format="feed",
        platform="instagram",
        caption=" ".join(f"#h{i}" for i in range(31)),
        media_urls=("https://x/1.jpg",),
    )
    assert "too_many_mentions" in validate_format(
        media_format="feed",
        platform="instagram",
        caption=" ".join(f"@u{i}" for i in range(21)),
        media_urls=("https://x/1.jpg",),
    )
    assert "aspect_too_tall" in validate_format(
        media_format="feed", width=1080, height=1920, **base
    )
    assert "duplicate_media" in validate_format(
        media_format="carousel",
        platform="instagram",
        caption="c",
        media_urls=("https://x/1.jpg", "https://x/1.jpg"),
    )
    assert validate_format(
        media_format="carousel",
        platform="facebook",
        caption="c",
        media_urls=("https://x/1.jpg", "https://x/2.jpg"),
    ) == ("unsupported_format:facebook/carousel",)


# ------------------------------------------------------------- spec/compiler
class _Provider:
    def fetch(self, *, tenant_id, product_id, fact_keys):
        values = {
            "price": FactValue("price", Decimal("450"), NOW, "variants:1"),
            "currency": FactValue("currency", "EGP", NOW, "tenant"),
            "product_title": FactValue("product_title", "فستان", NOW, "products:1"),
        }
        return FactsSnapshot(tenant_id, product_id, {k: values[k] for k in fact_keys})


def _spec(media_format="carousel", slides=3, caption_keys=("z_headline", "a_price")):
    return ContentSpec(
        spec_id="spec-1",
        intent=Intent("sell_product", "prod-1", "نساء", "زاوية"),
        template=TemplateRef("tpl", 1),
        layers=(
            ProductLayer("p1", 1, "prod-1", "img-1", PIN),
            TextLayer("t1", 2, "z_headline", "headline"),
        ),
        copy={"z_headline": "{product_title} جديد", "a_price": "بسعر {price} {currency}"},
        facts_bindings=(
            FactBinding("product_title"),
            FactBinding("price"),
            FactBinding("currency"),
        ),
        targets=(
            Target(
                channel="instagram",
                format="post_portrait",
                width=1080,
                height=1350,
                media_format=media_format,
            ),
        ),
        valid_until=NOW + timedelta(days=7),
        provenance=Provenance("u1", NOW, "manual"),
        slides=tuple(
            CarouselSlide(f"s{i}", "prod-1", f"img-{i}", chr(97 + i) * 64) for i in range(slides)
        ),
        caption_copy_keys=caption_keys,
    )


def test_carousel_compile_preserves_slide_and_caption_order():
    compiled = compile_spec(_spec(), tenant_id=str(TENANT), provider=_Provider(), now=NOW)
    target = compiled.targets[0]
    assert target.media_format == "carousel"
    assert [s.slide_id for s in target.slides] == ["s0", "s1", "s2"]
    assert [s.position for s in target.slides] == [0, 1, 2]
    # Author order, NOT sorted keys (a_price would sort first).
    assert target.caption == "فستان جديد\nبسعر 450 جنيه"
    # Round-trip through canonical storage keeps order + format.
    restored = from_canonical(to_canonical(_spec()))
    assert restored.targets[0].media_format == "carousel"
    assert [s.slide_id for s in restored.slides] == ["s0", "s1", "s2"]
    assert restored.caption_copy_keys == ("z_headline", "a_price")


def test_carousel_slide_count_and_duplicates_refused():
    with pytest.raises(SpecError):
        _spec(slides=1).validate()
    with pytest.raises(SpecError):
        _spec(slides=11).validate()
    spec = _spec(slides=2)
    dup = ContentSpec(**{**spec.__dict__, "slides": (spec.slides[0], spec.slides[0])})
    with pytest.raises(SpecError):
        dup.validate()


def test_story_compile_has_no_caption_and_needs_9x16():
    spec = _spec(media_format="story", slides=0)
    spec = ContentSpec(
        **{
            **spec.__dict__,
            "targets": (
                Target(
                    channel="instagram",
                    format="story",
                    width=1080,
                    height=1920,
                    media_format="story",
                ),
            ),
        }
    )
    compiled = compile_spec(spec, tenant_id=str(TENANT), provider=_Provider(), now=NOW)
    assert compiled.targets[0].caption == ""
    bad = ContentSpec(
        **{
            **spec.__dict__,
            "targets": (
                Target(
                    channel="instagram",
                    format="story",
                    width=1080,
                    height=1080,
                    media_format="story",
                ),
            ),
        }
    )
    with pytest.raises(SpecError):
        bad.validate()


def test_old_stored_spec_without_format_fields_still_loads():
    canonical = to_canonical(_spec(media_format="feed", slides=0))
    for key in ("slides", "caption_copy_keys"):
        canonical.pop(key)
    canonical["targets"][0].pop("media_format")
    restored = from_canonical(canonical)
    assert restored.targets[0].media_format == "feed"
    assert restored.slides == ()


# ------------------------------------------------------------------- gate
class _Adapter:
    def __init__(self, outcome=None):
        self.calls = []
        self.outcome = outcome
        self.posts = {}

    async def publish(
        self, credentials, *, caption, media_urls, link, schedule_at, media_format="feed"
    ):
        self.calls.append(
            {"caption": caption, "media_urls": media_urls, "media_format": media_format}
        )
        if isinstance(self.outcome, Exception):
            raise self.outcome
        post_id = f"ig-{len(self.calls)}"
        self.posts[post_id] = ProviderPost(post_id, caption or None, published_at=NOW)
        return ProviderReceipt(post_id=post_id)

    async def read_post(self, credentials, post_id):
        return self.posts.get(post_id)

    async def find_candidates(self, credentials, *, caption, since, until):
        return list(self.posts.values())

    async def delete_post(self, credentials, post_id):
        raise AssertionError("instagram delete must not be called")


class _Facts:
    def __init__(self, facts):
        self._facts = facts

    async def current_state(self, record):
        return CurrentState(
            facts=self._facts,
            account=AccountSnapshot("ig-1", connected=True, can_publish=True),
        )


def _intent(media_format, media_urls, caption):
    facts = FactSnapshot(("prod-1",), "450.00", "EGP", True, 10)
    scheduled = NOW + timedelta(hours=1)
    return PublishIntent(
        tenant_id=TENANT,
        platform="instagram",
        account_id="ig-1",
        caption=caption,
        media_urls=media_urls,
        facts=facts,
        approval_hash=approval_hash(
            platform="instagram",
            account_id="ig-1",
            caption=caption,
            media_urls=media_urls,
            link=None,
            scheduled_at=scheduled,
            facts=facts,
            media_format=media_format,
        ),
        scheduled_at=scheduled,
        idempotency_key=f"key-{media_format}-{len(media_urls)}",
        media_format=media_format,
    )


def _gate(adapter, facts):
    async def checkpoint():
        return None

    return PublishGate(
        InMemoryPublishStore(),
        {"instagram": adapter},
        _Facts(facts),
        InMemoryEffectRecorder(),
        mode=PublishGateMode.ON,
        checkpoint=checkpoint,
    )


async def test_gate_publishes_carousel_in_order_and_story_without_caption():
    facts = FactSnapshot(("prod-1",), "450.00", "EGP", True, 10)
    adapter = _Adapter()
    gate = _gate(adapter, facts)
    urls = ("https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg")
    record = await gate.schedule(_intent("carousel", urls, "كابشن"), now=NOW)
    assert record.media_format == "carousel"
    done = await gate.process(TENANT, record.id, now=NOW + timedelta(hours=1))
    assert done.status is PublishStatus.VERIFIED
    assert adapter.calls[0]["media_urls"] == urls
    assert adapter.calls[0]["media_format"] == "carousel"

    story = await gate.schedule(_intent("story", ("https://x/s.jpg",), ""), now=NOW)
    done = await gate.process(TENANT, story.id, now=NOW + timedelta(hours=1))
    assert done.status is PublishStatus.VERIFIED
    assert adapter.calls[1]["caption"] == ""


async def test_gate_refuses_story_with_caption_and_single_slide_carousel():
    facts = FactSnapshot(("prod-1",), "450.00", "EGP", True, 10)
    gate = _gate(_Adapter(), facts)
    with pytest.raises(Exception, match="caption_not_supported"):
        await gate.schedule(_intent("story", ("https://x/s.jpg",), "كابشن"), now=NOW)
    with pytest.raises(Exception, match="too_few_media"):
        await gate.schedule(_intent("carousel", ("https://x/1.jpg",), "كابشن"), now=NOW)


async def test_story_ambiguous_probe_escalates_never_retries():
    facts = FactSnapshot(("prod-1",), "450.00", "EGP", True, 10)
    adapter = _Adapter(outcome=ProviderOutcomeUnknown("timeout"))
    gate = _gate(adapter, facts)
    record = await gate.schedule(_intent("story", ("https://x/s.jpg",), ""), now=NOW)
    done = await gate.process(TENANT, record.id, now=NOW + timedelta(hours=1))
    assert done.status is PublishStatus.AMBIGUOUS
    probed = await gate.process(TENANT, record.id, now=NOW + timedelta(hours=2))
    assert probed.status is PublishStatus.AMBIGUOUS
    assert len(adapter.calls) == 1  # never re-submitted


async def test_instagram_adapter_routes_story_and_carousel():
    class FakeGateway:
        def __init__(self):
            self.calls = []

        async def publish_post(self, credentials, image_urls, caption):
            self.calls.append(("post", list(image_urls), caption))
            return "ig-post"

        async def publish_story(self, credentials, media_url):
            self.calls.append(("story", media_url))
            return "ig-story"

    gateway = FakeGateway()
    adapter = InstagramPublishAdapter(client=gateway)
    receipt = await adapter.publish(
        {},
        caption="",
        media_urls=("https://x/s.jpg",),
        link=None,
        schedule_at=None,
        media_format="story",
    )
    assert receipt.post_id == "ig-story"
    receipt = await adapter.publish(
        {},
        caption="c",
        media_urls=("https://x/1.jpg", "https://x/2.jpg"),
        link=None,
        schedule_at=None,
        media_format="carousel",
    )
    assert receipt.post_id == "ig-post"
    assert gateway.calls[1][1] == ["https://x/1.jpg", "https://x/2.jpg"]


# ------------------------------------------------------------ opportunities
def _event(event_type, **payload):
    return {"event_type": event_type, "payload": payload, "occurred_at": NOW}


def test_bulk_import_coalesces_one_opportunity_per_product():
    events = []
    for i in range(200):
        pid = f"p{i}"
        events += [
            _event("catalog.product.created", product_id=pid, status="draft"),
            _event(
                "catalog.product.updated",
                product_id=pid,
                status="active",
                previous_status="draft",
                changed_fields=["status"],
            ),
            _event("catalog.product.media_added", product_id=pid, image_id=f"im{i}"),
            _event(
                "inventory.stock_changed",
                product_id=pid,
                quantity=10,
                direction="in",
                balance_after=10,
            ),
        ]
    opps = classify_batch(events)
    assert len(opps) == 200
    assert {o.kind for o in opps} == {"new_product"}
    selected, inventory = plan_weekly_selection(
        apply_readiness(opps, {f"p{i}": (True, ()) for i in range(200)}),
        weekly_cap=7,
    )
    assert len(selected) == 7
    assert len(inventory) == 193
    assert all(o.reasons == ("weekly_cap",) for o in inventory)


def test_price_net_effect_and_stock_out_suppression():
    opps = classify_batch(
        [
            _event("pricing.price_changed", product_id="p1", old_price="500", new_price="450"),
            _event("pricing.price_changed", product_id="p1", old_price="450", new_price="480"),
            _event("pricing.price_changed", product_id="p2", old_price="100", new_price="120"),
            _event(
                "inventory.stock_changed",
                product_id="p3",
                quantity=5,
                direction="out",
                balance_after=0,
            ),
            _event(
                "inventory.stock_changed",
                product_id="p4",
                quantity=3,
                direction="in",
                balance_after=3,
            ),
            _event("offers.ended", discount_rule_id="offer-1", target_id="p5"),
        ]
    )
    by_product = {o.product_id: o for o in opps}
    assert by_product["p1"].kind == "price_drop"
    assert by_product["p1"].evidence["new_price"] == "480"
    assert by_product["p2"].status == "suppressed"
    assert by_product["p3"].kind == "out_of_stock"
    # p4: balance 0 -> 3 is back_in_stock (stronger than low_stock)
    assert by_product["p4"].kind == "back_in_stock"
    signals = invalidation_signals(opps)
    assert signals["p1"] == ("price_changed",)
    assert signals["p3"] == ("out_of_stock",)
    assert signals["p5"] == ("offer_ended",)


def test_readiness_blocks_unknown_and_not_ready():
    opps = classify_batch([_event("catalog.product.created", product_id="p1", status="draft")])
    blocked = apply_readiness(opps, {})
    assert blocked[0].status == "blocked"
    assert blocked[0].reasons == ("readiness_unknown",)
    blocked = apply_readiness(opps, {"p1": (False, ("product_not_active",))})
    assert blocked[0].reasons == ("product_not_active",)
    selected, inventory = plan_weekly_selection(blocked, weekly_cap=7)
    assert selected == [] and len(inventory) == 1


# ------------------------------------------------------- consumer end-to-end
@pytest.fixture
async def db():
    for name in ("tenants", "workspaces", "locations", "users"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    from app.modules.marketing.publishing.models import (
        MarketingPublishEvent,
        MarketingPublishRecord,
    )
    from app.modules.marketing.studio.models import (
        MarketingStudioApproval,
        MarketingStudioArtifact,
        MarketingStudioRevision,
        MarketingStudioSpec,
    )
    from app.modules.marketing.workspace_models import MarketingPlanItem

    engine = create_async_engine("sqlite+aiosqlite://")
    tables = [
        MarketingCatalogBatch.__table__,
        MarketingCatalogBatchEvent.__table__,
        MarketingStudioSpec.__table__,
        MarketingStudioRevision.__table__,
        MarketingStudioArtifact.__table__,
        MarketingStudioApproval.__table__,
        MarketingPlanItem.__table__,
        MarketingPublishRecord.__table__,
        MarketingPublishEvent.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=tables))
        await conn.execute(
            sa.text(
                "CREATE TABLE outbox_events (id CHAR(32) PRIMARY KEY, "
                "aggregate_type VARCHAR(63), aggregate_id CHAR(32), stream VARCHAR(127), "
                "payload JSON, meta JSON, status VARCHAR(15), attempts INTEGER, "
                "last_error TEXT, not_before DATETIME, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, published_at DATETIME)"
            )
        )
        # Readiness read-model tables (empty: readiness unknown -> blocked)
        for ddl in (
            "CREATE TABLE products (id CHAR(32) PRIMARY KEY, tenant_id CHAR(32), "
            "title TEXT, description TEXT, status TEXT, created_at DATETIME)",
            "CREATE TABLE product_variants (id CHAR(32) PRIMARY KEY, tenant_id CHAR(32), "
            "product_id CHAR(32), is_active BOOLEAN, price NUMERIC)",
            "CREATE TABLE product_images (id CHAR(32) PRIMARY KEY, tenant_id CHAR(32), "
            "product_id CHAR(32), position INTEGER)",
            "CREATE TABLE inventory_balances (id CHAR(32) PRIMARY KEY, tenant_id CHAR(32), "
            "variant_id CHAR(32), on_hand INTEGER, quarantined INTEGER, reserved INTEGER)",
            "CREATE TABLE marketing_media_metadata (id CHAR(32) PRIMARY KEY, "
            "tenant_id CHAR(32), product_image_id CHAR(32), status TEXT, quality TEXT, "
            "width INTEGER, height INTEGER, issues JSON, sha256 TEXT)",
        ):
            await conn.execute(sa.text(ddl))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


def _envelope(event_type, product_id, **payload):
    envelope = build_envelope(
        event_type,
        tenant_id=TENANT,
        workspace_id=None,
        aggregate_type="product",
        aggregate_id=product_id,
        payload={"product_id": str(product_id), **payload},
        producer="catalog",
    )
    envelope.meta["outbox_id"] = str(uuid.uuid4())
    return envelope


async def test_consumer_price_drop_and_stock_out_invalidate_approvals(db):
    from app.modules.marketing.studio.models import MarketingStudioSpec
    from app.modules.marketing.workspace_models import MarketingPlanItem

    product_id = uuid.uuid4()
    async with db() as session:
        async with session.begin():
            # week plan table is referenced by plan item FK only in PG;
            # sqlite fixture creates item directly.
            session.add(
                MarketingStudioSpec(
                    tenant_id=TENANT,
                    spec_id="spec-1",
                    status="approved",
                    current_revision=1,
                    spec_canonical={},
                    spec_hash="a" * 64,
                    product_id=str(product_id),
                    valid_until=NOW + timedelta(days=1),
                    authored_by="u1",
                )
            )
            session.add(
                MarketingPlanItem(
                    tenant_id=TENANT,
                    plan_id=uuid.uuid4(),
                    product_id=str(product_id),
                    channel="instagram",
                    scheduled_at=NOW + timedelta(days=1),
                    status="approved",
                )
            )
    async with db() as session:
        async with session.begin():
            await consumer.ingest_catalog_event(
                session,
                _envelope("pricing.price_changed", product_id, old_price="500", new_price="400"),
                now=NOW,
            )
            await consumer.ingest_catalog_event(
                session,
                _envelope(
                    "inventory.stock_changed",
                    product_id,
                    quantity=5,
                    direction="out",
                    balance_after=0,
                ),
                now=NOW,
            )
            batch = (await session.execute(sa.select(MarketingCatalogBatch))).scalar_one()
            batch_id = batch.id
    async with db() as session:
        async with session.begin():
            outcome = await consumer.flush_catalog_batch(
                session, TENANT, batch_id, now=NOW + timedelta(seconds=1000)
            )
            assert outcome == "ready"
    async with db() as session:
        batch = await session.get(MarketingCatalogBatch, batch_id)
        inventory = batch.summary["opportunities_inventory"]
        assert inventory and inventory[0]["kind"] == "out_of_stock"
        assert batch.summary["approvals_invalidated"]["specs_invalidated"] == 1
        assert batch.summary["approvals_invalidated"]["plan_items_blocked"] == 1
        spec = (await session.execute(sa.select(MarketingStudioSpec))).scalar_one()
        assert spec.status == "in_review"
        item = (await session.execute(sa.select(MarketingPlanItem))).scalar_one()
        assert item.status == "blocked"
