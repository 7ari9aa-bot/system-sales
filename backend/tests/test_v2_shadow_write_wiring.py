"""FIHRIST v2 Phase 3 (Team B): shadow wiring behind flag OFF +
settings.set_single PREPARE ONLY. Deterministic, no DB, no LLM.

Flag off must be zero behaviour change; flag on (shadow) prepares a real
immutable L3 Plan through the injected store protocols and executes
nothing. DB-backed PlanStore/execution-store behaviour is Team A's and is
NOT executed here -- the one DB test below skips honestly, never green.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.modules.ai.kernel.contract import Reversibility, RiskLevel, RolloutStage
from app.modules.ai.kernel.execution import ExecutionError, ExecutionStatus
from app.modules.ai.kernel.plan import PlanError, PlanStatus
from app.modules.ai.kernel.policy import CallerContext, Outcome
from app.modules.ai.kernel.seed import build_default_registry
from app.modules.ai.kernel.shadow import ShadowResult
from app.modules.ai.kernel.shadow_wiring import (
    NO_HISTORY,
    SAFE_SETTING_KEYS,
    SettingSnapshot,
    ShadowRefusal,
    ShadowWriteMode,
    ShadowWriteWiring,
    build_shadow_registry,
    shadow_write_mode,
)

NOW = datetime(2026, 12, 12, 0, 30, tzinfo=UTC)
TENANT = "tenant-a"


def ctx(**overrides) -> CallerContext:
    base = {
        "user_id": "user-1",
        "tenant_id": TENANT,
        "workspace_id": "ws-1",
        "skill": "orchestrator",
        "permissions": frozenset({"settings:write"}),
        "channel": "chat",
    }
    base.update(overrides)
    return CallerContext(**base)


class FakeReader:
    """Server-side snapshot reader; records every call."""

    def __init__(self, snapshot: SettingSnapshot | None = None) -> None:
        self.snapshot = snapshot or SettingSnapshot(current_value="old footer", history_id="h1")
        self.calls: list[str] = []

    async def read(self, ctx: CallerContext, key: str) -> SettingSnapshot:
        self.calls.append(key)
        return self.snapshot


def wiring(reader=None, *, audit=None, **kwargs) -> ShadowWriteWiring:
    from app.modules.settings.registry import REGISTRY

    kwargs.setdefault("definition_lookup", REGISTRY.get)
    return ShadowWriteWiring(
        reader=reader or FakeReader(),
        mode=ShadowWriteMode.SHADOW,
        audit_hook=audit.append if audit is not None else kwargs.pop("audit_hook", None),
        **kwargs,
    )


async def prepare(w: ShadowWriteWiring, context=None, **overrides):
    args = {
        "key": "print.footer_text",
        "value": "شكرا لزيارتكم",
        "task_id": "task-1",
        "step_id": "step-1",
        "now": NOW,
    }
    args.update(overrides)
    return await w.maybe_prepare(context or ctx(), **args)


# --- flag definition: default OFF, kill-switchable, no execute mode ----------


def test_flag_defaults_off_and_has_no_on_mode():
    from app.core.config import Settings

    assert Settings.model_fields["ai_v2_shadow_write"].default == "off"
    assert shadow_write_mode("off") is ShadowWriteMode.OFF
    assert shadow_write_mode(" shadow ") is ShadowWriteMode.SHADOW
    for raw in ("on", "pilot", "ga", "yes", ""):
        with pytest.raises(ValueError, match="off\\|shadow"):
            shadow_write_mode(raw)


async def test_flag_off_is_zero_behaviour_change():
    reader, audit = FakeReader(), []
    w = ShadowWriteWiring(reader=reader, audit_hook=audit.append)  # default OFF
    assert w.mode is ShadowWriteMode.OFF
    # Even a would-be-denied intent is untouched: no read, no store, no audit.
    assert await prepare(w) is None
    assert await prepare(w, key="billing.auto_renew", value=True, origin="attachment") is None
    assert reader.calls == []
    assert audit == []
    assert w.plans.list_for_task(TENANT, "task-1") == ()


async def test_kill_switch_stops_even_shadow():
    reader, audit = FakeReader(), []
    w = wiring(reader, audit=audit, kill_switch=True)
    assert await prepare(w) is None
    assert reader.calls == [] and audit == []


def test_seed_registry_still_ships_dark_and_shadow_registry_is_prepare_only():
    assert all(c.rollout.stage is RolloutStage.OFF for c in build_default_registry().all())
    shadow = build_shadow_registry()
    assert shadow.get("settings.set_single").rollout.stage is RolloutStage.SHADOW
    assert shadow.get("settings.set_single").risk is RiskLevel.L3_INTERNAL_WRITE
    delete = shadow.get("tenant.delete")
    assert delete.risk is RiskLevel.L5_FORBIDDEN and delete.rollout.stage is RolloutStage.OFF


def test_runtime_tool_surface_not_wired_in_this_phase():
    # The seam exists; the live assistant does not call it yet, so the model
    # tool surface is byte-identical with the flag off (and on, until the
    # coordinator wires the runtime call behind the same flag).
    backend = Path(__file__).resolve().parents[1]
    tools = (backend / "app/modules/ai/agents/sales_intelligence/tools.py").read_text()
    assert "shadow_wiring" not in tools
    assert not hasattr(ShadowWriteWiring, "execute")


# --- shadow prepare: real plan, executes nothing ------------------------------


async def test_shadow_prepares_immutable_l3_plan_and_executes_nothing():
    reader, audit = FakeReader(), []
    w = wiring(reader, audit=audit)
    result = await prepare(w)
    assert isinstance(result, ShadowResult)
    assert result.executed is False
    assert result.decision.outcome is Outcome.PREPARE_ONLY
    plan = result.plan
    assert plan.status is PlanStatus.PREPARED
    assert plan.capability == "settings.set_single"
    assert plan.risk is RiskLevel.L3_INTERNAL_WRITE
    assert plan.reversibility is Reversibility.REVERSIBLE
    assert plan.tenant_id == TENANT and plan.workspace_id == "ws-1"
    assert plan.scope == {"setting_key": "print.footer_text", "scope": "tenant"}
    (change,) = plan.changes
    assert (change.entity, change.entity_id, change.field) == (
        "workspace_setting",
        "print.footer_text",
        "value",
    )
    assert change.before == "old footer" and change.after == "شكرا لزيارتكم"
    assert plan.data_version == "h1"  # OCC expected_history_id
    assert plan.exceptions == ()
    assert plan.expires_at - plan.created_at == timedelta(minutes=60)
    assert len(plan.changes_hash) == 64 and len(plan.snapshot_hash) == 64
    # Stored through the injected protocol, tenant-scoped.
    assert w.plans.get(TENANT, plan.plan_id) is plan
    assert w.plans.get("tenant-b", plan.plan_id) is None
    # Shadow record can never be submitted: executing nothing is structural.
    assert result.record.shadow and result.record.status is ExecutionStatus.PREPARED
    with pytest.raises(ExecutionError, match="shadow"):
        w.executions.mark_submitted(TENANT, result.record.record_id, now=NOW)
    # Plan content is frozen and tamper-evident.
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.summary = "edited"  # type: ignore[misc]
    with pytest.raises(PlanError, match="changes_hash"):
        dataclasses.replace(plan, scope={"setting_key": "billing.auto_renew"})
    # Shadow decision recorded, without operand values.
    (record,) = audit
    assert record.outcome == "prepared" and record.executed is False
    assert record.plan_id == plan.plan_id and record.changes_hash == plan.changes_hash
    assert "شكرا" not in repr(record) and "old footer" not in repr(record)


async def test_first_write_binds_no_history_sentinel_and_exception():
    reader = FakeReader(SettingSnapshot(current_value="", history_id=None))
    result = await prepare(wiring(reader))
    assert isinstance(result, ShadowResult)
    assert result.plan.data_version == NO_HISTORY
    assert result.plan.exceptions == ("first_write_no_history",)


async def test_voice_and_chat_are_the_same_path():
    chat = await prepare(wiring(), ctx(channel="chat"))
    voice = await prepare(wiring(), ctx(channel="voice"))
    assert isinstance(chat, ShadowResult) and isinstance(voice, ShadowResult)
    # Same operands, same hash: channel is recorded, never branched on (L3).
    assert chat.plan.changes_hash == voice.plan.changes_hash
    assert chat.executed is voice.executed is False


async def test_value_is_validated_and_coerced_by_the_settings_registry():
    reader = FakeReader(SettingSnapshot(current_value=1, history_id="h9"))
    result = await prepare(wiring(reader), key="print.copies", value=2)
    assert isinstance(result, ShadowResult)
    assert result.plan.changes[0].after == 2.0  # registry NUMBER coercion


# --- refusals: recorded, no plan, reader untouched where prechecked ----------


@pytest.mark.parametrize(
    "key",
    [
        "billing.auto_renew",
        "security.ip_allowlist",
        "team.default_role",
        "team.require_2fa",
        "business.tax_id",
        "pos.max_discount_pct",
        "not.a.real.key",
    ],
)
async def test_non_allowlisted_keys_refused_by_name(key):
    reader, audit = FakeReader(), []
    result = await prepare(wiring(reader, audit=audit), key=key, value=True)
    assert isinstance(result, ShadowRefusal)
    assert result.reasons == ("setting_not_allowlisted",)
    assert result.executed is False
    assert reader.calls == []  # refused before any server read
    assert audit[0].outcome == "refused" and audit[0].setting_key == key


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("print.paper_width", "a3"),  # outside the enum
        ("print.copies", 99),  # above registry max
        ("notifications.low_stock_alert", "yes"),  # bool key, string value
        ("print.footer_text", "x" * 501),  # above max_length
    ],
)
async def test_invalid_values_refused_before_read(key, value):
    reader = FakeReader()
    result = await prepare(wiring(reader), key=key, value=value)
    assert isinstance(result, ShadowRefusal)
    assert result.reasons == ("invalid_value_for_setting",)
    assert reader.calls == []


async def test_no_change_refused():
    reader = FakeReader(SettingSnapshot(current_value="same", history_id="h1"))
    result = await prepare(wiring(reader), value="same")
    assert isinstance(result, ShadowRefusal) and result.reasons == ("no_change",)


@pytest.mark.parametrize(
    "context",
    [
        ctx(permissions=frozenset()),  # no settings:write
        ctx(permissions=frozenset({"settings:read"})),
        ctx(skill="customer_agent"),  # customer agent never inherits this
        ctx(user_id=None),  # writes require a known asker
        ctx(workspace_id=None),
    ],
)
async def test_permission_skill_and_identity_enforced_in_shadow(context):
    audit = []
    w = wiring(audit=audit)
    result = await prepare(w, context)
    assert isinstance(result, ShadowRefusal)
    assert result.decision is not None and result.decision.outcome is Outcome.DENY
    assert w.plans.list_for_task(TENANT, "task-1") == ()
    assert audit[0].outcome == "refused"


async def test_model_supplied_server_fields_are_injection():
    reader = FakeReader()
    for model_args in (
        {"key": "print.footer_text", "value": "x", "tenant_id": "tenant-b"},
        {"key": "print.footer_text", "value": "x", "permissions": ["settings:write"]},
        {"key": "print.footer_text", "value": "x", "expected_history_id": "forged"},
    ):
        result = await prepare(wiring(reader), model_args=model_args)
        assert isinstance(result, ShadowRefusal)
        assert result.reasons[0].split(":")[0] in (
            "server_injected_fields_supplied",
            "unknown_argument_fields",
        )
    assert reader.calls == []


@pytest.mark.parametrize("origin", ["attachment", "customer_message", "tool_output", ""])
async def test_attachment_content_can_never_originate_a_plan(origin):
    reader, audit = FakeReader(), []
    result = await prepare(wiring(reader, audit=audit), origin=origin)
    assert isinstance(result, ShadowRefusal)
    assert result.reasons == ("origin_not_merchant_request",)
    assert reader.calls == []
    assert audit[0].origin == origin and audit[0].outcome == "refused"


async def test_tenant_allowlist_restricts_shadow():
    result = await prepare(wiring(tenant_allowlist=frozenset({"tenant-b"})))
    assert isinstance(result, ShadowRefusal)
    assert result.reasons == ("tenant_not_in_shadow_allowlist",)


async def test_audit_failure_fails_closed():
    def broken_hook(record):
        raise RuntimeError("audit store down")

    w = wiring(audit_hook=broken_hook)
    with pytest.raises(RuntimeError, match="audit store down"):
        await prepare(w)


async def test_unwired_definition_lookup_fails_closed():
    reader = FakeReader()
    w = ShadowWriteWiring(reader=reader, mode=ShadowWriteMode.SHADOW)
    result = await prepare(w)
    assert isinstance(result, ShadowRefusal)
    assert result.reasons == ("definition_lookup_not_wired",)
    assert reader.calls == []


# --- allowlist pinned against the real settings registry ----------------------


def test_allowlist_keys_are_real_safe_and_enforced():
    from app.modules.settings.registry import REGISTRY, ApplyMode, Sensitivity

    denied_domains = {"billing", "security", "team", "einvoice", "pricing", "pos", "voice"}
    assert SAFE_SETTING_KEYS  # never empty by accident
    for key in SAFE_SETTING_KEYS:
        definition = REGISTRY[key]  # KeyError = allowlist rotted, fail loudly
        assert definition.domain not in denied_domains, key
        assert definition.sensitivity is Sensitivity.NORMAL, key
        assert definition.permission == "settings:write", key
        assert definition.impact_level == "low", key
        assert definition.apply_mode is not ApplyMode.APPROVAL_REQUIRED, key
        assert definition.rollback_supported, key
        assert definition.enforced, key  # a switch wired to nothing is a lie
        assert not definition.reserved, key


# --- DB stores are Team A's: honest skip, never claimed green -----------------


def test_db_backed_shadow_stores_not_executed_here():
    pytest.skip(
        "DB-backed PlanStore/execution store + RLS proof are Team A / CI "
        "(REQUIRE_DB=1); shadow wiring depends on the protocols only"
    )
