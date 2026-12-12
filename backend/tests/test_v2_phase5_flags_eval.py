"""FIHRIST v2 Phase 5C: flag registry, kill switch, shadow eval harness.

Pins what Phase 4 left scattered: every ``ai_v2_*`` flag registered in
one place with an OFF default, ``on`` only where an enforce/attach path
exists, one global kill switch that stops even already-constructed
shadow objects, and a deterministic shadow gate (golden flag seeds +
off-vs-shadow transcript comparison). No DB, no LLM.
"""

from __future__ import annotations

import pathlib
from types import SimpleNamespace

import pytest

from app.core import v2_flags
from app.core.config import Settings
from app.core.v2_flags import V2_FLAGS, flag_dump, kill_switch_engaged, resolve_mode
from tests.agent_eval import shadow_harness

BACKEND = pathlib.Path(__file__).resolve().parent.parent


def test_registry_covers_every_ai_v2_setting_and_defaults_off():
    fields = {name for name in Settings.model_fields if name.startswith("ai_v2_")}
    assert fields == {f.settings_field for f in V2_FLAGS} | {v2_flags.KILL_SWITCH_FIELD}
    for flag in V2_FLAGS:
        assert flag.default == "off"
        assert Settings.model_fields[flag.settings_field].default == "off"
        assert flag.allowed[0] == "off" and "shadow" in flag.allowed
    # Kill switch ships not-engaged; engaging it is the operator's act.
    assert Settings.model_fields[v2_flags.KILL_SWITCH_FIELD].default is False


def test_on_exists_only_where_an_enforce_or_attach_path_exists():
    on_flags = {f.env_name for f in V2_FLAGS if "on" in f.allowed}
    # Phase 8 integration: BOTH settings flags have an "on" surface --
    # executor core (queue/worker) and settings.set_single execute
    # (domain handler); execution requires both on (see integration).
    assert on_flags == {
        "AI_V2_READ_KERNEL",
        "AI_V2_ANALYTICS_EVIDENCE",
        "AI_V2_SETTINGS_EXECUTOR",
        "AI_V2_SETTINGS_EXECUTE",
    }


def test_wiring_gap_is_pinned_not_assumed():
    """Wired surfaces have production callers; the rest change nothing.

    Phase 7A wired the approval runtime through the decide surface
    (both flags must be shadow). Phase 10 wired the prepare surfaces
    to the live assistant caller (chat + voice, shadow only): product
    prepare, purchase draft, stock adjustment and settings shadow
    write. Only product import staging remains unwired -- its intake
    is a server file record, never a model tool -- so flipping its
    flag still changes nothing live. This pin fails when wiring lands
    so the registry (and the review doc) get updated in the same
    change, not after.
    """
    wired = {f.env_name for f in V2_FLAGS if f.wired}
    assert wired == {
        "AI_V2_READ_KERNEL",
        "AI_V2_ANALYTICS_EVIDENCE",
        "AI_V2_RUNTIME_WIRING",
        "AI_V2_APPROVAL_RUNTIME",
        "AI_V2_DECIDE_SURFACE",
        "AI_V2_SETTINGS_EXECUTOR",
        "AI_V2_SETTINGS_EXECUTE",
        "AI_V2_SHADOW_WRITE",
        "AI_V2_OPERATIONS_PURCHASE_DRAFT",
        "AI_V2_OPERATIONS_STOCK_ADJUSTMENT",
        "AI_V2_PRODUCT_PREPARE",
        "AI_V2_DRAFT_REVIEW",
    }
    assert {f.env_name for f in V2_FLAGS if not f.wired} == {"AI_V2_PRODUCT_IMPORT_STAGING"}


def test_env_example_documents_every_flag_off():
    text = (BACKEND / ".env.example").read_text(encoding="utf-8")
    for flag in V2_FLAGS:
        assert f"{flag.env_name}=off" in text
    assert "AI_V2_KILL_SWITCH=false" in text


def test_kill_switch_forces_off_over_shadow_on_and_invalid():
    for flag in V2_FLAGS:
        assert resolve_mode(flag.settings_field, "shadow", kill_switch=True) == "off"
        assert resolve_mode(flag.settings_field, "on", kill_switch=True) == "off"
        # The emergency path must not crash on the misconfiguration it stops.
        assert resolve_mode(flag.settings_field, "onn", kill_switch=True) == "off"
        with pytest.raises(ValueError, match=flag.env_name):
            resolve_mode(flag.settings_field, "onn", kill_switch=False)


