"""The repository must fill every fact the gate judges.

The gate claimed to check "account operational" and "workspace active" from the
start, but ``AccessFacts`` defaults both to True and the repository never
overwrote them, so in production those two gates could not close. These tests pin
the reads, and pin that a missing row is False rather than "no restriction".
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.applications import repository


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _Session:
    """Answers each statement with the next canned scalar."""

    def __init__(self, *values):
        self._values = list(values)

    async def execute(self, statement):  # noqa: ANN001, ARG002
        return _Result(self._values.pop(0))


@pytest.mark.asyncio
async def test_a_suspended_account_is_not_operational() -> None:
    suspended = await repository.tenant_operational(_Session("suspended"), tenant_id=uuid.uuid4())
    assert suspended is False


@pytest.mark.asyncio
async def test_an_active_account_is_operational() -> None:
    assert await repository.tenant_operational(_Session("active"), tenant_id=uuid.uuid4()) is True


@pytest.mark.asyncio
async def test_a_missing_account_does_not_read_as_no_restriction() -> None:
    assert await repository.tenant_operational(_Session(None), tenant_id=uuid.uuid4()) is False


@pytest.mark.asyncio
async def test_an_inactive_workspace_is_not_active() -> None:
    session = _Session(False)
    assert (
        await repository.workspace_active(
            session, tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
        )
        is False
    )


@pytest.mark.asyncio
async def test_a_workspace_from_another_account_does_not_count() -> None:
    # The query filters on tenant_id, so a foreign id comes back as no row.
    session = _Session(None)
    assert (
        await repository.workspace_active(
            session, tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
        )
        is False
    )


@pytest.mark.asyncio
async def test_gather_facts_carries_the_account_and_workspace_state(monkeypatch) -> None:
    async def _installed(session, *, workspace_id):  # noqa: ANN001, ARG001
        return {"retail.core": "active"}

    async def _entitled(session, *, tenant_id, workspace_id):  # noqa: ANN001, ARG001
        return frozenset({"retail.core"})

    monkeypatch.setattr(repository, "installed", _installed)
    monkeypatch.setattr(repository, "entitled", _entitled)

    facts = await repository.gather_facts(
        _Session("suspended", True),
        tenant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        application_key="retail.core",
    )
    assert facts.tenant_operational is False
    assert facts.workspace_active is True
