"""FIHRIST v2 Phase 8 (Team B): settings.set_single Execute capability.

Deterministic, no DB, no LLM. The domain boundary is a fake implementing
the SettingsDomain protocol (the real adapter wraps SettingsService);
DB/RLS proof of the domain service itself is existing settings coverage
+ CI, not claimed here.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import ConflictError
from app.modules.ai.kernel.contract import (
    Idempotency,
    ProbeKind,
    Reversibility,
    RiskLevel,
    RolloutStage,
    Verification,
)
from app.modules.ai.kernel.plan import PlanStatus
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.registry import CapabilityRegistry
from app.modules.ai.kernel.settings_capability import (
    DENIED_SETTING_DOMAINS,
    NO_HISTORY,
    SAFE_SETTING_KEYS,
    ExecuteStatus,
    SettingsCapabilityRefused,
    SettingsDomainAdapter,
    SettingsExecuteMode,
    SettingSnapshot,
    SettingsSetSingleCapability,
    register_settings_set_single,
    settings_execute_mode,
    settings_set_single_contract,
)
from app.modules.ai.kernel.unknown import ProbeOutcome

NOW = datetime(2026, 12, 12, 1, 0, tzinfo=UTC)
KEY = "print.footer_text"


def ctx(**overrides) -> CallerContext:
    base = {
        "user_id": "11111111-1111-1111-1111-111111111111",
        "tenant_id": "tenant-a",
        "workspace_id": "ws-1",
        "skill": "system_admin",
        "permissions": frozenset({"settings:write"}),
        "branch_id": None,
        "channel": "chat",
    }
    base.update(overrides)
    return CallerContext(**base)


class FakeDomain:
    """In-memory settings domain honouring OCC like SettingsService.set."""

    def __init__(self, value="old footer", history_id="h1"):
        self.value = value
        self.history_id = history_id
        self.reads: list[str] = []
        self.writes: list[dict] = []
        self.fail_mode: str | None = None  # applied_then_raise|raise|wrong_value

    async def read(self, context, key):
        self.reads.append(key)
        return SettingSnapshot(current_value=self.value, history_id=self.history_id)

    async def set_single(
        self, context, key, value, *, expected_history_id, expect_no_history, reason
    ):
        self.writes.append(
            {
                "key": key,
                "value": value,
                "expected": expected_history_id,
                "expect_no_history": expect_no_history,
                "tenant": context.tenant_id,
            }
        )
        if expect_no_history and self.history_id is not None:
            raise ConflictError("history exists")
        if expected_history_id is not None and expected_history_id != self.history_id:
            raise ConflictError("history moved")
        if self.fail_mode == "raise":
            raise RuntimeError("connection dropped before write")
        self.value = "something else" if self.fail_mode == "wrong_value" else value
        self.history_id = "h2" if self.history_id != "h2" else "h3"
        if self.fail_mode == "applied_then_raise":
            raise RuntimeError("connection dropped after write")
        return SettingSnapshot(current_value=self.value, history_id=self.history_id)


def handler(domain=None, *, mode=SettingsExecuteMode.ON, **kwargs):
    from app.modules.settings.registry import REGISTRY

    kwargs.setdefault("definition_lookup", REGISTRY.get)
    return SettingsSetSingleCapability(domain=domain or FakeDomain(), mode=mode, **kwargs)


async def prepared(h, context=None, **overrides):
    args = {
        "key": KEY,
        "value": "شكرا لزيارتكم",
        "task_id": "task-1",
        "step_id": "step-1",
        "now": NOW,
    }
    args.update(overrides)
    return await h.prepare(context or ctx(), **args)


async def approved(h, context=None, **overrides):
    plan = await prepared(h, context, **overrides)
    return plan.with_status(PlanStatus.APPROVED)


# --- contract / registry / flag -------------------------------------------


def test_contract_is_l3_system_owned_reversible_and_ships_dark():
    contract = settings_set_single_contract()
    assert contract.validate() == []
    assert contract.owner == "system"
    assert contract.risk is RiskLevel.L3_INTERNAL_WRITE
    assert contract.permission == "settings:write"
    assert contract.reversibility is Reversibility.REVERSIBLE
    assert contract.compensation_capability == "settings.set_single"
    assert contract.idempotency is Idempotency.KERNEL_KEY
    assert contract.verification is Verification.READ_BACK
    assert contract.probe.kind is ProbeKind.READ_BACK_STATE
    assert contract.external is False and contract.moves_money is False
    assert contract.rollout.stage is RolloutStage.OFF
    assert contract.approval_ttl_seconds == 3600


def test_register_into_registry_returns_handler_and_enables_nothing():
    registry = CapabilityRegistry()
    h = register_settings_set_single(registry, domain=FakeDomain())
    assert registry.get("settings.set_single").owner == "system"
    assert h.mode is SettingsExecuteMode.OFF  # registration alone enables nothing


def test_flag_defaults_off_and_kill_switch_wins():
    from app.core.config import Settings

    assert Settings.model_fields["ai_v2_settings_execute"].default == "off"
    assert settings_execute_mode("off") is SettingsExecuteMode.OFF
    assert settings_execute_mode("shadow") is SettingsExecuteMode.SHADOW
    assert settings_execute_mode("on") is SettingsExecuteMode.ON
    assert settings_execute_mode("on", kill_switch=True) is SettingsExecuteMode.OFF
    with pytest.raises(ValueError, match="AI_V2_SETTINGS_EXECUTE"):
        settings_execute_mode("yes", kill_switch=False)


def test_allowlist_pinned_safe_and_denied_domains_disjoint():
    from app.modules.settings.registry import REGISTRY, ApplyMode, Sensitivity

    assert SAFE_SETTING_KEYS
    for key in SAFE_SETTING_KEYS:
        definition = REGISTRY[key]
        assert definition.domain not in DENIED_SETTING_DOMAINS, key
        assert definition.sensitivity is Sensitivity.NORMAL, key
        assert definition.permission == "settings:write", key
        assert definition.impact_level == "low", key
        assert definition.apply_mode is not ApplyMode.APPROVAL_REQUIRED, key
        assert definition.rollback_supported and definition.enforced, key
        assert not definition.reserved, key


# --- prepare: immutable plan, no write -------------------------------------


async def test_prepare_builds_immutable_plan_and_writes_nothing():
    domain = FakeDomain()
    h = handler(domain, mode=SettingsExecuteMode.SHADOW)
    plan = await prepared(h)
    assert domain.writes == []
    assert plan.capability == "settings.set_single"
    assert plan.risk is RiskLevel.L3_INTERNAL_WRITE
    assert plan.reversibility is Reversibility.REVERSIBLE
    assert plan.status is PlanStatus.PREPARED
    (change,) = plan.changes
    assert (change.entity_id, change.before, change.after) == (KEY, "old footer", "شكرا لزيارتكم")
    assert plan.data_version == "h1"  # OCC expected_history_id snapshot
    assert plan.scope == {"setting_key": KEY, "scope": "tenant", "branch_id": None}
    assert plan.exceptions == ()
    assert plan.expires_at - plan.created_at == timedelta(minutes=60)
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.summary = "edited"  # type: ignore[misc]


async def test_prepare_first_write_binds_no_history_exception():
    domain = FakeDomain(value="", history_id=None)
    plan = await prepared(handler(domain, mode=SettingsExecuteMode.SHADOW))
    assert plan.data_version == NO_HISTORY
    assert plan.exceptions == ("first_write_no_history",)
    assert domain.writes == []


async def test_prepare_refusals_write_nothing():
    domain = FakeDomain()
    h = handler(domain, mode=SettingsExecuteMode.SHADOW)
    cases = [
        ({"value": "old footer"}, "no_change"),
        ({"origin": "attachment"}, "origin_not_merchant_request"),
        (
            {"model_args": {"key": KEY, "value": "x", "tenant_id": "tenant-b"}},
            "server_injected_fields_supplied:tenant_id",
        ),
        ({"value": "x" * 501}, "invalid_value_for_setting"),
    ]
    for overrides, reason in cases:
        with pytest.raises(SettingsCapabilityRefused) as exc:
            await prepared(h, **overrides)
        assert reason in exc.value.reasons
    with pytest.raises(SettingsCapabilityRefused, match="permission_not_held"):
        await prepared(h, ctx(permissions=frozenset()))
    with pytest.raises(SettingsCapabilityRefused, match="skill_not_allowed"):
        await prepared(h, ctx(skill="analytics"))
    assert domain.writes == []


@pytest.mark.parametrize(
    "key",
    [
        "billing.auto_renew",
        "team.default_role",
        "team.require_2fa",
        "security.ip_allowlist",
        "capability.whatsapp",
        "einvoice.enabled",
        "pricing.rounding_mode",
        "pos.max_discount_pct",
        "business.tax_id",
        "voice.model",
        "inventory.low_stock_threshold",  # real but not allowlisted
        "nope.not_a_setting",
    ],
)
async def test_denied_and_unallowlisted_keys_refused_before_read(key):
    domain = FakeDomain()
    h = handler(domain, mode=SettingsExecuteMode.SHADOW)
    with pytest.raises(SettingsCapabilityRefused):
        await prepared(h, key=key, value=True)
    assert domain.reads == [] and domain.writes == []


# --- execute: flag gating ----------------------------------------------------


async def test_execute_flag_off_and_shadow_refuse_without_touching_domain():
    for mode, reason in [
        (SettingsExecuteMode.OFF, "flag_off"),
        (SettingsExecuteMode.SHADOW, "shadow_prepare_only"),
    ]:
        domain = FakeDomain()
        # Prepare in shadow, then execute under the gated mode.
        plan = await approved(handler(domain, mode=SettingsExecuteMode.SHADOW))
        domain.reads.clear()
        outcome = await handler(domain, mode=mode).execute(ctx(), plan, now=NOW)
        assert outcome.status is ExecuteStatus.REFUSED
        assert outcome.reasons == (reason,)
        assert domain.reads == [] and domain.writes == []


async def test_kill_switch_refuses_execute_on_constructed_handler():
    domain = FakeDomain()
    plan = await approved(handler(domain))
    outcome = await handler(domain, kill_switch=True).execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.REFUSED and outcome.reasons == ("flag_off",)
    assert domain.writes == []


async def test_prepare_flag_off_refuses_without_read():
    domain = FakeDomain()
    with pytest.raises(SettingsCapabilityRefused, match="flag_off"):
        await prepared(handler(domain, mode=SettingsExecuteMode.OFF))
    assert domain.reads == [] and domain.writes == []


# --- execute: happy path, verify, idempotency --------------------------------


async def test_execute_applies_via_domain_and_verifies_by_reread():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.APPLIED
    assert outcome.verified is True and outcome.history_id == "h2"
    assert domain.value == "شكرا لزيارتكم"
    (write,) = domain.writes
    assert write["expected"] == "h1" and write["expect_no_history"] is False
    verify = await h.verify(ctx(), plan)
    assert verify.matches is True and verify.actual_value == "شكرا لزيارتكم"


async def test_execute_first_write_uses_expect_no_history():
    domain = FakeDomain(value="", history_id=None)
    h = handler(domain)
    plan = await approved(h)
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.APPLIED
    assert domain.writes[0]["expect_no_history"] is True
    assert domain.writes[0]["expected"] is None


async def test_idempotent_replay_never_writes_twice():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    first = await h.execute(ctx(), plan, now=NOW)
    second = await h.execute(ctx(), plan, now=NOW)
    assert first.status is ExecuteStatus.APPLIED
    assert second.status is ExecuteStatus.APPLIED and second.idempotent_replay is True
    assert len(domain.writes) == 1
    # Replay without the ledger (fresh handler): state check, still no write.
    fresh = await handler(domain).execute(ctx(), plan, now=NOW)
    assert fresh.status is ExecuteStatus.ALREADY_APPLIED and fresh.verified is True
    assert len(domain.writes) == 1


async def test_execute_requires_approved_unexpired_plan():
    domain = FakeDomain()
    h = handler(domain)
    plan = await prepared(h)  # PREPARED, not approved
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.REFUSED
    assert "plan_not_approved" in outcome.reasons
    expired = await h.execute(
        ctx(), plan.with_status(PlanStatus.APPROVED), now=NOW + timedelta(minutes=61)
    )
    assert expired.status is ExecuteStatus.REFUSED and "plan_expired" in expired.reasons
    assert domain.writes == []


# --- OCC conflict / verify mismatch / UNKNOWN ---------------------------------


async def test_occ_conflict_excludes_plan_and_writes_nothing():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    domain.value, domain.history_id = "someone else", "h9"  # moved since prepare
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.OCC_CONFLICT
    assert domain.writes == [] and domain.value == "someone else"


async def test_domain_occ_conflict_maps_to_occ_conflict():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)

    async def conflict(*args, **kwargs):
        raise ConflictError("history moved under lock")

    domain.set_single = conflict  # type: ignore[method-assign]
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.OCC_CONFLICT
    assert outcome.reasons == ("domain_occ_conflict",)


async def test_verify_mismatch_is_reported_not_claimed_applied():
    domain = FakeDomain()
    domain.fail_mode = "wrong_value"
    h = handler(domain)
    plan = await approved(h)
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.VERIFY_MISMATCH
    assert outcome.verified is False and outcome.applied is False
    verify = await h.verify(ctx(), plan)
    assert verify.matches is False and verify.actual_value == "something else"


async def test_unknown_after_ambiguous_failure_probes_actual_vs_intended():
    # Write landed, response lost: probe confirms applied.
    domain = FakeDomain()
    domain.fail_mode = "applied_then_raise"
    h = handler(domain)
    plan = await approved(h)
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.APPLIED and outcome.verified is True

    # Write never landed: exact before-state proves not applied.
    domain = FakeDomain()
    domain.fail_mode = "raise"
    h = handler(domain)
    plan = await approved(h)
    outcome = await h.execute(ctx(), plan, now=NOW)
    assert outcome.status is ExecuteStatus.NOT_APPLIED

    # Third value: inconclusive, stays UNKNOWN, no guessed outcome.
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    domain.value, domain.history_id = "third party", "h9"
    probe = await h.probe(ctx(), plan)
    assert probe.outcome is ProbeOutcome.INCONCLUSIVE and probe.conclusive is False


async def test_probe_classifies_applied_and_not_applied():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    probe = await h.probe(ctx(), plan)
    assert probe.outcome is ProbeOutcome.NOT_FOUND and probe.conclusive is True
    await h.execute(ctx(), plan, now=NOW)
    probe = await h.probe(ctx(), plan)
    assert probe.outcome is ProbeOutcome.FOUND and probe.conclusive is True


# --- tenant / branch isolation -------------------------------------------------


async def test_tenant_workspace_branch_isolation():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h, ctx(branch_id="branch-1"))
    for bad in [
        ctx(tenant_id="tenant-b", branch_id="branch-1"),
        ctx(workspace_id="ws-2", branch_id="branch-1"),
        ctx(branch_id="branch-2"),
        ctx(branch_id=None),
        ctx(branch_id="branch-1", permissions=frozenset()),
        ctx(branch_id="branch-1", skill="analytics"),
    ]:
        outcome = await h.execute(bad, plan, now=NOW)
        assert outcome.status is ExecuteStatus.REFUSED, bad
    assert domain.writes == []
    # Exact scope executes.
    outcome = await h.execute(ctx(branch_id="branch-1"), plan, now=NOW)
    assert outcome.status is ExecuteStatus.APPLIED


async def test_forged_plan_with_denied_key_refused_at_execute():
    from app.modules.ai.kernel.contract import Reversibility as Rev
    from app.modules.ai.kernel.plan import Change, build_plan

    domain = FakeDomain()
    h = handler(domain)
    forged = build_plan(
        tenant_id="tenant-a",
        workspace_id="ws-1",
        task_id="t",
        step_id="s",
        capability="settings.set_single",
        capability_version="1",
        workflow="settings.set_single",
        workflow_version="1",
        scope={"setting_key": "billing.auto_renew", "scope": "tenant", "branch_id": None},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="billing.auto_renew",
                field="value",
                before=False,
                after=True,
            ),
        ),
        summary="forged",
        read_set={"key": "billing.auto_renew"},
        risk=RiskLevel.L3_INTERNAL_WRITE,
        reversibility=Rev.REVERSIBLE,
        data_version="h1",
        now=NOW,
    ).with_status(PlanStatus.APPROVED)
    outcome = await h.execute(ctx(), forged, now=NOW)
    assert outcome.status is ExecuteStatus.REFUSED
    assert "setting_domain_denied" in outcome.reasons
    assert domain.writes == []


# --- compensation ---------------------------------------------------------------


async def test_compensation_is_new_correctable_plan_not_auto_execute():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    await h.execute(ctx(), plan, now=NOW)
    assert domain.value == "شكرا لزيارتكم"

    comp = await h.prepare_compensation(ctx(), plan, task_id="task-2", step_id="step-1", now=NOW)
    assert comp.status is PlanStatus.PREPARED  # needs its own approval
    assert comp.changes[0].before == "شكرا لزيارتكم"
    assert comp.changes[0].after == "old footer"
    assert comp.data_version == "h2"  # OCC against current history
    assert comp.scope["compensates_plan_id"] == plan.plan_id
    assert "compensation_restore_previous" in comp.exceptions
    assert domain.value == "شكرا لزيارتكم"  # prepare wrote nothing

    outcome = await h.execute(ctx(), comp.with_status(PlanStatus.APPROVED), now=NOW)
    assert outcome.status is ExecuteStatus.APPLIED
    assert domain.value == "old footer"

    with pytest.raises(SettingsCapabilityRefused, match="already_compensated"):
        await h.prepare_compensation(ctx(), plan, task_id="task-3", step_id="step-1", now=NOW)


async def test_compensation_refuses_when_third_party_moved_value():
    domain = FakeDomain()
    h = handler(domain)
    plan = await approved(h)
    await h.execute(ctx(), plan, now=NOW)
    domain.value, domain.history_id = "third party", "h9"
    with pytest.raises(SettingsCapabilityRefused, match="compensation_conflict"):
        await h.prepare_compensation(ctx(), plan, task_id="task-2", step_id="step-1", now=NOW)
    assert domain.value == "third party"


# --- domain adapter: SettingsService only, no SQL -------------------------------


async def test_adapter_calls_domain_service_resolve_and_set_only():
    calls = []

    class FakeSettingsService:
        async def resolve(self, key):
            calls.append(("resolve", key))
            return SimpleNamespace(value="v", latest_history_id=None)

        async def set(self, key, value, **kwargs):
            calls.append(("set", key, value, kwargs))

    adapter = SettingsDomainAdapter(service=FakeSettingsService())
    snap = await adapter.read(ctx(), KEY)
    assert snap.current_value == "v"
    await adapter.set_single(
        ctx(), KEY, "new", expected_history_id=None, expect_no_history=True, reason="r"
    )
    set_kwargs = calls[1][3]
    assert set_kwargs["permissions"] == {"settings:write"}  # never None/internal
    assert set_kwargs["expect_no_history"] is True
    assert set_kwargs["source"] == "ai_v2_settings_capability"
    assert str(set_kwargs["user_id"]) == "11111111-1111-1111-1111-111111111111"


def test_capability_module_has_no_direct_db_or_settings_imports():
    source = (
        Path(__file__).resolve().parents[1] / "app/modules/ai/kernel/settings_capability.py"
    ).read_text()
    for forbidden in [
        "sqlalchemy",
        "app.modules.settings",
        "session.execute",
        "select(",
        "TenantSetting",
    ]:
        assert forbidden not in source, forbidden


def test_not_wired_into_live_assistant_surface():
    backend = Path(__file__).resolve().parents[1]
    tools = (backend / "app/modules/ai/agents/sales_intelligence/tools.py").read_text()
    assert "settings_capability" not in tools
    assert "SettingsSetSingleCapability" not in tools
