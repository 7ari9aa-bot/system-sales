"""First production caller for PP-OCR: product-image shadow sweep.

The PP-OCR unit (``service.py``) shipped flag-gated with no caller, so
live inference on the workers container was unproven. This sweep is
that caller, deliberately in shadow:

- Behind TWO flags, both default off: ``pp_ocr_enabled`` (the unit
  itself) and ``pp_ocr_product_shadow_enabled`` (this caller). Either
  off = return 0 before touching the database, storage, or the engine.
- It reads the newest sellable product image per active tenant inside
  a short recency window, fetches the bytes through
  ``app.core.storage`` (SSRF-guarded, tenant-prefix-checked), and
  submits them to the in-process OCR service.
- The evidence is NOT persisted and the recognised text is NOT logged
  or written anywhere: only shape metrics (line count, mean
  confidence, elapsed, cache hit) reach the log. Where OCR evidence
  should land for search/marketing is a later product decision; this
  sweep proves the engine lives, measures it on real merchant images,
  and cannot change any store fact.
- Bounded so messages/webhooks keep priority: the OCR service already
  enforces concurrency 1 + queue backpressure + memory headroom; this
  caller additionally caps images per pass, tenants per pass (rotating
  so a busy tenant cannot starve the rest), per-image wait, and total
  pass budget. Every failure degrades to a counted skip — a bad image,
  a dead URL, a full queue, or a missing engine never fails the sweep
  or the scheduler loop behind it.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from app.workers.ocr.contracts import OcrError
from app.workers.ocr.service import get_ocr_service

logger = logging.getLogger(__name__)

#: Images created inside this window are candidates. The scheduler runs
#: the sweep every 15 minutes; the overlap plus the service's
#: fingerprint cache means a repeat is a cache hit, not re-inference,
#: and a worker restart inside the window loses nothing.
RECENCY_WINDOW = timedelta(minutes=20)
#: Hard cap on real inference work per pass, independent of tenant count
#: or upload bursts. Cache hits do NOT consume it: a tenant whose newest
#: image is already cached costs no inference, and counting it used to
#: let the first four (cached) tenants starve a fifth tenant whose image
#: actually needed reading, pass after pass.
MAX_IMAGES_PER_PASS = 4
#: Hard cap on image attempts per pass (cached reads and skips included):
#: every attempt still fetches bytes over storage/network, so cache hits
#: are bounded too — just by their own, larger budget.
MAX_ATTEMPTS_PER_PASS = 16
#: Per-image wait. The job itself is shielded inside the service, so
#: giving up waiting never cancels inference other callers may share.
PER_IMAGE_WAIT_SECONDS = 30.0
#: Total pass budget: global sweepers run sequentially in the scheduler,
#: and the 5-second auth-email sweepers sit behind this one. This is a
#: hard deadline, not a start-time check: fetch and submit each get only
#: the time remaining in the pass, so a 30s fetch followed by a 30s
#: submit can no longer stretch one tenant (or the pass) to ~120s.
PASS_BUDGET_SECONDS = 60.0
#: Scheduler interval for this sweep (scheduler_worker GLOBAL_SWEEPERS).
#: Tenant rotation buckets by the sweep interval itself — bucketing by
#: the 20-minute recency window repeated the same starting tenant on
#: consecutive 15-minute passes.
SWEEP_INTERVAL_SECONDS = 15 * 60

_TENANTS_SQL = text("SELECT id FROM tenants WHERE is_active ORDER BY id")

_NEWEST_IMAGE_SQL = text(
    """
    SELECT pi.id AS image_id, pi.product_id AS product_id, pi.url AS url
    FROM product_images pi
    JOIN products p
      ON p.id = pi.product_id
     AND p.tenant_id = pi.tenant_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND pi.created_at >= :since
    ORDER BY pi.created_at DESC, pi.id DESC
    LIMIT 1
    """
)


def _sellable_statuses() -> list[str]:
    """The checkout gate's sellable vocabulary, read lazily.

    Same lazy-import precedent as the vision indexer: catalog rows are
    read as parameter-bound SQL (no new cross-module model import),
    and the status vocabulary comes from its single owner so shadow
    OCR can never read a draft/archived product the store cannot sell.
    """
    from app.modules.orders.service import SELLABLE_PRODUCT_STATUSES

    return sorted(SELLABLE_PRODUCT_STATUSES)


async def sweep_product_image_ocr_shadow(
    *,
    settings: Any = None,
    service: Any = None,
    session_factory: Any = None,
    storage: Any = None,
    now: datetime | None = None,
) -> int:
    """Run one shadow pass; return how many images were read.

    Injectable seams (settings/service/session_factory/storage) exist
    for tests; production callers pass nothing.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    if not getattr(settings, "pp_ocr_enabled", False) or not getattr(
        settings, "pp_ocr_product_shadow_enabled", False
    ):
        return 0
    service = service if service is not None else get_ocr_service()
    if service is None:
        # Flag on but the unit is not registered in this process (e.g.
        # the scheduler pool running without the OCR unit started).
        # Loud, counted as nothing read, never an exception.
        logger.warning("pp_ocr.shadow_service_missing")
        return 0
    if session_factory is None:
        from app.core import db as _db

        session_factory = _db.get_sessionmaker()
    if storage is None:
        from app.core.storage import get_storage

        storage = get_storage()

    now = now or datetime.now(UTC)
    since = now - RECENCY_WINDOW
    sellable = _sellable_statuses()
    deadline = time.monotonic() + PASS_BUDGET_SECONDS
    read = 0
    cached = 0
    skipped = 0
    attempts = 0

    async with session_factory() as session:
        tenant_ids = list((await session.execute(_TENANTS_SQL)).scalars().all())
    if not tenant_ids:
        return 0
    # Rotate the starting tenant by pass bucket so the per-pass caps
    # cannot permanently starve tenants later in id order.
    bucket = int(now.timestamp()) // SWEEP_INTERVAL_SECONDS
    offset = bucket % len(tenant_ids)
    tenant_ids = tenant_ids[offset:] + tenant_ids[:offset]

    for tenant_id in tenant_ids:
        # Inference cap counts real reads + skips only; cache hits ride
        # the attempts cap. Deadline is checked here AND enforced inside
        # each attempt with the remaining budget.
        if read - cached + skipped >= MAX_IMAGES_PER_PASS or attempts >= MAX_ATTEMPTS_PER_PASS:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            outcome = await asyncio.wait_for(
                _read_newest_image(
                    tenant_id=tenant_id,
                    since=since,
                    sellable=sellable,
                    service=service,
                    session_factory=session_factory,
                    storage=storage,
                    max_image_bytes=int(
                        getattr(settings, "pp_ocr_max_image_bytes", 8 * 1024 * 1024)
                    ),
                    deadline=deadline,
                ),
                timeout=remaining,
            )
        except TimeoutError:
            # The whole attempt (DB + fetch + submit) outlived the pass
            # budget. The OCR job itself is shielded inside the service,
            # so cancelling our wait never cancels shared inference.
            logger.warning("pp_ocr.shadow_pass_deadline tenant=%s", tenant_id)
            attempts += 1
            skipped += 1
            break
        if outcome == "none":
            # No recent sellable image for this tenant; not a skip and
            # consumes neither cap.
            continue
        attempts += 1
        if outcome == "read":
            read += 1
        elif outcome == "cached":
            read += 1
            cached += 1
        elif outcome == "skipped":
            skipped += 1
    if read or skipped:
        logger.info("pp_ocr.shadow_pass read=%d cached=%d skipped=%d", read, cached, skipped)
    return read


