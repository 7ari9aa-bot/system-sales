"""Marketing media: image measurement + product readiness.

Pure tests (probe/quality/readiness/flag) run anywhere; service tests use
the real-DB fixtures and skip without a configured test database, like the
rest of the suite. Image fixtures are built byte-by-byte with struct so no
imaging library is needed to prove the header readers.
"""

from __future__ import annotations

import binascii
import hashlib
import struct
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.marketing.media_probe import (
    ImageProbeError,
    assess_quality,
    probe_image,
)
from app.modules.marketing.media_service import MarketingMediaService, media_mode
from app.modules.marketing.readiness import ImageFact, ProductFacts, evaluate_readiness

# ------------------------------------------------------------ fixtures ----


def _png(width: int, height: int, pad: int = 0) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(ihdr))
        + chunk
        + struct.pack(">I", binascii.crc32(chunk) & 0xFFFFFFFF)
        + b"\x00" * pad
    )


def _jpeg(width: int, height: int, orientation: int | None = None, pad: int = 0) -> bytes:
    out = bytearray(b"\xff\xd8")
    if orientation is not None:
        # APP1 Exif: little-endian TIFF, IFD0 with one orientation entry.
        tiff = (
            b"II*\x00\x08\x00\x00\x00"
            + struct.pack("<H", 1)
            + struct.pack("<HHI", 0x0112, 3, 1)
            + struct.pack("<HH", orientation, 0)
            + struct.pack("<I", 0)
        )
        payload = b"Exif\x00\x00" + tiff
        out += b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    sof = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    out += b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
    out += b"\x00" * pad + b"\xff\xd9"
    return bytes(out)


def _gif(width: int, height: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00\x00\x00;"


def _webp_vp8x(width: int, height: int) -> bytes:
    body = (
        b"WEBP"
        + b"VP8X"
        + struct.pack("<I", 10)
        + b"\x00\x00\x00\x00"
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little")
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _webp_vp8l(width: int, height: int) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    body = b"WEBP" + b"VP8L" + struct.pack("<I", 5) + b"\x2f" + bits.to_bytes(4, "little")
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _webp_vp8(width: int, height: int) -> bytes:
    frame = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height)
    body = b"WEBP" + b"VP8 " + struct.pack("<I", len(frame)) + frame
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _bmp(width: int, height: int) -> bytes:
    dib = struct.pack("<IiiHH", 40, width, height, 1, 24) + b"\x00" * 24
    return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + len(dib)) + dib


def _avif(width: int, height: int) -> bytes:
    ftyp = struct.pack(">I", 16) + b"ftyp" + b"avif" + b"\x00\x00\x00\x00"
    ispe = struct.pack(">I", 20) + b"ispe" + b"\x00\x00\x00\x00" + struct.pack(">II", width, height)
    return ftyp + ispe


# --------------------------------------------------------------- probe ----


@pytest.mark.parametrize(
    ("data", "fmt", "width", "height"),
    [
        (_png(1200, 900), "png", 1200, 900),
        (_jpeg(1080, 1350), "jpeg", 1080, 1350),
        (_gif(600, 600), "gif", 600, 600),
        (_webp_vp8x(1440, 1440), "webp", 1440, 1440),
        (_webp_vp8l(800, 1000), "webp", 800, 1000),
        (_webp_vp8(1024, 768), "webp", 1024, 768),
        (_bmp(500, 500), "bmp", 500, 500),
        (_avif(1080, 1080), "avif", 1080, 1080),
    ],
)
def test_probe_reads_dimensions_format_and_fingerprint(data, fmt, width, height):
    facts = probe_image(data)
    assert (facts.format, facts.width, facts.height) == (fmt, width, height)
    assert facts.byte_size == len(data)
    assert facts.sha256 == hashlib.sha256(data).hexdigest()


