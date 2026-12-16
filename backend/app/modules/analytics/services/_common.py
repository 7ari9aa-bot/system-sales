"""Common helpers, validators, and constants for analytics services."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.analytics.timekit import ResolvedTimezone, resolve_timezone
from app.modules.platform.metrics import MetricRegistry

# The shape a status word is allowed to have.
_STATUS_WORD = re.compile(r"^[a-z][a-z_]*$")


def bind_instant(value: object, name: str) -> datetime:
    """One window edge, proven to be an instant and rendered in UTC."""
    if not isinstance(value, datetime):
        raise ValidationError(
            f"{name} must be an ISO 8601 instant, not {type(value).__name__}: "
            f"{value!r}. A route parameter that never became a value is refused "
            f"here rather than at the driver.",
            details={name: repr(value), "required": "datetime carrying a UTC offset"},
        )
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValidationError(
            f"{name} must be an ISO 8601 instant carrying a UTC offset. A naive "
            f"value like '2026-09-01T00:00:00' names a wall clock, and Postgres "
            f"would read it in the connection's own timezone, not yours. Send "
            f"'2026-09-01T00:00:00Z' for UTC or '2026-09-01T00:00:00+03:00' for "
            f"an offset you mean.",
            details={name: value.isoformat(), "required": "UTC offset"},
        )
    return value.astimezone(UTC)


def bind_window(since: datetime, until: datetime) -> tuple[datetime, datetime]:
    """The ``[since, until)`` every reader binds with, or the refusal it owes."""
    return bind_instant(since, "since"), bind_instant(until, "until")


def bind_count(value: object, name: str) -> int:
    """One integer bind, proven to be an integer before it reaches the wire."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            f"{name} must be an integer, not {type(value).__name__}: {value!r}. A "
            f"route parameter that never became a value (a FastAPI Query "
            f"declaration, a string, a Decimal) is refused here rather than at "
            f"the driver.",
            details={name: repr(value), "required": "int"},
        )
    return int(value)


def _status_sql(values: Sequence[str]) -> str:
    """Render a status list as the SQL ``IN``/``NOT IN`` fragment it is."""
    if not values:
        raise ValueError("an empty status list is not a filter, it is a syntax error")
    for value in values:
        if not _STATUS_WORD.fullmatch(value or ""):
            raise ValueError(f"not a status word: {value!r}")
    return "(" + ", ".join(f"'{value}'" for value in values) + ")"


_GROSS_PAYMENT_STATUSES = _status_sql(MetricRegistry.get("revenue").filters["status"])
_REFUND_STATUSES = _status_sql(MetricRegistry.get("refunded_amount").filters["status"])
_UNPLACED_ORDER_STATUSES = _status_sql(
    MetricRegistry.get("orders_count").filters["status_excluded"]
)

MONEY_SCALE = Decimal("0.01")
ZERO = Decimal("0.00")
# The shop default for a variant that has no stored reorder level. It is the SAME number the
# inventory screen falls back to (inventory.stock_view.DEFAULT_REORDER_LEVEL) so the dashboard alert
# count and the screen cannot disagree; a test pins the two together.
LOW_STOCK_THRESHOLD = 2


def _money(value: object) -> Decimal:
    """Coerce a NUMERIC(14,2) aggregate to Decimal at money scale.

    HALF_UP, the same rule ``metric_service._money`` uses: the default
    context rounding (HALF_EVEN) made the summary and the cards disagree
    by a piastre on exact-half aggregates.
    """
    return Decimal(str(value or 0)).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)


def net_of(gross: object, refunded: object) -> tuple[Decimal, Decimal]:
    """``(net_revenue, refund_excess)`` for one window.

    Net is NOT floored at zero (review2, Shopify/Square ladder): a
    returns-heavy day is negative information, and flooring it broke the
    bridge every surface prints (``gross - refunded = net``) and hid the
    excess inside a fake zero. ``refund_excess`` still names the part of
    the refunds that exceeded the window's gross, for callers that want
    the magnitude stated separately.
    """
    collected, returned = _money(gross), _money(refunded)
    net = collected - returned
    return net, -net if net < ZERO else ZERO


