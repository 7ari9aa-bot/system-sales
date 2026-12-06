"""Closing an account: a deadline, a way back, and a sweep that keeps the promise.

The decision is deliberately a pure function so it can be read and tested without
a database: `due_action` answers wait / purge / hold / skip for one request, and
the sweep does nothing but obey it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.modules.identity import schemas
from app.modules.identity.routers import users as users_router
from app.modules.identity.services.account_closure import GRACE_DAYS, AccountClosureService

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _request(*, status="pending", effective_at=NOW - timedelta(seconds=1)):
    return SimpleNamespace(status=status, effective_at=effective_at)


def test_the_grace_period_is_fourteen_days() -> None:
    assert GRACE_DAYS == 14


def test_a_request_inside_its_grace_period_waits() -> None:
    future = NOW + timedelta(days=3)
    assert AccountClosureService.due_action(_request(effective_at=future), [], NOW) == "wait"


def test_a_request_past_its_deadline_is_executed() -> None:
    assert AccountClosureService.due_action(_request(), [], NOW) == "purge"


def test_a_request_written_before_the_column_existed_is_due() -> None:
    # Null means "asked before we promised a date"; those people already waited.
    assert AccountClosureService.due_action(_request(effective_at=None), [], NOW) == "purge"


def test_a_sole_owner_is_held_not_failed() -> None:
    blockers = [{"tenant_id": "x", "tenant_name": "متجر"}]
    assert AccountClosureService.due_action(_request(), blockers, NOW) == "hold"


def test_a_cancelled_or_completed_request_is_skipped() -> None:
    for status in ("cancelled", "completed"):
        assert AccountClosureService.due_action(_request(status=status), [], NOW) == "skip"


def test_the_request_body_requires_the_password() -> None:
    with pytest.raises(PydanticValidationError):
        schemas.AccountClosureRequestIn(mode="close")
    with pytest.raises(PydanticValidationError):
        schemas.AccountClosureRequestIn(mode="close", password="")
    with pytest.raises(PydanticValidationError):
        schemas.AccountClosureRequestIn(mode="archive", password="secret")
    body = schemas.AccountClosureRequestIn(mode="delete", password="secret")
    assert body.mode == "delete"


def test_the_deadline_is_part_of_what_the_screen_receives() -> None:
    assert "effective_at" in schemas.AccountClosureRequestOut.model_fields


def test_the_three_closure_routes_are_registered() -> None:
    routes = users_router.users_router.routes
    methods = {
        method
        for route in routes
        if route.path == "/users/me/closure-request"
        for method in route.methods
    }
    assert {"GET", "POST", "DELETE"} <= methods


# --- what "closed" actually means, applied in memory -------------------------
# These assert the state the login guard reads, not the SQL around it: the sweep
# owns the session, `apply_execution` owns the consequences.


def _user(**overrides):
    return SimpleNamespace(
        id="5f0c1d3e-0000-4000-8000-000000000001",
        is_active=True,
        auth_version=3,
        email="owner@example.com",
        full_name="سالم",
        phone="+201000000000",
        avatar_url="https://cdn/avatar.png",
        email_verified=True,
        password_hash="$argon2$real",
        **overrides,
    )


def test_closing_stops_sign_in_and_invalidates_live_tokens() -> None:
    user = _user()
    request = SimpleNamespace(mode="close", status="pending", decided_at=None)

    AccountClosureService.apply_execution(user, request, NOW)

    # is_active is the field the login guard refuses on; auth_version is what
    # makes an access token minted a minute ago useless.
    assert user.is_active is False
    assert user.auth_version == 4
    assert request.status == "completed"
    assert request.decided_at == NOW


def test_closing_keeps_the_name_and_address_the_shops_reference() -> None:
    user = _user()
    AccountClosureService.apply_execution(
        user, SimpleNamespace(mode="close", status="pending", decided_at=None), NOW
    )
    assert user.email == "owner@example.com"
    assert user.full_name == "سالم"
    assert user.password_hash == "$argon2$real"


def test_deleting_erases_the_personal_fields_and_the_password() -> None:
    user = _user()
    AccountClosureService.apply_execution(
        user, SimpleNamespace(mode="delete", status="pending", decided_at=None), NOW
    )
    assert user.email == f"deleted-{user.id}@removed.invalid"
    assert user.full_name == "حساب محذوف"
    assert user.phone is None
    assert user.avatar_url is None
    assert user.email_verified is False
    # A hash that no password matches, rather than a hash of a password nobody knows.
    assert user.password_hash != "$argon2$real"
    assert user.is_active is False


def test_the_login_guard_refuses_the_field_the_sweep_clears() -> None:
    # Contract between two files: the sweep clears `is_active`, and login is only
    # safe if login refuses on `is_active`. If either side renames the field, this
    # fails before a closed account can sign in again.
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "app/modules/identity/services/auth.py"
    ).read_text(encoding="utf-8")
    assert "if not user.is_active:" in source
    assert '"account disabled"' in source
