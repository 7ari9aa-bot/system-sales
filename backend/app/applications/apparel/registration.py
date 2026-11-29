"""What FIHRIST Apparel claims, in the platform's registry.

Kept separate from the manifest so the claim and the definition can be read
apart: the manifest says what the application is, this says what the platform
must stop answering for.
"""

from __future__ import annotations

from app.applications.apparel import consumers, events
from app.applications.apparel.compat import satisfied_by_legacy
from app.applications.apparel.manifest import APP_MANIFEST
from app.applications.apparel.permissions import NAMESPACE
from app.applications.apparel.routes import PREFIX
from app.applications.apparel.settings_ownership import owned_settings_domains
from app.core import sector_registry
from app.core.workspace_hooks import register_workspace_created_hook


async def _bootstrap_store_defaults(session, *, tenant_id, workspace_id) -> None:
    """A shop that just opened has a warehouse, so its first delivery can be received.

    Signing up installed the application but left the store with no warehouse, and every stock
    movement, POS register and sale needs one: the merchant could not receive stock or write a
    single invoice until somebody found the setup button. The bootstrap is the same race-safe
    "first active warehouse, creating 'Main'" the setup screen calls, so running it twice (or
    beside the screen) converges on one row instead of two.
    """
    from sqlalchemy import text

    from app.applications.apparel.modules.inventory.services import InventoryService

    # Ask the tenant, not the installation rows: this hook may run before or after the
    # applications layer writes them, and the shop's chosen application is a fact of the
    # account from the moment it exists.
    application_key = await session.scalar(
        text("SELECT application_key FROM tenants WHERE id = :tenant_id"),
        {"tenant_id": tenant_id},
    )
    if application_key != APP_MANIFEST.key:
        return
    await InventoryService.get_default_warehouse(session, tenant_id)


def register() -> None:
    """Claim the apparel application's names. Idempotent: startup may retry."""
    sector_registry.register(
        APP_MANIFEST.key,
        settings_domains=tuple(sorted(owned_settings_domains())),
        permission_namespaces=(NAMESPACE,),
        route_prefixes=(PREFIX,),
        # The same answer the guard gives a request: the apparel code, or the legacy code that
        # still stands in for it while roles are platform-era. Registered here so the platform
        # can ask "may this member open this screen" without knowing the bridge exists.
        satisfies=lambda code, held: code in held or satisfied_by_legacy(code, held),
    )
    # Event types the outbox must be able to deserialize (§17). Registered by
    # the application, so the platform's closed set never names a sector.
    events.register()
    # Consumers for the events this release actually acts on (§17).
    consumers.register()
    # A new store is born able to receive stock and sell (§15 provisioning).
    register_workspace_created_hook(_bootstrap_store_defaults)
