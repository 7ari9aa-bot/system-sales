"""FIHRIST v2 Phase 2A: si_* reads through the execution kernel, flag-gated.

No behaviour change is the contract: flag off is the old path (handlers not
even wrapped), shadow authorizes + audits but never blocks, and flag on
returns the handler's exact result for an authorized asker while denying an
unauthorized one before the handler runs. Tenant/asker scope is
server-injected (contextvars), never a model argument. ``si_memory`` writes
the owner's notes, so it is never registered as an L1 read.
"""

from __future__ import annotations

import uuid

import pytest

import app.modules.ai.agents.sales_intelligence.tools as si
from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.kernel import (
    NON_READ_SI_TOOLS,
    CallerContext,
    CapabilityContract,
    CapabilityRegistry,
    ExecutionKernel,
    Outcome,
    ReadGateway,
    ReadKernelMode,
    RegistryError,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    build_caller_context,
    build_read_registry,
    capability_name,
    read_kernel_mode,
)
from app.modules.ai.tools import TOOLS

si.register_si_tools()

READ_TOOLS = [name for name in si.SI_TOOLS if name not in NON_READ_SI_TOOLS]
TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")
EVERY_CODE = {
    "finance:read",
    "purchasing:read",
    "orders:read",
    "inventory:read",
    "customers:read",
    "settings:read",
    "products:read",
    "conversations:read",
    "ai:read",
}


def _specs():
    return [TOOLS[name] for name in si.SI_TOOLS]


def _gateway(mode=ReadKernelMode.ON, records=None):
    return ReadGateway(
        _specs(),
        mode=mode,
        audit_hook=(records.append if records is not None else None),
    )


def _fake_handler(calls, result=None):
    async def handler(session, tenant_id, **kwargs):
        calls.append((session, tenant_id, kwargs))
        return result if result is not None else {"ok": True, "kwargs": kwargs}

    return handler


# -- registry entries --------------------------------------------------------


def test_registry_covers_exactly_the_19_reads_and_never_si_memory():
    registry = build_read_registry(_specs(), mode=ReadKernelMode.ON)
    names = {c.name for c in registry.all()}
    assert names == {capability_name(name) for name in READ_TOOLS}
    assert len(names) == 19
    assert capability_name("si_memory") not in names
    # si_memory + si_marketing_control + Phase 10 si_prepare_*: never L1.
    assert NON_READ_SI_TOOLS == frozenset(
        {
            "si_memory",
            "si_marketing_control",
            "si_prepare_product_update",
            "si_prepare_product_variant_add",
            "si_prepare_purchase_draft",
            "si_prepare_stock_adjustment",
            "si_prepare_setting_change",
        }
    )
    assert registry.frozen


@pytest.mark.parametrize("name", READ_TOOLS)
def test_each_contract_mirrors_its_tool_spec(name):
    registry = build_read_registry(_specs(), mode=ReadKernelMode.ON)
    contract = registry.get(capability_name(name))
    spec = TOOLS[name]
    assert contract.risk is RiskLevel.L1_READ
    assert contract.owner == spec.owner
    assert contract.permission == spec.requires
    assert contract.allowed_skills == frozenset(spec.readable_by)
    assert contract.rollout.stage is RolloutStage.GA
    # Closed schema is the tool's own strict args model, field for field.
    assert [f.name for f in contract.input_schema] == list(spec.args_schema.model_fields)
    for field in contract.input_schema:
        assert field.required == spec.args_schema.model_fields[field.name].is_required()


def test_shadow_registry_stages_shadow_not_ga():
    registry = build_read_registry(_specs(), mode=ReadKernelMode.SHADOW)
    assert {c.rollout.stage for c in registry.all()} == {RolloutStage.SHADOW}


def test_ungated_permission_none_is_l1_only():
    base = dict(
        name="assistant.example",
        description="example",
        owner="analytics",
        allowed_skills=frozenset({"orchestrator"}),
        rollout=RolloutFlag(flag="cap.example", stage=RolloutStage.GA),
    )
    CapabilityRegistry().register(
        CapabilityContract(risk=RiskLevel.L1_READ, permission=None, **base)
    )
    with pytest.raises(RegistryError):
        CapabilityRegistry().register(
            CapabilityContract(risk=RiskLevel.L2_DRAFT, permission=None, **base)
        )


