"""A prefetched caller context must not cost the turn its RLS binding.

Production 2026-12-11 19:01 UTC: the call connected, ``voice.live_started``
fired, and every delegation then died ~170 ms later with
``NotFoundError: voice session not found`` in ``ensure_session_thread`` —
the caller heard a data-fetch error and no answer. The voice_sessions row
existed, with the ticket's tenant and its thread already set.

Root: prefetch builds the tenant context in its OWN session, where
``build_tenant_context`` binds ``app.tenant_id`` transaction-locally. That
session closes. The turn runner then reused the context in a fresh session
without binding, so FORCE-RLS tables were invisible there and the session
row itself read as missing. The fallback path (no prefetch) built the
context in the turn's own session and worked, which is why this only broke
once prefetch started hitting.

No database needed: the session factory, the binder and the turn are the
seams, and all three are faked. The assertion is ordering — the turn's
session is bound to the tenant BEFORE the turn reads anything.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.core import db as core_db
from app.modules.voice.application import assistant_turn, browser_call


class _FakeSession:
    def __init__(self) -> None:
        self.sync_session = SimpleNamespace(info={})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _Prefetch:
    """A warm prefetch: context prepared in a session that no longer exists."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx

    async def get(self):
        return self._ctx, None


async def test_prefetched_context_turn_binds_tenant_on_its_own_session(monkeypatch) -> None:
    order: list[str] = []
    session = _FakeSession()
    tenant_id = uuid.uuid4()
    ctx = SimpleNamespace(session=None, tenant_id=tenant_id, permission_codes=[])

    async def fake_bind(bound_session, bound_tenant) -> None:
        assert bound_session is session
        assert bound_tenant == tenant_id
        order.append("bind")

    async def fake_turn(turn_session, turn_ctx, **kwargs):
        assert turn_session is session
        assert turn_ctx is ctx
        order.append("turn")
        return SimpleNamespace(content="تمام", message=SimpleNamespace(structured_content=[]))

    monkeypatch.setattr(core_db, "get_sessionmaker", lambda: lambda: session)
    monkeypatch.setattr(core_db, "bind_tenant", fake_bind)
    monkeypatch.setattr(assistant_turn, "run_voice_turn", fake_turn)

    run = browser_call._turn_runner(
        uuid.uuid4(), tenant_id, uuid.uuid4(), None, {"ref": None}, _Prefetch(ctx)
    )
    answer = await run("كام قطعة متاحة؟", "key-1")

    assert answer == "تمام"
    assert order == ["bind", "turn"], (
        "the turn read FORCE-RLS tables before its session was tenant-bound; "
        "a prefetched context carries no binding from its closed session"
    )
    assert ctx.session is session
