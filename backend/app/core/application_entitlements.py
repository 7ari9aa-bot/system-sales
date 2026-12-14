"""Application-entitlement provider registry.

The applications module owns the commercial entitlement query, while billing
and marketing need its result without importing that module (which would add
cross-module edges and close import cycles). Same dependency-inversion
contract as ``core/agent_catalog.py``: applications registers its provider at
import time; callers fail closed when no provider is wired.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

ApplicationEntitlementsProvider = Callable[..., Awaitable[frozenset[str]]]

_provider: ApplicationEntitlementsProvider | None = None


def register_application_entitlements_provider(
    provider: ApplicationEntitlementsProvider,
) -> None:
    """Wire the applications module's entitlement query."""
    global _provider
    _provider = provider


async def entitled_applications(
    session: Any,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
) -> frozenset[str]:
    """Entitled application keys, or empty when applications is unwired."""
    if _provider is None:
        return frozenset()
    return await _provider(session, tenant_id=tenant_id, workspace_id=workspace_id)
