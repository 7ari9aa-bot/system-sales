"""Invitation tokens are stored hashed, and signing out everywhere stops access tokens.

Two gaps from docs/reviews/auth-gap-inventory.md are pinned here:

* M3 — an invitation token sat in the row in clear text, so anyone who could read
  the table, a backup or a log held a working key to the workspace.
* M4 — revoking refresh chains left an already-minted access token working until
  it expired, so "sign out everywhere" did not actually sign anything out.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest

from app.modules.identity.services import session as session_service
from app.modules.identity.services.tenant import _invite_hash


def test_the_stored_invitation_token_is_a_sha256_digest() -> None:
    raw = "A" * 32
    digest = _invite_hash(raw)
    assert digest == hashlib.sha256(raw.encode()).hexdigest()
    assert len(digest) == 64
    assert digest != raw


def test_two_invitations_never_share_a_digest() -> None:
    assert _invite_hash("first") != _invite_hash("second")


class _Result:
    rowcount = 3


class _Recorder:
    """A session stand-in that records the statements it is handed."""

    def __init__(self) -> None:
        self.statements = []

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(statement)
        return _Result()


@pytest.mark.asyncio
async def test_revoke_all_moves_the_auth_version() -> None:
    recorder = _Recorder()
    revoked = await session_service.SignedInDeviceService.revoke_all(recorder, uuid.uuid4())

    assert revoked == 3
    rendered = [str(statement) for statement in recorder.statements]
    assert any("UPDATE" in sql and "refresh_tokens" in sql for sql in rendered)
    assert any("UPDATE" in sql and "users" in sql and "auth_version" in sql for sql in rendered), (
        "revoking chains must also move auth_version, or live access tokens survive"
    )


@pytest.mark.asyncio
async def test_revoke_others_moves_the_auth_version() -> None:
    recorder = _Recorder()
    await session_service.SignedInDeviceService.revoke_others(recorder, uuid.uuid4())

    rendered = [str(statement) for statement in recorder.statements]
    assert any("users" in sql and "auth_version" in sql for sql in rendered)
