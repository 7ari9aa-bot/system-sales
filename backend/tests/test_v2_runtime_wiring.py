"""FIHRIST v2 Phase 5 (Team A): assistant runtime -> kernel shadow wiring.

Flag OFF (default) is zero behaviour change; shadow authorizes + records
owner-assistant tool calls through the kernel and never blocks, alters, or
executes anything. Chat and voice are one system: same wiring, channel
recorded. Deterministic, no DB, no LLM -- the runtime-level test drives
``AgentRunner._prepare_tool_call`` with a fake session whose only query is
the idempotency probe.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

import app.modules.ai.agents.sales_intelligence.tools as si
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.kernel.runtime_wiring import (
    RuntimeKernelWiring,
    RuntimeWiringMode,
    runtime_wiring_mode,
)
from app.modules.ai.tools import TOOLS

si.register_si_tools()

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")


def wiring(records=None, **kwargs) -> RuntimeKernelWiring:
    kwargs.setdefault("mode", RuntimeWiringMode.SHADOW)
    if records is not None:
        kwargs.setdefault("audit_hook", records.append)
    return RuntimeKernelWiring(**kwargs)


def observe(w: RuntimeKernelWiring, **overrides):
    args = {
        "tenant_id": TENANT,
        "agent_kind": "sales_intelligence",
        "tool_name": "si_shop_money",
        "arguments": {"view": "drawer"},
        "channel": "chat",
        "run_id": "run-1",
        "tool_call_id": "call-1",
    }
    args.update(overrides)
    return w.observe(**args)


# --- flag definition: default OFF, kill-switchable, no execute mode ----------


def test_flag_defaults_off_and_has_no_on_mode(monkeypatch):
    from app.core.config import Settings, get_settings

    assert Settings.model_fields["ai_v2_runtime_wiring"].default == "off"
    monkeypatch.delenv("AI_V2_RUNTIME_WIRING", raising=False)
    get_settings.cache_clear()
    try:
        assert runtime_wiring_mode() is RuntimeWiringMode.OFF
    finally:
        get_settings.cache_clear()
    assert runtime_wiring_mode(" shadow ") is RuntimeWiringMode.SHADOW
    for raw in ("on", "pilot", "ga", "yes", ""):
        with pytest.raises(ValueError, match="off\\|shadow"):
            runtime_wiring_mode(raw)


def test_flag_off_touches_nothing():
    records = []
    calls = []

    def specs_provider():
        calls.append(1)
        return [TOOLS[name] for name in si.SI_TOOLS]

    w = RuntimeKernelWiring(audit_hook=records.append, specs_provider=specs_provider)
    assert w.mode is RuntimeWiringMode.OFF
    # Even a would-be-denied call is untouched: no registry, no audit.
    assert observe(w) is None
    assert observe(w, tool_name="si_memory", arguments={"action": "forget_all"}) is None
    assert calls == []
    assert records == []


def test_kill_switch_stops_even_shadow():
    records = []
    assert observe(wiring(records, kill_switch=True)) is None
    assert records == []


# --- shadow reads: authorize + record, never block ---------------------------


def test_shadow_authorized_read_records_allow_and_real_channel():
    records = []
    with asking_with({"finance:read"}, user_id="user-1"):
        record = observe(wiring(records), channel="voice")
    assert record is not None
    assert record.outcome == "allow"
    assert record.capability == "assistant.si_shop_money"
    assert record.channel == "voice"  # voice is an interface, recorded as-is
    assert record.tenant_id == str(TENANT)
    assert record.user_id == "user-1"
    assert record.run_id == "run-1"
    assert record.tool_call_id == "call-1"
    assert record.fingerprint
    assert record.executed is False
    assert records == [record]
    assert "drawer" not in repr(record)  # fingerprint binds args, never values


def test_shadow_would_be_denial_is_recorded_not_blocked():
    records = []
    with asking_with(set(), user_id="user-1"):
        record = observe(wiring(records))
    assert record.outcome == "shadow_denied"
    assert "permission_not_held" in record.reasons
    assert record.executed is False


def test_shadow_model_supplied_server_field_is_a_recorded_denial():
    with asking_with({"finance:read"}, user_id="user-1"):
        record = observe(
            wiring([]),
            arguments={"view": "drawer", "tenant_id": str(TENANT)},
        )
    assert record.outcome == "shadow_denied"
    assert any(reason.startswith("invalid_args") for reason in record.reasons)


def test_shadow_already_gated_handler_is_not_double_counted():
    with asking_with({"finance:read"}, user_id="user-1"):
        record = observe(wiring([]), handler_already_gated=True)
    assert record.outcome == "already_gated"
    assert record.reasons == ("read_kernel_handler_wrap_active",)


def test_audit_hook_failure_never_costs_the_turn():
    def broken(_record):
        raise RuntimeError("audit down")

    with asking_with({"finance:read"}, user_id="user-1"):
        record = observe(wiring(audit_hook=broken))
    assert record.outcome == "allow"


# --- writes and other trust domains ------------------------------------------


def test_si_memory_write_intent_is_recorded_refused_never_prepared():
    records = []
    with asking_with(set(), user_id="user-1"):
        record = observe(
            wiring(records),
            tool_name="si_memory",
            arguments={"action": "remember", "note": "secret owner words"},
            channel="voice",
        )
    assert record.outcome == "shadow_refused"
    assert record.reasons == ("write_capability_not_shadow_wired",)
    assert record.executed is False
    assert "secret owner words" not in repr(record)


def test_other_agent_kinds_and_unknown_tools_are_untouched():
    records = []
    w = wiring(records)
    assert observe(w, agent_kind="customer") is None
    assert observe(w, agent_kind=None) is None
    assert observe(w, tool_name="check_stock") is None  # no v2 owner metadata
    assert observe(w, tool_name="no_such_tool") is None
    assert records == []


def test_unknown_channel_is_a_programming_error():
    with pytest.raises(ValueError, match="unknown assistant channel"):
        observe(wiring([]), channel="sms")


# --- runtime choke point: _prepare_tool_call ---------------------------------


class _FakeResult:
    def scalar_one_or_none(self):
        return None


class _FakeSession:
    """Only the idempotency probe runs before the shadow observe."""

    async def execute(self, _statement):
        return _FakeResult()


async def _prepare(monkeypatch, mode: str | None, *, channel: str = "voice"):
    from app.core.config import get_settings
    from app.modules.ai.providers import ToolCallRequest
    from app.modules.ai.runtime import AgentRunner

    if mode is None:
        monkeypatch.delenv("AI_V2_RUNTIME_WIRING", raising=False)
    else:
        monkeypatch.setenv("AI_V2_RUNTIME_WIRING", mode)
    get_settings.cache_clear()
    try:
        runner = AgentRunner.__new__(AgentRunner)
        with asking_with({"finance:read"}, user_id="user-1"):
            return await runner._prepare_tool_call(
                _FakeSession(),
                TENANT,
                run=SimpleNamespace(id=uuid.uuid4()),
                agent=SimpleNamespace(kind="sales_intelligence"),
                agent_tools=[SimpleNamespace(name="si_shop_money", policy={})],
                request=ToolCallRequest(
                    id="call-1", name="si_shop_money", arguments={"view": "drawer"}
                ),
                customer_id=None,
                conversation_id=None,
                inbound_message_id=None,
                customer_image_url=None,
                vision_state=None,
                channel=channel,
            )
    finally:
        get_settings.cache_clear()


async def test_runtime_prepare_flag_off_is_the_old_path(monkeypatch):
    prepared = await _prepare(monkeypatch, None)
    assert prepared["status"] == "ok"
    assert prepared["kernel_shadow"] is None
    assert prepared["kwargs"]["view"] == "drawer"


async def test_runtime_prepare_shadow_records_and_changes_nothing(monkeypatch):
    prepared = await _prepare(monkeypatch, "shadow")
    assert prepared["status"] == "ok"  # shadow never blocks or alters
    assert prepared["kwargs"]["view"] == "drawer"
    record = prepared["kernel_shadow"]
    assert record is not None
    assert record.outcome == "allow"
    assert record.channel == "voice"
    assert record.executed is False
