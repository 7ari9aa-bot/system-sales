"""Shared dependency aliases and RBAC gates for AI sub-routers.

Centralises the ``Annotated[TenantContext, Depends(...)]`` shortcuts so every
sub-router imports them from one place rather than re-declaring its own copy.
"""

from typing import Annotated

from fastapi import Depends

from app.core.errors import PermissionDeniedError
from app.modules.identity.deps import TenantContext, TenantCtxDep, require_permission

SettingsCtx = Annotated[TenantContext, Depends(require_permission("settings:write"))]
SettingsReadCtx = Annotated[TenantContext, Depends(require_permission("settings:read"))]
# The money gates (G8): the billing section belongs to owner + billing_manager
# (provision.py ROLE_MATRIX — only those two hold billing:read/write), so the
# AI cost surface reads and writes through the same two codes, not through
# settings:read/write (which admin/manager also hold).
BillingReadCtx = Annotated[TenantContext, Depends(require_permission("billing:read"))]
BillingWriteCtx = Annotated[TenantContext, Depends(require_permission("billing:write"))]
AnalyticsCtx = Annotated[TenantContext, Depends(require_permission("analytics:read"))]
# The handover queue is conversation work, so it is gated by the conversation
# permissions rather than by bare tenant membership (`TenantCtxDep`): reading
# the queue needs `conversations:read`, taking or closing an item needs
# `conversations:write`. Tenant isolation is unchanged — `require_permission`
# resolves the tenant the same way and RLS still binds every row.
HandoverReadCtx = Annotated[TenantContext, Depends(require_permission("conversations:read"))]
HandoverWriteCtx = Annotated[TenantContext, Depends(require_permission("conversations:write"))]


class require_ai_approve:
    """RBAC gate for a decision only a human may make: ``ai:approve``.

    Not plain ``require_permission("ai:approve")`` because the tenant owner
    passes without the code being on their role — the owner is the one who would
    have to seed it onto themselves before they could approve anything.

    A class with a ``code`` attribute, mirroring ``require_permission``, so the
    gate a route declares stays introspectable from the outside; as a bare
    closure it was invisible, and the test that pins this route's gate read it
    as "gated by nothing".
    """

    code = "ai:approve"

    async def __call__(self, ctx: TenantCtxDep) -> TenantContext:
        if self.code not in ctx.permission_codes and ctx.role_code != "owner":
            raise PermissionDeniedError(f"missing permission: {self.code}")
        return ctx


ApproveCtx = Annotated[TenantContext, Depends(require_ai_approve())]


class require_ai_entitlement:
    """Gate every token-spending AI surface on the tenant's plan.

    The customer auto-reply hook checked ``CanUseAI``; the sales-analysis and
    SI-chat routes did not, so a tenant without the entitlement could still
    spend model budget through them. Keeping this as a class with ``code``
    mirrors the approval gate and stays introspectable from route tests.
    """

    code = "CanUseAI"

    async def __call__(self, ctx: TenantCtxDep) -> TenantContext:
        from app.modules.billing.services.entitlements import EntitlementService

        if not await EntitlementService.can(ctx.session, ctx.tenant_id, self.code):
            # 403, not 429: a plan-capability gap is PERMANENT until the
            # merchant upgrades — 429's retry semantics made clients back off
            # and retry a surface that can never succeed (deep review).
            raise PermissionDeniedError(
                "plan does not allow AI agents",
                details={"capability": self.code},
            )
        return ctx


AIEntitledCtx = Annotated[TenantContext, Depends(require_ai_entitlement())]


async def _analytics_and_ai(
    ctx: Annotated[TenantContext, Depends(require_permission("analytics:read"))],
    _entitled: Annotated[None, Depends(require_ai_entitlement())] = None,
) -> TenantContext:
    """The analytics permission AND the AI plan entitlement, composed into one dependency.

    Declared as two ``Depends`` on one ``Annotated`` alias, FastAPI kept only one of them, so the
    dependency tree of every route on this alias carried ``CanUseAI`` and no permission gate at
    all: a signed-in user of a shop with the AI plan could post to the sales chat, spend model
    budget and read the answers without ever holding ``analytics:read``. A test that walks the
    route's dependency tree is what caught it; composing the two gates puts both back in the tree,
    where the same walk can see them. The voice door hit this exact bug first and is written the
    same way (``_voice_gate`` in app/modules/voice/routers/sessions.py).
    """
    return ctx


# Analytics permission AND the AI plan entitlement in one dependency.
AnalyticsAICtx = Annotated[TenantContext, Depends(_analytics_and_ai)]
