"""The invitation route spends a per-address budget before it does anything else.

Inviting the same mailbox over and over is the one abuse shape in this route that
costs a stranger something: every invitation is a message in their inbox. The
budget is checked before the entitlement query, so a spent budget is refused
without touching the database.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import RateLimitExceededError
from app.modules.identity.routers import tenants as tenants_router


@pytest.mark.asyncio
async def test_a_spent_budget_refuses_the_invitation(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    async def spent(**kwargs: object) -> None:
        calls.append(kwargs)
        raise RateLimitExceededError(
            "too many requests for this address",
            details={"tier": "preauth_email", "retry_after": 3000.0},
            retry_after_seconds=3000.0,
        )

    monkeypatch.setattr(tenants_router, "check_email_quota", spent)
    tenant_id = uuid.uuid4()
    ctx = SimpleNamespace(tenant_id=tenant_id, session=None, user=None, role_code="owner")
    body = SimpleNamespace(email="invitee@example.com", role_code=None)

    with pytest.raises(RateLimitExceededError):
        await tenants_router.create_invitation(tenant_id, body, ctx)  # type: ignore[arg-type]

    assert calls == [{"email": "invitee@example.com", "purpose": "invite"}]


@pytest.mark.asyncio
async def test_the_budget_is_checked_before_the_entitlement_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A spent budget must not cost a database read."""
    from app.modules.billing.service import EntitlementService

    order: list[str] = []

    async def spent(**_: object) -> None:
        order.append("quota")
        raise RateLimitExceededError("too many requests for this address")

    async def ensure(*_: object, **__: object) -> None:
        order.append("entitlement")

    monkeypatch.setattr(tenants_router, "check_email_quota", spent)
    monkeypatch.setattr(EntitlementService, "ensure", ensure)
    tenant_id = uuid.uuid4()
    ctx = SimpleNamespace(tenant_id=tenant_id, session=object(), user=None, role_code="owner")
    body = SimpleNamespace(email="invitee@example.com", role_code=None)

    with pytest.raises(RateLimitExceededError):
        await tenants_router.create_invitation(tenant_id, body, ctx)  # type: ignore[arg-type]

    assert order == ["quota"]
