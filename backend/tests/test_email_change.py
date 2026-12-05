"""The email-change surface exists, and refuses the shapes it must refuse.

The swap itself needs a database (two rows, one transaction), so what is pinned
here is everything that runs without one: the routes are registered, the bodies
are validated, the two sides are a closed set, and the flow's own rules are
declared where a reviewer can read them.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.modules.identity import schemas
from app.modules.identity.routers import auth as auth_router
from app.modules.identity.services.email_change import CHANGE_TTL, SIDES


def test_both_routes_are_registered() -> None:
    paths = {route.path for route in auth_router.router.routes}
    assert "/auth/email-change/request" in paths
    assert "/auth/email-change/confirm" in paths


def test_the_change_lasts_a_day_and_has_exactly_two_sides() -> None:
    assert CHANGE_TTL.total_seconds() == 24 * 3600
    assert SIDES == ("old", "new")


def test_the_request_body_needs_a_real_address_and_a_password() -> None:
    with pytest.raises(PydanticValidationError):
        schemas.EmailChangeRequest(email="not-an-address", password="x")
    with pytest.raises(PydanticValidationError):
        schemas.EmailChangeRequest(email="new@example.com", password="")
    body = schemas.EmailChangeRequest(email="new@example.com", password="secret")
    assert body.email == "new@example.com"


def test_the_confirm_body_needs_a_token() -> None:
    with pytest.raises(PydanticValidationError):
        schemas.EmailChangeConfirm(token="short")
    assert schemas.EmailChangeConfirm(token="a" * 43).token
