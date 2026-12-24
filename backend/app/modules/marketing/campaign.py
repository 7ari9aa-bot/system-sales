"""Spec §175 Phase 5 — Campaign execution engine.

A Campaign dispatches messages to a segment of customers in batches.
Execution is async: start_campaign creates a CampaignRun, process_batch
sends messages in chunks via ConversationService + outbox.

§144 fairness: batches respect tenant concurrency budgets — a large
campaign from Tenant A must not starve Tenant B.

The blast door is gated (review-loop team2 P1-3 / team3 P1): a draft
campaign no longer goes straight to RUNNING in one POST. The merchant
first previews (``preview_campaign``: segment size, consented count on
the channel, template approval, budget arithmetic) and then starts
with the approval hash that preview minted — bound to the exact
audience snapshot, copy, channel and money, expiring in minutes, so
what was approved is what runs and a changed audience refuses instead
of silently blasting different people. The approval hash is
SINGLE-USE and the idempotency key is REQUIRED server-side: replaying
the same approval (no key, or a fresh key) inside its TTL refuses
instead of minting a second run, and a start with no key at all
refuses rather than depending on the client to send one. Start is
idempotent on that key (a double-click / retry with the same key
replays the one run, never a second blast); a second blast needs a
fresh preview, hence a fresh hash. The audience is snapshotted at start (consented
recipients only; later segment joins/leaves do not move the target),
``total_recipients`` is that snapshot's real size, and per-recipient
failures are broken down by reason (consent / window-template /
provider) instead of one lying ``failed_count``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
from app.core.ids import uuid7
from app.core.model_kit import TenantMixin, TimestampMixin, WorkspaceScopeMixin

logger = logging.getLogger(__name__)

#: How long a preview's approval hash stays startable.
APPROVAL_TTL = timedelta(minutes=15)

#: A snapshot is stored on the run row; beyond this, split the segment.
MAX_AUDIENCE_SNAPSHOT = 50_000

FAILURE_REASONS = ("consent", "window_template", "provider", "other")

#: Channels a campaign may name — mirrors conversations.policy.CHANNEL_POLICIES
#: keys (the send door still enforces that policy per message). Mirrored
#: rather than imported: marketing -> conversations.policy would grow the
#: cross-module import ratchet for a constant.
CAMPAIGN_CHANNELS = frozenset(
    {"whatsapp", "messenger", "facebook", "instagram", "telegram", "webchat", "email"}
)


class CampaignRunStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


class CampaignRun(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    """One execution of a campaign — tracks progress and stats."""

    __tablename__ = "campaign_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE")
    )
    segment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(15), server_default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_recipients: Mapped[int] = mapped_column(Integer, server_default="0")
    sent_count: Mapped[int] = mapped_column(Integer, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    config_snapshot: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    cursor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    # --- blast gate (fe2026122301) ---
    idempotency_key: Mapped[str | None] = mapped_column(String(127), nullable=True)
    # The preview approval this run consumed (fe2026122401): unique per
    # tenant+campaign when present, so one approval can never start
    # two runs however the replay is keyed.
    approval_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    audience_snapshot: Mapped[list] = mapped_column(JSONB, server_default="[]")
    failure_breakdown: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    preflight: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    approved_by: Mapped[str | None] = mapped_column(String(127), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_campaign_runs_tenant_status", "tenant_id", "status"),
        Index(
            "uq_campaign_runs_idempotency",
            "tenant_id",
            "campaign_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "uq_campaign_runs_approval_hash",
            "tenant_id",
            "campaign_id",
            "approval_hash",
            unique=True,
            postgresql_where=text("approval_hash IS NOT NULL"),
        ),
    )


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _money(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValidationError(f"not a money amount: {value!r}") from None


def classify_send_failure(exc: Exception) -> str:
    """Bucket one recipient failure: consent vs window/template vs provider.

    The consent door stamps purpose=marketing in its details; channel
    policy refusals name the window/template. Anything else is a
    provider/other failure at queue time."""
    details = getattr(exc, "details", None) or {}
    message = str(exc).lower()
    if details.get("purpose") == "marketing" or "consent" in message:
        return "consent"
    if "window" in message or "template" in message:
        return "window_template"
    if getattr(exc, "code", None) == "outbound_blocked":
        return "window_template"
    return "provider"


class CampaignExecutionService:
    """§175: Campaign execution with fairness controls."""

    DEFAULT_BATCH_SIZE = 50

    @staticmethod
    async def _load_campaign(session, tenant_id, campaign_id):
        from app.modules.marketing.models import Campaign

        campaign = (
            await session.execute(
                select(Campaign).where(
                    Campaign.tenant_id == tenant_id,
                    Campaign.id == campaign_id,
                )
            )
        ).scalar_one_or_none()
        if campaign is None:
            raise NotFoundError("campaign not found")
        return campaign

    @staticmethod
    async def _segment_member_ids(session, tenant_id, segment_id):
        from app.modules.segments.service import SegmentService

        return sorted(
            await SegmentService.list_segment_customers(session, tenant_id, segment_id), key=str
        )

    @staticmethod
    def _validated_config(config: dict | None) -> dict:
        config = dict(config or {})
        channel = str(config.get("channel") or "whatsapp").strip().lower()
        if channel not in CAMPAIGN_CHANNELS:
            raise ValidationError(
                f"unknown channel {channel!r}; expected one of {sorted(CAMPAIGN_CHANNELS)}"
            )
        body = str(config.get("body") or "")
        template = str(config.get("template") or "").strip() or None
        if not body.strip() and not template:
            raise ValidationError("campaign needs a message body or an approved template")
        if len(body) > 4096:
            raise ValidationError("campaign body is too long (max 4096 chars)")
        cost = _money(config.get("cost_per_message"))
        if cost is not None and cost < 0:
            raise ValidationError("cost_per_message cannot be negative")
        return {
            "channel": channel,
            "body": body,
            "template": template,
            "template_language": str(config.get("template_language") or "ar"),
            "cost_per_message": str(cost) if cost is not None else None,
        }

    @staticmethod
    async def _consented_ids(session, tenant_id, customer_ids, channel):
        """Subset whose LATEST marketing consent on this channel is granted
        — the same §32 ledger rule the send door enforces, for the whole
        audience at once. No record = blocked; exact tie = revoked."""
        if not customer_ids:
            return []
        channels = ["facebook", "messenger"] if channel in ("facebook", "messenger") else [channel]
        rows = (
            await session.execute(
                text(
                    """
                    SELECT customer_id, status,
                           GREATEST(captured_at, COALESCE(revoked_at, captured_at)) AS decided_at
                      FROM consents
                     WHERE tenant_id = :tenant_id
                       AND customer_id = ANY(CAST(:ids AS uuid[]))
                       AND channel = ANY(CAST(:channels AS text[]))
                       AND purpose = 'marketing'
                    """
                ),
                {
                    "tenant_id": str(tenant_id),
                    "ids": [str(c) for c in customer_ids],
                    "channels": channels,
                },
            )
        ).mappings()
        latest: dict[str, tuple] = {}
        for row in rows:
            key = str(row["customer_id"])
            rank = (row["decided_at"], row["status"] == "revoked")
            if key not in latest or rank > latest[key][0]:
                latest[key] = (rank, row["status"])
        return [c for c in customer_ids if latest.get(str(c), (None, None))[1] == "granted"]

    @staticmethod
    async def _template_state(session, tenant_id, config):
        if not config["template"]:
            return None
        row = (
            (
                await session.execute(
                    text(
                        "SELECT status, category, provider FROM message_templates "
                        "WHERE tenant_id = :t AND name = :name AND language = :lang"
                    ),
                    {
                        "t": str(tenant_id),
                        "name": config["template"],
                        "lang": config["template_language"],
                    },
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return {"name": config["template"], "exists": False, "approved": False}
        return {
            "name": config["template"],
            "exists": True,
            "status": row["status"],
            "category": row["category"],
            "provider": row["provider"],
            "approved": row["status"] == "approved",
        }

    @staticmethod
    async def preview_campaign(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        campaign_id: uuid.UUID,
        segment_id: uuid.UUID | None = None,
        config: dict | None = None,
        now: datetime | None = None,
    ) -> dict:
        """Preflight truth + the approval hash that binds it.

        Refuses what can never run: unknown channel, no copy, an
        unapproved / non-marketing template, a budgeted campaign whose
        cost cannot be verified or exceeds budget, an empty segment,
        and an audience where nobody consented on the channel."""
        now = now or datetime.now(UTC)
        campaign = await CampaignExecutionService._load_campaign(session, tenant_id, campaign_id)
        if campaign.status not in ("active", "draft"):
            raise ValidationError(f"campaign is {campaign.status}")
        cfg = CampaignExecutionService._validated_config(config)
        if segment_id is None:
            raise ValidationError("campaign start needs a segment: no segment, no audience")
        member_ids = await CampaignExecutionService._segment_member_ids(
            session, tenant_id, segment_id
        )
        if not member_ids:
            raise ValidationError("segment is empty: nobody to send to")
        if len(member_ids) > MAX_AUDIENCE_SNAPSHOT:
            raise ValidationError(
                f"segment has {len(member_ids)} members; split it below "
                f"{MAX_AUDIENCE_SNAPSHOT} before blasting"
            )
        consented = await CampaignExecutionService._consented_ids(
            session, tenant_id, member_ids, cfg["channel"]
        )
        if not consented:
            raise ValidationError(
                f"nobody in this segment consented to marketing on {cfg['channel']}; "
                "refusing to start a blast that can only fail"
            )
        template = await CampaignExecutionService._template_state(session, tenant_id, cfg)
        if template is not None:
            if not template["exists"]:
                raise ValidationError(f"template {cfg['template']!r} does not exist")
            if not template["approved"]:
                raise ValidationError(
                    f"template {cfg['template']!r} is {template['status']}, not approved"
                )
            if template["category"] and str(template["category"]).upper() != "MARKETING":
                raise ValidationError(
                    f"template {cfg['template']!r} is {template['category']}, "
                    "not a MARKETING template"
                )
        budget = _money(campaign.budget)
        cost = _money(cfg["cost_per_message"])
        estimated = (cost * len(consented)) if cost is not None else None
        if budget is not None:
            if cost is None:
                raise ValidationError(
                    "campaign has a budget but no cost_per_message was given; "
                    "the spend cannot be verified, so it cannot start"
                )
            if estimated > budget:
                raise ValidationError(
                    f"estimated cost {estimated} for {len(consented)} recipients "
                    f"exceeds the campaign budget {budget}"
                )
        expires_at = now + APPROVAL_TTL
        preflight = {
            "campaign_id": str(campaign_id),
            "campaign_status": campaign.status,
            "segment_id": str(segment_id),
            "channel": cfg["channel"],
            "template": template,
            "segment_size": len(member_ids),
            "consented_count": len(consented),
            "consent_blocked_count": len(member_ids) - len(consented),
            "budget": str(budget) if budget is not None else None,
            "cost_per_message": cfg["cost_per_message"],
            "estimated_cost": str(estimated) if estimated is not None else None,
            "audience_hash": _sha([str(c) for c in consented]),
            "approval_expires_at": expires_at.isoformat(),
        }
        approval_hash = _sha({"tenant_id": str(tenant_id), "config": cfg, "preflight": preflight})
        return {**preflight, "approval_hash": approval_hash, "_consented_ids": consented}

    @staticmethod
    async def _run_by_key(session, tenant_id, campaign_id, idempotency_key):
        return (
            await session.execute(
                select(CampaignRun).where(
                    CampaignRun.tenant_id == tenant_id,
                    CampaignRun.campaign_id == campaign_id,
                    CampaignRun.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _run_by_approval(session, tenant_id, campaign_id, approval_hash):
        return (
            await session.execute(
                select(CampaignRun).where(
                    CampaignRun.tenant_id == tenant_id,
                    CampaignRun.campaign_id == campaign_id,
                    CampaignRun.approval_hash == approval_hash,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def start_campaign(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        campaign_id: uuid.UUID,
        segment_id: uuid.UUID | None = None,
        config: dict | None = None,
        approval_hash: str | None = None,
        approval_expires_at: datetime | None = None,
        idempotency_key: str | None = None,
        actor_id: str | None = None,
        now: datetime | None = None,
    ) -> CampaignRun:
        """Start ONLY what a fresh preview approved, exactly once.

        The idempotency key is required (body field or Idempotency-Key
        header, resolved by the router): double-click protection must
        not depend on the client volunteering a key. The approval hash
        is single-use: the run it starts records it under a unique
        index, and any later start presenting it — fresh key or not —
        conflicts. A retry of the SAME start (same key, same request)
        still replays the one run.
        """
        now = now or datetime.now(UTC)
        idempotency_key = (idempotency_key or "").strip()
        if not idempotency_key:
            raise ValidationError(
                "campaign start needs an idempotency_key: one key per approved "
                "blast, so a retry replays the run instead of double-sending"
            )
        if len(idempotency_key) > 127:
            raise ValidationError("idempotency_key is too long (max 127 chars)")
        cfg = CampaignExecutionService._validated_config(config)
        fingerprint = _sha(
            {"segment_id": str(segment_id), "config": cfg, "campaign_id": str(campaign_id)}
        )
        existing = await CampaignExecutionService._run_by_key(
            session, tenant_id, campaign_id, idempotency_key
        )
        if existing is not None:
            if (existing.config_snapshot or {}).get("request_fingerprint") != fingerprint:
                raise ConflictError(
                    "idempotency key was already used for a different campaign start"
                )
            return existing
        if not approval_hash:
            raise ValidationError(
                "campaign start needs the approval_hash from the preview: "
                "preview audience, consent and budget first, then approve exactly that"
            )
        if approval_expires_at is None:
            raise ValidationError("campaign start needs approval_expires_at from the preview")
        if approval_expires_at.tzinfo is None:
            approval_expires_at = approval_expires_at.replace(tzinfo=UTC)
        if approval_expires_at < now or approval_expires_at > now + APPROVAL_TTL + timedelta(
            minutes=1
        ):
            raise ValidationError("approval expired; preview again and re-approve")
        preview = await CampaignExecutionService.preview_campaign(
            session,
            tenant_id,
            campaign_id=campaign_id,
            segment_id=segment_id,
            config=cfg,
            now=approval_expires_at - APPROVAL_TTL,
        )
        if not hmac.compare_digest(preview["approval_hash"], approval_hash):
            raise ConflictError(
                "approval no longer matches the current audience/copy/budget; "
                "preview again and re-approve"
            )
        consumed = await CampaignExecutionService._run_by_approval(
            session, tenant_id, campaign_id, approval_hash
        )
        if consumed is not None:
            raise ConflictError(
                "approval already consumed by an earlier start; "
                "preview again and re-approve for another blast"
            )
        consented = preview.pop("_consented_ids")
        run = CampaignRun(
            tenant_id=tenant_id,
            campaign_id=campaign_id,
            segment_id=segment_id,
            status=CampaignRunStatus.RUNNING.value,
            started_at=now,
            config_snapshot={**cfg, "request_fingerprint": fingerprint},
            total_recipients=len(consented),
            audience_snapshot=[str(c) for c in consented],
            failure_breakdown={reason: 0 for reason in FAILURE_REASONS},
            preflight=preview,
            approved_by=actor_id,
            approved_at=now,
            idempotency_key=idempotency_key,
            approval_hash=approval_hash,
        )
        try:
            async with session.begin_nested():
                session.add(run)
                await session.flush()
        except IntegrityError:
            # A racing start won one of the unique indexes. Same key +
            # same request is the idempotent replay; a consumed
            # approval under a different key is the double-send this
            # gate exists to refuse.
            existing = await CampaignExecutionService._run_by_key(
                session, tenant_id, campaign_id, idempotency_key
            )
            if existing is not None:
                if (existing.config_snapshot or {}).get("request_fingerprint") != fingerprint:
                    raise ConflictError(
                        "idempotency key was already used for a different campaign start"
                    ) from None
                return existing
            consumed = await CampaignExecutionService._run_by_approval(
                session, tenant_id, campaign_id, approval_hash
            )
            if consumed is not None:
                raise ConflictError(
                    "approval already consumed by an earlier start; "
                    "preview again and re-approve for another blast"
                ) from None
            raise
        await add_outbox_event(
            session,
            event_type="campaign.run.started",
            aggregate_type="campaign_run",
            aggregate_id=run.id,
            tenant_id=tenant_id,
            payload={
                "campaign_id": str(campaign_id),
                "total_recipients": run.total_recipients,
                "consented_count": preview["consented_count"],
            },
        )
        return run

    @staticmethod
    async def process_batch(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run_id: uuid.UUID,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> CampaignRun:
        """Process one batch of recipients. Idempotent — cursor-based."""
        # Lock the run row for the whole batch: two pumps (duplicate
        # outbox delivery, started+batch events racing) must serialize
        # on the cursor, or both read the same cursor and every
        # recipient in the batch gets the blast twice.
        run = (
            await session.execute(
                select(CampaignRun)
                .where(
                    CampaignRun.tenant_id == tenant_id,
                    CampaignRun.id == run_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if run is None:
            raise NotFoundError("campaign run not found")
        if run.status != CampaignRunStatus.RUNNING.value:
            raise ValidationError(f"run is {run.status}, cannot process")
        customer_ids = await CampaignExecutionService._get_batch(
            session, tenant_id, run, batch_size
        )
        if not customer_ids:
            return await CampaignExecutionService._complete(session, run)
        config = run.config_snapshot or {}
        breakdown = {reason: 0 for reason in FAILURE_REASONS}
        breakdown.update(run.failure_breakdown or {})
        from app.modules.conversations.service import ConversationService

        for cid in customer_ids:
            try:
                await ConversationService.send_outbound_from_automation(
                    session,
                    tenant_id=tenant_id,
                    customer_id=cid,
                    body=config.get("body", ""),
                    template_name=config.get("template"),
                    channel=config.get("channel", "whatsapp"),
                    source="campaign",
                    correlation_id=f"campaign:{run.id}",
                )
                run.sent_count += 1
            except Exception as exc:
                logger.warning("campaign send error for %s: %s", cid, exc)
                run.failed_count += 1
                reason = classify_send_failure(exc)
                breakdown[reason] += 1
                run.last_error = f"{reason}: {exc}"[:500]
        run.failure_breakdown = breakdown
        run.cursor = str(customer_ids[-1])
        await session.flush()
        return run

    @staticmethod
    async def pause(session: AsyncSession, tenant_id: uuid.UUID, run_id: uuid.UUID) -> CampaignRun:
        run = (
            await session.execute(
                select(CampaignRun)
                .where(CampaignRun.tenant_id == tenant_id, CampaignRun.id == run_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if run is None:
            raise NotFoundError("campaign run not found")
        if run.status != CampaignRunStatus.RUNNING.value:
            raise ValidationError(f"run is {run.status}, cannot pause")
        run.status = CampaignRunStatus.PAUSED.value
        await session.flush()
        return run

    @staticmethod
    async def resume(session: AsyncSession, tenant_id: uuid.UUID, run_id: uuid.UUID) -> CampaignRun:
        run = (
            await session.execute(
                select(CampaignRun)
                .where(CampaignRun.tenant_id == tenant_id, CampaignRun.id == run_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if run is None:
            raise NotFoundError("campaign run not found")
        if run.status != CampaignRunStatus.PAUSED.value:
            raise ValidationError(f"run is {run.status}, cannot resume")
        run.status = CampaignRunStatus.RUNNING.value
        await session.flush()
        return run

    @staticmethod
    async def _get_batch(session, tenant_id, run, batch_size):
        """Next batch from the START-TIME audience snapshot — the segment
        is never re-evaluated mid-run. Pre-snapshot runs fall back to it."""
        snapshot = run.audience_snapshot or []
        if snapshot:
            ordered = [uuid.UUID(str(c)) for c in snapshot]
            if run.cursor:
                ordered = [c for c in ordered if str(c) > run.cursor]
            return ordered[:batch_size]
        if run.segment_id:
            ordered = await CampaignExecutionService._segment_member_ids(
                session, tenant_id, run.segment_id
            )
            if run.cursor:
                ordered = [c for c in ordered if str(c) > run.cursor]
            return ordered[:batch_size]
        return []

    @staticmethod
    async def _complete(session: AsyncSession, run: CampaignRun) -> CampaignRun:
        run.status = CampaignRunStatus.COMPLETED.value
        run.completed_at = datetime.now(UTC)
        await session.flush()
        await add_outbox_event(
            session,
            event_type="campaign.run.completed",
            aggregate_type="campaign_run",
            aggregate_id=run.id,
            tenant_id=run.tenant_id,
            payload={
                "sent": run.sent_count,
                "failed": run.failed_count,
                "total_recipients": run.total_recipients,
                "failure_breakdown": run.failure_breakdown or {},
            },
        )
        return run
