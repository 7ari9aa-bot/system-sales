"""Phase 1: a session that keeps its identity, its tenant and its permissions.

These run without a database and without a provider: the store is in memory. What is proven here
is the session lifecycle the architecture promises — the happy path and the refusal paths.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import VoiceSessionState
from app.modules.voice.security.capabilities import AuthenticationLevel

TENANT = uuid.uuid4()
OTHER_TENANT = uuid.uuid4()
USER = uuid.uuid4()


def _manager(store=None) -> VoiceSessionManager:
    return VoiceSessionManager(store or InMemorySessionStore())


async def _merchant_session(manager=None, scopes=("orders:read", "inventory:read")):
    manager = manager or _manager()
    return manager, await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset(scopes),
    )


class TestSessionLifecycle:
    async def test_a_started_session_holds_the_persona_and_a_trace(self) -> None:
        _, record = await _merchant_session()
        assert record.state is VoiceSessionState.CONFIGURING
        assert record.persona.value == "merchant_assistant"
        assert record.capability.scopes == frozenset({"orders:read", "inventory:read"})
        assert record.trace_id.startswith("voice-")
        assert record.tenant_id == TENANT

    async def test_the_same_client_key_does_not_open_a_second_session(self) -> None:
        manager, first = await _merchant_session()
        second = await manager.start(
            principal_type=PrincipalType.MERCHANT_USER,
            principal_id=USER,
            tenant_id=TENANT,
            held_scopes=frozenset({"orders:read"}),
            client_key="phone-retry-1",
        )
        again = await manager.start(
            principal_type=PrincipalType.MERCHANT_USER,
            principal_id=USER,
            tenant_id=TENANT,
            held_scopes=frozenset({"orders:read"}),
            client_key="phone-retry-1",
        )
        assert second.session_id == again.session_id
        assert second.session_id != first.session_id

    async def test_a_session_reached_with_another_tenant_is_refused(self) -> None:
        manager, record = await _merchant_session()
        await manager.for_tenant(record.session_id, TENANT)
        with pytest.raises(PermissionDeniedError):
            await manager.for_tenant(record.session_id, OTHER_TENANT)

    async def test_an_unknown_session_is_not_found(self) -> None:
        manager = _manager()
        with pytest.raises(NotFoundError):
            await manager.require(uuid.uuid4())

    async def test_a_closed_session_cannot_be_moved_again(self) -> None:
        manager, record = await _merchant_session()
        await manager.attach_provider(record.session_id, "fake-1")
        await manager.activate(record.session_id)
        await manager.close(record.session_id)
        with pytest.raises(ConflictError):
            await manager.activate(record.session_id)

    async def test_a_customer_starts_with_public_scopes_only(self) -> None:
        manager = _manager()
        record = await manager.start(
            principal_type=PrincipalType.CUSTOMER,
            principal_id=None,
            tenant_id=TENANT,
        )
        assert "catalog.published:read" in record.capability.scopes
        assert "customer.own_orders:read" not in record.capability.scopes

    async def test_a_verified_customer_earns_their_own_orders(self) -> None:
        manager = _manager()
        record = await manager.start(
            principal_type=PrincipalType.CUSTOMER,
            principal_id=uuid.uuid4(),
            tenant_id=TENANT,
            authentication_level=AuthenticationLevel.VERIFIED,
        )
        assert "customer.own_orders:read" in record.capability.scopes
        assert "analytics:read" not in record.capability.scopes