# -- flag --------------------------------------------------------------------


def test_flag_defaults_off_and_rejects_typos(monkeypatch):
    monkeypatch.delenv("AI_V2_READ_KERNEL", raising=False)
    assert read_kernel_mode() is ReadKernelMode.OFF
    assert read_kernel_mode(" shadow ") is ReadKernelMode.SHADOW
    assert read_kernel_mode("ON") is ReadKernelMode.ON
    with pytest.raises(ValueError, match="not one of"):
        read_kernel_mode("enabled")


def _reregister(monkeypatch, mode: str | None):
    # Settings are lru_cached: flipping the flag is a restart in production,
    # so the test clears the cache to simulate that restart.
    from app.core.config import get_settings

    if mode is None:
        monkeypatch.delenv("AI_V2_READ_KERNEL", raising=False)
    else:
        monkeypatch.setenv("AI_V2_READ_KERNEL", mode)
    get_settings.cache_clear()
    for name in si.SI_TOOLS:
        TOOLS.pop(name, None)
    si.register_si_tools()


def test_flag_off_registers_the_old_path_unwrapped(monkeypatch):
    _reregister(monkeypatch, None)
    for name in si.SI_TOOLS:
        assert not getattr(TOOLS[name].handler, "kernel_read_gateway", False), name


def test_flag_on_wraps_reads_but_never_si_memory(monkeypatch):
    _reregister(monkeypatch, "on")
    try:
        for name in READ_TOOLS:
            handler = TOOLS[name].handler
            # with_progress is outermost; the gateway marker rides its wraps.
            assert getattr(handler, "kernel_read_gateway", False) or getattr(
                handler.__wrapped__, "kernel_read_gateway", False
            ), name
        memory = TOOLS["si_memory"].handler
        assert not getattr(memory, "kernel_read_gateway", False)
        assert not getattr(memory.__wrapped__, "kernel_read_gateway", False)
    finally:
        _reregister(monkeypatch, None)
        from app.core.config import get_settings

        get_settings.cache_clear()


# -- same results ------------------------------------------------------------


async def test_authorized_read_returns_the_exact_handler_result():
    records = []
    gateway = _gateway(records=records)
    calls = []
    result = {"capability": "x", "summary": {"net": 450}}
    wrapped = gateway.wrap(TOOLS["si_shop_money"], _fake_handler(calls, result))
    context = {"customer_id": None}
    with asking_with({"finance:read"}, user_id="u1"):
        out = await wrapped(object(), TENANT, view="drawer", context=context)
    assert out is result
    assert calls[0][1] == TENANT
    assert calls[0][2] == {"view": "drawer", "context": context}
    assert [r.outcome for r in records] == ["allow"]
    assert records[0].tenant_id == str(TENANT)
    assert records[0].user_id == "u1"
    assert records[0].fingerprint


async def test_shadow_never_blocks_and_audits_the_would_be_denial():
    records = []
    gateway = _gateway(mode=ReadKernelMode.SHADOW, records=records)
    calls = []
    wrapped = gateway.wrap(TOOLS["si_shop_money"], _fake_handler(calls))
    with asking_with(set()):
        out = await wrapped(object(), TENANT, view="drawer")
    assert out["ok"] is True
    assert len(calls) == 1
    assert records[0].outcome == "shadow_denied"
    assert "permission_not_held" in records[0].reasons


# -- authorization / isolation -----------------------------------------------


async def test_unauthorized_asker_is_denied_before_the_handler_runs():
    records = []
    gateway = _gateway(records=records)
    calls = []
    wrapped = gateway.wrap(TOOLS["si_shop_money"], _fake_handler(calls))
    # Every other permission is not finance:read; unknown asker holds nothing.
    for codes in (EVERY_CODE - {"finance:read"}, set(), None):
        with asking_with(codes), pytest.raises(ValidationError, match="not allowed"):
            await wrapped(object(), TENANT, view="drawer")
    assert calls == []
    assert [r.outcome for r in records] == ["deny"] * 3


