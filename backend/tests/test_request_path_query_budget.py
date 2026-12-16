"""Request-path query budget (perf round 2026-12-16).

An empty account loaded slowly because the fixed cost before any data
query was ~20 sequential DB round trips (auth row, GUC binds, IP
allowlist twice, membership, tenant row, settings, permissions, scope,
then the application gate's own reads). These tests pin the
consolidated shapes with a counting fake session. No database needed.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.db import bind_scope, bind_tenant
from app.modules.applications import repository
from app.modules.identity import deps


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return _Result([row[0] for row in self._rows])

    def all(self):
        return list(self._rows)


class _CountingSession:
    def __init__(self, *row_sets):
        self.statements = []
        self._row_sets = list(row_sets)

    async def execute(self, statement, params=None):  # noqa: ANN001
        self.statements.append((str(statement), params))
        return _Result(self._row_sets.pop(0) if self._row_sets else [])


@pytest.mark.asyncio
async def test_bind_scope_is_one_round_trip() -> None:
    session = _CountingSession()
    await bind_scope(session, uuid.uuid4(), None)
    assert len(session.statements) == 1
    sql, params = session.statements[0]
    assert sql.count("set_config") == 2
    assert params["location_id"] is None


@pytest.mark.asyncio
async def test_bind_tenant_with_user_is_one_round_trip() -> None:
    session = _CountingSession()
    await bind_tenant(session, uuid.uuid4(), user_id=uuid.uuid4())
    assert len(session.statements) == 1
    assert session.statements[0][0].count("set_config") == 2


@pytest.mark.asyncio
async def test_bind_tenant_omitted_scope_sets_nothing_extra() -> None:
    session = _CountingSession()
    await bind_tenant(session, uuid.uuid4())
    assert session.statements[0][0].count("set_config") == 1


@pytest.mark.asyncio
async def test_membership_row_is_one_query_and_grant_wins() -> None:
    grant_role, legacy_role = uuid.uuid4(), uuid.uuid4()
    session = _CountingSession(
        [
            (
                "active",
                "EGP",
                uuid.uuid4(),
                grant_role,
                "owner",
                uuid.uuid4(),
                legacy_role,
                "staff",
                ["orders:read", "settings:write"],
            )
        ]
    )
    row = await deps._membership_row(session, user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
    assert len(session.statements) == 1
    assert row["is_member"] is True
    assert row["role_id"] == grant_role
    assert row["lifecycle_state"] == "active"
    assert row["permission_codes"] == {"orders:read", "settings:write"}


@pytest.mark.asyncio
async def test_membership_row_grant_without_role_is_still_a_member() -> None:
    session = _CountingSession(
        [("active", "EGP", uuid.uuid4(), None, None, None, None, None, None)]
    )
    row = await deps._membership_row(session, user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
    assert row["is_member"] is True
    assert row["permission_codes"] == set()


@pytest.mark.asyncio
async def test_membership_row_non_member_and_missing_tenant() -> None:
    session = _CountingSession([("active", "EGP", None, None, None, None, None, None, None)])
    row = await deps._membership_row(session, user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
    assert row["is_member"] is False
    empty = _CountingSession([])
    assert await deps._membership_row(empty, user_id=uuid.uuid4(), tenant_id=uuid.uuid4()) is None


@pytest.mark.asyncio
async def test_entitled_is_one_union_query() -> None:
    session = _CountingSession([[("retail.core",), ("ai.assistant",)]])
    keys = await repository.entitled(session, tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    assert len(session.statements) == 1
    assert "UNION" in session.statements[0][0].upper()
    assert keys == frozenset({"retail.core", "ai.assistant"})


@pytest.mark.asyncio
async def test_gather_facts_does_not_reread_lifecycle(monkeypatch) -> None:
    async def _boom(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("tenant_operational must not be re-read")

    async def _true(*args, **kwargs):  # noqa: ANN002, ANN003
        return True

    async def _installed(*args, **kwargs):  # noqa: ANN002, ANN003
        return {"retail.core": "installed"}

    async def _profile(*args, **kwargs):  # noqa: ANN002, ANN003
        return "apparel", frozenset()

    async def _entitled(*args, **kwargs):  # noqa: ANN002, ANN003
        return frozenset({"retail.core"})

    monkeypatch.setattr(repository, "tenant_operational", _boom)
    monkeypatch.setattr(repository, "workspace_active", _true)
    monkeypatch.setattr(repository, "installed", _installed)
    monkeypatch.setattr(repository, "shop_profile", _profile)
    monkeypatch.setattr(repository, "entitled", _entitled)
    facts = await repository.gather_facts(
        object(),
        tenant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        application_key="retail.core",
        lifecycle_state="suspended",
    )
    assert facts.tenant_operational is False
