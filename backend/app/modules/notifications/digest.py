"""Spec §166 — Notification infrastructure enhancements.

Extends the existing Notification model with:
    NotificationDigest      — aggregated notifications (dedupe)
    NotificationAggregator  — prevents notification storms (40 updates → 1)

§166: "40 updates for the same conversation should not produce 40
notifications. Dedupe/aggregation."

``NotificationPreference`` is NOT declared here: the canonical model lives in
``app.modules.platform.models`` (re-exported by ``app.modules.notifications.models``).
This module previously re-declared ``__tablename__ = "notification_preferences"``,
so importing it next to the canonical model raised SQLAlchemy table-redefinition
(InvalidRequestError) — a latent startup crash, hidden only because nothing
imported the module. It now binds the canonical class instead.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import uuid7
from app.core.model_kit import TenantMixin, TimestampMixin

# The canonical NotificationPreference (app.modules.platform.models), reached
# through this module's own re-export surface rather than a second direct
# platform import — the module-boundary ratchet (tests/test_module_boundaries.py)
# is at its baseline, and same-module imports do not count against it.
from app.modules.notifications.models import NotificationPreference


class NotificationDigest(TenantMixin, TimestampMixin, Base):
    """Aggregated notification group (§166 dedupe).

    When multiple notifications share the same dedupe_key (e.g. 40
    conversation updates), they are aggregated into a single digest.
    The digest is delivered as one notification.
    """

    __tablename__ = "notification_digests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    # The dedupe key — e.g. "conversation:8821"
    dedupe_key: Mapped[str] = mapped_column(String(255))
    # Aggregated count
    count: Mapped[int] = mapped_column(Integer, server_default="1")
    # The latest notification payload
    latest_payload: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # First and last occurrence — TIMESTAMPTZ in the migration (§166), so the
    # model must declare timezone=True or asyncpg gets a naive datetime.
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # allowed: pending | delivered | expired
    status: Mapped[str] = mapped_column(String(15), server_default="pending")
    # Delivery channels: {in_app: bool, email: bool, push: bool}
    channels: Mapped[dict] = mapped_column(JSONB, server_default="{}")

    __table_args__ = (
        Index("ix_notif_digests_tenant_user_status", "tenant_id", "user_id", "status"),
        Index("ix_notif_digests_dedupe", "dedupe_key", "status"),
    )


class NotificationAggregator:
    """§166: dedupe and aggregate notifications.

    Rules:
    - Same dedupe_key within the digest window → increment count
    - Critical priority bypasses digest (sent immediately)
    - Quiet hours: hold non-critical, deliver in next window
    """

    @staticmethod
    async def should_send_immediately(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        priority: str = "information",
    ) -> bool:
        """Check if a notification should be sent immediately or digested.

        Falls back to the tenant-level ``notifications.quiet_hours_*`` and
        ``notifications.digest_mode`` settings when no user preference exists.
        """
        # Critical always sends immediately
        if priority == "critical":
            return True

        # One quiet-hours rule everywhere (see quiet_hours_active): the
        # person's own window replaces the workspace fallback.
        pref = await NotificationAggregator._get_preference(session, tenant_id, user_id)
        if await NotificationAggregator.quiet_hours_active(session, tenant_id, user_id, pref):
            return False

        # NOTE: there is no per-person "digest enabled" flag. The table has three
        # channel switches and a quiet-hours window, nothing else; an earlier
        # version of this method read ``pref.digest_enabled``, a column that never
        # existed, so any preference row made this raise AttributeError. Whether a
        # non-critical notification is digested stays a WORKSPACE rule
        # (``notifications.digest_mode``) — the person controls the channels and the
        # quiet hours, the workspace controls the batching. The mode is read for
        # EVERY caller, not only when no preference row exists: a person who has
        # opened the settings screen once must not silently lose the workspace's
        # digest mode (that was the old bug — the check below used to sit
        # behind ``if pref is None``).

        # Tenant-level digest mode (notifications.digest_mode).
        # Read via app.core.settings_read (no import cycle with settings).
        from app.core.settings_read import resolve_setting

        mode = await resolve_setting(session, tenant_id, "notifications.digest_mode")
        if mode and mode != "realtime":
            return False

        return True

    @staticmethod
    async def quiet_hours_active(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        pref: NotificationPreference | None,
    ) -> bool:
        """Is this person quiet right now? The ONE precedence rule.

        A personal window REPLACES the workspace window; the workspace
        ``notifications.quiet_hours_*`` settings are only the fallback for a
        person who never set their own. ``_route_external`` used to OR the
        two, so a personal 23:00-07:00 in a 22:00-06:00 workspace still
        muted from 22:00, while ``should_send_immediately`` already treated
        the personal window as the replacement — the same notification was
        quiet or not depending on which door it came through.
        """
        if pref is not None and pref.quiet_start is not None and pref.quiet_end is not None:
            from app.modules.notifications.service import person_local_time

            local_now = await person_local_time(session, tenant_id, user_id)
            return NotificationAggregator._in_quiet_hours(pref, now_time=local_now)
        return await NotificationAggregator._tenant_quiet_hours_active(session, tenant_id, user_id)

    @staticmethod
    def _parse_hhmm(value: object) -> time | None:
        """A strict ``HH:MM`` tenant setting, or None when it cannot be read.

        The registry stores the window as a free string, so ``99:99`` and
        ``9:00`` are storable. Parsing them with fixed slices raised
        ValueError out of the digest sweep, wedging every pending digest
        behind one bad setting; an unreadable window is no window.
        """
        if not isinstance(value, str):
            return None
        parts = value.strip().split(":")
        if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
            return None
        try:
            return time(int(parts[0]), int(parts[1]))
        except ValueError:
            return None

    @staticmethod
    def _in_window(start: time, end: time, moment: time) -> bool:
        """``start`` inclusive, ``end`` exclusive; equal times are no window.

        The end-exclusive rule matches the frontend's ``inQuietHours`` and
        the personal write path, which refuses equal times outright.
        """
        if start == end:
            return False
        if start < end:
            return start <= moment < end
        return moment >= start or moment < end

    @staticmethod
    async def _tenant_quiet_hours_active(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
    ) -> bool:
        """Check tenant-level quiet hours settings as a fallback.

        The window is a LOCAL time of day — the store's clock, not UTC.
        Comparing it against UTC ran an Egyptian store's 22:00-06:00 as
        00:00-08:00 local. The zone resolves exactly as the personal path
        resolves it (the person's own, else the workspace's).
        """
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        from app.core.settings_read import resolve_settings

        settings = await resolve_settings(
            session,
            tenant_id,
            ["notifications.quiet_hours_start", "notifications.quiet_hours_end"],
        )
        start = NotificationAggregator._parse_hhmm(settings.get("notifications.quiet_hours_start"))
        end = NotificationAggregator._parse_hhmm(settings.get("notifications.quiet_hours_end"))
        if start is None or end is None:
            return False
        if user_id is not None:
            from app.modules.notifications.service import person_timezone

            zone = await person_timezone(session, tenant_id, user_id)
        else:
            from sqlalchemy import text as _text

            from app.core.shop_timezone import shop_timezone

            row = (
                await session.execute(
                    _text("SELECT timezone, country_code FROM tenants WHERE id = :tenant_id"),
                    {"tenant_id": tenant_id},
                )
            ).first()
            zone = shop_timezone(row[0], row[1]) if row is not None else "UTC"
        try:
            local_now = datetime.now(UTC).astimezone(ZoneInfo(zone)).time().replace(tzinfo=None)
        except (ZoneInfoNotFoundError, ValueError):
            local_now = datetime.now(UTC).time()
        return NotificationAggregator._in_window(start, end, local_now)

    @staticmethod
    async def add_to_digest(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        dedupe_key: str,
        payload: dict,
        channels: dict,
    ) -> NotificationDigest:
        """Add a notification to a digest (or create one)."""
        # Serialise per recipient+key: check-then-insert with no pending
        # unique constraint created two pending groups under concurrency,
        # and every later add died on scalar_one_or_none (swallowed by the
        # best-effort router, so the digest silently stopped growing).
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"digest:{tenant_id}:{user_id}:{dedupe_key}"},
        )
        existing = (
            (
                await session.execute(
                    select(NotificationDigest)
                    .where(
                        NotificationDigest.tenant_id == tenant_id,
                        NotificationDigest.user_id == user_id,
                        NotificationDigest.dedupe_key == dedupe_key,
                        NotificationDigest.status == "pending",
                    )
                    .order_by(NotificationDigest.first_at)
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )

        if existing:
            existing.count += 1
            existing.latest_payload = payload
            existing.last_at = datetime.now(UTC)
            existing.channels = channels
            await session.flush()
            return existing

        digest = NotificationDigest(
            tenant_id=tenant_id,
            user_id=user_id,
            dedupe_key=dedupe_key,
            count=1,
            latest_payload=payload,
            channels=channels,
            status="pending",
        )
        session.add(digest)
        await session.flush()
        return digest

    @staticmethod
    async def _get_preference(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> NotificationPreference | None:
        return (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.tenant_id == tenant_id,
                    NotificationPreference.user_id == user_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    def _in_quiet_hours(pref: NotificationPreference, *, now_time: time | None = None) -> bool:
        """Is the person inside their quiet window right now?

        The window is a LOCAL time of day, so it is compared against a local clock:
        the caller passes ``now_time`` already resolved in the person's zone (see
        ``notifications.service.person_local_time``). Comparing a Cairo window to
        UTC is a two-hour error twice a year and a three-hour error the rest of it.
        """
        if pref.quiet_start is None or pref.quiet_end is None:
            return False
        moment = now_time or datetime.now(UTC).time()
        return NotificationAggregator._in_window(pref.quiet_start, pref.quiet_end, moment)
