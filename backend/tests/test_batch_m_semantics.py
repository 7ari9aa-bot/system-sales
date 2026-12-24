"""Batch M — owner/customer semantics (re-audit remaining code-fixable).

Each test pins one ledger item: default-auto language, ai_processing
consent gate, author attribution + no invisible continuation, learned-
memory notice + extraction pre-filter, streaming validated flag, page
context wiring, thread content search, answer citations, entity
grounding, catalog fetch-cap honesty (E13), fairness-after-commit
(M-E5). Disclosure wording is HAMED's decision and is NOT changed here.
"""

from __future__ import annotations

import inspect
import uuid
from types import SimpleNamespace

import pytest

# ---------------------------------------------------------- language --


def test_response_language_defaults_to_auto() -> None:
    from app.modules.settings.registry import get_definition

    definition = get_definition("customer_agent.response_language")
    assert definition.default == "auto"
    assert set(definition.allowed_values) == {"ar", "en", "auto"}


# ------------------------------------------------- ai_processing gate --


class _ConsentSession:
    """Answers the latest-consent SQL with a pinned status."""

    def __init__(self, status):
        self.status = status
        self.calls = []

    async def execute(self, statement, params=None):
        self.calls.append(params)
        status = self.status
        return SimpleNamespace(scalar_one_or_none=lambda: status)


@pytest.mark.parametrize(
    ("status", "allowed"),
    [(None, True), ("granted", True), ("revoked", False)],
)
async def test_ai_processing_gate_blocks_only_explicit_revocation(status, allowed) -> None:
    from app.core.consent import evaluate_ai_processing_consent

    session = _ConsentSession(status)
    decision = await evaluate_ai_processing_consent(
        session,
        uuid.uuid4(),
        customer_id=uuid.uuid4(),
        channel="whatsapp",
    )
    assert decision.allowed is allowed
    assert session.calls[0]["purpose"] == "ai_processing"


async def test_ai_processing_gate_without_customer_allows() -> None:
    from app.core.consent import evaluate_ai_processing_consent

    decision = await evaluate_ai_processing_consent(
        _ConsentSession("revoked"), uuid.uuid4(), customer_id=None, channel="whatsapp"
    )
    assert decision.allowed


def test_hooks_consult_ai_processing_gate_before_model() -> None:
    from app.modules.ai import hooks

    source = inspect.getsource(hooks._do_auto_reply)
    assert "evaluate_ai_processing_consent" in source
    # The gate sits before history/knowledge processing, not after it.
    assert source.index("evaluate_ai_processing_consent") < source.index("history_context")


# ------------------------------------------- author / continuation ----


class _AppendSession:
    """Minimal session double for append_user_message's guard paths."""

    def __init__(self):
        self.added = []

    async def execute(self, statement, params=None):
        return SimpleNamespace(scalar_one_or_none=lambda: None, scalar_one=lambda: 0)

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        pass


def _ctx(user_id):
    return SimpleNamespace(tenant_id=uuid.uuid4(), user=SimpleNamespace(id=user_id))


async def test_owner_cannot_invisibly_continue_staff_thread() -> None:
    from app.core.errors import ConflictError
    from app.modules.ai.chat.service import append_user_message

    staff_id, owner_id = uuid.uuid4(), uuid.uuid4()
    thread = SimpleNamespace(
        id=uuid.uuid4(), status="active", created_by_user_id=staff_id, last_message_at=None
    )
    with pytest.raises(ConflictError):
        await append_user_message(
            _AppendSession(),
            _ctx(owner_id),
            thread,
            content="كمّل على كلامه",
            idempotency_key=None,
        )


async def test_user_turn_is_stamped_with_its_author() -> None:
    from app.modules.ai.chat.service import append_user_message

    user_id = uuid.uuid4()
    thread = SimpleNamespace(
        id=uuid.uuid4(), status="active", created_by_user_id=user_id, last_message_at=None
    )
    session = _AppendSession()
    row, created = await append_user_message(
        session, _ctx(user_id), thread, content="بعت بكام النهارده؟", idempotency_key=None
    )
    assert created
    assert row.author_user_id == user_id


def test_thread_search_covers_message_content() -> None:
    from app.modules.ai.chat import service

    source = inspect.getsource(service.list_threads)
    assert "AIChatMessage.content.ilike" in source
    assert "AIChatThread.title.ilike" in source


# ------------------------------------------------- memory notice ------


def test_memory_notice_persists_on_answer_row() -> None:
    from app.modules.ai.chat import turns

    source = inspect.getsource(turns._schedule_memory_extraction)
    assert "row.memory_updated = saved" in source


# --------------------------------------- streaming / page context -----


def test_stream_delta_carries_unvalidated_flag() -> None:
    from app.modules.ai.routers.sales import SalesChatStreamDelta

    frame = SalesChatStreamDelta(text="جزء")
    assert frame.validated is False