def _aov(money: Decimal, count: int) -> Decimal:
    """Average order value for one money family."""
    if count == 0:
        return ZERO
    return (money / Decimal(count)).quantize(MONEY_SCALE, rounding=ROUND_HALF_UP)


def _declared_or_country_zone(declared: str | None, country_code: str | None) -> str | None:
    """The tenant layer of the reporting chain.

    A declared zone is validated strictly: a stored zone the runtime cannot
    resolve fails closed (UnknownTimezoneError) rather than silently
    bucketing in another zone. With no declared zone, the country profile's
    clock answers (EG -> Africa/Cairo); with neither, None lets the
    deployment layer answer. ``shop_timezone`` is deliberately NOT used
    here: it never raises and always returns a zone (UTC last), which would
    swallow both the fail-closed rule and the deployment layer.
    """
    from app.core.country import get_country
    from app.core.shop_timezone import resolve_timezone

    if declared and declared.strip():
        return str(resolve_timezone(tenant_timezone=declared))
    country = get_country(country_code)
    if country is not None and country.default_timezone:
        return str(resolve_timezone(tenant_timezone=country.default_timezone))
    return None


async def tenant_timezone(session: AsyncSession, tenant_id: uuid.UUID) -> str | None:
    """The zone this merchant counts its days in: declared, else country's.

    A shop that never picked a zone still registered in a market, and
    that market's clock (EG -> Africa/Cairo) is its day boundary — the
    old NULL -> deployment/UTC fallthrough bucketed Cairo sales by a
    UTC day while the notifications screen said the same UTC, and both
    disagreed with the till's local day.
    """
    row = (
        await session.execute(
            text('SELECT "timezone", country_code FROM tenants WHERE id = :tenant_id'),
            {"tenant_id": str(tenant_id)},
        )
    ).first()
    return _declared_or_country_zone(row[0], row[1]) if row is not None else None


async def tenant_locale(
    session: AsyncSession, tenant_id: uuid.UUID
) -> tuple[str | None, str | None]:
    """``(tenants.timezone, tenants.currency)`` in ONE round trip.

    The readers used to fetch the two columns in two separate queries — and
    each reader in a request did it again, so one ``/analytics/overview`` call
    read the same tenant row three times. One SELECT serves every reader in
    the request; pass the pair down instead of re-querying it.
    """
    row = (
        await session.execute(
            text('SELECT "timezone", currency, country_code FROM tenants WHERE id = :tenant_id'),
            {"tenant_id": str(tenant_id)},
        )
    ).first()
    if row is None:
        return None, None
    return _declared_or_country_zone(row[0], row[2]), row[1]


async def resolve_report_timezone(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    caller_timezone: str | None = None,
) -> ResolvedTimezone:
    """The zone THIS read model buckets in: caller -> tenant -> deployment -> UTC."""
    return resolve_timezone(
        caller_timezone, tenant_timezone=await tenant_timezone(session, tenant_id)
    )


async def resolve_locale(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    caller_timezone: str | None = None,
) -> tuple[ResolvedTimezone, str]:
    """``(ResolvedTimezone, currency)`` for one tenant in ONE tenant-row read.

    ``resolve_report_timezone`` and ``resolve_tenant_currency`` each read the
    tenant row on their own; a request that needs both paid two round trips
    for one row, and every reader in the request paid it again. Callers that
    need both take this; callers that need only one keep the single-purpose
    helpers.
    """
    from app.core.tenancy import DEFAULT_CURRENCY

    tz_raw, currency_raw = await tenant_locale(session, tenant_id)
    return (
        resolve_timezone(caller_timezone, tenant_timezone=tz_raw),
        (currency_raw or DEFAULT_CURRENCY).upper(),
    )


async def _sum_by_bucket(session: AsyncSession, sql: str, params: dict) -> dict[date, Decimal]:
    rows = (await session.execute(text(sql), params)).all()
    return {row.day.date(): _money(row.value) for row in rows}


async def _count_by_bucket(session: AsyncSession, sql: str, params: dict) -> dict[date, int]:
    rows = (await session.execute(text(sql), params)).all()
    return {row.day.date(): int(row.value or 0) for row in rows}