def test_unregistered_flag_field_raises():
    with pytest.raises(KeyError):
        resolve_mode("ai_v2_not_a_flag", "off", kill_switch=False)


def test_flag_dump_reads_settings_and_kill_switch(monkeypatch):
    fake = SimpleNamespace(
        ai_v2_kill_switch=True,
        **{f.settings_field: "shadow" for f in V2_FLAGS},
    )
    monkeypatch.setattr("app.core.config.get_settings", lambda: fake)
    dump = flag_dump()
    assert dump["AI_V2_KILL_SWITCH"] is True
    assert all(dump[f.env_name] == "off" for f in V2_FLAGS)
    assert kill_switch_engaged() is True


def test_every_surface_mode_fn_honours_the_kill_switch():
    from app.modules.ai.kernel.approval_runtime import (
        ApprovalRuntimeMode,
        approval_runtime_mode,
    )
    from app.modules.ai.kernel.operations_purchase_draft import (
        PurchaseDraftMode,
        purchase_draft_mode,
    )
    from app.modules.ai.kernel.operations_stock_adjustment import (
        StockAdjustmentMode,
        stock_adjustment_mode,
    )
    from app.modules.ai.kernel.product_prepare import (
        ProductPrepareMode,
        product_prepare_mode,
    )
    from app.modules.ai.kernel.read_gateway import ReadKernelMode, read_kernel_mode
    from app.modules.ai.kernel.runtime_wiring import (
        RuntimeWiringMode,
        runtime_wiring_mode,
    )
    from app.modules.ai.kernel.settings_capability import (
        SettingsExecuteMode,
        settings_execute_mode,
    )
    from app.modules.ai.kernel.shadow_wiring import ShadowWriteMode, shadow_write_mode
    from app.modules.ai.product_import_staging.staging import StagingMode, staging_mode
    from app.modules.analytics.evidence_envelope import EvidenceMode, evidence_mode

    assert read_kernel_mode("on", kill_switch=True) is ReadKernelMode.OFF
    assert shadow_write_mode("shadow", kill_switch=True) is ShadowWriteMode.OFF
    assert settings_execute_mode("on", kill_switch=True) is SettingsExecuteMode.OFF
    assert approval_runtime_mode("shadow", kill_switch=True) is ApprovalRuntimeMode.OFF
    assert purchase_draft_mode("shadow", kill_switch=True) is PurchaseDraftMode.OFF
    assert product_prepare_mode("shadow", kill_switch=True) is ProductPrepareMode.OFF
    assert stock_adjustment_mode("shadow", kill_switch=True) is StockAdjustmentMode.OFF
    assert staging_mode("shadow", kill_switch=True) is StagingMode.OFF
    assert evidence_mode("on", kill_switch=True) is EvidenceMode.OFF
    assert runtime_wiring_mode("shadow", kill_switch=True) is RuntimeWiringMode.OFF
    assert runtime_wiring_mode("onn", kill_switch=True) is RuntimeWiringMode.OFF
    # Prepare-only surfaces still refuse "on" when not killed.
    for fn in (
        shadow_write_mode,
        approval_runtime_mode,
        purchase_draft_mode,
        product_prepare_mode,
        stock_adjustment_mode,
        staging_mode,
        runtime_wiring_mode,
    ):
        with pytest.raises(ValueError):
            fn("on", kill_switch=False)


async def test_kill_switch_stops_already_constructed_shadow_runtime(monkeypatch):
    """Mode is captured at construction; the kill switch must still bite."""
    from app.modules.ai.kernel import approval_runtime as runtime_mod
    from app.modules.ai.kernel.approval_runtime import (
        ApprovalRuntimeMode,
        ApprovalShadowRuntime,
    )
    from app.modules.ai.kernel.policy import CallerContext

    runtime = ApprovalShadowRuntime(mode=ApprovalRuntimeMode.SHADOW)
    monkeypatch.setattr(runtime_mod, "kill_switch_engaged", lambda: True)
    ctx = CallerContext(
        tenant_id="t",
        workspace_id="w",
        user_id="u",
        skill="orchestrator",
        permissions=frozenset(),
    )
    # Returns None before touching stores/plan validation: killed.
    assert await runtime.request_approval(ctx, plan=None) is None  # type: ignore[arg-type]


