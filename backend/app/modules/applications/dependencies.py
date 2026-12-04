"""The gate a route asks for: does this workspace have this application?

``access.decide_access`` is pure and knows nothing about FastAPI. This module is
the seam: it turns a facts provider into a dependency, so a route says
``Depends(require_application("retail.purchasing"))`` and the decision happens in
one place instead of in every handler.

One rule is deliberate and temporary: a workspace with no installation rows at
all is treated as not yet provisioned, so the installation gates cannot speak for
it. It is not a free pass. Everything that does not depend on installation rows is
still enforced, entitlement above all: an application the subscription does not
include is refused whether or not onboarding has run. What an unprovisioned
workspace does not lose is the application it paid for.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace

from app.core.errors import PermissionDeniedError
from app.modules.applications.access import AccessFacts, decide_access
from app.modules.applications.manifests import get_manifest
from app.modules.applications.repository import gather_facts

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GateResult:
    """What the route should do, and why — the reason is logged, never shown raw."""

    allowed: bool
    reason: str


def evaluate(
    facts: AccessFacts,
    application_key: str,
    *,
    provisioned: bool = True,
) -> GateResult:
    """Decide one application for one workspace.

    ``provisioned`` is false when the workspace has no installation rows yet: the
    installation gates are skipped, entitlement and the rest are not. The key is
    validated either way, so a typo never reads as "no restriction".
    """
    get_manifest(application_key)  # raises on an unknown key: fail closed
    decision = decide_access(
        replace(facts, application_key=application_key), provisioned=provisioned
    )
    return GateResult(decision.allowed, decision.reason)


def require_application(
    application_key: str,
    *,
    facts_provider: Callable[[str], AccessFacts] | None = None,
) -> Callable[[], GateResult]:
    """Build the dependency a route declares.

    ``facts_provider`` is injected so the decision can be tested without a
    database; the real provider is wired when the repository lands.
    """
    get_manifest(application_key)  # fail at import time, not at first request

    def dependency() -> GateResult:
        if facts_provider is None:
            raise RuntimeError(
                "application gate has no facts provider yet: wire the repository "
                "before attaching require_application to a route"
            )
        return evaluate(facts_provider(application_key), application_key)

    return dependency


async def workspace_gate(application_key: str, ctx) -> GateResult:
    """Read the facts for this request's workspace, then judge one application.

    The context must carry the request's session: ``gather_facts`` starts querying
    immediately, so a context without one used to surface as an ``AttributeError``
    on ``NoneType.execute`` from inside ``applications/repository.py`` and read as a
    repository bug (Phase 1 filed it that way twice). ``get_tenant_ctx`` is the only
    constructor of a context and always passes the session, so this is a fail-fast
    on a broken wiring, not a condition any request can reach.
    """
    if getattr(ctx, "session", None) is None:
        raise RuntimeError(
            "application gate needs the request's database session, but the "
            f"context for tenant {getattr(ctx, 'tenant_id', None)!s} carries none: "
            "the gate was called outside a request (or the tenant dependency was "
            "overridden without a session)"
        )
    facts = await gather_facts(
        ctx.session,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        application_key=application_key,
    )
    result = evaluate(facts, application_key, provisioned=bool(facts.installation_states))
    if not result.allowed:
        # The reason never reaches the caller (it would leak which gate closed to
        # someone who may not own the product), so it has to land somewhere: a
        # support question is "why is this screen missing", and this line is the
        # only answer the platform has.
        logger.info(
            "application gate denied: %s",
            result.reason,
            extra={
                "application_key": application_key,
                "workspace_id": str(ctx.workspace_id),
                "tenant_id": str(ctx.tenant_id),
                "reason": result.reason,
            },
        )
        raise PermissionDeniedError(result.reason)
    return result


async def tenant_gate(session, *, tenant_id, application_key: str) -> GateResult:
    """Judge one application for a whole account, for routes that carry a key, not a user.

    The storefront bridges authenticate with a per-account key: no user, no workspace,
    so there is no context to read and the installation half of the gate has nothing to
    ask. What the key does identify is the account, so entitlement is enforced at that
    level: a key belonging to an account that never bought the core product must not read
    the catalogue or place an order, whether or not anyone signed in.
    """
    facts = await gather_facts(
        session, tenant_id=tenant_id, workspace_id=None, application_key=application_key
    )
    result = evaluate(facts, application_key, provisioned=False)
    if not result.allowed:
        # Same rule as the workspace gate: the reason is for support, never for the caller.
        logger.info(
            "application gate denied: %s",
            result.reason,
            extra={
                "application_key": application_key,
                "tenant_id": str(tenant_id),
                "reason": result.reason,
                "surface": "account_key",
            },
        )
        raise PermissionDeniedError(result.reason)
    return result
