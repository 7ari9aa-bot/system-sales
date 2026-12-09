"""NOTIFICATIONS service — create, list, mark-read, mark-all-read."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.errors import NotFoundError, ValidationError
from app.modules.notifications import schemas
from app.modules.notifications.models import Notification, NotificationPreference

logger = logging.getLogger(__name__)

#: Currency symbols for the Arabic copy: amounts always read with their unit.
CURRENCY_AR: dict[str, str] = {
    "EGP": "ج.م",
    "SAR": "ر.س",
    "USD": "دولار",
    "AED": "د.إ",
    "KWD": "د.ك",
    "EUR": "يورو",
}

#: Inbound channel names as the shop owner reads them.
CHANNEL_AR: dict[str, str] = {
    "whatsapp": "واتساب",
    "messenger": "ماسنجر",
    "instagram": "إنستجرام",
    "telegram": "تيليجرام",
    "webchat": "الموقع",
}

#: Order milestones that ring the owner's bell, with the plain-Arabic label
#: each one carries. There is no ``ready`` status in the order machine
#: (pending → confirmed → processing → shipped → delivered → completed):
#: ``processing`` is the milestone the brief calls "ready" — the order is
#: being prepared — and it is labelled as preparation, not as a status code.
ORDER_STATUS_AR: dict[str, str] = {
    "confirmed": "تم تأكيد الطلب",
    "processing": "الطلب قيد التجهيز",
    "shipped": "تم شحن الطلب",
    "delivered": "تم تسليم الطلب",
}


def format_money_ar(amount: object, currency: str | None) -> str:
    """``450.00 ج.م`` — two decimals and the Arabic unit, never a bare number.

    An unknown currency falls back to its code, so a new currency never
    renders as a naked amount the owner has to guess the unit of.
    """
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    unit = CURRENCY_AR.get((currency or "").upper(), (currency or "").upper() or "EGP")
    return f"{value} {unit}"


async def role_user_ids(
    session: AsyncSession, tenant_id: uuid.UUID, roles: tuple[str, ...] = ("owner",)
) -> list[uuid.UUID]:
    """User ids holding any of ``roles`` in this tenant.

    One query, raw SQL on purpose: the same shape every producer already
    used, and it keeps identity's tables out of this module's imports.
    """
    rows = (
        await session.execute(
            text(
                "SELECT tu.user_id FROM tenant_users tu "
                "JOIN roles r ON r.id = tu.role_id "
                "WHERE tu.tenant_id = :tid AND r.code = ANY(:codes)"
            ),
            {"tid": str(tenant_id), "codes": list(roles)},
        )
    ).scalars()
    return list(rows)


#: The columns a row is read back with. ``updated_at`` is deliberately NOT one
#: of them (see ``mark_read``): a full-entity SELECT lists it, and a guard that
#: looks for a refused write in the emitted SQL then reads the column name as
#: the write itself. Loading only what ``NotificationOut`` renders also keeps the
#: centre from dragging every notification's body through a badge refresh.
#:
#: EVERY field ``NotificationOut`` renders must be here. ``title_ar``/``body_ar``
#: were missing, so ``from_row`` reading them on a fresh session lazy-loaded
#: every deferred column (workspace_id/location_id included) from sync code:
#: the bell list 500d while the aggregate-only unread count kept working —
#: badge 4, list dead (live 2026-12-08). The scope columns stay OUT on
#: purpose: production was already caught missing them on the sibling table,
#: and this read must never name a column the table may not have.
_ROW_COLUMNS = (
    Notification.id,
    Notification.kind,
    Notification.title,
    Notification.title_ar,
    Notification.body,
    Notification.body_ar,
    Notification.action_url,
    Notification.payload,
    Notification.read_at,
    Notification.created_at,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _checked_page(*, limit: int, offset: int) -> tuple[int, int]:
    """The P7 bounds, enforced where the SQL is built rather than only at the edge.

    ``GET /notifications`` refuses a bad query string with 422 before this runs,
    but the route is not the only caller: an in-process ``limit=-1`` used to ride
    into ``LIMIT -1`` and ``offset=-1`` into ``OFFSET must not be negative`` —
    both Postgres errors, both a 500 from a caller that never touched HTTP.
    A negative (or absent) page is a bug in the caller, so it is refused; an
    oversized ``limit`` is a caller that just wants everything, so it is capped
    at ``PAGE_MAX`` like it always was — the cap is the contract, not the number.
    An oversized ``offset`` is refused rather than clamped: silently moving the
    page boundary would hand back a different list than the one asked for.
    """
    if limit < 1:
        raise ValidationError(
            f"limit must be at least 1, got {limit}",
            details={"limit": limit, "min": 1, "max": schemas.PAGE_MAX},
        )
    if offset < 0:
        raise ValidationError(
            f"offset must be 0 or more, got {offset}",
            details={"offset": offset, "min": 0, "max": schemas.OFFSET_MAX},
        )
    if offset > schemas.OFFSET_MAX:
        raise ValidationError(
            f"offset beyond {schemas.OFFSET_MAX} needs a cursor, not a bigger page",
            details={"offset": offset, "min": 0, "max": schemas.OFFSET_MAX},
        )
    return min(limit, schemas.PAGE_MAX), offset


async def person_timezone(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """The zone this person reads a clock in: their own, else the workspace's.

    It is the same resolution ``GET /users/me/preferences`` reports as
    ``effective_timezone``, and it exists so a quiet-hours window is compared
    against the clock the person is actually living in. A stored zone Python
    cannot resolve falls back to UTC rather than raising: a notification is not
    worth failing a checkout over.
    """
    from sqlalchemy import text as _text

    from app.core.shop_timezone import shop_timezone

    row = (
        await session.execute(
            _text(
                "SELECT u.timezone, t.timezone, t.country_code FROM users u "
                "JOIN tenants t ON t.id = :tenant_id WHERE u.id = :user_id"
            ),
            {"tenant_id": tenant_id, "user_id": user_id},
        )
    ).first()
    if row is None:
        return "UTC"
    # The person's own zone wins; a person who never chose reads the
    # SHOP's clock (declared zone, else its country's), never bare UTC
    # for a Cairo/Riyadh shop that simply never opened the setting.
    return row[0] or shop_timezone(row[1], row[2])


async def person_local_time(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> time:
    """The person's current local time of day, for quiet-hours comparison."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    zone = await person_timezone(session, tenant_id, user_id)
    try:
        moment = datetime.now(ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError):
        moment = datetime.now(UTC)
    return moment.time().replace(tzinfo=None)


