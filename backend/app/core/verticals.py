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

The source of the list is the data-driven pack registry
(``app/modules/settings/packs/*.json``): a pack is live when it says so
(``live: true``) or when every item of its six-item launch checklist passes
(``loader.is_available``). The plain shop (``general``) has no pack file — it
is the default vertical, always live — so it is prepended here. Nothing in
this module hardcodes a vertical id: adding a pack file (or flipping one
live) changes what ``live_verticals()`` answers, with no code change. The
loader is pure (JSON only), so importing it here cannot form a cycle, and
the list is read at CALL time — a pack that lands mid-process is live
without a restart.

``SECTOR_TO_VERTICAL`` maps the signup form's older ``sector`` word onto the
vertical: ``apparel`` is a vertical, ``retail`` is a plain general shop.
"""

from __future__ import annotations

from app.modules.settings.packs.loader import is_available, list_packs

DEFAULT_VERTICAL = "general"

# The signup form's sector -> the vertical it means. A sector is the shop's
# trade as the owner described it; the vertical is the app that runs it.
SECTOR_TO_VERTICAL: dict[str, str] = {"apparel": "apparel", "retail": "general"}


def live_verticals() -> tuple[str, ...]:
    """The verticals a new app can be created with today.

    Read at call time from the pack registry (plus the pack-less ``general``),
    never from a hardcoded tuple: launching a vertical is a pack-file change.
    """
    available = sorted(pack["id"] for pack in list_packs() if is_available(pack))
    return (DEFAULT_VERTICAL, *available)


def coming_soon_verticals() -> tuple[str, ...]:
    """Verticals shown as "coming soon" cards — visible, not selectable."""
    return tuple(sorted(pack["id"] for pack in list_packs() if not is_available(pack)))


def is_live_vertical(value: str | None) -> bool:
    """Whether ``value`` names a vertical a new app can be created with."""
    return isinstance(value, str) and value.strip().lower() in live_verticals()


def is_known_vertical(value: str | None) -> bool:
    """Whether ``value`` names any vertical the product knows, live or not."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip().lower()
    return cleaned in live_verticals() or cleaned in coming_soon_verticals()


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
    if cleaned in live_verticals():
        return cleaned
    return vertical_for_sector(cleaned)


def vertical_from_sources(
    *,
    setting: str | None = None,
    sector: str | None = None,
    application_key: str | None = None,
) -> str | None:
    """The one vertical answer from every source a tenant may carry.

    Order is deliberate: an explicit ``business.vertical`` setting (the
    owner/app choice, workspace scope already resolved by the caller)
    wins; then the signup ``business.sector``; then the tenant row's
    ``application_key`` — the legacy column production tenants were born
    with (``apparel``) before the setting existed. A legacy tenant with
    no setting and no sector is therefore still the apparel shop it was
    created as, instead of silently resolving to the registry default
    ``general`` and losing every apparel-only surface. Unknown words
    answer None (fail closed), never a guessed vertical.
    """
    for raw in (setting,):
        if isinstance(raw, str) and raw.strip():
            cleaned = raw.strip().lower()
            if is_known_vertical(cleaned):
                return cleaned
            mapped = vertical_for_sector(cleaned)
            if mapped is not None:
                return mapped
            return None
    mapped_sector = vertical_for_sector(sector)
    if mapped_sector is not None:
        return mapped_sector
    if isinstance(application_key, str) and application_key.strip():
        cleaned = application_key.strip().lower()
        if is_known_vertical(cleaned):
            return cleaned
        return vertical_for_sector(cleaned)
    return None


async def resolve_tenant_vertical(session, tenant_id, workspace_id=None) -> str | None:
    """Resolve a tenant's vertical from the database, one source order.

    Workspace-scoped ``business.vertical`` (the workspace settings store
    first, then a legacy workspace row in ``tenant_settings``) outranks
    the tenant-scoped setting; either outranks sector/application_key.
    Presence is read from the rows themselves — the registry default
    (``general``) is NOT an answer here, because a missing row is
    exactly the legacy case ``application_key`` must cover.
    """
    from sqlalchemy import text

    setting = None
    if workspace_id is not None:
        setting = (
            await session.execute(
                text(
                    "SELECT value->>'v' FROM workspace_settings "
                    "WHERE workspace_id = :wid AND key = 'business.vertical'"
                ),
                {"wid": workspace_id},
            )
        ).scalar_one_or_none()
        if setting is None:
            setting = (
                await session.execute(
                    text(
                        "SELECT value->>'v' FROM tenant_settings "
                        "WHERE tenant_id = :tid AND key = 'business.vertical' "
                        "AND scope = 'workspace' AND scope_id = :wid"
                    ),
                    {"tid": tenant_id, "wid": workspace_id},
                )
            ).scalar_one_or_none()
    if setting is None:
        setting = (
            await session.execute(
                text(
                    "SELECT value->>'v' FROM tenant_settings "
                    "WHERE tenant_id = :tid AND key = 'business.vertical' "
                    "AND scope = 'tenant'"
                ),
                {"tid": tenant_id},
            )
        ).scalar_one_or_none()
    if setting is not None:
        return vertical_from_sources(setting=str(setting))
    sector = (
        await session.execute(
            text(
                "SELECT value->>'v' FROM tenant_settings "
                "WHERE tenant_id = :tid AND key = 'business.sector' "
                "AND scope = 'tenant'"
            ),
            {"tid": tenant_id},
        )
    ).scalar_one_or_none()
    application_key = (
        await session.execute(
            text("SELECT application_key FROM tenants WHERE id = :tid"),
            {"tid": tenant_id},
        )
    ).scalar_one_or_none()
    return vertical_from_sources(
        sector=str(sector) if sector is not None else None,
        application_key=str(application_key) if application_key is not None else None,
    )
