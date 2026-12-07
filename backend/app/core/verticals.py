"""The verticals (apps) FIHRIST sells — and which of them are live.

ONE module owns the live-vertical list, behind ``live_verticals()``. Every
other place that used to carry its own copy — the signup schema's
``LIVE_SECTORS``, ``shop_type.CHOOSABLE_VERTICALS``, the first-run setup —
reads it from here, so launching a vertical is one list change, not a hunt.

Two lists that look alike are deliberately NOT the same:

* ``live_verticals()`` — the launch gate: a new app can be created with one
  of these today. A vertical leaves this list only when its pack (choice
  card, setup questions, seed data, compliance rule — design §5) is complete.
* ``settings.capabilities.VERTICALS`` — the capability-default table: which
  verticals the capability switches know about. It is wider on purpose
  (pharmacy/restaurant exist there as data), and ``defaults_for`` falls back
  to ``general`` for anything it does not know.

The packs worker owns the data-driven pack registry; at integration its
registry replaces this module's list as the source — which is why the list
is read only through ``live_verticals()`` and never by importing the tuple.

``SECTOR_TO_VERTICAL`` maps the signup form's older ``sector`` word onto the
vertical: ``apparel`` is a vertical, ``retail`` is a plain general shop.
"""

from __future__ import annotations

# A new app can be created with one of these today. "general" is the plain
# shop (what sector=retail always meant); "apparel" is the clothing app.
LIVE_VERTICALS: tuple[str, ...] = ("general", "apparel")

# Cards the signup page may show as "coming soon" (design §6.8): visible,
# never selectable, never a dead end. Shoes ship as "coming soon" until the
# model is verified with a real shoe-shop owner (design §4 warning).
COMING_SOON_VERTICALS: tuple[str, ...] = ("shoes", "restaurant", "pharmacy")

# Every vertical the product knows by name, live or not.
KNOWN_VERTICALS: tuple[str, ...] = LIVE_VERTICALS + COMING_SOON_VERTICALS

DEFAULT_VERTICAL = "general"

# The signup form's sector -> the vertical it means. A sector is the shop's
# trade as the owner described it; the vertical is the app that runs it.
SECTOR_TO_VERTICAL: dict[str, str] = {"apparel": "apparel", "retail": "general"}


def live_verticals() -> tuple[str, ...]:
    """The verticals a new app can be created with today.

    The single function the packs worker's registry replaces at integration:
    read the list through this, never through the tuple, and never by
    hardcoding a vertical id anywhere else.
    """
    return LIVE_VERTICALS


def coming_soon_verticals() -> tuple[str, ...]:
    """Verticals shown as "coming soon" cards — visible, not selectable."""
    return COMING_SOON_VERTICALS


def is_live_vertical(value: str | None) -> bool:
    """Whether ``value`` names a vertical a new app can be created with."""
    return isinstance(value, str) and value.strip().lower() in LIVE_VERTICALS


def is_known_vertical(value: str | None) -> bool:
    """Whether ``value`` names any vertical the product knows, live or not."""
    return isinstance(value, str) and value.strip().lower() in KNOWN_VERTICALS


def vertical_for_sector(sector: str | None) -> str | None:
    """The vertical a signup ``sector`` means, or None when it means none."""
    if not isinstance(sector, str):
        return None
    return SECTOR_TO_VERTICAL.get(sector.strip().lower())


def normalize_vertical(value: str | None) -> str | None:
    """A vertical id as the frontend sends it, or None when it is not live.

    The frontend's general-shop card is ``retail`` (``apps.js``
    FALLBACK_VERTICALS) — the same word the signup sector uses — so a
    ``vertical`` of ``retail`` means the general app, exactly like a sector
    of ``retail`` does. Anything else that is not a live vertical is not
    normalised into existence: it answers None and the caller refuses it.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if cleaned in LIVE_VERTICALS:
        return cleaned
    return vertical_for_sector(cleaned)
