"""Logging out kills that session now, not after a grace window.

`refresh` tolerates a token revoked a few seconds ago so two tabs rotating at the
same instant do not sign the person out. On production, `POST /auth/logout` then
`POST /auth/refresh` with the same token returned 200 and a fresh pair: on a shared
machine, "log out" left the session alive. Logout now expires the row as well, and
the expiry check refuses it even inside the grace window.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.modules.identity.services import auth as auth_module


class _Session:
    def __init__(self, row):
        self.row = row

    async def execute(self, *_args, **_kwargs):
        row = self.row
        return SimpleNamespace(scalar_one_or_none=lambda: row)


@pytest.mark.asyncio
async def test_logout_expires_the_row_so_refresh_refuses_it() -> None:
    row = SimpleNamespace(
        revoked_at=None,
        expires_at=datetime.now(UTC) + timedelta(days=30),
        user_id=uuid.uuid4(),
    )
    await auth_module.AuthService.logout(_Session(row), refresh_token="raw-token")
    assert row.revoked_at is not None
    assert row.expires_at <= row.revoked_at, "an expired row cannot pass the refresh check"


@pytest.mark.asyncio
async def test_a_second_logout_leaves_the_first_revocation_alone() -> None:
    first = datetime.now(UTC) - timedelta(hours=1)
    row = SimpleNamespace(revoked_at=first, expires_at=first, user_id=uuid.uuid4())
    await auth_module.AuthService.logout(_Session(row), refresh_token="raw-token")
    assert row.revoked_at == first