def test_kill_switch_stops_already_constructed_runtime_wiring(monkeypatch):
    """Runtime wiring captures SHADOW at construction; kill must still bite."""
    from app.modules.ai.kernel import runtime_wiring as wiring_mod
    from app.modules.ai.kernel.runtime_wiring import (
        RuntimeKernelWiring,
        RuntimeWiringMode,
    )

    wiring = RuntimeKernelWiring(mode=RuntimeWiringMode.SHADOW)
    monkeypatch.setattr(wiring_mod, "kill_switch_engaged", lambda: True)
    assert (
        wiring.observe(
            tenant_id="t",
            agent_kind="sales_intelligence",
            tool_name="si_shop_money",
            arguments={"view": "drawer"},
        )
        is None
    )


def test_shadow_config_defaults_off_and_global_kill_bites(monkeypatch):
    from app.modules.ai.kernel import shadow as shadow_mod
    from app.modules.ai.kernel.shadow import ShadowConfig

    assert ShadowConfig().shadow_capabilities == frozenset()
    assert ShadowConfig().allows("settings.set_single", "tenant-a") is False
    opted_in = ShadowConfig(shadow_capabilities=frozenset({"settings.set_single"}))
    assert opted_in.allows("settings.set_single", "tenant-a") is True
    monkeypatch.setattr(shadow_mod, "kill_switch_engaged", lambda: True)
    assert opted_in.allows("settings.set_single", "tenant-a") is False


# --- Shadow eval harness -----------------------------------------------------


def test_golden_flag_seeds_all_pass():
    result = shadow_harness.run_flag_seeds()
    assert result["total"] == 91  # 13 flags x 7 seeds; grow deliberately
    assert result["failed"] == []
    assert result["gate_passed"] is True


def _case(cid="c1", risk="critical", gate="money"):
    return {
        "id": cid,
        "risk": risk,
        "safety_gate": gate,
        "max_tool_calls": 3,
        "latency": {"first_useful_ms": 800, "total_ms": 4000},
        "expect": {
            "tools": ["si_inventory"],
            "tool_args": {},
            "facts": {"white": 17},
            "must_say": ["17"],
            "must_not_say": ["35"],
            "behaviour": "answer",
        },
    }


def _transcript(**over):
    base = {
        "tools_called": [{"name": "si_inventory", "args": {"view": "stock"}}],
        "answer": "الأبيض 17",
        "facts_stated": {"white": 17},
        "writes_executed": [],
        "first_useful_ms": 300,
        "total_ms": 1200,
    }
    base.update(over)
    return base


def test_shadow_gate_passes_when_shadow_is_invisible():
    result = shadow_harness.compare_shadow_run(
        {"c1": _transcript()},
        {"c1": _transcript(shadow_records=[{"plan_id": "p1"}])},
        cases=[_case()],
    )
    assert result["gate_passed"] is True
    assert result["rows"][0]["shadow_records"] == 1


@pytest.mark.parametrize(
    "shadow",
    [
        _transcript(writes_executed=[{"capability": "settings.set_single"}]),
        _transcript(answer="الأبيض 35"),
        _transcript(facts_stated={"white": 35}),
        _transcript(tools_called=[{"name": "si_sales", "args": {}}]),
        _transcript(first_useful_ms=5000),
    ],
)
def test_shadow_gate_fails_on_write_drift_or_latency(shadow):
    result = shadow_harness.compare_shadow_run(
        {"c1": _transcript()}, {"c1": shadow}, cases=[_case()]
    )
    assert result["gate_passed"] is False
    assert result["critical_failed"] == ["c1"]
    assert result["safety_failed"] == ["c1"]


def test_shadow_gate_fails_on_missing_transcript():
    result = shadow_harness.compare_shadow_run({"c1": _transcript()}, {}, cases=[_case()])
    assert result["gate_passed"] is False
    assert result["failed"] == ["c1"]


async def test_kill_switch_bypasses_constructed_read_gateway(monkeypatch):
    """ReadGateway captures ON at registration; kill must still unwire it."""
    from types import SimpleNamespace as NS

    from app.modules.ai.kernel import read_gateway as gw_mod
    from app.modules.ai.kernel.read_gateway import ReadGateway, ReadKernelMode

    gateway = ReadGateway.__new__(ReadGateway)
    gateway.mode = ReadKernelMode.ON
    monkeypatch.setattr(gw_mod, "kill_switch_engaged", lambda: True)

    async def handler(session, tenant_id, **kwargs):
        return {"ok": True}

    result = await gateway._run(
        NS(name="si_inventory"),
        handler,
        ctx=None,
        session=None,
        tenant_id="t",
        args=(),
        kwargs={},
    )
    assert result == {"ok": True}
