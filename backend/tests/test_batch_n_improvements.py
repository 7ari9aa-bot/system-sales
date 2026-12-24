"""Batch N improvements sweep (ledger re-audit): topic routing, sunset,
specialist least-privilege, approval inbox, canary default-off, per-user
fairness, clarifying chips, owner typed grounding."""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.ai.agents.sales_intelligence import topics
from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS, register_si_tools
from app.modules.ai.tools import TOOLS

register_si_tools()


# ── topic-scoped routing ────────────────────────────────────────────


def test_topics_are_bounded_and_cover_every_tool():
    assert len(topics.TOPIC_TOOL_SETS) <= 10
    covered = set()
    for name, tools in topics.TOPIC_TOOL_SETS.items():
        assert len(set(tools)) <= 15, name
        assert set(topics.CORE_TOOLS) <= set(tools), name
        covered.update(tools)
    assert covered == set(SI_TOOLS)


def test_tools_for_topics_narrows_and_fails_open():
    inventory = topics.tools_for_topics(("inventory",))
    assert inventory is not None
    assert "si_inventory" in inventory
    assert "si_marketing_control" not in inventory
    assert "si_conversation" not in inventory
    # Unknown/empty topics narrow nothing — a hint never strands a turn.
    assert topics.tools_for_topics(("nope",)) is None
    assert topics.tools_for_topics(()) is None
    assert topics.tools_for_topics(None) is None


def test_topic_for_path_uses_explicit_page_context_only():
    assert topics.topic_for_path("/inventory") == "inventory"
    assert topics.topic_for_path("/purchases/123") == "purchasing"
    assert topics.topic_for_path("/whatever") is None
    assert topics.topic_for_path(None) is None


# ── specialist least-privilege ──────────────────────────────────────


def test_specialist_sets_are_least_privilege():
    for specialist, tools in topics.SPECIALIST_TOOL_SETS.items():
        assert set(tools) < set(SI_TOOLS), specialist
    # The marketing specialist cannot read conversations or finance.
    assert "si_conversation" not in topics.SPECIALIST_TOOL_SETS["marketing"]
    assert "si_expenses_profit" not in topics.SPECIALIST_TOOL_SETS["marketing"]
    # si_memory belongs to the orchestrator alone.
    assert TOOLS["si_memory"].readable_by == ("orchestrator",)
    assert TOOLS["si_marketing_control"].readable_by == ("orchestrator", "marketing")


# ── search_knowledge sunset ─────────────────────────────────────────


def test_search_knowledge_sunset_contract():
    spec = TOOLS["search_knowledge"]
    assert spec.deprecated_since == "2026-12-24"
    assert spec.sunset_date == "2027-06-30"
    assert spec.replacement == "get_store_info"
    # No agent kind authorizes a deprecated tool.
    from app.modules.ai.core.registry import AgentRegistry

    for kind in ("customer", "sales_intelligence"):
        definition = AgentRegistry.get(kind)
        assert "search_knowledge" not in definition.allowed_tools


async def test_search_knowledge_handler_still_works_with_deprecation(monkeypatch):
    from app.modules.ai import knowledge
    from app.modules.ai.agents.customer.tools.store import _search_knowledge

    async def fake_search(session, tenant_id, query, *, limit, visibility):
        assert visibility == "customer_facing"
        return [(SimpleNamespace(title="t", content="c", source_type="policy"), 0.1)]

    monkeypatch.setattr(knowledge, "search_knowledge", fake_search)
    result = await _search_knowledge(None, uuid.uuid4(), query="shipping")
    assert result["deprecated"] is True
    assert result["replacement"] == "get_store_info"
    assert result["results"][0]["title"] == "t"


# ── owner typed grounding ───────────────────────────────────────────


