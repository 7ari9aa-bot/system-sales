"""Opening a voice session spends model budget, so it asks the plan, not just the permission.

The text assistant has carried ``require_ai_entitlement`` since the customer auto-reply hook
was the only surface checking ``CanUseAI``. The voice door asked for ``analytics:read`` and
stopped there, so a shop whose plan does not include AI could still speak to the assistant and
be billed for the tokens. These tests pin both halves of that gate.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.ai.routers._deps import require_ai_entitlement
from app.modules.voice.routers import sessions as voice_sessions


def _gate_codes(route) -> set[str]:
    return set(_gates(route))


def _gates(route) -> list[str]:
    """Every permission/entitlement code a route declares, through its dependency tree."""
    found: list[str] = []

    def walk(dependant) -> None:
        for dep in dependant.dependencies:
            found.append(getattr(dep.call, "code", None) or getattr(dep.call, "__name__", "?"))
            walk(dep)

    walk(route.dependant)
    return found


def _start_session_route():
    for route in voice_sessions.router.routes:
        if getattr(route, "path", "").endswith("/voice/sessions") and "POST" in getattr(
            route, "methods", set()
        ):
            return route
    raise AssertionError("the start-session route is gone")


def test_the_voice_door_asks_the_plan_and_the_permission() -> None:
    route = _start_session_route()
    codes = _gate_codes(route)

    assert "CanUseAI" in codes, "a shop without the AI entitlement can open a paid call"
    # The permission gate is a plain closure (require_permission returns a function, not an
    # object carrying ``code``), so it is counted rather than named: two dependencies on the
    # route mean the permission is still there beside the entitlement.
    gates = _gates(route)
    assert len(gates) >= 2, f"the assistant permission gate was dropped: {gates}"


@pytest.mark.asyncio
async def test_a_shop_without_the_ai_plan_is_refused(monkeypatch) -> None:
    from app.modules.billing.services.entitlements import EntitlementService

    async def no(_session, _tenant_id, _code) -> bool:
        return False

    monkeypatch.setattr(EntitlementService, "can", no)
    ctx = type("Ctx", (), {"session": object(), "tenant_id": uuid.uuid4()})()

    with pytest.raises(PermissionDeniedError) as refused:
        await require_ai_entitlement()(ctx)

    assert refused.value.details.get("capability") == "CanUseAI"


@pytest.mark.asyncio
async def test_a_shop_with_the_ai_plan_passes(monkeypatch) -> None:
    from app.modules.billing.services.entitlements import EntitlementService

    async def yes(_session, _tenant_id, _code) -> bool:
        return True

    monkeypatch.setattr(EntitlementService, "can", yes)
    ctx = type("Ctx", (), {"session": object(), "tenant_id": uuid.uuid4()})()

    assert await require_ai_entitlement()(ctx) is ctx
