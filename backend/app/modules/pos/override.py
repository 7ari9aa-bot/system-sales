"""Manager override: a caller who holds ``pos:override`` may work on another cashier's shift.

That is all it used to do. Round 2 (D15) adds the second way in: a manager
PIN grant. A manager standing at the till types their PIN once
(``POST /pos/manager-pins/verify``); the till gets a 10-minute grant token
and sends it as ``X-Manager-PIN-Grant``. The grant is bound to (tenant,
manager, cashier) in Redis — see ``pos.manager_pins`` — so a token minted
for one cashier never elevates another, and one minted in one shop never
works in another. Redis down fails the PIN path closed (no grant can be
read); the permission path never touches Redis.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app.modules.identity.deps import TenantCtxDep

OVERRIDE_PERMISSION = "pos:override"

#: The header a PIN grant travels in. A random token, not a credential the
#: till stores: it lives in memory for ten minutes and then it is gone.
PIN_GRANT_HEADER = "X-Manager-PIN-Grant"


@dataclass(frozen=True, slots=True)
class OverrideGrant:
    """Whether the caller may act on a shift another cashier holds."""

    active: bool
    #: True when the grant came from a manager PIN rather than the caller's
    #: own role — the audit trail (and the till) can tell the two apart.
    via_pin: bool = False
    #: The manager whose PIN opened the till, when via_pin.
    manager_user_id: UUID | None = None


async def resolve_override(ctx: TenantCtxDep, request: Request | None = None) -> OverrideGrant:
    if OVERRIDE_PERMISSION in ctx.permission_codes:
        return OverrideGrant(active=True)
    token = None
    if request is not None:
        token = request.headers.get(PIN_GRANT_HEADER)
    if not token:
        return OverrideGrant(active=False)
    # Function-scope import: pos.manager_pins imports pos.override for the
    # permission constant, so a module-scope import here would be circular.
    from app.core.redis import get_redis_or_none
    from app.modules.pos.manager_pins import ManagerPinService

    grant = await ManagerPinService.read_grant(
        get_redis_or_none(),
        token,
        tenant_id=ctx.tenant_id,
        cashier_user_id=ctx.user.id,
    )
    if grant is None:
        return OverrideGrant(active=False)
    return OverrideGrant(
        active=True,
        via_pin=True,
        manager_user_id=UUID(grant["manager_user_id"]),
    )


async def _override_dependency(ctx: TenantCtxDep, request: Request) -> OverrideGrant:
    """The FastAPI dependency behind ``OverrideDep``.

    It exists because ``resolve_override`` takes ``Request | None`` (direct
    callers pass no request), and FastAPI cannot build a request field out
    of a ``Request | None`` parameter — the app fails to import. A bare
    ``Request`` here is injected by FastAPI, never validated as a field.
    """
    return await resolve_override(ctx, request)


OverrideDep = Annotated[OverrideGrant, Depends(_override_dependency)]

__all__ = [
    "OVERRIDE_PERMISSION",
    "PIN_GRANT_HEADER",
    "OverrideDep",
    "OverrideGrant",
    "resolve_override",
]
