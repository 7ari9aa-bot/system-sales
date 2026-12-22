"""Keeping one customer's data out of another's session: capability and tool isolation."""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.voice.security.capabilities import (
    AuthenticationLevel,
    ChannelType,
    PrincipalType,
    ToolGateway,
    resolve_capability,
)

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
CUSTOMER = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER = uuid.UUID("33333333-3333-3333-3333-333333333333")


def _customer(level: AuthenticationLevel, *, principal: uuid.UUID = CUSTOMER):
    return resolve_capability(
        principal_type=PrincipalType.CUSTOMER,
        principal_id=principal,
        tenant_id=TENANT,
        workspace_id=None,
        held_scopes=frozenset(),
        channel=ChannelType.WEB_VOICE,
        authentication_level=level,
    )


class TestCustomerCapability:
    def test_an_anonymous_customer_holds_no_private_scope(self) -> None:
        capability = _customer(AuthenticationLevel.ANONYMOUS)
        assert "customer.own_orders:read" not in capability.scopes
        assert "catalog.published:read" in capability.scopes

    def test_verification_is_what_adds_the_customers_own_data(self) -> None:
        capability = _customer(AuthenticationLevel.VERIFIED)
        assert "customer.own_orders:read" in capability.scopes
        assert "customer.own_returns:read" in capability.scopes

    def test_a_customer_never_holds_merchant_scopes_even_if_they_were_offered(self) -> None:
        capability = resolve_capability(
            principal_type=PrincipalType.CUSTOMER,
            principal_id=CUSTOMER,
            tenant_id=TENANT,
            workspace_id=None,
            held_scopes=frozenset({"analytics:read", "expenses:read"}),
            channel=ChannelType.WHATSAPP_VOICE,
            authentication_level=AuthenticationLevel.VERIFIED,
        )
        assert capability.scopes & {"analytics:read", "expenses:read"} == frozenset()


class TestToolIsolation:
    def test_a_customer_may_read_their_own_orders_and_nothing_else(self) -> None:
        gateway = ToolGateway()
        capability = _customer(AuthenticationLevel.VERIFIED)
        gateway.authorize(capability, "customer.own_orders", subject_id=CUSTOMER)
        with pytest.raises(PermissionDeniedError):
            gateway.authorize(capability, "customer.own_orders", subject_id=OTHER)
        with pytest.raises(PermissionDeniedError):
            gateway.authorize(capability, "analytics.read")
        with pytest.raises(PermissionDeniedError):
            gateway.authorize(capability, "expenses.read")

    def test_an_unverified_customer_cannot_reach_orders_at_all(self) -> None:
        gateway = ToolGateway()
        capability = _customer(AuthenticationLevel.IDENTIFIED)
        with pytest.raises(PermissionDeniedError):
            gateway.authorize(capability, "customer.own_orders", subject_id=CUSTOMER)
