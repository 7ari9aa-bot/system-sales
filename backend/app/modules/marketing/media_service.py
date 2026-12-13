"""Marketing media service — measure product images, judge readiness.

Flag ``MARKETING_MEDIA_READINESS`` (Settings.marketing_media_readiness),
default ``off``:

- ``off``    — the routes answer 404 and nothing here runs; zero behaviour
  change anywhere (catalog upload/gallery paths are untouched).
- ``shadow`` — readiness reads work and assess/backfill MEASURE and report,
  but persist nothing. The operator sees exactly what would be recorded.
- ``on``     — measurements persist to ``marketing_media_metadata``.

An unrecognised value raises: a typo must never silently mean off while the
operator believes the surface is live (the v2-flags rule).

Cross-domain facts (products/variants/stock/gallery) are read with
parameter-bound SQL — the read-model precedent (customers/timeline,
conversations/inbox) — so this adds no new cross-module import edge.
Availability subtracts quarantined AND reserved, per inventory_balances'
contract. Bytes are fetched only through ``app.core.storage`` (SSRF-guarded
fetch for external URLs, tenant-prefix-checked key for our own uploads);
this service never opens a URL itself.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import get_storage
from app.modules.marketing.media_models import MarketingMediaMetadata
from app.modules.marketing.media_probe import (
    ImageFacts,
    ImageProbeError,
    QualityVerdict,
    assess_quality,
    probe_image,
)
from app.modules.marketing.readiness import (
    ImageFact,
    ProductFacts,
    ReadinessVerdict,
    evaluate_readiness,
)

logger = logging.getLogger(__name__)

OFF = "off"
SHADOW = "shadow"
ON = "on"
_ALLOWED_MODES = (OFF, SHADOW, ON)

# Same ceiling the catalog upload path enforces; a stored/external image
# larger than this is not fetched into memory to be measured.
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_BACKFILL_BATCH = 200
MAX_READINESS_PAGE = 200


def media_mode(settings: Any = None) -> str:
    """Resolve the flag; raise on an unrecognised value (never guess)."""
    settings = settings if settings is not None else get_settings()
    if getattr(settings, "ai_v2_kill_switch", False):
        return OFF
    raw = getattr(settings, "marketing_media_readiness", OFF)
    mode = str(raw or OFF).strip().lower()
    if mode not in _ALLOWED_MODES:
        raise ValueError(
            f"MARKETING_MEDIA_READINESS={raw!r} is not one of {_ALLOWED_MODES}; "
            "refusing to guess whether marketing media readiness is live"
        )
    return mode


@dataclass(frozen=True)
class AssessmentResult:
    image_id: str
    product_id: str
    status: str  # ok | unreadable | fetch_failed
    persisted: bool
    facts: ImageFacts | None = None
    quality: QualityVerdict | None = None
    error_reason: str | None = None
    error_detail: str | None = None


@dataclass(frozen=True)
class BackfillReport:
    dry_run: bool
    scanned: int
    ok: int
    unreadable: int
    fetch_failed: int
    remaining_unassessed: int
    results: tuple[AssessmentResult, ...]


class MarketingMediaService:
    """Static methods taking (session, tenant_id); flush, never commit."""

    # ---------------------------------------------------------- measure ----

    @staticmethod
    async def record_from_bytes(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        image_id: UUID,
        product_id: UUID,
        data: bytes,
        source: str,
        persist: bool,
    ) -> AssessmentResult:
        """Probe bytes already in hand (upload path / assess / backfill)."""
        try:
            facts = probe_image(data)
        except ImageProbeError as exc:
            result = AssessmentResult(
                image_id=str(image_id),
                product_id=str(product_id),
                status="unreadable",
                persisted=False,
                error_reason=exc.reason,
                error_detail=exc.detail or str(exc),
            )
            if persist:
                await MarketingMediaService._upsert(session, tenant_id, result, source=source)
                result = _with_persisted(result)
            return result
        verdict = assess_quality(facts)
        result = AssessmentResult(
            image_id=str(image_id),
            product_id=str(product_id),
            status="ok",
            persisted=False,
            facts=facts,
            quality=verdict,
        )
        if persist:
            await MarketingMediaService._upsert(session, tenant_id, result, source=source)
            result = _with_persisted(result)
        return result

    @staticmethod
    async def assess_image(
        session: AsyncSession,
        tenant_id: UUID,
        image_id: UUID,
        *,
        source: str = "assess",
        persist: bool,
        storage: Any = None,
    ) -> AssessmentResult:
        """Fetch one gallery image's bytes and measure them.

        A fetch failure is a recorded fact (``fetch_failed``), not an
        exception: readiness must be able to say the image could not be
        opened instead of silently treating it as unmeasured forever.
        """
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id, product_id, url FROM product_images "
                        "WHERE tenant_id = :tenant_id AND id = :image_id"
                    ),
                    {"tenant_id": tenant_id, "image_id": image_id},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise NotFoundError("product image not found")
        product_id = row["product_id"]
        try:
            data = await MarketingMediaService._fetch_bytes(
                row["url"], tenant_id=tenant_id, storage=storage
            )
        except Exception as exc:  # storage/network/scheme — recorded, not raised
            logger.warning(
                "marketing media fetch failed image=%s tenant=%s: %s",
                image_id,
                tenant_id,
                exc,
            )
            result = AssessmentResult(
                image_id=str(image_id),
                product_id=str(product_id),
                status="fetch_failed",
                persisted=False,
                error_reason="fetch_error",
                error_detail=str(exc)[:500],
            )
            if persist:
                await MarketingMediaService._upsert(session, tenant_id, result, source=source)
                result = _with_persisted(result)
            return result
        return await MarketingMediaService.record_from_bytes(
            session,
            tenant_id,
            image_id=image_id,
            product_id=product_id,
            data=data,
            source=source,
            persist=persist,
        )

    @staticmethod
    async def backfill(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        limit: int = 50,
        dry_run: bool = True,
        storage: Any = None,
    ) -> BackfillReport:
        """Measure gallery images that have no metadata row yet.

        Dry-run by default and whenever the caller says so: it fetches and
        probes (read-only) and reports what WOULD be recorded, persisting
        nothing. Bounded batch; call again to continue — already-measured
        images are skipped by the anti-join, so re-runs are idempotent.
        One bad image never aborts the batch.
        """
        if limit < 1 or limit > MAX_BACKFILL_BATCH:
            raise ValidationError(f"limit must be between 1 and {MAX_BACKFILL_BATCH}")
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT i.id FROM product_images i "
                        "LEFT JOIN marketing_media_metadata m "
                        "  ON m.tenant_id = i.tenant_id AND m.product_image_id = i.id "
                        "WHERE i.tenant_id = :tenant_id AND m.id IS NULL "
                        "ORDER BY i.created_at, i.id LIMIT :limit"
                    ),
                    {"tenant_id": tenant_id, "limit": limit},
                )
            )
            .scalars()
            .all()
        )
        results: list[AssessmentResult] = []
        for image_id in rows:
            results.append(
                await MarketingMediaService.assess_image(
                    session,
                    tenant_id,
                    image_id,
                    source="backfill",
                    persist=not dry_run,
                    storage=storage,
                )
            )
        remaining = (
            await session.execute(
                text(
                    "SELECT count(*) FROM product_images i "
                    "LEFT JOIN marketing_media_metadata m "
                    "  ON m.tenant_id = i.tenant_id AND m.product_image_id = i.id "
                    "WHERE i.tenant_id = :tenant_id AND m.id IS NULL"
                ),
                {"tenant_id": tenant_id},
            )
        ).scalar_one()
        return BackfillReport(
            dry_run=dry_run,
            scanned=len(results),
            ok=sum(1 for r in results if r.status == "ok"),
            unreadable=sum(1 for r in results if r.status == "unreadable"),
            fetch_failed=sum(1 for r in results if r.status == "fetch_failed"),
            remaining_unassessed=int(remaining),
            results=tuple(results),
        )

    # -------------------------------------------------------- readiness ----

    @staticmethod
    async def product_readiness(
        session: AsyncSession, tenant_id: UUID, product_id: UUID
    ) -> ReadinessVerdict:
        facts = await MarketingMediaService._product_facts(session, tenant_id, [product_id])
        if not facts:
            raise NotFoundError("product not found")
        return evaluate_readiness(facts[0])

    @staticmethod
    async def list_readiness(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
        only_not_ready: bool = False,
    ) -> tuple[list[ReadinessVerdict], int]:
        """One page of verdicts + total product count for the tenant.

        ``only_not_ready`` filters AFTER evaluation (the verdict is the
        product of several facts, not a column), so it filters within the
        requested page; callers page through with offset. Documented here
        rather than pretending it is a global filter.
        """
        if limit < 1 or limit > MAX_READINESS_PAGE:
            raise ValidationError(f"limit must be between 1 and {MAX_READINESS_PAGE}")
        if offset < 0:
            raise ValidationError("offset must be >= 0")
        total = (
            await session.execute(
                text("SELECT count(*) FROM products WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
        ).scalar_one()
        ids = (
            (
                await session.execute(
                    text(
                        "SELECT id FROM products WHERE tenant_id = :tenant_id "
                        "ORDER BY created_at, id LIMIT :limit OFFSET :offset"
                    ),
                    {"tenant_id": tenant_id, "limit": limit, "offset": offset},
                )
            )
            .scalars()
            .all()
        )
        facts = await MarketingMediaService._product_facts(session, tenant_id, list(ids))
        verdicts = [evaluate_readiness(f) for f in facts]
        if only_not_ready:
            verdicts = [v for v in verdicts if not v.ready]
        return verdicts, int(total)

    @staticmethod
    async def readiness_for_products(
        session: AsyncSession, tenant_id: UUID, product_ids: list[UUID]
    ) -> dict[str, tuple[bool, tuple[str, ...]]]:
        """Batch readiness verdicts keyed by product id (event consumer).

        Missing products are simply absent from the dict; the caller
        treats unknown as blocked, never as ready.
        """
        if not product_ids:
            return {}
        facts = await MarketingMediaService._product_facts(session, tenant_id, product_ids)
        out: dict[str, tuple[bool, tuple[str, ...]]] = {}
        for fact in facts:
            verdict = evaluate_readiness(fact)
            out[verdict.product_id] = (
                verdict.ready,
                tuple(issue.code for issue in verdict.blockers),
            )
        return out

    # ------------------------------------------------------------ inner ----

    @staticmethod
    async def _fetch_bytes(url: str, *, tenant_id: UUID, storage: Any = None) -> bytes:
        storage = storage if storage is not None else get_storage()
        if url.startswith("s3://"):
            key = url[len("s3://") :]
            # Same tenant-prefix rule resolve_product_image_url enforces:
            # never read another tenant's object by a crafted gallery row.
            prefix = f"product-images/{tenant_id}/"
            filename = key[len(prefix) :] if key.startswith(prefix) else ""
            if not filename or "/" in filename:
                raise ValidationError("product image key is outside the tenant image prefix")
            fetched = await storage.read_object(key, max_bytes=MAX_IMAGE_BYTES)
            return fetched.data
        if url.startswith(("https://", "http://")):
            fetched = await storage.fetch(url, max_bytes=MAX_IMAGE_BYTES)
            return fetched.data
        raise ValidationError("product image url scheme is not fetchable")

    @staticmethod
    async def _upsert(
        session: AsyncSession,
        tenant_id: UUID,
        result: AssessmentResult,
        *,
        source: str,
    ) -> None:
        existing = (
            await session.execute(
                select(MarketingMediaMetadata).where(
                    MarketingMediaMetadata.tenant_id == tenant_id,
                    MarketingMediaMetadata.product_image_id == UUID(result.image_id),
                )
            )
        ).scalar_one_or_none()
        row = existing or MarketingMediaMetadata(
            tenant_id=tenant_id,
            product_image_id=UUID(result.image_id),
            product_id=UUID(result.product_id),
        )
        facts, verdict = result.facts, result.quality
        row.product_id = UUID(result.product_id)
        row.status = result.status
        row.format = facts.format if facts else None
        row.width = facts.width if facts else None
        row.height = facts.height if facts else None
        row.byte_size = facts.byte_size if facts else None
        row.sha256 = facts.sha256 if facts else None
        row.quality = verdict.tier if verdict else None
        row.issues = list(verdict.issues) if verdict else []
        row.source = source
        row.error_reason = result.error_reason
        row.error_detail = result.error_detail
        row.assessed_at = datetime.now(UTC)
        if existing is None:
            session.add(row)
        await session.flush()

    @staticmethod
    async def _product_facts(
        session: AsyncSession, tenant_id: UUID, product_ids: list[UUID]
    ) -> list[ProductFacts]:
        if not product_ids:
            return []
        products = (
            (
                await session.execute(
                    text(
                        "SELECT p.id, p.title, p.status, p.description, "
                        "  count(v.id) FILTER (WHERE v.is_active) AS active_variants, "
                        "  count(v.id) FILTER (WHERE v.is_active AND v.price > 0) "
                        "    AS priced_variants, "
                        "  min(v.price) FILTER (WHERE v.is_active AND v.price > 0) AS min_price, "
                        "  EXISTS (SELECT 1 FROM inventory_balances b "
                        "          JOIN product_variants bv ON bv.id = b.variant_id "
                        "          WHERE b.tenant_id = p.tenant_id AND bv.product_id = p.id "
                        "            AND bv.is_active) AS stock_tracked, "
                        "  COALESCE((SELECT sum(b.on_hand - b.quarantined - b.reserved) "
                        "            FROM inventory_balances b "
                        "            JOIN product_variants bv ON bv.id = b.variant_id "
                        "            WHERE b.tenant_id = p.tenant_id AND bv.product_id = p.id "
                        "              AND bv.is_active), 0) AS available_units "
                        "FROM products p "
                        "LEFT JOIN product_variants v "
                        "  ON v.tenant_id = p.tenant_id AND v.product_id = p.id "
                        "WHERE p.tenant_id = :tenant_id AND p.id = ANY(:product_ids) "
                        "GROUP BY p.id, p.title, p.status, p.description"
                    ),
                    {"tenant_id": tenant_id, "product_ids": product_ids},
                )
            )
            .mappings()
            .all()
        )
        by_id = {row["id"]: row for row in products}

        image_rows = (
            (
                await session.execute(
                    text(
                        "SELECT i.id, i.product_id, m.status, m.quality, m.width, m.height, "
                        "       m.issues, (m.id IS NOT NULL) AS assessed, "
                        "       EXISTS (SELECT 1 FROM marketing_media_metadata other "
                        "               WHERE other.tenant_id = i.tenant_id "
                        "                 AND m.sha256 IS NOT NULL "
                        "                 AND other.sha256 = m.sha256 "
                        "                 AND other.product_id <> i.product_id) "
                        "AS duplicate_elsewhere "
                        "FROM product_images i "
                        "LEFT JOIN marketing_media_metadata m "
                        "  ON m.tenant_id = i.tenant_id AND m.product_image_id = i.id "
                        "WHERE i.tenant_id = :tenant_id AND i.product_id = ANY(:product_ids) "
                        "ORDER BY i.position, i.created_at, i.id"
                    ),
                    {"tenant_id": tenant_id, "product_ids": product_ids},
                )
            )
            .mappings()
            .all()
        )
        images_by_product: dict[UUID, list[ImageFact]] = {}
        duplicate_by_product: dict[UUID, bool] = {}
        for row in image_rows:
            images_by_product.setdefault(row["product_id"], []).append(
                ImageFact(
                    image_id=str(row["id"]),
                    assessed=bool(row["assessed"]),
                    status=row["status"],
                    quality=row["quality"],
                    width=row["width"],
                    height=row["height"],
                    issues=tuple(row["issues"] or ()),
                )
            )
            if row["duplicate_elsewhere"]:
                duplicate_by_product[row["product_id"]] = True

        facts: list[ProductFacts] = []
        for product_id in product_ids:
            row = by_id.get(product_id)
            if row is None:
                continue
            facts.append(
                ProductFacts(
                    product_id=str(product_id),
                    title=row["title"] or "",
                    status=row["status"],
                    description=row["description"],
                    active_variant_count=int(row["active_variants"] or 0),
                    priced_variant_count=int(row["priced_variants"] or 0),
                    min_price=str(row["min_price"]) if row["min_price"] is not None else None,
                    stock_tracked=bool(row["stock_tracked"]),
                    available_units=int(row["available_units"] or 0),
                    images=tuple(images_by_product.get(product_id, ())),
                    duplicate_image_of_other_product=duplicate_by_product.get(product_id, False),
                )
            )
        return facts


def _with_persisted(result: AssessmentResult) -> AssessmentResult:
    return AssessmentResult(
        image_id=result.image_id,
        product_id=result.product_id,
        status=result.status,
        persisted=True,
        facts=result.facts,
        quality=result.quality,
        error_reason=result.error_reason,
        error_detail=result.error_detail,
    )