def test_owner_kind_binding_refuses_revenue_as_stock():
    from app.modules.ai.agents.sales_intelligence.response import (
        typed_evidence_from_facts,
        validate_answer,
    )

    evidence = {
        "facts": [
            {"metric": "delivered_revenue", "value": "500", "unit": "money"},
            {"metric": "stock_available", "value": "3", "unit": "count"},
        ]
    }
    typed = typed_evidence_from_facts(evidence)
    assert typed["price"] == {Decimal("500")}
    assert typed["stock"] == {Decimal("3")}
    allowed = {"500", "3"}
    assert validate_answer("المبيعات 500 جنيه، ومتوفر 3 قطع.", allowed, [], typed_facts=typed) == []
    problems = validate_answer("متوفر 500 قطعة.", allowed, [], typed_facts=typed)
    assert any("borrows a price fact" in p for p in problems)


def test_owner_kind_binding_ignores_untyped_numbers():
    from app.modules.ai.agents.sales_intelligence.response import validate_answer

    typed = {"price": {Decimal("500")}, "stock": set(), "discount": set()}
    # A colour count is in no kind set: not this gate's to refuse.
    assert validate_answer("متوفر 3 ألوان.", {"3"}, [], typed_facts=typed) == []


# ── clarifying chips ────────────────────────────────────────────────


def _result_with_matches(matches, total=None):
    return SimpleNamespace(
        tool_calls_made=[
            {
                "status": "ok",
                "result": {"matches": matches, "total_matches": total or len(matches)},
            }
        ]
    )


def test_clarifying_chips_from_ambiguous_lookup():
    from app.modules.ai.chat.turns import clarifying_chips_block

    block = clarifying_chips_block(
        _result_with_matches([{"title": "تيشيرت أبيض"}, {"title": "تيشيرت أسود"}])
    )
    assert block["type"] == "clarifying_chips"
    assert [c["label"] for c in block["chips"]] == ["تيشيرت أبيض", "تيشيرت أسود"]
    assert block["chips"][0]["value"] == "أقصد تيشيرت أبيض"


def test_clarifying_chips_absent_when_unambiguous():
    from app.modules.ai.chat.turns import clarifying_chips_block

    assert clarifying_chips_block(_result_with_matches([{"title": "واحد"}])) is None
    assert clarifying_chips_block(SimpleNamespace(tool_calls_made=[])) is None
    # Order numbers chip by number; duplicates collapse.
    block = clarifying_chips_block(
        _result_with_matches([{"number": "1001"}, {"number": "1002"}, {"number": "1001"}])
    )
    assert [c["label"] for c in block["chips"]] == ["#1001", "#1002"]


def test_chips_block_validates_against_wire_schema():
    from app.modules.ai.chat.schemas import MessageOut

    message = MessageOut(
        id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        sequence_no=1,
        role="assistant",
        status="complete",
        content="x",
        structured_content=[
            {
                "type": "clarifying_chips",
                "question": "تقصد أنهي واحد؟",
                "chips": [{"label": "أ", "value": "أقصد أ"}],
            }
        ],
        run_id=None,
        analysis_id=None,
        error_code=None,
        created_at="2026-12-24T00:00:00Z",
    )
    assert message.structured_content[0].type == "clarifying_chips"


# ── per-user fairness ───────────────────────────────────────────────


def test_per_user_limit_is_half_tenant_by_default(monkeypatch):
    from app.core import fairness

    monkeypatch.delenv("FAIRNESS_AI_TOKENS_PER_USER_DAILY", raising=False)
    monkeypatch.delenv("FAIRNESS_AI_TOKENS_DAILY", raising=False)
    assert (
        fairness.per_user_daily_limit()
        == fairness.daily_limit(fairness.ResourceType.AI_TOKENS) // 2
    )
    monkeypatch.setenv("FAIRNESS_AI_TOKENS_PER_USER_DAILY", "12345")
    assert fairness.per_user_daily_limit() == 12345
    monkeypatch.setenv("FAIRNESS_AI_TOKENS_PER_USER_DAILY", "junk")
    assert fairness.per_user_daily_limit() != 0