async def _read_newest_image(
    *,
    tenant_id: uuid.UUID,
    since: datetime,
    sellable: list[str],
    service: Any,
    session_factory: Any,
    storage: Any,
    max_image_bytes: int,
    deadline: float,
) -> str:
    """One tenant, one image. Returns "read" | "cached" | "skipped" | "none".

    ``deadline`` is the pass deadline (monotonic): fetch and submit each
    wait at most ``min(PER_IMAGE_WAIT_SECONDS, time remaining)``, so the
    two sequential waits together can never exceed the pass budget.
    """
    from app.core.db import bind_tenant

    try:
        async with session_factory() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                row = (
                    (
                        await session.execute(
                            _NEWEST_IMAGE_SQL,
                            {"tenant_id": tenant_id, "sellable": sellable, "since": since},
                        )
                    )
                    .mappings()
                    .first()
                )
        if row is None:
            return "none"
        fetched = await asyncio.wait_for(
            storage.read_product_image(row["url"], tenant_id=tenant_id, max_bytes=max_image_bytes),
            timeout=min(PER_IMAGE_WAIT_SECONDS, max(deadline - time.monotonic(), 0.0)),
        )
        evidence = await asyncio.wait_for(
            service.submit(fetched.data),
            timeout=min(PER_IMAGE_WAIT_SECONDS, max(deadline - time.monotonic(), 0.0)),
        )
    except TimeoutError:
        logger.warning("pp_ocr.shadow_timeout tenant=%s", tenant_id)
        return "skipped"
    except OcrError as exc:
        # Queue full / unavailable / invalid image: OCR yields to the
        # pools by design. Type only — never image content or text.
        logger.warning(
            "pp_ocr.shadow_unavailable tenant=%s error=%s", tenant_id, type(exc).__name__
        )
        return "skipped"
    except Exception as exc:  # noqa: BLE001 — shadow must never break the sweep
        logger.warning("pp_ocr.shadow_failed tenant=%s error=%s", tenant_id, type(exc).__name__)
        return "skipped"

    confidences = [line.confidence for line in evidence.lines]
    logger.info(
        "pp_ocr.shadow_read tenant=%s image=%s lines=%d mean_confidence=%.3f "
        "elapsed_ms=%.0f cached=%s model=%s",
        tenant_id,
        row["image_id"],
        len(evidence.lines),
        sum(confidences) / len(confidences) if confidences else 0.0,
        evidence.elapsed_ms,
        evidence.cached,
        evidence.model_name,
    )
    return "cached" if evidence.cached else "read"
