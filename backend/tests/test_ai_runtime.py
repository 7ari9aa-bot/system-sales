"""AgentRunner tests — tool loop, policy enforcement, run/tool_call records."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.errors import DomainError, ExternalProviderError, NotFoundError
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import Agent, AgentRun, AgentTool, AIUsage, ToolCall
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from app.modules.ai.runtime import AgentRunner
from app.modules.ai.tools import (
    _search_catalog,
    get_tool,
    tool_to_openai_schema,
)
from app.modules.catalog.models import Product, ProductVariant
from app.modules.errors import NotFoundError as ModuleNotFoundError
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.orders.service import SELLABLE_PRODUCT_STATUSES


def _result(content=None, tool_calls=None, tokens_in=0, tokens_out=0) -> ChatCompletionResult:
    return ChatCompletionResult(
        content=content,
        tool_calls=tool_calls or [],
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        raw_model="fake-model",
    )


async def _agent_with_tool(db, tenant_id, *, name="search_catalog", policy=None) -> Agent:
    agent = Agent(
        tenant_id=tenant_id, name="Sales Agent", model="fast", system_prompt="You sell things."
    )
    db.add(agent)
    await db.flush()
    db.add(AgentTool(tenant_id=tenant_id, agent_id=agent.id, name=name, policy=policy or {}))
    await db.flush()
    return agent


async def _seed_variant(db, tenant_id, *, status: str = "active", price=Decimal("25.50")):
    product = Product(
        tenant_id=tenant_id,
        title="Blue Widget",
        slug=f"bw-{uuid.uuid4().hex[:8]}",
        status=status,
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"BW-{uuid.uuid4().hex[:6].upper()}",
        title="Blue Widget M",
        price=price,
    )
    db.add(variant)
    await db.flush()
    return variant


def _patch_gateway_chat(monkeypatch, results: list[ChatCompletionResult]) -> dict:
    calls = {"count": 0, "tools": None, "tools_by_call": [], "messages": None}

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        calls["count"] += 1
        calls["tools"] = tools
        calls["tools_by_call"].append(tools)
        calls["messages"] = messages
        return results[min(calls["count"], len(results)) - 1]

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    return calls


# ---------------------------------------------------------------- runtime ---


async def test_agent_run_calls_tool_then_answers(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id)
    variant = await _seed_variant(db, tenant_id)

    results = [
        _result(
            tool_calls=[
                ToolCallRequest(
                    id="call_1",
                    name="search_catalog",
                    arguments={"query": "widget", "limit": 5},
                )
            ],
            tokens_in=10,
        ),
        _result(content="Found it — Blue Widget M is 25.5.", tokens_in=30, tokens_out=8),
    ]
    calls = _patch_gateway_chat(monkeypatch, results)

    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_id, agent_id=agent.id, user_message="how much is the widget?"
    )

    assert result.content == "Found it — Blue Widget M is 25.5."
    assert result.tokens_in == 40
    assert result.tokens_out == 8
    assert [(tc["name"], tc["status"]) for tc in result.tool_calls_made] == [
        ("search_catalog", "ok")
    ]

    # The tool schema was advertised and the follow-up request carried the
    # tool result message. The tools are read off the FIRST call: the answer
    # round after a tool result deliberately withdraws them (tools=None) so
    # the round streams as it is written — the last call's tools are None
    # by design, not by omission.
    assert calls["tools_by_call"][0] is not None
    assert calls["tools_by_call"][0][0]["function"]["name"] == "search_catalog"
    assert any(m["role"] == "tool" for m in calls["messages"])

    run = (
        (await db.execute(select(AgentRun).where(AgentRun.tenant_id == tenant_id))).scalars().one()
    )
    assert run.status == "succeeded"
    assert run.tokens_in == 40
    assert run.tokens_out == 8
    assert run.output["content"] == result.content
    assert run.started_at is not None
    assert run.finished_at is not None
    assert run.error is None

    tc_row = (
        (await db.execute(select(ToolCall).where(ToolCall.tenant_id == tenant_id))).scalars().one()
    )
    assert tc_row.run_id == run.id
    assert tc_row.name == "search_catalog"
    assert tc_row.status == "ok"
    assert tc_row.agent_tool_id is not None
    assert tc_row.args == {"query": "widget", "limit": 5}
    assert tc_row.result["results"][0]["variant_id"] == str(variant.id)
    assert tc_row.result["results"][0]["sku"] == variant.sku
    # §47/ADR-053: money crosses the wire as the exact Decimal STRING, never a
    # binary float — "25.50" carries the cents the price row holds.
    assert tc_row.result["results"][0]["price"] == "25.50"
    assert tc_row.duration_ms is not None

    # Usage rollup written by the finalize step.
    usage = (
        (await db.execute(select(AIUsage).where(AIUsage.tenant_id == tenant_id))).scalars().one()
    )
    assert usage.agent_id == agent.id
    assert usage.tokens_in == 40
    assert usage.tokens_out == 8
    assert usage.model_calls == 1


async def test_agent_run_records_the_concrete_model_not_the_alias(db, tenant_ctx, monkeypatch):
    """Provenance: `model` is the alias, `model_name` is what answered.

    The provider returns the concrete model in `raw_model`; dropping it made
    every stored analysis claim the alias ("fast") answered it, which tells a
    reader nothing three months later.
    """
    agent = await _agent_with_tool(db, tenant_ctx.tenant_id)
    _patch_gateway_chat(monkeypatch, [_result(content="تم", tokens_in=3, tokens_out=1)])

    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_ctx.tenant_id, agent_id=agent.id, user_message="hi"
    )

    assert result.model == "fast"
    assert result.model_name == "fake-model"
    run = (await db.execute(select(AgentRun).where(AgentRun.agent_id == agent.id))).scalars().one()
    assert run.output["model"] == "fast"
    assert run.output["model_name"] == "fake-model"


async def test_agent_run_uses_configured_step_limit(db, tenant_ctx, monkeypatch):
    agent = await _agent_with_tool(db, tenant_ctx.tenant_id)
    agent.run_limits = {"max_steps": 1}
    await db.flush()

    calls = _patch_gateway_chat(
        monkeypatch,
        [
            _result(
                tool_calls=[
                    ToolCallRequest(
                        id="limited_call",
                        name="search_catalog",
                        arguments={"query": "widget"},
                    )
                ]
            ),
            _result(content="should not run"),
        ],
    )

    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_ctx.tenant_id, agent_id=agent.id, user_message="search"
    )

    assert calls["count"] == 1
    assert result.content is None

    run = (await db.execute(select(AgentRun).where(AgentRun.agent_id == agent.id))).scalars().one()
    assert run.status == "timeout"
    assert run.error == "run limit hit: max_steps"


async def test_agent_run_denies_tool_by_policy(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id, policy={"denied": ["search_catalog"]})

    results = [
        _result(
            tool_calls=[ToolCallRequest(id="c1", name="search_catalog", arguments={"query": "x"})]
        ),
        _result(content="I cannot check the catalog.", tokens_in=5, tokens_out=2),
    ]
    _patch_gateway_chat(monkeypatch, results)

    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_id, agent_id=agent.id, user_message="search"
    )

    assert result.tool_calls_made[0]["status"] == "denied"
    assert result.content == "I cannot check the catalog."

    tc_row = (
        (await db.execute(select(ToolCall).where(ToolCall.tenant_id == tenant_id))).scalars().one()
    )
    assert tc_row.status == "denied"
    assert tc_row.error == "tool denied by policy"
    assert tc_row.result is None

    run = (
        (await db.execute(select(AgentRun).where(AgentRun.tenant_id == tenant_id))).scalars().one()
    )
    assert run.status == "succeeded"


async def test_agent_run_denies_tool_not_enabled_for_agent(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = Agent(tenant_id=tenant_id, name="No Tools", model="fast")
    db.add(agent)
    await db.flush()

    results = [
        _result(tool_calls=[ToolCallRequest(id="c1", name="get_store_info", arguments={})]),
        _result(content="Sorry, no tools.", tokens_in=3, tokens_out=1),
    ]
    _patch_gateway_chat(monkeypatch, results)

    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_id, agent_id=agent.id, user_message="stock?"
    )

    assert result.tool_calls_made[0]["status"] == "denied"
    tc_row = (
        (await db.execute(select(ToolCall).where(ToolCall.tenant_id == tenant_id))).scalars().one()
    )
    assert tc_row.status == "denied"
    assert tc_row.error == "tool not enabled for this agent"
    assert tc_row.agent_tool_id is None


async def test_agent_run_failed_on_gateway_error(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id)

    async def boom(self, session, tenant_id, **kwargs):
        raise NotFoundError("no model configured for alias fast")

    monkeypatch.setattr(AIGateway, "chat", boom)
    with pytest.raises(NotFoundError):
        await AgentRunner(gateway=AIGateway()).run(
            db, tenant_id, agent_id=agent.id, user_message="hi"
        )

    run = (
        (await db.execute(select(AgentRun).where(AgentRun.tenant_id == tenant_id))).scalars().one()
    )
    assert run.status == "failed"
    assert "no model configured" in run.error
    assert run.finished_at is not None


async def test_a_run_that_fails_after_billed_calls_still_counts_against_the_cap(
    db, tenant_ctx, monkeypatch
):
    """§42 integrity: the first gateway call lands (tokens billed), the second
    explodes mid-loop. The provider bills the first call whether or not the run
    finishes — usage must be recorded, or repeated failing runs spend real
    money that never touches the monthly cap."""
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id)
    await _seed_variant(db, tenant_id)
    calls = {"n": 0}

    async def fake_chat(self, session, tid, *, alias, messages, tools=None, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return _result(
                tool_calls=[
                    ToolCallRequest(
                        id="call1", name="search_catalog", arguments={"query": "widget"}
                    )
                ],
                tokens_in=40,
                tokens_out=8,
            )
        raise ExternalProviderError("provider 500 mid-loop")

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    with pytest.raises(DomainError):
        await AgentRunner(gateway=AIGateway()).run(
            db, tenant_id, agent_id=agent.id, user_message="hi"
        )

    run = (await db.execute(select(AgentRun).where(AgentRun.agent_id == agent.id))).scalar_one()
    assert run.status == "failed"
    assert (run.tokens_in, run.tokens_out) == (40, 8)
    usage = (
        (await db.execute(select(AIUsage).where(AIUsage.tenant_id == tenant_id))).scalars().all()
    )
    assert len(usage) == 1
    assert (usage[0].tokens_in, usage[0].tokens_out) == (40, 8)
    assert usage[0].cost > 0


async def test_unknown_agent_kind_blocks_before_any_model_call(db, tenant_ctx, monkeypatch):
    """A definition typo must not spend money before failing closed."""
    agent = Agent(
        tenant_id=tenant_ctx.tenant_id,
        kind="ghost_kind",
        name="Ghost",
        model="fast",
    )
    db.add(agent)
    await db.flush()

    calls = {"n": 0}

    async def fake_chat(self, session, tenant_id, **kwargs):
        calls["n"] += 1
        return _result(content="should not run")

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_ctx.tenant_id, agent_id=agent.id, user_message="hi"
    )

    assert calls["n"] == 0
    assert result.content is None
    assert result.guardrail_reason == "unknown_agent_kind"
    # The block is free but not invisible: a minimal failed run row must be
    # persisted so a deployment typo shows up in the runs audit trail.
    row = (await db.execute(select(AgentRun).where(AgentRun.agent_id == agent.id))).scalar_one()
    assert row.status == "failed"
    assert row.error == "unknown_agent_kind"
    assert row.tokens_in == 0 and row.tokens_out == 0
    assert row.finished_at is not None


async def test_run_unknown_agent_raises_not_found(db, tenant_ctx):
    with pytest.raises(NotFoundError):
        await AgentRunner().run(db, tenant_ctx.tenant_id, agent_id=uuid.uuid4(), user_message="hi")


# ------------------------------------------------------- gateway alias set ---


def test_runtime_resolves_aliases_against_the_gateway_set():
    """`gateway.ALIASES` is the single source of truth: the runtime must bind
    the SAME object (not a drifted copy), so adding an alias to the gateway
    needs no second edit anywhere."""
    from app.modules.ai import gateway as ai_gateway
    from app.modules.ai import runtime as runtime_module

    assert runtime_module.ALIASES is ai_gateway.ALIASES
    assert "omni" in runtime_module.ALIASES


async def test_agent_configured_with_omni_alias_reaches_the_gateway_as_omni(
    db, tenant_ctx, monkeypatch
):
    """An agent row with model="omni" passes registry validation (which checks
    the gateway set), so the runtime must not silently demote it to "fast" —
    that is exactly the drift the duplicated alias sets used to cause."""
    agent = Agent(tenant_id=tenant_ctx.tenant_id, kind="customer", name="Voice", model="omni")
    db.add(agent)
    await db.flush()

    aliases: list[str] = []

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        aliases.append(alias)
        return _result(content="hello", tokens_in=1, tokens_out=1)

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    result = await AgentRunner(gateway=AIGateway()).run(
        db, tenant_ctx.tenant_id, agent_id=agent.id, user_message="hi"
    )

    assert result.content == "hello"
    assert aliases == ["omni"]


def test_unknown_alias_still_falls_back_to_fast():
    """The fallback contract is unchanged: an alias the gateway does not know
    (and no registry default) resolves to "fast"."""
    agent = Agent(tenant_id=uuid.uuid4(), kind="ghost_kind", name="Ghost", model="bogus_alias")
    assert AgentRunner._alias_for(agent) == "fast"


# ------------------------------------------------------------------ tools ---


def test_core_tools_are_registered():
    for name in ("search_catalog", "get_product_details", "get_product_photos", "get_store_info"):
        spec = get_tool(name)
        assert spec is not None
        assert spec.name == name
        assert spec.description
        assert spec.args_schema is not None
        assert spec.handler is not None


def test_no_sales_tool_is_registered():
    """The scope cut is a registry fact: no sales surface exists to steer."""
    for name in ("create_order", "get_order", "add_task", "add_tag"):
        assert get_tool(name) is None
    spec = get_tool("search_catalog")
    schema = tool_to_openai_schema(spec)
    assert schema["type"] == "function"
    properties = schema["function"]["parameters"]["properties"]
    # §132: the model must NEVER choose the customer — there is no customer
    # argument to pass at all.
    assert "customer_id" not in properties


async def test_search_catalog_availability_sums_across_warehouses(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant = await _seed_variant(db, tenant_id)
    warehouse = Warehouse(tenant_id=tenant_id, name="WH", code=f"W-{uuid.uuid4().hex[:6].upper()}")
    db.add(warehouse)
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=warehouse.id,
            variant_id=variant.id,
            on_hand=10,
            reserved=3,
        )
    )
    await db.flush()

    spec = get_tool("search_catalog")
    kwargs = spec.args_schema(query="Widget").model_dump()
    result = await spec.handler(db, tenant_id, **kwargs)
    row = result["results"][0]
    assert row["sku"] == variant.sku
    assert row["availability"]["status"] == "متوفر"


async def test_get_product_details_unknown_raises(db, tenant_ctx):
    spec = get_tool("get_product_details")
    with pytest.raises(ModuleNotFoundError):
        await spec.handler(db, tenant_ctx.tenant_id, product_id=str(uuid.uuid4()))


# ------------------------------------- W4-T5: money wire + sellable browse gate --


class _StubResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def __iter__(self):
        # A ScalarResult is iterable as well as .all()-able: the catalog search iterates the
        # variants and SettingsService._load_overrides calls .all() on the same object.
        return iter(self._rows)

    def all(self):
        return self._rows

    def scalars(self):
        # SQLAlchemy's Result.scalars() returns a ScalarResult, not a list: callers go on to
        # .all() it (SettingsService._load_overrides does exactly that now that the catalog
        # search reads the shop's settings). Returning the rows directly made every one of
        # those calls raise "'list' object has no attribute 'all'".
        return self

    def scalar_one(self):
        return 0

    def scalar_one_or_none(self):
        return None  # tenant currency: unset -> the platform default

    def first(self):
        return self._rows[0] if self._rows else None


class _StubSession:
    """Records the statement and replays canned rows — no database needed.

    ``rows`` is a LIST OF BATCHES, one per execute call (main select, then
    the availability map's balance and restock reads); the last batch repeats.
    The money tests exercise only the serialization half of a handler, and
    the browse contract test only its WHERE clause; neither may pretend to
    have run the DB-backed half, which is why the behavior test below uses
    the real `db` fixture and skips honestly without one.
    """

    def __init__(self, rows=()):
        self._batches = [list(batch) for batch in rows] or [[]]
        self.statements = []

    async def execute(self, stmt, params=None):
        self.statements.append(stmt)
        batch = self._batches[min(len(self.statements), len(self._batches)) - 1]
        return _StubResult(batch)


def _stub_variant(price):
    return SimpleNamespace(
        id=uuid.uuid4(), product_id=uuid.uuid4(), title="Blue Widget M", sku="BW-1", price=price
    )


async def test_search_catalog_price_crosses_as_exact_string():
    # 25.55 must not round-trip through binary float (§47): the tool result
    # carries the exact Decimal string the price row holds.
    variant = _stub_variant(Decimal("25.55"))
    result = await _search_catalog(
        _StubSession([[], [], [(variant, "Blue Widget")], [], [], [], [], []]),
        uuid.uuid4(),
        query="widget",
    )
    price = result["results"][0]["price"]
    assert price == "25.55"
    assert isinstance(price, str)


async def test_null_price_stays_null_not_zero():
    # None is "no price recorded", not "0" and not 0.0 — the wire keeps it null.
    variant = _stub_variant(None)
    search = await _search_catalog(
        _StubSession([[], [], [(variant, "Blue Widget")], [], [], [], [], []]),
        uuid.uuid4(),
        query="widget",
    )
    assert search["results"][0]["price"] is None
    assert search["results"][0]["availability"]["status"] == "خلص"


async def test_search_catalog_browse_filter_agrees_with_the_sell_gate():
    # The browse query must constrain Product.status to exactly the statuses
    # checkout sells (orders.service.SELLABLE_PRODUCT_STATUSES), not re-type
    # the vocabulary.
    session = _StubSession()
    await _search_catalog(session, uuid.uuid4(), query="widget")
    # statements[0] is the SET LOCAL, the last one is the threshold RESET —
    # the browse select is the statement that carries the status filter.
    sql = str(
        [
            str(stmt.compile(compile_kwargs={"literal_binds": True}))
            for stmt in session.statements
            if "products.status IN" in str(stmt)
        ][0]
    )
    match = re.search(r"products\.status IN \(([^)]*)\)", sql)
    assert match is not None, (
        "the browse query never filters Product.status — a draft/archived "
        "product is enumerable by the assistant although checkout refuses it"
    )
    statuses = {value.strip().strip("'") for value in match.group(1).split(",")}
    assert statuses == set(SELLABLE_PRODUCT_STATUSES)


async def test_browse_tool_hides_unlisted_products(db, tenant_ctx):
    # The behavioral half of the same rule, against real rows: only the
    # active product's variant comes back; draft and archived stay invisible.
    tenant_id = tenant_ctx.tenant_id
    active = await _seed_variant(db, tenant_id, status="active")
    await _seed_variant(db, tenant_id, status="draft")
    await _seed_variant(db, tenant_id, status="archived")

    spec = get_tool("search_catalog")
    kwargs = spec.args_schema(query="Widget", limit=20).model_dump()
    result = await spec.handler(db, tenant_id, **kwargs)
    assert [row["variant_id"] for row in result["results"]] == [str(active.id)]


# ------------------------------------------------------- deterministic router ---
# The router decides in code what a known question needs to read, so its read runs BEFORE the
# first model call and the model's first turn is the answer turn. Source: OpenAI latency
# optimization — «Each sequential model or tool call adds another wait» and «Don't default to
# an LLM. Use application code when you already know the answer».


async def test_a_prefetched_read_removes_the_tool_selection_round(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id)
    await _seed_variant(db, tenant_id)

    calls = _patch_gateway_chat(monkeypatch, [_result(content="Blue Widget M is 25.5.")])

    result = await AgentRunner(gateway=AIGateway()).run(
        db,
        tenant_id,
        agent_id=agent.id,
        user_message="how much is the widget?",
        prefetched_tool_calls=[
            {"name": "search_catalog", "arguments": {"query": "widget", "limit": 5}}
        ],
    )

    assert calls["count"] == 1, "the model must be called once: the read already happened"
    roles = [message["role"] for message in calls["messages"]]
    assert ["assistant", "tool"] == roles[2:4], f"the read is in hand before the answer: {roles}"
    assert "tool" in roles and calls["tools"] is None, (
        "the answer round offers no tools: a known question must not pay for a second round"
    )
    assert result.tool_calls_made, "the prefetched read is recorded like any other tool call"
    assert "25.5" in (result.content or "")


async def test_a_prefetched_read_the_agent_does_not_hold_is_ignored(db, tenant_ctx, monkeypatch):
    """A tool the agent was never granted must not be executed on the router's say-so."""
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent_with_tool(db, tenant_id)

    calls = _patch_gateway_chat(
        monkeypatch,
        [
            _result(content="no tools here"),
        ],
    )

    await AgentRunner(gateway=AIGateway()).run(
        db,
        tenant_id,
        agent_id=agent.id,
        user_message="how much is the widget?",
        prefetched_tool_calls=[{"name": "si_metric", "arguments": {"mode": "value"}}],
    )

    roles = [message["role"] for message in calls["messages"]]
    assert "tool" not in roles, "an unheld tool is never prefetched"
