"""PP-OCR product shadow sweep: first caller, metrics only, fail-safe.

No database, no storage, no engine: fakes at every seam. The contract
under test: both flags off (the default) means zero touches; on means
the newest sellable product image per tenant is read and ONLY shape
metrics are logged — recognised text never reaches a log or a table.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.storage import FetchedMedia, ObjectStorage
from app.workers.ocr.contracts import OcrEvidence, OcrLine, OcrQueueFull
from app.workers.ocr.product_shadow import sweep_product_image_ocr_shadow

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
IMAGE_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
SECRET_TEXT = "نص الملصق الذي يجب ألا يظهر في السجل"


@dataclass
class FakeSettings:
    pp_ocr_enabled: bool = True
    pp_ocr_product_shadow_enabled: bool = True
    pp_ocr_max_image_bytes: int = 1024


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None


class _Begin:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, factory):
        self._factory = factory

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        return _Begin()

    async def execute(self, statement, params=None):
        sql = str(statement)
        self._factory.calls.append((sql, params))
        if "set_config" in sql:
            return _Result([])
        if "FROM tenants" in sql:
            return _Result(self._factory.tenant_ids)
        if "FROM product_images" in sql:
            row = self._factory.images.get(params["tenant_id"])
            return _Result([row] if row else [])
        raise AssertionError(f"unexpected SQL: {sql}")


class FakeSessionFactory:
    def __init__(self, tenant_ids, images):
        self.tenant_ids = tenant_ids
        self.images = images
        self.calls = []

    def __call__(self):
        return FakeSession(self)


class FakeStorage:
    def __init__(self, data=b"image-bytes", error=None):
        self.data = data
        self.error = error
        self.calls = []

    async def read_product_image(self, url, *, tenant_id, max_bytes=None):
        self.calls.append((url, tenant_id, max_bytes))
        if self.error is not None:
            raise self.error
        return FetchedMedia(data=self.data, content_type="image/png", checksum="x")


class FakeService:
    def __init__(self, error=None):
        self.error = error
        self.submitted = []

    async def submit(self, image_bytes):
        self.submitted.append(image_bytes)
        if self.error is not None:
            raise self.error
        box = ((0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (0.0, 5.0))
        return OcrEvidence(
            lines=(OcrLine(text=SECRET_TEXT, confidence=0.9, box=box, box_score=0.8),),
            image_sha256="abc",
            model_name="pp-ocrv5-arabic-mobile",
            elapsed_ms=12.0,
        )


def _image_row(url="s3://product-images/x/a.png"):
    return {"image_id": IMAGE_ID, "product_id": uuid.uuid4(), "url": url}


def test_shadow_flag_off_by_default() -> None:
    assert get_settings().pp_ocr_product_shadow_enabled is False


@pytest.mark.parametrize(
    "settings",
    [
        FakeSettings(pp_ocr_enabled=False, pp_ocr_product_shadow_enabled=False),
        FakeSettings(pp_ocr_enabled=True, pp_ocr_product_shadow_enabled=False),
        FakeSettings(pp_ocr_enabled=False, pp_ocr_product_shadow_enabled=True),
    ],
)
async def test_either_flag_off_touches_nothing(settings) -> None:
    factory = FakeSessionFactory([TENANT], {TENANT: _image_row()})
    storage = FakeStorage()
    service = FakeService()
    read = await sweep_product_image_ocr_shadow(
        settings=settings, service=service, session_factory=factory, storage=storage
    )
    assert read == 0
    assert factory.calls == []
    assert storage.calls == []
    assert service.submitted == []


async def test_missing_service_is_a_quiet_zero(monkeypatch) -> None:
    monkeypatch.setattr("app.workers.ocr.product_shadow.get_ocr_service", lambda: None)
    factory = FakeSessionFactory([TENANT], {TENANT: _image_row()})
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(), session_factory=factory, storage=FakeStorage()
    )
    assert read == 0
    assert factory.calls == []


async def test_reads_newest_image_and_logs_metrics_only(caplog) -> None:
    factory = FakeSessionFactory([TENANT], {TENANT: _image_row()})
    storage = FakeStorage()
    service = FakeService()
    with caplog.at_level(logging.INFO, logger="app.workers.ocr.product_shadow"):
        read = await sweep_product_image_ocr_shadow(
            settings=FakeSettings(),
            service=service,
            session_factory=factory,
            storage=storage,
            now=datetime(2026, 12, 16, tzinfo=UTC),
        )
    assert read == 1
    assert service.submitted == [b"image-bytes"]
    assert storage.calls[0][1] == TENANT
    assert storage.calls[0][2] == 1024  # pp_ocr_max_image_bytes cap rides along
    assert "pp_ocr.shadow_read" in caplog.text
    assert "lines=1" in caplog.text
    assert SECRET_TEXT not in caplog.text  # text is never logged
    # The selection is tenant-bound and sellable-only.
    image_sql = [sql for sql, _ in factory.calls if "FROM product_images" in sql][0]
    assert "p.tenant_id = pi.tenant_id" in image_sql
    assert "p.status = ANY(:sellable)" in image_sql


async def test_no_recent_image_is_not_a_skip() -> None:
    factory = FakeSessionFactory([TENANT, TENANT_B], {TENANT_B: _image_row()})
    service = FakeService()
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=service,
        session_factory=factory,
        storage=FakeStorage(),
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    assert read == 1
    assert len(service.submitted) == 1


@pytest.mark.parametrize(
    "storage,service",
    [
        (FakeStorage(error=RuntimeError("dead url")), FakeService()),
        (FakeStorage(), FakeService(error=OcrQueueFull("full"))),
    ],
)
async def test_failures_degrade_to_skip(storage, service) -> None:
    factory = FakeSessionFactory([TENANT], {TENANT: _image_row()})
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=service,
        session_factory=factory,
        storage=storage,
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    assert read == 0


async def test_per_pass_cap() -> None:
    tenants = [uuid.UUID(int=i + 1) for i in range(10)]
    factory = FakeSessionFactory(tenants, {t: _image_row() for t in tenants})
    service = FakeService()
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=service,
        session_factory=factory,
        storage=FakeStorage(),
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    assert read == 4  # MAX_IMAGES_PER_PASS
    assert len(service.submitted) == 4


def test_scheduler_registers_shadow_sweep() -> None:
    from app.workers.scheduler_worker import GLOBAL_SWEEPERS

    interval, _handler = GLOBAL_SWEEPERS["pp_ocr.product_shadow"]
    assert interval.total_seconds() == 15 * 60


# --- ObjectStorage.read_product_image: the shared gallery read path ---


async def test_read_product_image_rejects_other_tenant_key() -> None:
    storage = ObjectStorage()
    with pytest.raises(ValidationError):
        await storage.read_product_image(f"s3://product-images/{TENANT_B}/a.png", tenant_id=TENANT)
    with pytest.raises(ValidationError):
        await storage.read_product_image(
            f"s3://product-images/{TENANT}/nested/a.png", tenant_id=TENANT
        )
    with pytest.raises(ValidationError):
        await storage.read_product_image("ftp://example.invalid/a.png", tenant_id=TENANT)


async def test_read_product_image_delegates(monkeypatch) -> None:
    storage = ObjectStorage()
    seen = {}

    async def fake_read_object(key, *, max_bytes=None):
        seen["key"] = key
        return FetchedMedia(data=b"own", content_type=None, checksum="x")

    async def fake_fetch(url, *, max_bytes=None):
        seen["url"] = url
        return FetchedMedia(data=b"ext", content_type=None, checksum="x")

    monkeypatch.setattr(storage, "read_object", fake_read_object)
    monkeypatch.setattr(storage, "fetch", fake_fetch)
    own = await storage.read_product_image(f"s3://product-images/{TENANT}/a.png", tenant_id=TENANT)
    assert own.data == b"own"
    assert seen["key"] == f"product-images/{TENANT}/a.png"
    ext = await storage.read_product_image("https://cdn.example.invalid/a.png", tenant_id=TENANT)
    assert ext.data == b"ext"


class _CachedThenRealService(FakeService):
    """First ``cached_count`` submits are cache hits, the rest real reads."""

    def __init__(self, cached_count):
        super().__init__()
        self.cached_count = cached_count

    async def submit(self, image_bytes):
        evidence = await super().submit(image_bytes)
        if len(self.submitted) <= self.cached_count:
            return OcrEvidence(
                lines=evidence.lines,
                image_sha256=evidence.image_sha256,
                model_name=evidence.model_name,
                elapsed_ms=evidence.elapsed_ms,
                cached=True,
            )
        return evidence


async def test_cache_hits_do_not_consume_inference_cap() -> None:
    """Four cached tenants must not starve the fifth: cache hits ride
    their own attempts budget, the inference cap counts real reads."""
    tenants = [uuid.UUID(int=i + 1) for i in range(9)]
    factory = FakeSessionFactory(tenants, {t: _image_row() for t in tenants})
    service = _CachedThenRealService(cached_count=4)
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=service,
        session_factory=factory,
        storage=FakeStorage(),
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    # 4 cached + 4 real (MAX_IMAGES_PER_PASS) = 8; the 9th waits a pass.
    assert read == 8
    assert len(service.submitted) == 8


async def test_pass_deadline_bounds_fetch_plus_submit(monkeypatch) -> None:
    """Fetch and submit share the pass budget: a slow fetch leaves the
    submit only the remaining time, and the pass ends on deadline
    instead of fetch(30s) + submit(30s) per tenant."""
    import asyncio
    import time

    from app.workers.ocr import product_shadow

    monkeypatch.setattr(product_shadow, "PASS_BUDGET_SECONDS", 0.2)
    monkeypatch.setattr(product_shadow, "PER_IMAGE_WAIT_SECONDS", 30.0)

    class SlowStorage(FakeStorage):
        async def read_product_image(self, url, *, tenant_id, max_bytes=None):
            await asyncio.sleep(0.15)
            return await super().read_product_image(url, tenant_id=tenant_id, max_bytes=max_bytes)

    class SlowService(FakeService):
        async def submit(self, image_bytes):
            await asyncio.sleep(10)
            return await super().submit(image_bytes)

    tenants = [uuid.UUID(int=i + 1) for i in range(4)]
    factory = FakeSessionFactory(tenants, {t: _image_row() for t in tenants})
    started = time.monotonic()
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=SlowService(),
        session_factory=factory,
        storage=SlowStorage(),
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    elapsed = time.monotonic() - started
    assert read == 0
    assert elapsed < 2.0  # deadline ~0.2s, not 30s + 30s


async def test_pass_deadline_stops_before_next_tenant(monkeypatch) -> None:
    """Once the budget is spent mid-pass, later tenants are not started."""
    import asyncio

    from app.workers.ocr import product_shadow

    monkeypatch.setattr(product_shadow, "PASS_BUDGET_SECONDS", 0.1)

    class SlowStorage(FakeStorage):
        async def read_product_image(self, url, *, tenant_id, max_bytes=None):
            await asyncio.sleep(0.3)
            return await super().read_product_image(url, tenant_id=tenant_id, max_bytes=max_bytes)

    tenants = [uuid.UUID(int=i + 1) for i in range(4)]
    factory = FakeSessionFactory(tenants, {t: _image_row() for t in tenants})
    storage = SlowStorage()
    read = await sweep_product_image_ocr_shadow(
        settings=FakeSettings(),
        service=FakeService(),
        session_factory=factory,
        storage=storage,
        now=datetime(2026, 12, 16, tzinfo=UTC),
    )
    assert read == 0
    assert len(storage.calls) == 0  # cancelled during the first fetch wait
