"""The spoken turn's tenant context is built from the same rules as a typed one.

``build_tenant_context_for_user`` is the identity entry point a websocket carrier
uses: it has a user id and a tenant id and no HTTP request. It used to build its
``AuthedUser`` without ``role_code`` — a required field with no column behind it on
``users`` (the role is the membership's, resolved inside ``build_tenant_context``) —
so the FIRST line of every spoken turn raised

    TypeError: AuthedUser.__init__() missing 1 required positional argument: 'role_code'

before the assistant was ever called. Measured live on fihrist.world: the gateway
heard the caller, delegated, and ``voice.delegation_failed`` fired 160 ms later with
that traceback, while the caller heard the apology note and no answer.

These tests need no database: the row lookup and the context builder are the two
seams, and both are faked.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.modules.identity import deps


def _user_row(*, active: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        is_active=active,
        is_platform_admin=False,
        auth_version=3,
    )


class _Session:
    """Only ``get`` is used before the context builder takes over."""

    def __init__(self, row) -> None:
        self._row = row
        self.asked: list = []

    async def get(self, model, key):  # noqa: ANN001 - mirrors AsyncSession.get
        self.asked.append((model, key))
        return self._row


async def _run(monkeypatch, row):
    seen: dict = {}

    async def fake_build(session, caller, *, tenant_id, path=""):  # noqa: ANN001
        seen["caller"] = caller
        seen["tenant_id"] = tenant_id
        seen["path"] = path
        return SimpleNamespace(marker="ctx")

    monkeypatch.setattr(deps, "build_tenant_context", fake_build)
    session = _Session(row)
    tenant_id = uuid.uuid4()
    ctx = await deps.build_tenant_context_for_user(
        session, user_id=row.id, tenant_id=tenant_id, path="/api/v1/voice/sessions/stream"
    )
    return ctx, seen, tenant_id


async def test_a_spoken_turn_can_build_its_caller_at_all(monkeypatch) -> None:
    """The constructor must not raise: a required field with no source behind it did."""
    row = _user_row()
    ctx, seen, tenant_id = await _run(monkeypatch, row)
    assert ctx.marker == "ctx"
    assert seen["tenant_id"] == tenant_id
    assert seen["caller"].id == row.id


async def test_the_caller_carries_the_rows_admin_flag_and_auth_version(monkeypatch) -> None:
    row = _user_row()
    row.is_platform_admin = True
    row.auth_version = 7
    _, seen, _ = await _run(monkeypatch, row)
    assert seen["caller"].is_platform_admin is True
    assert seen["caller"].auth_version == 7
    assert seen["caller"].is_active is True


async def test_the_role_is_left_to_the_membership(monkeypatch) -> None:
    """``users`` has no role column; claiming one here would be a second, weaker copy."""
    row = _user_row()
    _, seen, _ = await _run(monkeypatch, row)
    assert seen["caller"].role_code is None


async def test_an_inactive_caller_is_refused_before_any_context(monkeypatch) -> None:
    from app.core.errors import PermissionDeniedError

    called = False

    async def fake_build(session, caller, *, tenant_id, path=""):  # noqa: ANN001
        nonlocal called
        called = True
        return SimpleNamespace(marker="ctx")

    monkeypatch.setattr(deps, "build_tenant_context", fake_build)
    with pytest.raises(PermissionDeniedError):
        await deps.build_tenant_context_for_user(
            _Session(_user_row(active=False)), user_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
    assert called is False
