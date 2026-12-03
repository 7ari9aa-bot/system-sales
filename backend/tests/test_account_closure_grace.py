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
        method for route in routes if route.path == "/users/me/closure-request" for method in route.methods
    }
    assert {"GET", "POST", "DELETE"} <= methods