async def test_consume_user_caps_one_user_not_another(monkeypatch):
    from app.core import fairness

    store: dict[str, int] = {}

    class FakePipe:
        def __init__(self):
            self.ops = []

        def incrby(self, key, units):
            self.ops.append((key, units))
            return self

        def expire(self, key, seconds):
            return self

        async def execute(self):
            key, units = self.ops[0]
            store[key] = store.get(key, 0) + units
            return [store[key], True]

    class FakeRedis:
        def pipeline(self):
            return FakePipe()

    monkeypatch.setattr(fairness, "get_redis", lambda: FakeRedis())
    monkeypatch.setenv("FAIRNESS_AI_TOKENS_PER_USER_DAILY", "100")
    tenant = uuid.uuid4()
    assert await fairness.consume_user(tenant, "user-a", units=60) is True
    assert await fairness.consume_user(tenant, "user-a", units=60) is False
    assert await fairness.consume_user(tenant, "user-b", units=60) is True
    assert await fairness.consume_user(tenant, None, units=10_000) is True


def test_asking_with_binds_fairness_user():
    from app.core.fairness import current_fairness_user
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    user = uuid.uuid4()
    assert current_fairness_user() is None
    with asking_with({"analytics:read"}, user_id=user):
        assert current_fairness_user() == user
    assert current_fairness_user() is None


# ── canary default off ──────────────────────────────────────────────


def test_canary_automation_default_off():
    from app.core.config import Settings
    from app.modules.ai.evaluation import canary_auto_rollback_enabled

    assert Settings.model_fields["ai_canary_auto_rollback"].default is False
    assert canary_auto_rollback_enabled() is False


# ── approval inbox route ────────────────────────────────────────────


def test_approval_inbox_route_is_mounted_and_gated():
    from app.modules.ai.router import router

    routes = [r for r in router.routes if getattr(r, "path", "") == "/ai/approval-inbox"]
    assert len(routes) == 1
    assert routes[0].methods == {"GET"}


@pytest.mark.parametrize("source", ["tool_approval", "plan_approval", "draft_review"])
def test_approval_inbox_sources_named(source):
    from app.modules.ai.routers.approval_inbox import ApprovalInboxItemOut

    item = ApprovalInboxItemOut(
        source=source,
        id="x",
        title="t",
        status="PENDING",
        detail_path="/d",
        decide_path="/decide",
    )
    assert item.source == source
    # No payload/operands field exists to leak.
    assert "payload" not in ApprovalInboxItemOut.model_fields
    assert "plan" not in ApprovalInboxItemOut.model_fields


async def test_approval_inbox_aggregates_sources_without_payloads(db, tenant_ctx):
    """DB half (CI): v1 pending rows appear normalized, flag-off v2
    surfaces report unavailable instead of reading as empty, and no
    payload rides the inbox."""
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app
    from app.modules.ai.models import ApprovalRequest
    from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx

    db.add(
        ApprovalRequest(
            tenant_id=tenant_ctx.tenant_id,
            requested_by="ai",
            entity_type="order",
            entity_id=uuid.uuid4().hex[:16],
            action="create_order",
            risk_level="HIGH",
            payload={"arguments": {"secret": "must-not-leak"}},
            status="PENDING",
        )
    )
    await db.flush()

    app = create_app()

    async def _ctx() -> TenantContext:
        return TenantContext(
            session=db,
            user=AuthedUser(
                id=tenant_ctx.user.id, tenant_id=tenant_ctx.tenant_id, role_code="owner"
            ),
            tenant_id=tenant_ctx.tenant_id,
            role_code="owner",
            permission_codes=set(),
        )

    app.dependency_overrides[get_tenant_ctx] = _ctx
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/ai/approval-inbox")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_pending"] == 1
    item = body["items"][0]
    assert item["source"] == "tool_approval"
    assert item["title"] == "create_order"
    assert item["decide_path"].endswith("/decide")
    assert "must-not-leak" not in resp.text
    sources = {s["source"]: s for s in body["sources"]}
    assert sources["tool_approval"] == {
        "source": "tool_approval",
        "available": True,
        "count": 1,
        "truncated": False,
    }
    # v2 surfaces are flag-off by default: reported, not hidden.
    assert sources["plan_approval"]["available"] is False
    assert sources["draft_review"]["available"] is False
