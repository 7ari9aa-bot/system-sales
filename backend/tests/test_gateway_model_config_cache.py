"""The alias is resolved once per few seconds, never twice on one turn's critical path.

Measured on fihrist.world: the routed answer resolved its alias a second time inside the 762 ms
between the read landing and the model request (trace a4cf5039). The lookup is a SELECT on a table
only an operator edits, so a burst of questions should pay for it once.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.errors import ValidationError
from app.modules.ai import gateway


class _CountingSession:
    """A session that answers one active model_configs row and counts how often it was asked."""

    def __init__(self) -> None:
        self.queries = 0

    async def execute(self, statement: Any) -> Any:
        self.queries += 1

        class _Result:
            def scalar_one_or_none(self) -> Any:
                class _Row:
                    provider = "openai"
                    model = "openai/gpt-6-luna"
                    secret_ref = None
                    config = {"base_url": ""}

                return _Row()

        return _Result()


@pytest.mark.asyncio
async def test_the_second_resolution_in_a_turn_costs_no_query() -> None:
    tenant_id = uuid.uuid4()
    session = _CountingSession()

    first = await gateway.resolve_model_config(session, tenant_id, "fast")
    second = await gateway.resolve_model_config(session, tenant_id, "fast")

    assert session.queries == 1, "the alias was read from the database twice"
    assert first["model"] == second["model"] == "openai/gpt-6-luna"


@pytest.mark.asyncio
async def test_a_different_alias_is_its_own_read() -> None:
    tenant_id = uuid.uuid4()
    session = _CountingSession()

    await gateway.resolve_model_config(session, tenant_id, "fast")
    await gateway.resolve_model_config(session, tenant_id, "strong")

    assert session.queries == 2


@pytest.mark.asyncio
async def test_another_tenant_never_reads_this_tenants_model() -> None:
    session = _CountingSession()

    await gateway.resolve_model_config(session, uuid.uuid4(), "fast")
    await gateway.resolve_model_config(session, uuid.uuid4(), "fast")

    assert session.queries == 2, "one tenant's model was served to another"


@pytest.mark.asyncio
async def test_an_edit_forgets_the_cached_row() -> None:
    tenant_id = uuid.uuid4()
    session = _CountingSession()

    await gateway.resolve_model_config(session, tenant_id, "fast")
    gateway.forget_model_config(tenant_id, "fast")
    await gateway.resolve_model_config(session, tenant_id, "fast")

    assert session.queries == 2


@pytest.mark.asyncio
async def test_an_unknown_alias_still_raises_and_is_never_cached() -> None:
    tenant_id = uuid.uuid4()
    session = _CountingSession()

    with pytest.raises(ValidationError):
        await gateway.resolve_model_config(session, tenant_id, "not-an-alias")
    with pytest.raises(ValidationError):
        await gateway.resolve_model_config(session, tenant_id, "not-an-alias")

    assert gateway._MODEL_CONFIG_CACHE.get((tenant_id, "not-an-alias")) is None
