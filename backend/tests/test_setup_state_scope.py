"""The first-run setup answer belongs to the store, not only to the account.

These are static guards: the sandbox Postgres cannot run the settings chain, so they read the code
that would. They exist because the bug they describe is silent - a second store under one account
inherited the first store's industry and was never asked to set itself up, and nothing failed.
"""

from __future__ import annotations

import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_setup_state_may_be_set_on_the_store():
    registry = (BACKEND / "app/platform/settings/registry.py").read_text(encoding="utf-8")
    block = registry[registry.index('key="business.setup_state"') :]
    block = block[: block.index(")") + 1]
    assert "Scope.WORKSPACE" in block, "business.setup_state must be settable per store"


def test_the_reader_asks_the_store_first():
    source = (BACKEND / "app/core/activity_setup.py").read_text(encoding="utf-8")
    read = source[source.index("async def read_state(") :]
    read = read[: read.index("async def _write_state(")]
    assert "workspace_id" in read
    assert 'scope="workspace"' in read, "read_state must resolve at the store when it knows one"
    # A store deleted mid-request must not fail a read: the account answer is the fallback.
    assert "UnknownScopeError" in read


def test_the_writer_writes_where_the_reader_looks():
    source = (BACKEND / "app/core/activity_setup.py").read_text(encoding="utf-8")
    write = source[source.index("async def _write_state(") :]
    write = write[: write.index("async def mark_not_started(")]
    assert 'scope="workspace"' in write and "scope_id=workspace_id" in write


def test_the_till_reads_the_setup_of_its_own_store():
    pos = (BACKEND / "app/applications/apparel/modules/pos/service.py").read_text(encoding="utf-8")
    assert "read_state(session, tenant_id, pos_session.workspace_id)" in pos


def test_the_migration_copies_both_answers_to_each_store():
    migrations = "\n".join(
        f.read_text(encoding="utf-8")
        for f in sorted((BACKEND / "migrations/versions").glob("fe2026112909*.py"))
    )
    assert migrations, "the copy-down migration is missing"
    for key in ("business.setup_state", "business.vertical"):
        assert key in migrations
    # Copy, never move: the account row is what a store created later inherits.
    assert "ON CONFLICT" in migrations and "DO NOTHING" in migrations
    assert not re.search(r"DELETE FROM tenant_settings[^;]*scope = 'tenant'", migrations)
