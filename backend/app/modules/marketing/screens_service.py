"""Brand Marketing screens service: Library, Brand Brain, Insights,
Accounts/settings, and the full approval preview.

Read models over real tables only — empty means empty, unknown means
unknown, nothing is invented to fill a screen. Merchant writes are
screen-only (WriteCtx in the router); the assistant can never call the
write functions here, and its Control API grants are revocable rows
this service enforces.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing import workspace_service as svc
from app.modules.marketing.capabilities import GRANTABLE
from app.modules.marketing.fact_provider import fetch_snapshot, load_channel_account
from app.modules.marketing.publishing.flags import publish_gate_mode
from app.modules.marketing.publishing.models import MarketingPublishRecord
from app.modules.marketing.screens_models import (
    ASSET_KINDS,
    CHECK_STATUSES,
    EXPERIMENT_STATUSES,
    KNOWLEDGE_LAYERS,
    RIGHTS_STATUSES,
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
    MarketingStudioSpec,
)
from app.modules.marketing.studio.spec import from_canonical
from app.modules.marketing.workspace_models import (
    MarketingControlEvent,
    MarketingPlanItem,
)

AUTONOMY_LEVELS = {
    0: {"code": "A0", "label_ar": "موافقة على كل منشور قبل أي خطوة"},
    1: {"code": "A1", "label_ar": "تجهيز وجدولة مقترحة، والموافقة منك"},
    2: {"code": "A2", "label_ar": "جدولة داخل حدود وافقت عليها، مع إيقاف فوري"},
    3: {"code": "A3", "label_ar": "تشغيل واسع داخل الدستور، ومراجعة دورية منك"},
}


class ScreensError(svc.WorkspaceError):
    pass


# --- Library ---------------------------------------------------------------


LIBRARY_SCAN_CAP = 2000
LIBRARY_SORTS = ("title", "kind", "usage_count")


async def library(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    limit: int = 100,
    offset: int = 0,
    q: str | None = None,
    kind: str | None = None,
    rights_status: str | None = None,
    check_status: str | None = None,
    product_id: str | None = None,
    channel: str | None = None,
    sort: str | None = None,
) -> dict:
    """Originals (product photos + measured metadata), rendered studio
    artifacts, merchant-registered generated/template assets, and the
    templates specs actually use. Rights/check/usage per asset.

    Search/filter/pagination run over the unified item set (templates
    included as items, and still mirrored in ``templates`` for the
    existing screen). Each source scan is bounded; ``truncated`` says
    honestly when a source hit the cap instead of pretending the page
    is the whole library. ``empty`` keeps its old meaning (the library
    itself is empty); a filter with no hits is ``total == 0`` with
    ``has_any`` true.
    """
    if limit < 1 or limit > 200:
        raise ScreensError("limit must be between 1 and 200")
    if offset < 0:
        raise ScreensError("offset must not be negative")
    if kind is not None and kind not in ASSET_KINDS:
        raise ScreensError(f"unknown asset kind {kind!r}")
    if rights_status is not None and rights_status not in RIGHTS_STATUSES:
        raise ScreensError(f"unknown rights status {rights_status!r}")
    if check_status is not None and check_status not in CHECK_STATUSES:
        raise ScreensError(f"unknown check status {check_status!r}")
    if channel is not None and channel not in ("facebook", "instagram"):
        raise ScreensError(f"unknown channel {channel!r}")
    if sort is not None and sort not in LIBRARY_SORTS:
        raise ScreensError(f"unknown library sort {sort!r}")
    scan = LIBRARY_SCAN_CAP + 1
    truncated = False
    originals = (
        (
            await session.execute(
                text(
                    """
                    SELECT CAST(i.id AS TEXT) AS id, i.url, i.alt,
                           CAST(i.product_id AS TEXT) AS product_id,
                           p.title AS product_title,
                           m.status AS check_status, m.quality, m.width, m.height,
                           m.sha256, m.issues
                    FROM product_images i
                    JOIN products p
                      ON p.id = i.product_id AND p.tenant_id = i.tenant_id
                    LEFT JOIN public.marketing_media_metadata m
                      ON m.tenant_id = i.tenant_id AND m.product_image_id = i.id
                    WHERE i.tenant_id = :t
                    ORDER BY p.title, i.position
                    LIMIT :limit
                    """
                ),
                {"t": str(tenant_id), "limit": scan},
            )
        )
        .mappings()
        .all()
    )
    truncated = truncated or len(originals) > LIBRARY_SCAN_CAP
    originals = originals[:LIBRARY_SCAN_CAP]
    # Usage of an original = specs whose product layer pins its hash.
    specs = list(
        (
            await session.execute(
                select(MarketingStudioSpec)
                .where(MarketingStudioSpec.tenant_id == tenant_id)
                .limit(scan)
            )
        )
        .scalars()
        .all()
    )
    truncated = truncated or len(specs) > LIBRARY_SCAN_CAP
    specs = specs[:LIBRARY_SCAN_CAP]
    hash_use: dict[str, int] = {}
    template_use: dict[str, dict] = {}
    for row in specs:
        canonical = row.spec_canonical or {}
        for layer in canonical.get("layers", []):
            pin = layer.get("image_sha256")
            if pin:
                hash_use[pin] = hash_use.get(pin, 0) + 1
        for slide in canonical.get("slides", []):
            pin = slide.get("image_sha256")
            if pin:
                hash_use[pin] = hash_use.get(pin, 0) + 1
        template = canonical.get("template") or {}
        if template.get("template_id"):
            key = f"{template['template_id']}@{template.get('template_version', 1)}"
            entry = template_use.setdefault(
                key,
                {
                    "id": key,
                    "kind": "template",
                    "title": str(template["template_id"]),
                    "version": template.get("template_version", 1),
                    "usage_count": 0,
                    "rights_status": "owned",
                    "check_status": "ok",
                    "source": "studio_specs",
                },
            )
            entry["usage_count"] += 1
    assets = []
    for row in originals:
        assets.append(
            {
                "id": row["id"],
                "kind": "original",
                "title": row["alt"] or row["product_title"],
                "product_id": row["product_id"],
                "product_title": row["product_title"],
                "storage_ref": row["url"],
                "sha256": row["sha256"],
                "width": row["width"],
                "height": row["height"],
                "quality": row["quality"],
                # Catalog photos are the merchant's own gallery; rights
                # are still stated, not assumed for external reuse.
                "rights_status": "owned",
                "check_status": row["check_status"] or "unchecked",
                "issues": row["issues"] or [],
                "usage_count": hash_use.get(row["sha256"] or "", 0),
                "source": "product_images",
            }
        )
    rendered = list(
        (
            await session.execute(
                select(MarketingStudioArtifact, MarketingStudioSpec.spec_id)
                .join(
                    MarketingStudioSpec,
                    MarketingStudioSpec.id == MarketingStudioArtifact.spec_row_id,
                )
                .where(MarketingStudioArtifact.tenant_id == tenant_id)
                .order_by(MarketingStudioArtifact.created_at.desc())
                .limit(scan)
            )
        ).all()
    )
    truncated = truncated or len(rendered) > LIBRARY_SCAN_CAP
    rendered = rendered[:LIBRARY_SCAN_CAP]
    for artifact, spec_id in rendered:
        assets.append(
            {
                "id": str(artifact.id),
                "kind": "rendered",
                "title": f"{spec_id} — {artifact.channel}/{artifact.target_format}",
                "spec_id": spec_id,
                "channel": artifact.channel,
                "storage_ref": artifact.storage_ref,
                "sha256": artifact.artifact_hash,
                "width": artifact.width,
                "height": artifact.height,
                "rights_status": "owned",
                "check_status": "ok" if artifact.storage_ref else "unchecked",
                "usage_count": 1,
                "source": "studio_artifacts",
            }
        )
    registered = list(
        (
            await session.execute(
                select(MarketingLibraryAsset)
                .where(MarketingLibraryAsset.tenant_id == tenant_id)
                .order_by(MarketingLibraryAsset.created_at.desc())
                .limit(scan)
            )
        )
        .scalars()
        .all()
    )
    truncated = truncated or len(registered) > LIBRARY_SCAN_CAP
    registered = registered[:LIBRARY_SCAN_CAP]
    for asset in registered:
        assets.append(_asset_out(asset))
    assets.extend(sorted(template_use.values(), key=lambda t: t["title"]))
    has_any = bool(assets)

    needle = q.strip().casefold() if q and q.strip() else None

    def matches(asset: dict) -> bool:
        if kind and asset["kind"] != kind:
            return False
        if rights_status and asset.get("rights_status") != rights_status:
            return False
        if check_status and asset.get("check_status") != check_status:
            return False
        if product_id and str(asset.get("product_id") or "") != product_id:
            return False
        if channel and asset.get("channel") != channel:
            return False
        if needle:
            haystack = " ".join(
                str(asset.get(field) or "")
                for field in ("title", "product_title", "spec_id", "id", "kind")
            ).casefold()
            if needle not in haystack:
                return False
        return True

    filtered = [asset for asset in assets if matches(asset)]
    if sort == "title":
        filtered.sort(key=lambda a: str(a.get("title") or "").casefold())
    elif sort == "kind":
        filtered.sort(key=lambda a: (a["kind"], str(a.get("title") or "").casefold()))
    elif sort == "usage_count":
        filtered.sort(key=lambda a: (-int(a.get("usage_count") or 0), str(a.get("title") or "")))
    counts = {asset_kind: 0 for asset_kind in ASSET_KINDS}
    for asset in filtered:
        counts[asset["kind"]] = counts.get(asset["kind"], 0) + 1
    page = filtered[offset : offset + limit]
    return {
        "assets": page,
        "items": page,
        "templates": [asset for asset in page if asset["kind"] == "template"],
        "counts": counts,
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(page) < len(filtered),
        "has_any": has_any,
        "truncated": truncated,
        "filters": {
            "q": q,
            "kind": kind,
            "rights_status": rights_status,
            "check_status": check_status,
            "product_id": product_id,
            "channel": channel,
            "sort": sort,
        },
        "empty": not has_any,
    }


def _asset_out(asset: MarketingLibraryAsset) -> dict:
    return {
        "id": str(asset.id),
        "kind": asset.kind,
        "title": asset.title,
        "storage_ref": asset.storage_ref,
        "sha256": asset.sha256,
        "product_id": asset.product_id,
        "rights_status": asset.rights_status,
        "rights_note": asset.rights_note,
        "check_status": asset.check_status,
        "usage_count": asset.usage_count,
        "last_used_at": asset.last_used_at.isoformat() if asset.last_used_at else None,
        "source": "library_assets",
    }


async def register_asset(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    kind: str,
    title: str,
    storage_ref: str,
    rights_status: str = "unknown",
    rights_note: str | None = None,
    sha256: str | None = None,
    product_id: str | None = None,
) -> dict:
    if kind not in ASSET_KINDS or kind == "rendered":
        raise ScreensError("asset kind must be original, generated, or template")
    if rights_status not in RIGHTS_STATUSES:
        raise ScreensError(f"unknown rights_status {rights_status!r}")
    if not title.strip() or not storage_ref.strip():
        raise ScreensError("asset needs a title and a storage reference")
    asset = MarketingLibraryAsset(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        kind=kind,
        title=title.strip()[:255],
        storage_ref=storage_ref.strip(),
        sha256=sha256,
        product_id=product_id,
        rights_status=rights_status,
        rights_note=rights_note,
        # Registration is not measurement: unchecked until probed.
        check_status="unchecked",
        created_by=actor_id,
    )
    session.add(asset)
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="library_register_asset",
        allowed=True,
        target_ref=str(asset.id),
        detail={"kind": kind, "rights_status": rights_status},
    )
    return _asset_out(asset)


async def update_asset_rights(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    asset_id: uuid.UUID,
    rights_status: str,
    rights_note: str | None = None,
    check_status: str | None = None,
) -> dict:
    if rights_status not in RIGHTS_STATUSES:
        raise ScreensError(f"unknown rights_status {rights_status!r}")
    if check_status is not None and check_status not in CHECK_STATUSES:
        raise ScreensError(f"unknown check_status {check_status!r}")
    asset = (
        await session.execute(
            select(MarketingLibraryAsset).where(
                MarketingLibraryAsset.tenant_id == tenant_id,
                MarketingLibraryAsset.id == asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise ScreensError("library asset not found")
    asset.rights_status = rights_status
    if rights_note is not None:
        asset.rights_note = rights_note
    if check_status is not None:
        asset.check_status = check_status
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="library_asset_rights",
        allowed=True,
        target_ref=str(asset.id),
        detail={"rights_status": rights_status},
    )
    return _asset_out(asset)


# --- Brand Brain -----------------------------------------------------------


def _constitution_out(row: MarketingBrandConstitution | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.id),
        "version": row.version,
        "status": row.status,
        "layers": row.layers or [],
        "golden_set": row.golden_set or [],
        "created_by": row.created_by,
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def _constitutions(session, tenant_id) -> list[MarketingBrandConstitution]:
    return list(
        (
            await session.execute(
                select(MarketingBrandConstitution)
                .where(MarketingBrandConstitution.tenant_id == tenant_id)
                .order_by(MarketingBrandConstitution.version.desc())
            )
        )
        .scalars()
        .all()
    )


async def brand_brain(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    versions = await _constitutions(session, tenant_id)
    active = next((v for v in versions if v.status == "active"), None)
    current = active or (versions[0] if versions else None)
    profile = await svc.get_profile(session, tenant_id)
    feedback = list(
        (
            await session.execute(
                select(MarketingFeedbackEvent)
                .where(MarketingFeedbackEvent.tenant_id == tenant_id)
                .order_by(MarketingFeedbackEvent.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    layers = (current.layers if current else []) or []
    return {
        "constitution": _constitution_out(current),
        "versions": [
            {
                "version": v.version,
                "status": v.status,
                "created_by": v.created_by,
                "entries": len(v.layers or []),
                "golden": len(v.golden_set or []),
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in versions
        ],
        "knowledge_layers": list(KNOWLEDGE_LAYERS),
        "unconfirmed_inferred": [
            e for e in layers if e.get("source") == "inferred" and not e.get("confirmed")
        ],
        # The activation profile is system-collected fact, shown as its
        # own layer — never merged into the merchant constitution.
        "system_profile": profile.profile if profile else None,
        "feedback_ledger": [_feedback_out(f) for f in feedback],
        "empty": current is None,
    }


def _feedback_out(event: MarketingFeedbackEvent) -> dict:
    return {
        "id": str(event.id),
        "spec_id": event.spec_id,
        "kind": event.kind,
        "reason": event.reason,
        "actor_kind": event.actor_kind,
        "actor_id": event.actor_id,
        "detail": event.detail or {},
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def _clean_entries(entries: list[dict]) -> list[dict]:
    cleaned = []
    for entry in entries:
        layer = str(entry.get("layer") or "constitution")
        if layer not in KNOWLEDGE_LAYERS:
            raise ScreensError(f"unknown knowledge layer {layer!r}")
        text_value = str(entry.get("text") or "").strip()
        if not text_value:
            raise ScreensError("constitution entry needs text")
        source = str(entry.get("source") or "merchant")
        if source not in ("merchant", "inferred", "system"):
            raise ScreensError(f"unknown entry source {source!r}")
        cleaned.append(
            {
                "id": str(entry.get("id") or uuid.uuid4()),
                "layer": layer,
                "text": text_value[:2000],
                "source": source,
                # Merchant-written entries are confirmed by authorship;
                # inferred ones stay unconfirmed until the merchant acts.
                "confirmed": bool(entry.get("confirmed")) or source == "merchant",
            }
        )
    return cleaned


async def save_constitution(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    entries: list[dict],
    golden_set: list[dict] | None = None,
    activate: bool = True,
    now: datetime | None = None,
) -> dict:
    """Mint a new constitution version. The old active version is
    superseded, never edited in place — history stays replayable."""
    now = now or datetime.now(UTC)
    versions = await _constitutions(session, tenant_id)
    current = versions[0] if versions else None
    row = MarketingBrandConstitution(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        version=(current.version + 1) if current else 1,
        status="active" if activate else "draft",
        layers=_clean_entries(entries),
        golden_set=golden_set
        if golden_set is not None
        else list(current.golden_set or [])
        if current
        else [],
        created_by=actor_id,
        activated_at=now if activate else None,
    )
    if activate:
        for old in versions:
            if old.status == "active":
                old.status = "superseded"
    session.add(row)
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="brand_constitution_save",
        allowed=True,
        target_ref=str(row.version),
        detail={"entries": len(row.layers)},
    )
    return _constitution_out(row)


async def confirm_inferred(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    entry_id: str,
    accept: bool = True,
    now: datetime | None = None,
) -> dict:
    """Merchant confirms (or drops) one inferred entry. Either way a new
    version is minted; inferred knowledge never silently becomes fact."""
    versions = await _constitutions(session, tenant_id)
    current = next((v for v in versions if v.status == "active"), None) or (
        versions[0] if versions else None
    )
    if current is None:
        raise ScreensError("no brand constitution yet")
    entries = [dict(e) for e in (current.layers or [])]
    match = next((e for e in entries if str(e.get("id")) == entry_id), None)
    if match is None:
        raise ScreensError("constitution entry not found")
    if match.get("source") != "inferred" or match.get("confirmed"):
        raise ScreensError("entry is not an unconfirmed inference")
    if accept:
        match["confirmed"] = True
        match["source"] = "merchant"
    else:
        entries = [e for e in entries if str(e.get("id")) != entry_id]
    return await save_constitution(
        session,
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        actor_id=actor_id,
        entries=entries,
        golden_set=list(current.golden_set or []),
        activate=True,
        now=now,
    )


async def add_golden_case(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    title: str,
    expected: str,
    spec_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    if not title.strip() or not expected.strip():
        raise ScreensError("golden case needs a title and the expected outcome")
    versions = await _constitutions(session, tenant_id)
    current = next((v for v in versions if v.status == "active"), None) or (
        versions[0] if versions else None
    )
    golden = list(current.golden_set or []) if current else []
    golden.append(
        {
            "id": str(uuid.uuid4()),
            "title": title.strip()[:255],
            "expected": expected.strip()[:2000],
            "spec_id": spec_id,
            "added_by": actor_id,
        }
    )
    return await save_constitution(
        session,
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        actor_id=actor_id,
        entries=list(current.layers or []) if current else [],
        golden_set=golden,
        activate=True,
        now=now,
    )


async def record_feedback(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_kind: str,
    actor_id: str,
    kind: str,
    spec_id: str | None = None,
    reason: str | None = None,
    detail: dict | None = None,
) -> MarketingFeedbackEvent:
    if actor_kind not in ("merchant", "assistant", "system"):
        raise ScreensError(f"unknown actor_kind {actor_kind!r}")
    event = MarketingFeedbackEvent(
        tenant_id=tenant_id,
        spec_id=spec_id,
        kind=kind,
        reason=reason,
        actor_kind=actor_kind,
        actor_id=actor_id,
        detail=detail or {},
    )
    session.add(event)
    await session.flush()
    return event


# --- Insights --------------------------------------------------------------


async def record_cost_event(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    role: str,
    model_id: str | None,
    cost_usd: Decimal | None,
    price_verification: str = "unverified",
    spec_id: str | None = None,
    request_ref: str | None = None,
) -> MarketingCostEvent:
    event = MarketingCostEvent(
        tenant_id=tenant_id,
        role=role,
        model_id=model_id,
        spec_id=spec_id,
        cost_usd=cost_usd,
        price_verification=price_verification,
        request_ref=request_ref,
    )
    session.add(event)
    await session.flush()
    return event


def _publish_out(record: MarketingPublishRecord) -> dict:
    return {
        "id": str(record.id),
        "platform": record.platform,
        "account_id": record.account_id,
        "media_format": record.media_format,
        "status": record.status,
        "caption": record.caption,
        "scheduled_at": record.scheduled_at.isoformat() if record.scheduled_at else None,
        "published_at": record.published_at.isoformat() if record.published_at else None,
        "provider_permalink": record.provider_permalink,
        "blocked_reasons": record.blocked_reasons or [],
        "attempts": record.attempts,
    }


async def insights(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    channel: str | None = None,
    campaign_id: uuid.UUID | None = None,
) -> dict:
    """Performance + experiments + Trust Ledger + cost per accepted
    post. Every number names its source; absent data is stated.

    Filters: date range (publish/plan by scheduled time, the rest by
    creation), channel (facebook/instagram — publish/plan only), and
    campaign (a week-plan id — its items and their linked publish
    records/content). Sections a filter cannot honestly attribute
    (experiments/trust under channel/campaign, cost under channel)
    answer null/empty with a note instead of an invented zero.
    Platform performance (reach/engagement) is not measured yet and
    stays null — never estimated.
    """
    from app.modules.marketing.workspace_models import MarketingWeekPlan

    def aware(value):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    start, end = aware(date_from), aware(date_to)
    if start and end and end <= start:
        raise ScreensError("date range end must be after its start")
    if channel is not None and channel not in ("facebook", "instagram"):
        raise ScreensError(f"unknown channel {channel!r}")
    notes: list[str] = []

    campaign_spec_ids: list[str] | None = None
    campaign_record_ids: list[uuid.UUID] | None = None
    if campaign_id is not None:
        plan = (
            await session.execute(
                select(MarketingWeekPlan).where(
                    MarketingWeekPlan.tenant_id == tenant_id,
                    MarketingWeekPlan.id == campaign_id,
                )
            )
        ).scalar_one_or_none()
        if plan is None:
            raise ScreensError("campaign not found")
        campaign_items = list(
            (
                await session.execute(
                    select(MarketingPlanItem).where(
                        MarketingPlanItem.tenant_id == tenant_id,
                        MarketingPlanItem.plan_id == campaign_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        campaign_spec_ids = sorted({i.spec_id for i in campaign_items if i.spec_id})
        campaign_record_ids = [i.publish_record_id for i in campaign_items if i.publish_record_id]

    record_where = [MarketingPublishRecord.tenant_id == tenant_id]
    if start:
        record_where.append(MarketingPublishRecord.scheduled_at >= start)
    if end:
        record_where.append(MarketingPublishRecord.scheduled_at < end)
    if channel:
        record_where.append(MarketingPublishRecord.platform == channel)
    if campaign_record_ids is not None:
        record_where.append(MarketingPublishRecord.id.in_(campaign_record_ids or [uuid.uuid4()]))
    counts = {
        status: int(n)
        for status, n in (
            await session.execute(
                select(MarketingPublishRecord.status, func.count())
                .where(*record_where)
                .group_by(MarketingPublishRecord.status)
            )
        ).all()
    }
    recent = list(
        (
            await session.execute(
                select(MarketingPublishRecord)
                .where(*record_where)
                .order_by(MarketingPublishRecord.scheduled_at.desc())
                .limit(30)
            )
        )
        .scalars()
        .all()
    )
    item_where = [MarketingPlanItem.tenant_id == tenant_id]
    if start:
        item_where.append(MarketingPlanItem.scheduled_at >= start)
    if end:
        item_where.append(MarketingPlanItem.scheduled_at < end)
    if channel:
        item_where.append(MarketingPlanItem.channel == channel)
    if campaign_id is not None:
        item_where.append(MarketingPlanItem.plan_id == campaign_id)
    item_counts = {
        status: int(n)
        for status, n in (
            await session.execute(
                select(MarketingPlanItem.status, func.count())
                .where(*item_where)
                .group_by(MarketingPlanItem.status)
            )
        ).all()
    }

    attributable = channel is None and campaign_id is None
    if attributable:
        trust_where = [MarketingControlEvent.tenant_id == tenant_id]
        if start:
            trust_where.append(MarketingControlEvent.created_at >= start)
        if end:
            trust_where.append(MarketingControlEvent.created_at < end)
        trust = list(
            (
                await session.execute(
                    select(MarketingControlEvent)
                    .where(*trust_where)
                    .order_by(MarketingControlEvent.created_at.desc())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
        refused: int | None = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(MarketingControlEvent)
                    .where(*trust_where, MarketingControlEvent.allowed.is_(False))
                )
            ).scalar_one()
        )
        experiment_where = [MarketingExperiment.tenant_id == tenant_id]
        if start:
            experiment_where.append(MarketingExperiment.created_at >= start)
        if end:
            experiment_where.append(MarketingExperiment.created_at < end)
        experiments = list(
            (
                await session.execute(
                    select(MarketingExperiment)
                    .where(*experiment_where)
                    .order_by(MarketingExperiment.created_at.desc())
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )
    else:
        trust = []
        refused = None
        experiments = []
        notes.append("سجل الثقة والتجارب غير مرتبطين بقناة أو حملة، فلا يظهران تحت هذا المرشح.")

    if channel is not None:
        cost = {
            "accepted_posts": None,
            "model_calls": None,
            "priced_calls": None,
            "unpriced_calls": None,
            "total_cost_usd": None,
            "cost_per_accepted_post_usd": None,
            "note": "تكلفة النموذج غير مرتبطة بقناة، فلن نعرض رقمًا منسوبًا خطأ.",
        }
    else:
        approval_where = [
            MarketingStudioApproval.tenant_id == tenant_id,
            MarketingStudioApproval.decision == "approved",
        ]
        if start:
            approval_where.append(MarketingStudioApproval.created_at >= start)
        if end:
            approval_where.append(MarketingStudioApproval.created_at < end)
        if campaign_spec_ids is not None:
            approval_where.append(
                MarketingStudioApproval.spec_row_id.in_(
                    select(MarketingStudioSpec.id).where(
                        MarketingStudioSpec.tenant_id == tenant_id,
                        MarketingStudioSpec.spec_id.in_(campaign_spec_ids or [""]),
                    )
                )
            )
        accepted = int(
            (
                await session.execute(
                    select(func.count(func.distinct(MarketingStudioApproval.spec_row_id))).where(
                        *approval_where
                    )
                )
            ).scalar_one()
        )
        cost_where = [MarketingCostEvent.tenant_id == tenant_id]
        if start:
            cost_where.append(MarketingCostEvent.created_at >= start)
        if end:
            cost_where.append(MarketingCostEvent.created_at < end)
        if campaign_spec_ids is not None:
            cost_where.append(MarketingCostEvent.spec_id.in_(campaign_spec_ids or [""]))
        cost_row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(MarketingCostEvent.cost_usd), 0),
                    func.count(MarketingCostEvent.id),
                    func.count(MarketingCostEvent.cost_usd),
                ).where(*cost_where)
            )
        ).one()
        total_cost, cost_calls, priced_calls = (
            Decimal(str(cost_row[0] or 0)),
            int(cost_row[1]),
            int(cost_row[2]),
        )
        unpriced = cost_calls - priced_calls
        if accepted and priced_calls:
            cost_per_accepted = str((total_cost / accepted).quantize(Decimal("0.0001")))
            cost_note = None
        else:
            cost_per_accepted = None
            cost_note = (
                "لا توجد بعد منشورات مقبولة أو تكلفة نموذج مسجلة بسعر معروف، فلن نعرض رقمًا مخترعًا."
            )
        cost = {
            "accepted_posts": accepted,
            "model_calls": cost_calls,
            "priced_calls": priced_calls,
            "unpriced_calls": unpriced,
            "total_cost_usd": str(total_cost) if priced_calls else None,
            "cost_per_accepted_post_usd": cost_per_accepted,
            "note": cost_note,
        }
    return {
        "filters": {
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
            "channel": channel,
            "campaign_id": str(campaign_id) if campaign_id else None,
        },
        "filter_notes": notes,
        "publish_counts": counts,
        "published_or_verified": counts.get("published", 0) + counts.get("verified", 0),
        "scheduled": counts.get("scheduled", 0),
        "ambiguous": counts.get("ambiguous", 0),
        "recent_publishes": [_publish_out(r) for r in recent],
        "plan_item_counts": item_counts,
        "experiments": [_experiment_out(e) for e in experiments],
        "trust_ledger": [
            {
                "actor_kind": e.actor_kind,
                "actor_id": e.actor_id,
                "action": e.action,
                "allowed": e.allowed,
                "target_ref": e.target_ref,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in trust
        ],
        "refused_actions": refused,
        "cost": cost,
        "platform_metrics": {
            "measured": False,
            "reach": None,
            "impressions": None,
            "engagement": None,
            "clicks": None,
            "note": "أداء المنصة لم يُقَس بعد؛ لا أرقام وصول أو تفاعل معروضة.",
        },
        "scope_note": (
            "أرقام النشر والخطة والتكلفة من سجلات التسويق نفسها، "
            "ليست مبيعات منسوبة ولا أداء منصة لم يُقَس بعد."
        ),
        "empty": not counts and not item_counts and not experiments and not trust,
    }


def _experiment_out(experiment: MarketingExperiment) -> dict:
    return {
        "id": str(experiment.id),
        "name": experiment.name,
        "hypothesis": experiment.hypothesis,
        "metric": experiment.metric,
        "status": experiment.status,
        "result": experiment.result or {},
        "created_by": experiment.created_by,
        "created_at": experiment.created_at.isoformat() if experiment.created_at else None,
    }


async def create_experiment(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    actor_id: str,
    name: str,
    hypothesis: str,
    metric: str,
) -> dict:
    if not name.strip() or not hypothesis.strip() or not metric.strip():
        raise ScreensError("experiment needs a name, hypothesis, and metric")
    experiment = MarketingExperiment(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        name=name.strip()[:255],
        hypothesis=hypothesis.strip()[:2000],
        metric=metric.strip()[:127],
        status="planned",
        created_by=actor_id,
    )
    session.add(experiment)
    await session.flush()
    return _experiment_out(experiment)


async def update_experiment(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    experiment_id: uuid.UUID,
    status: str,
    result: dict | None = None,
) -> dict:
    if status not in EXPERIMENT_STATUSES:
        raise ScreensError(f"unknown experiment status {status!r}")
    experiment = (
        await session.execute(
            select(MarketingExperiment).where(
                MarketingExperiment.tenant_id == tenant_id,
                MarketingExperiment.id == experiment_id,
            )
        )
    ).scalar_one_or_none()
    if experiment is None:
        raise ScreensError("experiment not found")
    if status == "done" and not (result or experiment.result):
        raise ScreensError("a done experiment needs a recorded result, not a guess")
    experiment.status = status
    if result is not None:
        experiment.result = result
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="experiment_update",
        allowed=True,
        target_ref=str(experiment.id),
        detail={"status": status},
    )
    return _experiment_out(experiment)


# --- Accounts / settings ---------------------------------------------------


async def assistant_grants(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, bool]:
    rows = list(
        (
            await session.execute(
                select(MarketingAssistantGrant).where(
                    MarketingAssistantGrant.tenant_id == tenant_id
                )
            )
        )
        .scalars()
        .all()
    )
    overrides = {row.capability: row.granted for row in rows}
    return {cap: overrides.get(cap, True) for cap in GRANTABLE}


async def grant_allows(session: AsyncSession, tenant_id: uuid.UUID, capability: str) -> bool:
    """Revocation check for the Control API. R4 is never grantable and
    stays refused by the allowed-set check before this is consulted."""
    if capability not in GRANTABLE:
        return False
    row = (
        await session.execute(
            select(MarketingAssistantGrant).where(
                MarketingAssistantGrant.tenant_id == tenant_id,
                MarketingAssistantGrant.capability == capability,
            )
        )
    ).scalar_one_or_none()
    return True if row is None else bool(row.granted)


async def set_grant(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    capability: str,
    granted: bool,
) -> dict:
    if capability not in GRANTABLE:
        raise ScreensError(
            f"{capability!r} is not grantable; approve/publish/schedule/"
            "autonomy/link stay screen-only"
        )
    row = (
        await session.execute(
            select(MarketingAssistantGrant).where(
                MarketingAssistantGrant.tenant_id == tenant_id,
                MarketingAssistantGrant.capability == capability,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = MarketingAssistantGrant(
            tenant_id=tenant_id,
            capability=capability,
            granted=granted,
            granted_by=actor_id,
        )
        session.add(row)
    else:
        row.granted = granted
        row.granted_by = actor_id
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="assistant_grant_set",
        allowed=True,
        target_ref=capability,
        detail={"granted": granted},
    )
    return {"capability": capability, "granted": granted}


async def accounts(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    profile = await svc.get_profile(session, tenant_id)
    mode = svc.control_mode()
    gate = publish_gate_mode().value
    channels = []
    for platform in ("facebook", "instagram"):
        channel = await load_channel_account(session, tenant_id=tenant_id, platform=platform)
        connected = bool(
            channel and channel["status"] in ("active", "connected") and channel["account_id"]
        )
        # Publish capability is factored through every gate, never the
        # connection alone: in shadow (or with the publish gate off) a
        # connected account still cannot publish, and the payload must
        # say so with named blockers instead of overpromising.
        blockers: list[str] = []
        if not connected:
            blockers.append("not_connected")
        if profile is None or profile.status == "inactive":
            blockers.append("not_activated")
        elif profile.status == "paused":
            blockers.append("paused")
        if mode == "shadow":
            blockers.append("workspace_shadow")
        elif mode != "on":
            blockers.append("workspace_off")
        if gate == "shadow":
            blockers.append("publish_gate_shadow")
        elif gate != "on":
            blockers.append("publish_gate_off")
        can_publish_now = not blockers
        channels.append(
            {
                "platform": platform,
                "connected": connected,
                "status": channel["status"] if channel else "not_connected",
                "account_id": channel["account_id"] if channel else None,
                "display_name": channel["display_name"] if channel else None,
                "can_prepare": True,
                "can_publish": can_publish_now,
                "can_publish_now": can_publish_now,
                "publish_blockers": blockers,
                "link_route": "/settings/channels",
                "assistant_can_link": False,
                "publish_note": (
                    "النشر يمر بموافقتك وبوابة النشر قبل أي إرسال."
                    if can_publish_now
                    else "النشر غير متاح الآن؛ التحضير والمراجعة عاملان، والربط من إعدادات القنوات."
                ),
            }
        )
    level = profile.autonomy_level if profile else 0
    return {
        "mode": mode,
        "publish_gate": gate,
        "channels": channels,
        "profile_status": profile.status if profile else "inactive",
        "store_name": profile.store_name if profile else None,
        "autonomy": {
            "level": level,
            **AUTONOMY_LEVELS.get(level, AUTONOMY_LEVELS[0]),
            "levels": [{"level": n, **AUTONOMY_LEVELS[n]} for n in sorted(AUTONOMY_LEVELS)],
            "effective": False,
            "inert_reason_ar": (
                "هذا المستوى محفوظ كتفضيل وليس له بعد تنفيذ فعلي؛ كل منشور يمر بموافقتك."
            ),
            "upgrade_rule": (
                "الترقية من هذه الشاشة فقط، خطوة واحدة في المرة وبتأكيد صريح. "
                "المساعد لا يستطيع ترقية نفسه أبدًا."
            ),
        },
        "assistant_grants": await assistant_grants(session, tenant_id),
        "assistant_forbidden": sorted(svc.ASSISTANT_FORBIDDEN),
    }


async def set_autonomy(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: str,
    level: int,
    step_up_confirmed: bool,
) -> dict:
    """Screen-only autonomy change. Upgrade = one step + explicit
    step-up confirmation; downgrade is immediate. The assistant path
    (upgrade_autonomy) stays refused in chat_control."""
    if level not in AUTONOMY_LEVELS:
        raise ScreensError("autonomy level must be A0..A3 (0..3)")
    profile = await svc.get_profile(session, tenant_id)
    if profile is None:
        raise ScreensError("marketing is not activated yet")
    current = profile.autonomy_level
    if level > current:
        if level != current + 1:
            raise ScreensError("autonomy upgrades one step at a time")
        if not step_up_confirmed:
            raise ScreensError("autonomy upgrade needs step-up confirmation on screen")
    profile.autonomy_level = level
    await session.flush()
    await svc._log(
        session,
        tenant_id=tenant_id,
        actor_kind="merchant",
        actor_id=actor_id,
        action="autonomy_set",
        allowed=True,
        detail={"from": current, "to": level, "step_up": step_up_confirmed},
    )
    return {"level": level, **AUTONOMY_LEVELS[level]}


# --- Approval preview ------------------------------------------------------


async def approval_preview(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    spec_row: MarketingStudioSpec,
    currency: str = "EGP",
    now: datetime | None = None,
) -> dict:
    """Exactly what the merchant approves: image(s), fresh price/stock,
    channel, account, scheduled time, CTA, and the author-order caption
    the gate will publish. Missing pieces are named, not hidden."""
    now = now or datetime.now(UTC)
    spec = from_canonical(spec_row.spec_canonical)
    snapshot = await fetch_snapshot(
        session,
        tenant_id=tenant_id,
        product_id=spec.intent.product_id,
        fact_keys=(
            "product_title",
            "price",
            "compare_at_price",
            "currency",
            "availability",
            "stock_count",
            "variant_title",
            "variant_size",
            "variant_colour",
            "store_name",
        ),
        currency=currency,
        now=now,
    )
    facts = {
        key: (str(value.value) if value.value is not None else None)
        for key, value in snapshot.values.items()
    }
    artifacts = list(
        (
            await session.execute(
                select(MarketingStudioArtifact)
                .where(
                    MarketingStudioArtifact.tenant_id == tenant_id,
                    MarketingStudioArtifact.spec_row_id == spec_row.id,
                    MarketingStudioArtifact.revision_number == spec_row.current_revision,
                )
                .order_by(
                    MarketingStudioArtifact.channel,
                    MarketingStudioArtifact.position,
                )
            )
        )
        .scalars()
        .all()
    )
    item = (
        await session.execute(
            select(MarketingPlanItem)
            .where(
                MarketingPlanItem.tenant_id == tenant_id,
                MarketingPlanItem.spec_id == spec_row.spec_id,
            )
            .order_by(MarketingPlanItem.scheduled_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    targets = []
    for target in spec.targets:
        channel = await load_channel_account(session, tenant_id=tenant_id, platform=target.channel)
        targets.append(
            {
                "channel": target.channel,
                "format": target.format,
                "media_format": target.media_format,
                "account_id": channel["account_id"] if channel else None,
                "account_name": channel["display_name"] if channel else None,
                "account_connected": bool(channel and channel["status"] in ("active", "connected")),
                "images": [
                    {
                        "storage_ref": a.storage_ref,
                        "artifact_hash": a.artifact_hash,
                        "width": a.width,
                        "height": a.height,
                        "position": a.position,
                    }
                    for a in artifacts
                    if a.channel == target.channel
                ],
            }
        )
    caption_keys = spec.caption_copy_keys or tuple(spec.copy.keys())
    caption = "\n".join(spec.copy[key] for key in caption_keys if spec.copy.get(key)).strip()
    missing = []
    if not artifacts:
        missing.append("image")
    if facts.get("price") is None and spec.intent.product_id:
        missing.append("price")
    if not any(t["account_connected"] for t in targets):
        missing.append("account")
    if item is None:
        missing.append("scheduled_at")
    return {
        "spec_id": spec_row.spec_id,
        "status": spec_row.status,
        "revision": spec_row.current_revision,
        "headline": spec.copy.get("headline"),
        "body": spec.copy.get("body"),
        "cta": spec.copy.get("cta"),
        "caption": caption,
        "product_id": spec.intent.product_id,
        "product_title": facts.get("product_title"),
        "price": facts.get("price"),
        "compare_at_price": facts.get("compare_at_price"),
        "currency": facts.get("currency") or currency,
        "availability": facts.get("availability"),
        "stock_count": facts.get("stock_count"),
        "variant_title": facts.get("variant_title"),
        "variant_size": facts.get("variant_size"),
        "variant_colour": facts.get("variant_colour"),
        "targets": targets,
        "scheduled_at": item.scheduled_at.isoformat() if item else None,
        "plan_item_id": str(item.id) if item else None,
        "plan_item_status": item.status if item else None,
        "authored_by": spec.provenance.authored_by,
        "backdrop_generated": spec.provenance.backdrop_generated,
        "missing": missing,
    }