def test_probe_applies_exif_orientation_to_display_dimensions():
    # Stored landscape, EXIF says rotate 90°: the shopper sees portrait.
    facts = probe_image(_jpeg(1600, 1200, orientation=6))
    assert (facts.width, facts.height) == (1200, 1600)
    assert facts.orientation == 6
    facts = probe_image(_jpeg(1600, 1200, orientation=1))
    assert (facts.width, facts.height) == (1600, 1200)


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"", "truncated"),
        (b"not an image at all", "unsupported_format"),
        (b"\x89PNG\r\n\x1a\nshort", "truncated"),
        (_png(0, 100), "corrupt_header"),
        (b"\xff\xd8\xff\xd9", "corrupt_header"),
        (b"GIF89a\x00\x00\x00\x00", "corrupt_header"),
    ],
)
def test_probe_refuses_unreadable_bytes_with_a_reason(data, reason):
    with pytest.raises(ImageProbeError) as caught:
        probe_image(data)
    assert caught.value.reason == reason


def test_quality_tiers_follow_the_publish_floor_and_recommendation():
    assert assess_quality(probe_image(_png(1080, 1080))).tier == "good"
    usable = assess_quality(probe_image(_png(800, 800)))
    assert usable.tier == "usable" and "below_recommended_size" in usable.issues
    weak = assess_quality(probe_image(_png(320, 320)))
    assert weak.tier == "weak" and "too_small" in weak.issues
    # Shortest side decides: a wide banner is not a product shot.
    assert assess_quality(probe_image(_png(2400, 400))).tier == "weak"


def test_quality_flags_extreme_aspect_and_heavy_compression():
    banner = assess_quality(probe_image(_png(3000, 1080)))
    assert "extreme_aspect_ratio" in banner.issues and banner.tier == "usable"
    # A 1080x1080 JPEG in a few hundred bytes is over-compressed mush.
    mush = assess_quality(probe_image(_jpeg(1080, 1080)))
    assert "heavily_compressed" in mush.issues
    padded = assess_quality(probe_image(_jpeg(1080, 1080, pad=200_000)))
    assert "heavily_compressed" not in padded.issues


# ----------------------------------------------------------- readiness ----


def _facts(**overrides) -> ProductFacts:
    base = dict(
        product_id=str(uuid.uuid4()),
        title="قميص كتان",
        status="active",
        description="قميص كتان خفيف بأكمام طويلة، متوفر بعدة ألوان ومقاسات من S إلى XL.",
        active_variant_count=3,
        priced_variant_count=3,
        min_price="450.00",
        stock_tracked=True,
        available_units=12,
        images=(
            ImageFact("i1", True, "ok", "good", 1200, 1200),
            ImageFact("i2", True, "ok", "usable", 800, 800),
        ),
    )
    base.update(overrides)
    return ProductFacts(**base)


def _codes(issues) -> set[str]:
    return {issue.code for issue in issues}


def test_a_complete_product_is_ready_with_no_image_request():
    verdict = evaluate_readiness(_facts())
    assert verdict.ready and not verdict.blockers
    assert not verdict.better_image_request.needed
    assert verdict.best_image_quality == "good"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"status": "draft"}, "product_not_active"),
        ({"description": ""}, "missing_description"),
        ({"description": None}, "missing_description"),
        ({"active_variant_count": 0, "priced_variant_count": 0}, "no_active_variant"),
        ({"priced_variant_count": 0}, "missing_price"),
        ({"available_units": 0}, "out_of_stock"),
        ({"images": ()}, "missing_image"),
        ({"images": (ImageFact("i1", False),)}, "image_not_assessed"),
        ({"images": (ImageFact("i1", True, "fetch_failed"),)}, "image_unreadable"),
        ({"images": (ImageFact("i1", True, "ok", "weak", 320, 320),)}, "image_too_weak"),
    ],
)
def test_each_blocker_names_its_reason_in_arabic(overrides, code):
    verdict = evaluate_readiness(_facts(**overrides))
    assert not verdict.ready
    assert code in _codes(verdict.blockers)
    issue = next(i for i in verdict.blockers if i.code == code)
    assert issue.message_ar and issue.action_ar