async def test_ungated_read_still_runs_for_an_unknown_asker():
    # si_data_status has requires=None today; flag-on must not invent a gate.
    gateway = _gateway()
    calls = []
    wrapped = gateway.wrap(TOOLS["si_data_status"], _fake_handler(calls))
    with asking_with(None):
        out = await wrapped(object(), TENANT)
    assert out["ok"] is True


async def test_model_supplied_scope_is_denied_as_injection():
    gateway = _gateway()
    calls = []
    wrapped = gateway.wrap(TOOLS["si_inventory"], _fake_handler(calls))
    with asking_with({"inventory:read"}):
        for injected in ({"tenant_id": str(OTHER_TENANT)}, {"warehouse_id": "w9"}):
            with pytest.raises(ValidationError, match="not allowed"):
                await wrapped(object(), TENANT, view="stock", **injected)
    assert calls == []


def test_fingerprint_binds_the_server_tenant_not_the_arguments():
    gateway = _gateway()
    args = {"view": "stock"}
    ctx_a = build_caller_context(tenant_id=TENANT, permissions={"inventory:read"})
    ctx_b = build_caller_context(tenant_id=OTHER_TENANT, permissions={"inventory:read"})
    decision_a = gateway.authorize("si_inventory", ctx_a, args)
    decision_b = gateway.authorize("si_inventory", ctx_b, args)
    assert decision_a.outcome is Outcome.ALLOW
    assert decision_b.outcome is Outcome.ALLOW
    assert decision_a.fingerprint != decision_b.fingerprint


def test_authorize_denies_unknown_tool_and_invalid_arguments():
    gateway = _gateway()
    ctx = build_caller_context(tenant_id=TENANT, permissions=EVERY_CODE)
    assert gateway.authorize("si_memory", ctx, {"action": "list"}).outcome is Outcome.DENY
    assert gateway.authorize("si_nope", ctx, {}).outcome is Outcome.DENY
    bad = gateway.authorize("si_inventory", ctx, {"view": "not-a-view"})
    assert bad.outcome is Outcome.DENY
    assert bad.reasons[0].startswith("invalid_args")


async def test_audit_record_never_carries_argument_values():
    records = []
    gateway = _gateway(records=records)
    wrapped = gateway.wrap(TOOLS["si_customer_lookup"], _fake_handler([]))
    with asking_with({"customers:read"}):
        await wrapped(object(), TENANT, query="0100-secret-phone")
    assert records[0].outcome == "allow"
    assert "0100-secret-phone" not in repr(records[0])


async def test_handler_error_propagates_and_is_audited():
    records = []
    gateway = _gateway(records=records)

    async def boom(session, tenant_id, **kwargs):
        raise ValidationError("the owner is not allowed to read the refunds here")

    wrapped = gateway.wrap(TOOLS["si_shop_money"], boom)
    with asking_with({"finance:read"}), pytest.raises(ValidationError, match="refunds"):
        await wrapped(object(), TENANT, view="refunds")
    assert records[0].outcome == "allow"
    assert records[0].error_type == "ValidationError"


def test_l1_unknown_asker_allowed_but_draft_requires_known_user():
    # Kernel-level: tenant is always required; user/workspace only above L1.
    registry = build_read_registry(_specs(), mode=ReadKernelMode.ON)
    kernel = ExecutionKernel(registry)
    unknown = CallerContext(
        user_id=None,
        tenant_id=str(TENANT),
        workspace_id=None,
        skill="orchestrator",
        permissions=frozenset(),
    )
    assert kernel.authorize("assistant.si_data_status", unknown, {}).allowed
    no_tenant = CallerContext(
        user_id="u1",
        tenant_id="",
        workspace_id="w1",
        skill="orchestrator",
        permissions=frozenset(),
    )
    assert not kernel.authorize("assistant.si_data_status", no_tenant, {}).allowed
