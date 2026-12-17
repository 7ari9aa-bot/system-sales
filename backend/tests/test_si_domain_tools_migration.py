"""fe2026120902: the three mega-tools become seventeen domain tools per shop.

A shop that switched a mega-tool off must keep its children off — money
especially. ``si_audience`` has two parents, so it is on only when both
were. A ``denied`` policy naming the parent becomes children off, never
wider. The downgrade collapses back to the three.
"""

from __future__ import annotations

import importlib.util
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.modules.ai.agents.sales_intelligence.tools import SI_TOOL_CATALOG, SI_TOOLS

PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "fe2026120902_si_domain_tools.py"
)
PARENTS = {"si_metric": True, "si_shop": True, "si_finance": True}


def _load():
    spec = importlib.util.spec_from_file_location("si_domain_tools_migration", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _BindOp:
    def __init__(self, bind: Any) -> None:
        self._bind = bind

    def execute(self, statement: str) -> None:
        self._bind.execute(sa.text(statement))


@pytest.fixture
async def conn():
    url = get_settings().database_url_admin
    if not url:
        pytest.skip("no DATABASE_URL_ADMIN configured")
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as c:
            trans = await c.begin()
            yield c
            await trans.rollback()
    finally:
        await engine.dispose()


async def _agent(conn, tools: dict[str, tuple[bool, dict]]) -> uuid.UUID:
    tid, aid = uuid.uuid4(), uuid.uuid4()
    slug = f"t-{tid.hex[:12]}"
    await conn.execute(
        sa.text(
            "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
            "is_active, created_at, updated_at) VALUES (CAST(md5(:s || '::ws') AS "
            "UUID), NULL, 'WS', :s || '-ws', true, now(), now())) INSERT INTO tenants "
            "(id, slug, name, workspace_id) VALUES (:i, :s, 'T', CAST(md5(:s || "
            "'::ws') AS UUID))"
        ),
        {"i": tid, "s": slug},
    )
    await conn.execute(
        sa.text(
            "INSERT INTO agents (id, tenant_id, kind, name, system_prompt) "
            "VALUES (:i, :t, 'sales_intelligence', 'A', 'p')"
        ),
        {"i": aid, "t": tid},
    )
    for name, (active, policy) in tools.items():
        await conn.execute(
            sa.text(
                "INSERT INTO agent_tools (id, agent_id, name, policy, is_active, tenant_id) "
                "VALUES (gen_random_uuid(), :a, :n, CAST(:p AS jsonb), :act, :t)"
            ),
            {"a": aid, "n": name, "p": json.dumps(policy), "act": active, "t": tid},
        )
    return aid


async def _rows(conn, aid) -> dict[str, tuple[bool, dict]]:
    res = await conn.execute(
        sa.text("SELECT name, is_active, policy FROM agent_tools WHERE agent_id = :a"),
        {"a": aid},
    )
    return {r[0]: (r[1], r[2]) for r in res}


async def _drive(conn, direction: str) -> None:
    module = _load()

    def _run(sync_conn: Any) -> None:
        module.op = _BindOp(sync_conn)
        getattr(module, direction)()

    await conn.run_sync(_run)


def _parents(**overrides) -> dict[str, tuple[bool, dict]]:
    return {name: (overrides.get(name, True), {}) for name in PARENTS}


async def test_all_on_becomes_the_seventeen_all_on(conn):
    aid = await _agent(conn, _parents())
    await _drive(conn, "upgrade")
    rows = await _rows(conn, aid)
    # The 0902 upgrade produces its seventeen children; si_analytics is
    # derived later by fe2026120904 and si_memory/si_marketing/
    # si_marketing_control joined the catalog after it (self-heal attaches
    # them), not by this migration.
    later = {"si_analytics", "si_memory", "si_marketing", "si_marketing_control"}
    assert set(rows) == set(SI_TOOLS) - later
    assert all(active for active, _ in rows.values())


async def test_a_shop_that_disabled_finance_keeps_money_tools_off(conn):
    aid = await _agent(conn, _parents(si_finance=False))
    await _drive(conn, "upgrade")
    rows = await _rows(conn, aid)
    assert rows["si_expenses_profit"][0] is False
    assert rows["si_purchasing"][0] is False
    assert rows["si_sales_metrics"][0] is True
    assert rows["si_inventory"][0] is True


async def test_audience_needs_both_parents_on(conn):
    for off in ("si_metric", "si_shop"):
        aid = await _agent(conn, _parents(**{off: False}))
        await _drive(conn, "upgrade")
        rows = await _rows(conn, aid)
        assert rows["si_audience"][0] is False, off


async def test_policy_carries_and_denied_parent_becomes_children_off(conn):
    tools = _parents()
    tools["si_finance"] = (True, {"max_calls": 3, "denied": ["si_finance", "other"]})
    aid = await _agent(conn, tools)
    await _drive(conn, "upgrade")
    rows = await _rows(conn, aid)
    for child in ("si_expenses_profit", "si_purchasing"):
        active, policy = rows[child]
        assert active is False, child
        assert policy.get("max_calls") == 3
        assert "si_finance" not in policy.get("denied", [])


async def test_an_agent_with_no_parent_row_gets_no_children(conn):
    aid = await _agent(conn, {"search_catalog": (True, {})})
    await _drive(conn, "upgrade")
    assert set(await _rows(conn, aid)) == {"search_catalog"}


async def test_upgrade_is_idempotent(conn):
    aid = await _agent(conn, _parents(si_shop=False))
    await _drive(conn, "upgrade")
    first = await _rows(conn, aid)
    await _drive(conn, "upgrade")
    assert await _rows(conn, aid) == first


async def test_downgrade_collapses_back_to_the_three(conn):
    aid = await _agent(conn, _parents(si_finance=False))
    await _drive(conn, "upgrade")
    await _drive(conn, "downgrade")
    rows = await _rows(conn, aid)
    assert set(rows) == set(PARENTS)
    assert rows["si_metric"][0] is True
    assert rows["si_shop"][0] is True
    assert rows["si_finance"][0] is False


def test_children_match_the_catalog():
    module = _load()
    catalog = {name: tuple(parents) for name, parents, _r, _t in SI_TOOL_CATALOG}
    for later in ("si_analytics", "si_memory", "si_marketing", "si_marketing_control"):
        catalog.pop(later)  # joined after fe2026120902; not its children
    assert module._CHILDREN == catalog