def test_weak_image_produces_a_blocking_better_image_request():
    verdict = evaluate_readiness(_facts(images=(ImageFact("i1", True, "ok", "weak", 320, 240),)))
    request = verdict.better_image_request
    assert request.needed and request.blocking
    assert request.reason_code == "image_too_weak"
    assert (request.current_best_width, request.current_best_height) == (320, 240)
    assert (request.min_width, request.min_height) == (1080, 1080)
    assert "320×240" in request.message_ar


def test_usable_image_is_ready_but_still_requests_a_better_one():
    verdict = evaluate_readiness(_facts(images=(ImageFact("i1", True, "ok", "usable", 800, 800),)))
    assert verdict.ready
    assert verdict.better_image_request.needed
    assert not verdict.better_image_request.blocking
    assert "image_below_recommended" in _codes(verdict.warnings)
    assert "single_image" in _codes(verdict.warnings)


def test_untracked_stock_warns_instead_of_blocking():
    verdict = evaluate_readiness(_facts(stock_tracked=False, available_units=0))
    assert verdict.ready
    assert "stock_untracked" in _codes(verdict.warnings)


def test_duplicate_image_of_another_product_warns():
    verdict = evaluate_readiness(_facts(duplicate_image_of_other_product=True))
    assert "duplicate_image" in _codes(verdict.warnings)


# ---------------------------------------------------------------- flag ----


def test_flag_defaults_off_and_refuses_typos():
    assert media_mode(SimpleNamespace()) == "off"
    assert media_mode(SimpleNamespace(marketing_media_readiness="shadow")) == "shadow"
    assert media_mode(SimpleNamespace(marketing_media_readiness="ON")) == "on"
    with pytest.raises(ValueError):
        media_mode(SimpleNamespace(marketing_media_readiness="onn"))


@pytest.mark.asyncio
async def test_routes_answer_404_while_the_flag_is_off(monkeypatch):
    from app.modules.marketing.routers import media as media_router

    ctx = SimpleNamespace(session=None, tenant_id=uuid.uuid4())

    async def _apparel(session, tenant_id, workspace_id=None):
        return True

    monkeypatch.setattr(media_router, "is_brand_marketing_tenant", _apparel)
    monkeypatch.setattr(media_router, "media_mode", lambda: "off")
    with pytest.raises(HTTPException) as caught:
        await media_router._require_surface(ctx)
    assert caught.value.status_code == 404
    monkeypatch.setattr(media_router, "media_mode", lambda: "shadow")
    assert await media_router._require_surface(ctx) == "shadow"


# -------------------------------------------------------------- service ----

pytestmark_db = pytest.mark.asyncio


class _FakeStorage:
    def __init__(self, payloads: dict[str, bytes]):
        self.payloads = payloads

    async def fetch(self, url, *, max_bytes=None):
        if url not in self.payloads:
            raise RuntimeError("404 from origin")
        return SimpleNamespace(data=self.payloads[url])

    async def read_object(self, key, *, max_bytes=None):
        return SimpleNamespace(data=self.payloads[key])

    async def read_product_image(self, url, *, tenant_id, max_bytes=None):
        return await self.fetch(url, max_bytes=max_bytes)


async def _product_with_image(db, tenant_id, *, url="https://cdn.example.com/a.png"):
    from app.modules.catalog.models import Product, ProductImage, ProductVariant

    product = Product(
        tenant_id=tenant_id,
        title="قميص كتان",
        slug=f"mkt-{uuid.uuid4().hex[:10]}",
        status="active",
        description="قميص كتان خفيف بأكمام طويلة، متوفر بعدة ألوان ومقاسات من S إلى XL.",
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"MKT-{uuid.uuid4().hex[:8]}",
        price="450.00",
        is_active=True,
    )
    image = ProductImage(tenant_id=tenant_id, product_id=product.id, url=url, position=0)
    db.add_all([variant, image])
    await db.flush()
    return product, variant, image