def test_message_out_validated_and_author_fields() -> None:
    from app.modules.ai.chat.schemas import MessageOut

    fields = MessageOut.model_fields
    assert fields["validated"].default is True
    assert "author_user_id" in fields and "author_name" in fields


def test_current_path_wired_from_request_to_turn() -> None:
    from app.modules.ai.chat.schemas import MessageSendRequest
    from app.modules.ai.routers import sales

    assert MessageSendRequest(content="hi", current_path="/inventory").current_path == "/inventory"
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        MessageSendRequest(content="hi", current_path="https://evil.example/x")
    assert "current_path=getattr(body" in inspect.getsource(sales._chat_turn_input)


# ------------------------------------------------------ citations -----


def test_citations_built_from_tool_evidence_only() -> None:
    from app.modules.ai.chat.turns import _citations_block

    result = SimpleNamespace(
        tool_calls_made=[
            {"name": "si_sales", "status": "ok"},
            {"name": "si_sales", "status": "ok"},
            {"name": "si_stock", "status": "error"},
        ],
        facts=[{"source": "orders", "label_ar": "مبيعات", "metric": "revenue"}],
    )
    block = _citations_block(result)
    assert block["type"] == "citations"
    tools = [item["tool"] for item in block["items"]]
    assert tools == ["si_sales", "orders"]  # deduped, failed tool excluded


def test_no_citations_without_tools() -> None:
    from app.modules.ai.chat.turns import _citations_block

    assert _citations_block(SimpleNamespace(tool_calls_made=[], facts=[])) is None


# ------------------------------------------------ entity grounding ----


def test_invented_colour_is_ungrounded() -> None:
    from app.modules.ai.agents.customer.grounding import check_grounding

    facts = ["تيشيرت أسود متوفر بسعر 500"]
    assert check_grounding("التيشيرت الأسود متوفر", facts) is None
    failure = check_grounding("التيشيرت الأحمر متوفر", facts)
    assert failure is not None and "colour" in failure


def test_colour_echoed_from_customer_is_allowed() -> None:
    from app.modules.ai.agents.customer.grounding import check_grounding

    facts = ["تيشيرت متوفر بسعر 500"]
    assert (
        check_grounding("الأحمر اللي سألت عنه متوفر", facts, customer_message="عندك أحمر؟") is None
    )


def test_invented_material_is_ungrounded() -> None:
    from app.modules.ai.agents.customer.grounding import check_grounding

    facts = ["تيشيرت متوفر بسعر 500"]
    failure = check_grounding("التيشيرت خامة قطن ومريح", facts)
    assert failure is not None and "material" in failure
    assert check_grounding("التيشيرت خامة قطن", ["تيشيرت قطن 500"]) is None


# ------------------------------------------------------- E13 honesty --


def test_catalog_total_no_longer_uses_candidates_considered() -> None:
    from app.modules.ai.agents.customer.tools import catalog

    source = inspect.getsource(catalog._search_catalog_unified)
    assert "max(len(ordered), result.candidates_considered)" not in source
    assert "results_may_be_incomplete" in source


# ------------------------------------------------------------ M-E5 ----


async def test_fairness_charge_lands_only_on_flush(monkeypatch) -> None:
    from app.core import fairness

    charged = []

    async def _consume(tenant_id, resource, *, units=1):
        charged.append((tenant_id, resource, units))
        return True

    monkeypatch.setattr(fairness, "consume", _consume)
    session = SimpleNamespace(info={})
    tenant_id = uuid.uuid4()
    fairness.charge_after_commit(
        session, tenant_id, fairness.ResourceType.MESSAGES_OUTBOUND, units=3
    )
    assert charged == []  # inside the transaction: nothing billed yet
    assert await fairness.flush_pending_charges(session) == 1
    assert charged == [(tenant_id, fairness.ResourceType.MESSAGES_OUTBOUND, 3)]
    # A second flush never double-charges.
    assert await fairness.flush_pending_charges(session) == 0
    assert len(charged) == 1


async def test_fairness_discard_on_rollback_charges_nothing(monkeypatch) -> None:
    from app.core import fairness

    charged = []

    async def _consume(tenant_id, resource, *, units=1):
        charged.append(units)
        return True

    monkeypatch.setattr(fairness, "consume", _consume)
    session = SimpleNamespace(info={})
    fairness.charge_after_commit(
        session, uuid.uuid4(), fairness.ResourceType.MESSAGES_OUTBOUND, units=5
    )
    assert fairness.discard_pending_charges(session) == 1
    assert await fairness.flush_pending_charges(session) == 0
    assert charged == []


def test_catalog_results_carry_product_title() -> None:
    # variant.title is often just the size; entity grounding must be
    # able to trace a material/colour word in the product's own name.
    from app.modules.ai.agents.customer.tools import catalog

    assert inspect.getsource(catalog).count('"product_title": product_title') == 2
