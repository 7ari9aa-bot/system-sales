"""fe2026111210: short answers in plain words, for every shop that already has the agent.

The owner decided that a shop owner who asks "how much did I sell" means the money from orders that
reached the customer. Collected money lags the real sale on cash-on-delivery and cannot be split by
channel, product or governorate; delivered revenue can. The previous text (fe2026111206, already in
production) said "start with collected", so every shop on it must be moved, and no shop whose owner
edited the prompt may be touched.

Runs as the role that really runs migrations (``DATABASE_URL_ADMIN``): the app role is under row
level security, so a test on it could not tell "updated every shop" from "updated one". Everything
is rolled back; skipped when no admin URL is configured.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
PATH = VERSIONS / "fe2026111210_si_prompt_short_plain_answers.py"
PREVIOUS = VERSIONS / "fe2026111208_si_prompt_sales_means_delivered.py"


def _load(path: Path = PATH):
    spec = importlib.util.spec_from_file_location(f"mod_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _BindOp:
    def __init__(self, bind: Any) -> None:
        self._bind = bind

    def execute(self, statement: str) -> None:
        self._bind.execute(sa.text(statement))


def test_the_migration_sits_on_the_current_head_and_ships_the_code_prompt() -> None:
    module = _load()
    assert module.revision == "fe2026111210"
    assert module.down_revision == "fe2026111209"
    # the text it writes was the code text when it shipped; fe2026111215 moved the code text on, so
    # this one is frozen (a migration must not change when prompts.py does)
    assert module._NEW != SI_SYSTEM_PROMPT
    # and the text it replaces is exactly what fe2026111208 put in production
    assert module._OLD == _load(PREVIOUS)._NEW
    assert module._OLD != module._NEW


def test_the_prompt_keeps_the_sales_means_money_rule_and_names_real_metrics() -> None:
    from app.modules.analytics import compiler

    assert "Start with delivered_revenue" in SI_SYSTEM_PROMPT
    computable = compiler.computable_metric_names()
    for name in ("delivered_revenue", "collected_revenue", "orders_placed"):
        assert name in SI_SYSTEM_PROMPT
        assert name in computable, f"the prompt sends the model to {name}, which no tool computes"


_TEXT = _load()._NEW  # the text this migration wrote (history), not the code of today


def test_the_prompt_asks_for_short_on_topic_answers() -> None:
    assert "جاوب على اللي اتسأل بس" in _TEXT
    assert "بأقصر شكل" in _TEXT


def test_a_greeting_gets_one_short_line_with_no_tools_and_no_menu() -> None:
    assert "تحية" in _TEXT
    assert "جملة واحدة قصيرة" in _TEXT
    assert "من غير أدوات" in _TEXT
    assert "قوائم اقتراحات" in _TEXT


def test_the_prompt_forbids_internal_names_and_says_what_to_say_instead() -> None:
    assert "متكتبش أبداً أسماء داخلية" in _TEXT
    assert "الفلوس اللي اتحصّلت" in _TEXT
    assert "المرتجعات" in _TEXT


def test_the_prompt_answers_in_the_owners_own_language() -> None:
    assert "بنفس لغة وأسلوب صاحب المحل" in _TEXT


def test_the_prompt_stays_small_because_every_word_is_paid_for_on_every_message() -> None:
    # raised on purpose from 1400 by fe2026111215: the assistant now covers the whole shop, reads a
    # period from the date and tells three kinds of "no data" apart. Every line was measured and the
    # duplicated rules were removed (about +280 tokens a turn). Growing past this is a decision.
    assert len(_TEXT) < 2100


@pytest.fixture
async def admin_conn():
    url = get_settings().database_url_admin
    if not url:
        pytest.skip("no DATABASE_URL_ADMIN: the migration role is needed for this test")
    engine = create_async_engine(url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            yield conn
            await trans.rollback()
    finally:
        await engine.dispose()


async def _shop(conn, kind: str, prompt: str | None) -> uuid.UUID:
    tid = uuid.uuid4()
    await conn.execute(
        sa.text(
            "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
            "is_active, created_at, updated_at) VALUES (CAST(md5(:s || '::ws') AS "
            "UUID), NULL, 'WS', :s || '-ws', true, now(), now())) INSERT INTO tenants "
            "(id, slug, name, workspace_id) VALUES (:i, :s, 'T', CAST(md5(:s || "
            "'::ws') AS UUID))"
        ),
        {"i": tid, "s": f"t-{tid.hex[:12]}"},
    )
    aid = uuid.uuid4()
    await conn.execute(
        sa.text(
            "INSERT INTO agents (id, tenant_id, kind, name, system_prompt) "
            "VALUES (:i, :t, :k, 'A', :p)"
        ),
        {"i": aid, "t": tid, "k": kind, "p": prompt},
    )
    return aid


async def _prompt(conn, agent_id: uuid.UUID) -> str | None:
    return (
        await conn.execute(
            sa.text("SELECT system_prompt FROM agents WHERE id = :i"), {"i": agent_id}
        )
    ).scalar_one()


async def _drive(conn, direction: str) -> None:
    module = _load()

    def _run(sync_conn: Any) -> None:
        module.op = _BindOp(sync_conn)
        getattr(module, direction)()

    await conn.run_sync(_run)


async def test_every_shop_on_the_previous_text_is_moved_and_nobody_else_is_touched(
    admin_conn,
) -> None:
    m = _load()
    a = await _shop(admin_conn, "sales_intelligence", m._OLD)
    b = await _shop(admin_conn, "sales_intelligence", m._OLD)  # a second shop, not just one
    edited = await _shop(admin_conn, "sales_intelligence", "برومبت عدّله صاحب المحل بنفسه")
    empty = await _shop(admin_conn, "sales_intelligence", None)
    # a shop still on the text BEFORE fe2026111206 is not this migration's business either
    ancient = await _shop(admin_conn, "sales_intelligence", _load(PREVIOUS)._OLD)
    other_kind = await _shop(admin_conn, "customer", m._OLD)

    await _drive(admin_conn, "upgrade")

    assert await _prompt(admin_conn, a) == m._NEW
    assert await _prompt(admin_conn, b) == m._NEW
    assert await _prompt(admin_conn, edited) == "برومبت عدّله صاحب المحل بنفسه"
    assert await _prompt(admin_conn, empty) is None
    assert await _prompt(admin_conn, ancient) == _load(PREVIOUS)._OLD
    assert await _prompt(admin_conn, other_kind) == m._OLD


async def test_running_it_twice_changes_nothing_more(admin_conn) -> None:
    m = _load()
    a = await _shop(admin_conn, "sales_intelligence", m._OLD)
    await _drive(admin_conn, "upgrade")
    await _drive(admin_conn, "upgrade")
    assert await _prompt(admin_conn, a) == m._NEW


async def test_downgrade_restores_only_what_it_wrote(admin_conn) -> None:
    m = _load()
    moved = await _shop(admin_conn, "sales_intelligence", m._OLD)
    edited = await _shop(admin_conn, "sales_intelligence", "نص تاني")
    await _drive(admin_conn, "upgrade")
    await _drive(admin_conn, "downgrade")
    assert await _prompt(admin_conn, moved) == m._OLD
    assert await _prompt(admin_conn, edited) == "نص تاني"


async def test_updated_at_moves_for_the_rows_it_changes_and_not_for_the_rest(admin_conn) -> None:
    m = _load()
    moved = await _shop(admin_conn, "sales_intelligence", m._OLD)
    kept = await _shop(admin_conn, "sales_intelligence", "نص تاني")
    await admin_conn.execute(
        sa.text("UPDATE agents SET updated_at = '2020-01-01' WHERE id IN (:a, :b)"),
        {"a": moved, "b": kept},
    )
    await _drive(admin_conn, "upgrade")
    rows = {
        r.id: r.updated_at.year
        for r in (
            await admin_conn.execute(
                sa.text("SELECT id, updated_at FROM agents WHERE id IN (:a, :b)"),
                {"a": moved, "b": kept},
            )
        )
    }
    assert rows[moved] > 2020
    assert rows[kept] == 2020