class NotificationPreferencesService:
    """The person's own notification settings: which channels, and when to be quiet.

    One row per person (migration fe2026112611). Reading CREATES the row when it is
    missing, because the screen has to show real state — "no row yet" and "email is
    on" are the same thing, and a screen that renders neither is a screen the person
    cannot reason about. The defaults are the model's: email on, push off, no quiet
    hours.
    """

    @staticmethod
    async def get_or_create(
        session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationPreference:
        pref = (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.tenant_id == tenant_id,
                    NotificationPreference.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if pref is not None:
            return pref
        pref = NotificationPreference(tenant_id=tenant_id, user_id=user_id)
        session.add(pref)
        try:
            await session.flush()
        except IntegrityError:
            # Two tabs opened the screen at once: the other one created the row.
            await session.rollback()
            pref = (
                await session.execute(
                    select(NotificationPreference).where(
                        NotificationPreference.tenant_id == tenant_id,
                        NotificationPreference.user_id == user_id,
                    )
                )
            ).scalar_one()
        return pref

    @staticmethod
    async def read(
        session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationPreference | None:
        """The person's row, or None when they have never opened the screen.

        Deliberately does not create one: ``dispatch`` runs inside the caller's
        transaction, and a preference write there could roll back the notification
        it was called to deliver. No row means the model's defaults, which the
        caller applies itself.
        """
        return (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.tenant_id == tenant_id,
                    NotificationPreference.user_id == user_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def update(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        email_enabled: bool | None = None,
        push_enabled: bool | None = None,
        quiet_start: str | None = None,
        quiet_end: str | None = None,
    ) -> NotificationPreference:
        """Rewrite the person's channels and quiet window.

        ``None`` leaves a value alone, so one switch saves without resending the
        rest. An empty string on either end of the window CLEARS the window — a
        half-open window is not a thing, and silently keeping yesterday's end time
        would be a screen that lies about when it goes quiet.
        """
        pref = await NotificationPreferencesService.get_or_create(session, tenant_id, user_id)

        if email_enabled is not None and email_enabled != pref.email_enabled:
            pref.email_enabled = email_enabled
        if push_enabled is not None and push_enabled != pref.push_enabled:
            pref.push_enabled = push_enabled

        if quiet_start is not None or quiet_end is not None:
            raw_start = quiet_start if quiet_start is not None else ""
            raw_end = quiet_end if quiet_end is not None else ""
            if not raw_start.strip() and not raw_end.strip():
                pref.quiet_start = None
                pref.quiet_end = None
            else:
                pref.quiet_start = NotificationPreferencesService._parse_time(
                    raw_start, "quiet hours start"
                )
                pref.quiet_end = NotificationPreferencesService._parse_time(
                    raw_end, "quiet hours end"
                )
                if pref.quiet_start == pref.quiet_end:
                    raise ValidationError(
                        "a quiet window needs two different times",
                        details={"quiet_start": raw_start, "quiet_end": raw_end},
                    )

        await session.flush()
        return pref

    @staticmethod
    def _parse_time(value: str, label: str) -> time:
        """``HH:MM`` (24h) is the only shape the screen sends. Anything else is a 400."""
        raw = (value or "").strip()
        try:
            hour, minute = raw.split(":")
            parsed = time(hour=int(hour), minute=int(minute))
        except (ValueError, TypeError) as exc:
            raise ValidationError(
                f"{label} must be a time of day as HH:MM, got '{raw}'",
                details={"value": raw},
            ) from exc
        if not (0 <= parsed.hour <= 23 and 0 <= parsed.minute <= 59):
            raise ValidationError(f"{label} must be a time of day as HH:MM, got '{raw}'")
        return parsed


def digest_due(mode: str, first_at: datetime, moment: datetime, zone_name: str) -> bool:
    """Is a held digest group due? Hourly = age; daily = shop's next day.

    A DAILY digest is due when the recipient's next local day starts,
    not 24h after the first held row: a 23:00 order belongs in tomorrow
    morning's summary, a 01:00 order must not wait until 01:00 tomorrow.
    The zone is the recipient's clock (own, else the shop's
    declared/country zone) — never bare UTC for a Cairo shop.
    """
    from datetime import timedelta as _timedelta
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if mode == "hourly":
        return moment - first_at >= _timedelta(hours=1)
    if mode == "daily":
        try:
            zone = ZoneInfo(zone_name)
        except (ZoneInfoNotFoundError, ValueError):
            zone = UTC
        return moment.astimezone(zone).date() > first_at.astimezone(zone).date()
    return True


class NotificationService:
    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        kind: str,
        body: str,
        title: str | None = None,
        title_ar: str | None = None,
        body_ar: str | None = None,
        action_url: str | None = None,
        payload: dict | None = None,
        dedup_key: str | None = None,
        priority: str = "information",
        sound: str | None = None,
    ) -> Notification:
        """Create a notification, or skip silently on duplicate dedup_key.

        Server-side only, on purpose: no route calls this, because a
        client-writable create would let any user push a row into another user's
        inbox in the same tenant. Every producer is in-process — the AI gateway,
        break-glass, automation runs.

        The in-app row is the record and always lands. Email/push are routed
        here (see ``_route_external``), so EVERY producer — not just the ones
        that remember to call ``dispatch`` — is gated by the workspace masters,
        the person's channels, quiet hours and digest mode. A duplicate
        dedup_key returns the existing row WITHOUT re-routing: a replayed
        producer must not re-send the email. Routing is best-effort by
        contract: a bell that fails must never fail the checkout, return or
        handover that produced it, so a routing error is logged and swallowed.
        """
        if dedup_key:
            # Idempotent upsert: if a row with the same dedup_key already
            # exists for this tenant+user, return without inserting a duplicate.
            existing = (
                await session.execute(
                    select(Notification).where(
                        Notification.tenant_id == tenant_id,
                        Notification.user_id == user_id,
                        Notification.dedup_key == dedup_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing

        notif = Notification(
            tenant_id=tenant_id,
            user_id=user_id,
            kind=kind,
            title=title,
            title_ar=title_ar,
            body=body,
            body_ar=body_ar,
            action_url=action_url,
            payload=payload or {},
            dedup_key=dedup_key,
        )
        # The pre-check above is check-then-act: two concurrent producers can
        # both see "absent". The partial unique index
        # (ix_notifications_tenant_user_dedup) makes the database the arbiter —
        # the loser's savepoint rolls back and it returns the winner's row,
        # exactly the ToolCall insert-race pattern.
        try:
            async with session.begin_nested():
                session.add(notif)
                await session.flush()
        except IntegrityError:
            existing = (
                await session.execute(
                    select(Notification).where(
                        Notification.tenant_id == tenant_id,
                        Notification.user_id == user_id,
                        Notification.dedup_key == dedup_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
            raise
        await NotificationService._announce(
            session, tenant_id, user_id, notif, event_type="notification.created", kind=kind
        )
        await NotificationService._route_external(
            session,
            tenant_id,
            user_id,
            kind=kind,
            title=title,
            title_ar=title_ar,
            body=body,
            body_ar=body_ar,
            dedup_key=dedup_key,
            priority=priority,
            sound=sound,
        )
        return notif

    @staticmethod
    async def notify_roles(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        roles: tuple[str, ...] = ("owner",),
        kind: str,
        title: str | None = None,
        title_ar: str | None = None,
        body: str,
        body_ar: str | None = None,
        action_url: str | None = None,
        payload: dict | None = None,
        dedup_key: str | None = None,
        priority: str = "information",
    ) -> list[Notification]:
        """One bell row per person holding any of ``roles``.

        The shared recipient resolution for the new producers (returns,
        refunds, new customers, member joins, automation): owners are the
        base, managers join where the event concerns them (returns, refunds,
        variance). Each row goes through ``create`` — dedup, Arabic copy and
        the email/push/quiet/digest routing all apply per recipient.
        """
        created: list[Notification] = []
        for user_id in await role_user_ids(session, tenant_id, roles):
            created.append(
                await NotificationService.create(
                    session,
                    tenant_id,
                    user_id,
                    kind=kind,
                    title=title,
                    title_ar=title_ar,
                    body=body,
                    body_ar=body_ar,
                    action_url=action_url,
                    payload=payload,
                    dedup_key=dedup_key,
                    priority=priority,
                )
            )
        return created

    @staticmethod
    async def notify_new_message(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID,
        channel: str,
        customer_name: str | None,
        preview: str | None,
    ) -> Notification | None:
        """Bell row for an inbound WhatsApp/Messenger/Instagram message.

        Aggregated per conversation (§166: "40 updates → 1"): an unread row
        for the same conversation is bumped — its count, preview and Arabic
        body — instead of writing a second row. Once the owner reads it, the
        next message starts a new row. The first message of a thread goes
        through ``create`` (so email/push/quiet/digest apply); a bump only
        rewrites the in-app row, it never re-stages an email.
        """
        from app.modules.notifications.push_tokens import resolve_push_sound

        channel_ar = CHANNEL_AR.get(channel, channel)
        name = (customer_name or "").strip() or "عميل"
        snippet = (preview or "").strip()
        if len(snippet) > 120:
            snippet = snippet[:117] + "…"
        owner_ids = await role_user_ids(session, tenant_id, ("owner",))
        if not owner_ids:
            return None
        # Aggregate on the FIRST owner's thread row: every owner sees the same
        # conversation, and the bump below is per owner anyway.
        first_row: Notification | None = None
        for user_id in owner_ids:
            existing = (
                await session.execute(
                    select(Notification).where(
                        Notification.tenant_id == tenant_id,
                        Notification.user_id == user_id,
                        Notification.kind == "new_message",
                        Notification.read_at.is_(None),
                        Notification.payload["conversation_id"].astext == str(conversation_id),
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                count = int((existing.payload or {}).get("count", 1)) + 1
                existing.payload = {
                    **(existing.payload or {}),
                    "count": count,
                    "preview": snippet,
                    "customer_name": name,
                    "channel": channel,
                }
                existing.body = (
                    f"{count} new messages from {name} on {channel_ar}: {snippet}"
                    if snippet
                    else f"{count} new messages from {name} on {channel_ar}."
                )
                existing.body_ar = (
                    f"{count} رسائل جديدة من {name} على {channel_ar}"
                    + (f": {snippet}" if snippet else "")
                    + ". افتح المحادثة للرد."
                )
                await session.flush()
                # Message 2..n in the thread: same row id, so without this
                # trigger the live bell never re-rings (the frontend diff
                # keys on id; it now also watches payload.count).
                await NotificationService._announce(
                    session,
                    tenant_id,
                    user_id,
                    existing,
                    event_type="notification.updated",
                    kind="new_message",
                    count=count,
                )
                if first_row is None:
                    first_row = existing
                continue
            sound, _repeat = await resolve_push_sound(
                session, tenant_id, channel=channel, user_id=user_id
            )
            # No dedup_key here on purpose: the unread-row lookup above is
            # the aggregation guard. A static key would make ``create`` hand
            # back the READ row on the next message and no new row would ever
            # start after the owner reads the thread.
            row = await NotificationService.create(
                session,
                tenant_id,
                user_id,
                kind="new_message",
                title=f"New message on {channel_ar}",
                title_ar=f"رسالة جديدة على {channel_ar}",
                body=(
                    f"New message from {name} on {channel_ar}: {snippet}"
                    if snippet
                    else f"New message from {name} on {channel_ar}."
                ),
                body_ar=(
                    f"رسالة جديدة من {name} على {channel_ar}"
                    + (f": {snippet}" if snippet else "")
                    + ". افتح المحادثة للرد."
                ),
                action_url=f"/inbox?conversation={conversation_id}",
                payload={
                    "conversation_id": str(conversation_id),
                    "channel": channel,
                    "customer_name": name,
                    "count": 1,
                    "preview": snippet,
                },
                sound=sound,
            )
            if first_row is None:
                first_row = row
        return first_row

    @staticmethod
    async def _announce(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        notif: Notification,
        *,
        event_type: str,
        kind: str,
        count: int | None = None,
    ) -> None:
        """Stage the live-bell trigger on ``notification.events`` (same tx).

        The in-app row is the record; this event is only how an open
        dashboard learns about it NOW. It must fire regardless of the
        email/push masters and the person's external switches — under the
        shipped defaults (email master off, person push off) routing staged
        nothing, so the bell and its sound waited for the 60s quiet poll.
        Trigger-only payload: the bell re-reads its own rows through the
        authenticated API, so no title/body/email ever rides the stream.
        """
        from app.core.events.writer import add_outbox_event

        payload: dict[str, Any] = {
            "notification_id": str(notif.id),
            "user_id": str(user_id),
            "kind": kind,
        }
        if count is not None:
            payload["count"] = count
        await add_outbox_event(
            session,
            aggregate_type="notification",
            aggregate_id=notif.id,
            event_type=event_type,
            tenant_id=tenant_id,
            producer="notifications",
            payload=payload,
        )

    @staticmethod
    async def _route_external(
        session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, **kwargs
    ) -> None:
        """Best-effort external routing inside a SAVEPOINT.

        Catching the exception is not enough: a database error inside
        routing leaves the Postgres transaction aborted, so the caller's
        commit (checkout, return, webhook ingest) failed anyway — the exact
        outcome the best-effort contract promises never happens. The
        savepoint rolls the routing writes back and leaves the caller's
        transaction usable.
        """
        try:
            async with session.begin_nested():
                await NotificationService._route_external_inner(
                    session, tenant_id, user_id, **kwargs
                )
        except Exception:  # noqa: BLE001 — the bell is best-effort by contract
            logger.warning(
                "notification.route_external_failed kind=%s user=%s",
                kwargs.get("kind"),
                user_id,
                exc_info=True,
            )

    @staticmethod
    async def _route_external_inner(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        kind: str,
        title: str | None,
        title_ar: str | None,
        body: str,
        body_ar: str | None,
        dedup_key: str | None,
        priority: str,
        sound: str | None,
    ) -> None:
        """Fan a fresh in-app row out to email/push — or hold it in a digest.

        Gap 4, fixed where it belongs: inside ``create``, so the nine live
        producers (and every new one) are gated the same way without each
        remembering to call ``dispatch``.

        * Both gates must be open per channel: the workspace master
          (``notifications.email_enabled`` / ``notifications.push_enabled``)
          AND the person's own switch (defaults: email on, push off).
        * Quiet hours (the person's window, else the workspace's) and a
          non-``realtime`` digest mode HOLD external delivery: the row goes
          into ``notification_digests`` (one pending group per kind) instead
          of staging an email/push now. ``send_due_digests`` delivers it
          later. ``critical`` priority bypasses the hold.
        * The in-app row already landed — the bell is the silent record, the
          hold is about waking the owner, not about losing the event.

        Best-effort: any failure here is logged and swallowed. A settings
        read must never roll back the sale, return or handover that produced
        the notification.
        """
        from app.core.settings_read import resolve_settings
        from app.modules.notifications.digest import NotificationAggregator

        channels = await resolve_settings(
            session,
            tenant_id,
            [
                "notifications.email_enabled",
                "notifications.push_enabled",
                "notifications.digest_mode",
                "notifications.quiet_hours_start",
                "notifications.quiet_hours_end",
            ],
        )
        pref = await NotificationPreferencesService.read(session, tenant_id, user_id)
        person_email = True if pref is None else pref.email_enabled
        person_push = False if pref is None else pref.push_enabled
        want_email = bool(channels["notifications.email_enabled"]) and person_email
        want_push = bool(channels["notifications.push_enabled"]) and person_push
        if not want_email and not want_push:
            return
        quiet = await NotificationAggregator.quiet_hours_active(session, tenant_id, user_id, pref)
        digest_mode = channels["notifications.digest_mode"] or "realtime"
        if priority != "critical" and (quiet or digest_mode != "realtime"):
            await NotificationAggregator.add_to_digest(
                session,
                tenant_id,
                user_id,
                dedupe_key=f"digest:{kind}",
                payload={
                    "kind": kind,
                    "title": title,
                    "title_ar": title_ar,
                    "body": body,
                    "body_ar": body_ar,
                },
                channels={"email": want_email, "push": want_push, "in_app": True},
            )
            from app.core.metrics import increment as _increment

            await _increment(
                "notification_delivery_total",
                value=1,
                strict=False,
                outcome="held",
            )
            return
        display_title = title_ar or title or kind
        display_body = body_ar or body
        outcome = "delivered"
        if want_email:
            await NotificationService._send_email(
                session, tenant_id, user_id, title=display_title, body=display_body
            )
            outcome = "delivered"
        if want_push:
            await NotificationService._send_push(
                session,
                tenant_id,
                user_id,
                title=display_title,
                body=display_body,
                sound=sound,
            )
            outcome = "delivered"
        from app.core.metrics import increment

        await increment(
            "notification_delivery_total",
            value=1,
            strict=False,
            outcome=outcome,
        )

    @staticmethod
    async def send_due_digests(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        force: bool = False,
        now: datetime | None = None,
    ) -> dict[str, int]:
        """Deliver pending digest groups whose window has passed (gap 13).

        Due means: ``force`` (the scheduler's hourly sweep passes it when the
        window has elapsed — due is checked below instead), or the mode's
        window — hourly groups older than an hour, daily groups whose
        shop-local next day has started (see ``digest_due``) —
        or, in ``realtime`` mode, any group (it can only be a quiet-hours
        hold whose window has ended). Quiet hours are NEVER overridden:
        a group whose owner is quiet right now is counted in
        ``skipped_quiet`` and stays pending. One email (and one push, when
        wanted) per group, summarising its count; the group is then marked
        delivered. The individual in-app rows already exist — the digest
        delivers the external nudge, it does not re-create them.
        """
        from app.core.settings_read import resolve_setting, resolve_settings
        from app.modules.notifications.digest import (
            NotificationAggregator,
            NotificationDigest,
        )

        moment = now or datetime.now(UTC)
        mode = await resolve_setting(session, tenant_id, "notifications.digest_mode")
        mode = mode or "realtime"
        pending = list(
            (
                await session.execute(
                    select(NotificationDigest).where(
                        NotificationDigest.tenant_id == tenant_id,
                        NotificationDigest.status == "pending",
                    )
                )
            )
            .scalars()
            .all()
        )
        if not pending:
            return {"sent": 0, "skipped_quiet": 0, "pending": 0}
        masters = await resolve_settings(
            session,
            tenant_id,
            ["notifications.email_enabled", "notifications.push_enabled"],
        )
        sent = 0
        skipped_quiet = 0
        for digest in pending:
            pref = await NotificationPreferencesService.read(session, tenant_id, digest.user_id)
            quiet = await NotificationAggregator.quiet_hours_active(
                session, tenant_id, digest.user_id, pref
            )
            if quiet:
                skipped_quiet += 1
                continue
            # Age runs from the FIRST held notification: from last_at the
            # window slid with every new arrival and a busy shop's hourly
            # digest never became due.
            first_at = digest.first_at or digest.created_at or moment
            if not force:
                zone_name = (
                    await person_timezone(session, tenant_id, digest.user_id)
                    if mode == "daily"
                    else "UTC"
                )
                if not digest_due(mode, first_at, moment, zone_name):
                    continue
            channels = digest.channels or {}
            person_email = True if pref is None else pref.email_enabled
            person_push = False if pref is None else pref.push_enabled
            want_email = (
                bool(channels.get("email"))
                and bool(masters["notifications.email_enabled"])
                and person_email
            )
            want_push = (
                bool(channels.get("push"))
                and bool(masters["notifications.push_enabled"])
                and person_push
            )
            if not want_email and not want_push:
                digest.status = "delivered"
                await session.flush()
                continue
            payload = digest.latest_payload or {}
            kind = payload.get("kind") or digest.dedupe_key.replace("digest:", "", 1)
            count = digest.count or 1
            title = payload.get("title_ar") or payload.get("title") or kind
            summary_ar = f"لديك {count} إشعارات جديدة: {title}."
            summary_en = f"You have {count} new notifications: {title}."
            if want_email:
                await NotificationService._send_email(
                    session,
                    tenant_id,
                    digest.user_id,
                    title=title,
                    body=f"{summary_ar}\n{summary_en}",
                )
            if want_push:
                await NotificationService._send_push(
                    session,
                    tenant_id,
                    digest.user_id,
                    title=title,
                    body=summary_ar,
                )
            digest.status = "delivered"
            await session.flush()
            sent += 1
        return {"sent": sent, "skipped_quiet": skipped_quiet, "pending": len(pending)}

    @staticmethod
    async def list_for_user(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        unread_only: bool = False,
        kind: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Notification]:
        limit, offset = _checked_page(limit=limit, offset=offset)
        stmt = (
            select(Notification)
            .options(load_only(*_ROW_COLUMNS))
            .where(
                Notification.tenant_id == tenant_id,
                Notification.user_id == user_id,
            )
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        )
        if unread_only:
            stmt = stmt.where(Notification.read_at.is_(None))
        if kind:
            # The centre filters by kind; without this the UI would have to
            # fetch everything and filter in the browser, which cannot page.
            stmt = stmt.where(Notification.kind == kind)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows)

    @staticmethod
    async def summary(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Counts the centre needs to label its filters: total, unread, by kind.

        The shape is the wire contract ``schemas.NotificationSummary``; the route
        validates this dict against it, so a renamed key fails there rather than
        quietly changing the body.
        """
        rows = (
            await session.execute(
                select(
                    Notification.kind,
                    func.count().label("total"),
                    func.count().filter(Notification.read_at.is_(None)).label("unread"),
                )
                .where(
                    Notification.tenant_id == tenant_id,
                    Notification.user_id == user_id,
                )
                .group_by(Notification.kind)
            )
        ).all()

        by_kind = [
            {"kind": kind, "total": int(total), "unread": int(unread)}
            for kind, total, unread in rows
        ]
        by_kind.sort(key=lambda row: row["total"], reverse=True)
        return {
            "total": sum(row["total"] for row in by_kind),
            "unread": sum(row["unread"] for row in by_kind),
            "by_kind": by_kind,
        }

    @staticmethod
    async def mark_read(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        notification_id: uuid.UUID,
    ) -> Notification:
        """Mark one notification read.

        Raises NotFoundError rather than returning None: the route used to
        answer HTTP 200 with {"detail": "not found"}, so a client marking a
        notification that had been deleted believed it had worked. The lookup
        runs BEFORE anything is written, so a refused read stamps no row — and
        it loads only the projected columns, so the one statement this path
        emits is a plain read.
        """
        notif = (
            await session.execute(
                select(Notification)
                .options(load_only(*_ROW_COLUMNS))
                .where(
                    Notification.tenant_id == tenant_id,
                    Notification.user_id == user_id,
                    Notification.id == notification_id,
                )
            )
        ).scalar_one_or_none()
        if notif is None:
            raise NotFoundError("notification not found")
        if notif.read_at is None:
            notif.read_at = _now()
        return notif

    @staticmethod
    async def mark_many_read(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        notification_ids: list[uuid.UUID],
    ) -> int:
        """Bulk mark-read, scoped to this user's own notifications."""
        result = await session.execute(
            update(Notification)
            .where(
                Notification.tenant_id == tenant_id,
                Notification.user_id == user_id,
                Notification.id.in_(notification_ids),
                Notification.read_at.is_(None),
            )
            .values(read_at=_now())
        )
        return result.rowcount  # type: ignore[return-value]

    @staticmethod
    async def mark_all_read(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int:
        """Mark all unread notifications as read. Returns count updated."""
        result = await session.execute(
            update(Notification)
            .where(
                Notification.tenant_id == tenant_id,
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
            )
            .values(read_at=_now())
        )
        return result.rowcount  # type: ignore[return-value]

    @staticmethod
    async def unread_count(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int:
        result = (
            await session.execute(
                select(func.count()).where(
                    Notification.tenant_id == tenant_id,
                    Notification.user_id == user_id,
                    Notification.read_at.is_(None),
                )
            )
        ).scalar_one()
        return result or 0

    # ------------------------------------------------------------------
    # §166 — Notification dispatch (email / push gating)
    # ------------------------------------------------------------------

    @staticmethod
    async def dispatch(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        kind: str,
        body: str,
        title: str | None = None,
        title_ar: str | None = None,
        body_ar: str | None = None,
        action_url: str | None = None,
        payload: dict | None = None,
        dedup_key: str | None = None,
        priority: str = "information",
        sound: str | None = None,
    ) -> Notification:
        """Create an in-app notification and fan out to email/push channels.

        Kept for the callers that already use it (and its tests). The gating
        now lives in ``create`` — ``dispatch`` is a thin wrapper over it, so
        the two entry points can never drift apart again. Email delivery is
        gated by ``notifications.email_enabled`` (workspace master, default
        False) AND the person's own switch; push the same way; quiet hours
        and digest mode hold external delivery into a pending digest group.
        The in-app bell always receives the row — only the external channels
        are conditional.
        """
        return await NotificationService.create(
            session,
            tenant_id,
            user_id,
            kind=kind,
            body=body,
            title=title,
            title_ar=title_ar,
            body_ar=body_ar,
            action_url=action_url,
            payload=payload,
            dedup_key=dedup_key,
            priority=priority,
            sound=sound,
        )

    @staticmethod
    async def _send_email(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        title: str,
        body: str,
    ) -> None:
        """Queue an email notification for the user.

        Uses the existing outbox pattern so delivery is durable and retried
        by the worker.  The email provider (Resend) is configured separately
        via ``auth_email_delivery_configured``; when it is not configured the
        email is silently skipped — the in-app notification still lands.
        """
        from sqlalchemy import text as _text

        from app.core.events.writer import add_outbox_event

        # Look up the recipient address (RLS-scoped by tenant_id GUC) — raw SQL
        # to avoid a cross-module import into identity.models.
        row = (
            await session.execute(
                _text("SELECT email FROM users WHERE id = :uid"), {"uid": user_id}
            )
        ).first()
        if row is None or not row[0]:
            return
        await add_outbox_event(
            session,
            aggregate_type="notification",
            aggregate_id=user_id,
            event_type="notification.email",
            tenant_id=tenant_id,
            producer="notifications",
            payload={
                "to": row[0],
                "subject": title,
                "body": body,
                "user_id": str(user_id),
            },
        )

    @staticmethod
    async def _send_push(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        title: str,
        body: str,
        sound: str | None = None,
    ) -> None:
        """Queue a push notification for the user.

        The event is staged in the outbox so the delivery worker can pick it
        up; the worker resolves the user's device tokens (see
        ``push_tokens.resolve_push_tokens``) and sends through the FCM HTTP
        v1 provider. ``sound`` carries the tone name the frontend plays on
        arrival (``notifications.sound.<channel>``); None means the client's
        default for the channel.
        """
        from app.core.events.writer import add_outbox_event

        payload: dict[str, Any] = {
            "title": title,
            "body": body,
            "user_id": str(user_id),
        }
        if sound:
            payload["sound"] = sound
        await add_outbox_event(
            session,
            aggregate_type="notification",
            aggregate_id=user_id,
            event_type="notification.push",
            tenant_id=tenant_id,
            producer="notifications",
            payload=payload,
        )

    # ------------------------------------------------------------------
    # §166 — Notification dedupe/digest
    # ------------------------------------------------------------------
    # The dedupe path is already wired (dedup_key above). The DIGEST path
    # groups unread notifications by kind and returns a summary so a user
    # can see "5 new orders, 2 SLA breaches" instead of 7 individual rows.
    # The route uses this to power the bell's collapsed view.

    @staticmethod
    async def digest(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> dict[str, Any]:
        """§166: group unread notifications by kind for the bell's collapsed view.

        The shape is the wire contract ``schemas.NotificationDigest``.
        """
        rows = (
            await session.execute(
                select(
                    Notification.kind,
                    func.count().label("count"),
                    func.max(Notification.created_at).label("latest_at"),
                )
                .where(
                    Notification.tenant_id == tenant_id,
                    Notification.user_id == user_id,
                    Notification.read_at.is_(None),
                )
                .group_by(Notification.kind)
                .order_by(func.count().desc())
            )
        ).all()

        groups = [
            {
                "kind": kind,
                "count": int(count),
                "latest_at": latest_at.isoformat() if latest_at else None,
            }
            for kind, count, latest_at in rows
        ]
        return {
            "total_unread": sum(g["count"] for g in groups),
            "groups": groups,
        }

    @staticmethod
    async def record_monitor_alerts(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        owner_ids: list[uuid.UUID],
        alerts: list[dict],
    ) -> int:
        """Land tripped tenant-health monitors in the owners' bell.

        The producer is the platform monitors scheduler (workers layer), which
        passes the alert dicts and the owner ids it already resolved — this
        module imports nothing from the monitoring module, so the dependency
        stays one-directional (deep-review boundary discipline). Dedup key
        carries the UTC date: a monitor that stays tripped reminds the
        merchant once per day, not every five minutes.
        """
        from datetime import datetime as _dt

        if not alerts or not owner_ids:
            return 0
        today = _dt.now(UTC).strftime("%Y-%m-%d")
        created = 0
        for alert in alerts:
            for user_id in owner_ids:
                await NotificationService.create(
                    session,
                    tenant_id,
                    user_id,
                    kind="health",
                    title=f"Monitor: {alert['code']}",
                    title_ar="تنبيه من مراقبة النظام",
                    body=alert["detail"],
                    body_ar=(
                        f"رصد النظام مشكلة: {alert['detail']} راجع لوحة النظام وتحقق من التنبيه."
                    ),
                    payload={"severity": alert["severity"], "code": alert["code"]},
                    dedup_key=f"monitor:{alert['fingerprint']}:{today}",
                )
                created += 1
        return created