@pytestmark_db
async def test_assess_persists_facts_and_readiness_uses_them(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    product, _variant, image = await _product_with_image(db, tenant_id)
    storage = _FakeStorage({"https://cdn.example.com/a.png": _png(1200, 1200)})

    # Before measurement: unknown is not ready.
    verdict = await MarketingMediaService.product_readiness(db, tenant_id, product.id)
    assert not verdict.ready
    assert "image_not_assessed" in _codes(verdict.blockers)

    result = await MarketingMediaService.assess_image(
        db, tenant_id, image.id, persist=True, storage=storage
    )
    assert result.status == "ok" and result.persisted
    assert result.facts is not None and result.facts.width == 1200
    assert result.quality is not None and result.quality.tier == "good"

    # Stock untracked warns but does not block; the image now passes.
    verdict = await MarketingMediaService.product_readiness(db, tenant_id, product.id)
    assert verdict.ready, verdict.blockers
    assert verdict.best_image_quality == "good"

    # Re-assessment upserts the same row instead of duplicating it.
    again = await MarketingMediaService.assess_image(
        db, tenant_id, image.id, persist=True, storage=storage
    )
    assert again.status == "ok"
    from sqlalchemy import func, select

    from app.modules.marketing.media_models import MarketingMediaMetadata

    count = (
        await db.execute(
            select(func.count(MarketingMediaMetadata.id)).where(
                MarketingMediaMetadata.tenant_id == tenant_id
            )
        )
    ).scalar_one()
    assert count == 1


@pytestmark_db
async def test_shadow_assessment_measures_without_persisting(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    product, _variant, image = await _product_with_image(db, tenant_id)
    storage = _FakeStorage({"https://cdn.example.com/a.png": _png(300, 300)})
    result = await MarketingMediaService.assess_image(
        db, tenant_id, image.id, persist=False, storage=storage
    )
    assert result.status == "ok" and not result.persisted
    assert result.quality is not None and result.quality.tier == "weak"
    verdict = await MarketingMediaService.product_readiness(db, tenant_id, product.id)
    assert "image_not_assessed" in _codes(verdict.blockers)


@pytestmark_db
async def test_fetch_failure_is_recorded_not_raised(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    product, _variant, image = await _product_with_image(
        db, tenant_id, url="https://cdn.example.com/gone.png"
    )
    result = await MarketingMediaService.assess_image(
        db, tenant_id, image.id, persist=True, storage=_FakeStorage({})
    )
    assert result.status == "fetch_failed" and result.persisted
    verdict = await MarketingMediaService.product_readiness(db, tenant_id, product.id)
    assert "image_unreadable" in _codes(verdict.blockers)
    assert verdict.better_image_request.blocking


@pytestmark_db
async def test_backfill_dry_run_writes_nothing_then_real_run_fills(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    _product, _variant, _image = await _product_with_image(db, tenant_id)
    storage = _FakeStorage({"https://cdn.example.com/a.png": _png(1200, 1200)})

    dry = await MarketingMediaService.backfill(
        db, tenant_id, limit=10, dry_run=True, storage=storage
    )
    assert dry.dry_run and dry.scanned == 1 and dry.ok == 1
    assert dry.remaining_unassessed == 1  # nothing was written

    real = await MarketingMediaService.backfill(
        db, tenant_id, limit=10, dry_run=False, storage=storage
    )
    assert real.scanned == 1 and real.remaining_unassessed == 0

    # Idempotent: a second run finds nothing left to measure.
    again = await MarketingMediaService.backfill(
        db, tenant_id, limit=10, dry_run=False, storage=storage
    )
    assert again.scanned == 0


@pytestmark_db
async def test_readiness_is_tenant_scoped(db, tenant_ctx):
    from app.core.errors import NotFoundError

    product, _variant, _image = await _product_with_image(db, tenant_ctx.tenant_id)
    with pytest.raises(NotFoundError):
        await MarketingMediaService.product_readiness(db, uuid.uuid4(), product.id)
