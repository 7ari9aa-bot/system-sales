"""The analysis defaults the engine reads, and where each one comes from.

Two numbers decide what a report MEANS before a single row is counted: the trailing
window the overview uses when the caller states none, and the unit count at which a
variant counts as low stock. Both used to be constants in this package (``days=30``
on the route, ``LOW_STOCK_THRESHOLD`` in the stock read model), which is how the
analytics screen and the replenishment engine could disagree about the same shop:
section 09 already edits ``inventory.safety_stock_default``, and the analytics
figure kept answering with 5.

Now each value resolves from the registry, and this module reports the value
together with the layer that answered (tenant override or factory default) so a
page can say "30, default" instead of implying the owner chose it.

Nothing here writes. Each key keeps exactly ONE editor — section 14 owns the
window, section 09 owns the stock rule — and this service only answers what the
engine will do when the next report runs.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.services._common import (
    LOW_STOCK_THRESHOLD,
    resolve_report_timezone,
    tenant_timezone,
)

#: The trailing window ``/analytics/overview`` uses when the caller states none.
WINDOW_DAYS_KEY = "analytics.default_window_days"
#: The shop-wide low-stock rule, edited in section 09 next to the rest of stock policy.
LOW_STOCK_KEY = "inventory.safety_stock_default"

#: Factory answers, used only when the stored row itself cannot be read.
FALLBACK_WINDOW_DAYS = 30
FALLBACK_LOW_STOCK_THRESHOLD = LOW_STOCK_THRESHOLD

MAX_WINDOW_DAYS = 365
MAX_LOW_STOCK_THRESHOLD = 10_000


def _source_of(resolved) -> str:
    """Which layer answered: the shop's own value, or the factory default."""
    if getattr(resolved, "is_default", False) or resolved.scope == "default":
        return "default"
    return resolved.scope


async def _resolve(session: AsyncSession, tenant_id: uuid.UUID, key: str):
    """One registry read, through the settings module's own door.

    Imported inside the function because this is the only place analytics needs the
    settings service; a module-scope edge would couple the two packages permanently
    for one lookup.
    """
    from app.modules.settings.service import SettingsService

    return await SettingsService(session, tenant_id).resolve(key)


def _bounded(value, *, minimum: int, maximum: int, fallback: int) -> int:
    """The stored number, or the fallback when the row holds something unusable.

    The registry validates on write, so this can only fire on a row written before a
    bound changed. Answering with the fallback keeps a report producing rather than
    turning a stale value into a 500 on the dashboard.
    """
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if minimum <= number <= maximum else fallback


class AnalysisSettingsService:
    """What the analytics engine will do, and who decided it."""

    @staticmethod
    async def window_days(session: AsyncSession, tenant_id: uuid.UUID) -> int:
        """The trailing window in days a caller gets when it names none."""
        resolved = await _resolve(session, tenant_id, WINDOW_DAYS_KEY)
        return _bounded(
            resolved.value,
            minimum=1,
            maximum=MAX_WINDOW_DAYS,
            fallback=FALLBACK_WINDOW_DAYS,
        )

    @staticmethod
    async def low_stock_threshold(session: AsyncSession, tenant_id: uuid.UUID) -> int:
        """Available units at which a variant counts as low, from the shop's own rule."""
        resolved = await _resolve(session, tenant_id, LOW_STOCK_KEY)
        return _bounded(
            resolved.value,
            minimum=0,
            maximum=MAX_LOW_STOCK_THRESHOLD,
            fallback=FALLBACK_LOW_STOCK_THRESHOLD,
        )

    @staticmethod
    async def read(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        """The page's payload: every default the engine applies, with its source."""
        window = await _resolve(session, tenant_id, WINDOW_DAYS_KEY)
        stock = await _resolve(session, tenant_id, LOW_STOCK_KEY)
        zone = await resolve_report_timezone(session, tenant_id, None)
        return {
            "window_days": _bounded(
                window.value,
                minimum=1,
                maximum=MAX_WINDOW_DAYS,
                fallback=FALLBACK_WINDOW_DAYS,
            ),
            "window_days_source": _source_of(window),
            "window_days_key": WINDOW_DAYS_KEY,
            "low_stock_threshold": _bounded(
                stock.value,
                minimum=0,
                maximum=MAX_LOW_STOCK_THRESHOLD,
                fallback=FALLBACK_LOW_STOCK_THRESHOLD,
            ),
            "low_stock_threshold_source": _source_of(stock),
            "low_stock_key": LOW_STOCK_KEY,
            "timezone": str(zone),
            "timezone_source": getattr(zone, "source", "fallback"),
            "timezone_stored": await tenant_timezone(session, tenant_id),
        }


__all__ = [
    "AnalysisSettingsService",
    "FALLBACK_LOW_STOCK_THRESHOLD",
    "FALLBACK_WINDOW_DAYS",
    "LOW_STOCK_KEY",
    "MAX_LOW_STOCK_THRESHOLD",
    "MAX_WINDOW_DAYS",
    "WINDOW_DAYS_KEY",
]
