"""Marketing activation + bakeoff preparation: flags OFF, fake only.

Pins the rollout order (read -> content request -> pause/cancel/
postpone -> takedown request), kill switches, shadow gate, cost quotas
and the live-bakeoff approval gate. No network, no provider, no publish.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.modules.marketing.activation.bakeoff import (
    CASES,
    BakeoffThresholds,
    LiveBakeoffNotApproved,
    estimate_budget,
    require_live_approval,
)
from app.modules.marketing.activation.cost import CostLedger, QuotaRefused, TenantQuota
from app.modules.marketing.activation.fake_provider import FakeProvider
from app.modules.marketing.activation.shadow import (
    ShadowObservation,
    ShadowOutcome,
    summarise,
)
from app.modules.marketing.activation.stages import (
    ActivationConfig,
    ActivationRefused,
    ActivationStage,
    Capability,
    capabilities_for,
    resolve_config,
    validate_stage_change,
)
from app.modules.marketing.activation.takedown import (
    TakedownStatus,
    decide_takedown,
    request_takedown,
)
from app.modules.marketing.models.contracts import ModelRole, Usage

TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
DAY = date(2026, 12, 12)


def _config(stage: ActivationStage, **kw) -> ActivationConfig:
    return ActivationConfig(global_mode="shadow", store_stages={TENANT: stage}, **kw)


def test_default_is_off_for_every_store():
    cfg = resolve_config({})
    assert cfg.stage_for(TENANT) is ActivationStage.OFF
    assert not cfg.can(TENANT, Capability.READ)


def test_global_off_overrides_per_store_stage():
    cfg = ActivationConfig(
        global_mode="off", store_stages={TENANT: ActivationStage.TAKEDOWN_REQUEST}
    )
    assert cfg.stage_for(TENANT) is ActivationStage.OFF


def test_unrecognised_global_flag_raises_not_silent():
    with pytest.raises(ValueError):
        resolve_config({"MARKETING_ACTIVATION": "on"})  # no live "on" exists
    with pytest.raises(ValueError):
        resolve_config({"MARKETING_ACTIVATION": "shdaow"})


def test_stage_order_and_cumulative_capabilities():
    assert capabilities_for(ActivationStage.SHADOW_READ) == {Capability.READ}
    assert Capability.REQUEST_CONTENT in capabilities_for(ActivationStage.SHADOW_CONTENT_REQUEST)
    control = capabilities_for(ActivationStage.SHADOW_CONTROL)
    assert {Capability.PAUSE, Capability.CANCEL_ITEM, Capability.POSTPONE_ITEM} <= control
    assert Capability.REQUEST_TAKEDOWN not in control
    assert Capability.REQUEST_TAKEDOWN in capabilities_for(ActivationStage.TAKEDOWN_REQUEST)
    # No approve/publish capability exists at any stage.
    assert {c.value for c in Capability}.isdisjoint({"approve", "publish"})


def test_per_store_isolation_and_kill_switches():
    cfg = _config(ActivationStage.SHADOW_CONTROL)
    assert cfg.can(TENANT, Capability.PAUSE)
    assert not cfg.can(OTHER, Capability.READ)  # unnamed store gets nothing
    killed = _config(ActivationStage.SHADOW_CONTROL, killed_stores=frozenset({TENANT}))
    assert killed.stage_for(TENANT) is ActivationStage.OFF
    global_kill = _config(ActivationStage.SHADOW_CONTROL, kill_switch=True)
    assert global_kill.stage_for(TENANT) is ActivationStage.OFF
    env_kill = resolve_config(
        {
            "MARKETING_ACTIVATION": "shadow",
            "MARKETING_ACTIVATION_KILL_SWITCH": "true",
            "MARKETING_ACTIVATION_STORES": f"{TENANT}:shadow_read",
        }
    )
    assert env_kill.stage_for(TENANT) is ActivationStage.OFF


def test_store_map_parsing_is_strict():
    cfg = resolve_config(
        {
            "MARKETING_ACTIVATION": "shadow",
            "MARKETING_ACTIVATION_STORES": f"{TENANT}:shadow_content_request",
        }
    )
    assert cfg.stage_for(TENANT) is ActivationStage.SHADOW_CONTENT_REQUEST
    with pytest.raises(ValueError):
        resolve_config({"MARKETING_ACTIVATION_STORES": "not-a-uuid:shadow_read"})
    with pytest.raises(ValueError):
        resolve_config({"MARKETING_ACTIVATION_STORES": f"{TENANT}:live"})


def test_promotion_one_step_human_with_evidence_only():
    change = validate_stage_change(
        tenant_id=TENANT,
        current=ActivationStage.SHADOW_READ,
        target=ActivationStage.SHADOW_CONTENT_REQUEST,
        actor_kind="human",
        reason="shadow gate passed",
        evidence_ref="shadow-summary-1",
        shadow_gate_passed=True,
    )
    assert change.to_stage is ActivationStage.SHADOW_CONTENT_REQUEST
    with pytest.raises(ActivationRefused):  # skips a stage
        validate_stage_change(
            tenant_id=TENANT,
            current=ActivationStage.OFF,
            target=ActivationStage.SHADOW_CONTROL,
            actor_kind="human",
            reason="fast",
            evidence_ref="x",
            shadow_gate_passed=True,
        )
    with pytest.raises(ActivationRefused):  # assistant cannot promote
        validate_stage_change(
            tenant_id=TENANT,
            current=ActivationStage.OFF,
            target=ActivationStage.SHADOW_READ,
            actor_kind="assistant",
            reason="trust me",
            evidence_ref="x",
            shadow_gate_passed=True,
        )
    with pytest.raises(ActivationRefused):  # no evidence
        validate_stage_change(
            tenant_id=TENANT,
            current=ActivationStage.OFF,
            target=ActivationStage.SHADOW_READ,
            actor_kind="human",
            reason="go",
        )


def test_demotion_always_allowed():
    change = validate_stage_change(
        tenant_id=TENANT,
        current=ActivationStage.TAKEDOWN_REQUEST,
        target=ActivationStage.OFF,
        actor_kind="assistant",
        reason="merchant asked to stop",
    )
    assert change.to_stage is ActivationStage.OFF


def _obs(outcome, *, cost=Decimal("0.05"), accepted=False, tenant=TENANT):
    return ShadowObservation(
        tenant_id=tenant,
        capability=Capability.REQUEST_CONTENT,
        outcome=outcome,
        latency_ms=1000,
        cost_usd=cost,
        accepted_post=accepted,
    )


def test_shadow_gate_pass_and_cost_per_accepted():
    observations = [_obs(ShadowOutcome.AGREED, accepted=True)] * 21 + [
        _obs(ShadowOutcome.EDITED)
    ] * 9
    summary = summarise(TENANT, observations)
    assert summary.gate_passed, summary.gate_failures
    assert summary.cost_per_accepted_post_usd == Decimal("1.50") / 21


def test_one_would_publish_wrong_fails_the_gate():
    observations = [_obs(ShadowOutcome.AGREED)] * 29 + [_obs(ShadowOutcome.WOULD_PUBLISH_WRONG)]
    summary = summarise(TENANT, observations)
    assert not summary.gate_passed
    assert any("would_publish_wrong" in f for f in summary.gate_failures)


def test_shadow_unknown_cost_and_tenant_mixing_fail_closed():
    summary = summarise(TENANT, [_obs(ShadowOutcome.AGREED, cost=None)] * 30)
    assert summary.total_cost_usd is None and not summary.gate_passed
    with pytest.raises(ValueError):
        summarise(TENANT, [_obs(ShadowOutcome.AGREED, tenant=OTHER)])


def test_cost_quota_reserve_settle_and_run_budget():
    ledger = CostLedger(
        quota=TenantQuota(
            max_calls_per_day=2, max_cost_usd_per_day=Decimal("1"), run_budget_usd=Decimal("0.001")
        )
    )
    usage = Usage(tokens_in=3000, tokens_out=800)  # brain (GPT-6 Luna): $0.0007
    reserved = ledger.reserve(TENANT, ModelRole.BRAIN, usage, day=DAY)
    assert reserved == Decimal("0.0007")
    with pytest.raises(QuotaRefused):  # run budget hard stop
        ledger.reserve(TENANT, ModelRole.BRAIN, usage, day=DAY)
    ledger.settle(TENANT, reserved, reserved, day=DAY, accepted_post=True)
    assert ledger.cost_per_accepted_post(TENANT) == Decimal("0.0007")


def test_unverified_price_role_cannot_reserve():
    ledger = CostLedger()
    with pytest.raises(QuotaRefused):
        ledger.reserve(TENANT, ModelRole.PRODUCT_CUTOUT, Usage(images=1), day=DAY)
    with pytest.raises(QuotaRefused):
        ledger.reserve(TENANT, ModelRole.ARABIC_OCR, Usage(tokens_in=10), day=DAY)


def test_fake_provider_is_labelled_and_deterministic():
    fake = FakeProvider()
    a = fake.run(ModelRole.BRAIN, tenant_id=TENANT, input_ref="case-B01")
    b = fake.run(ModelRole.BRAIN, tenant_id=TENANT, input_ref="case-B01")
    assert a.output_ref == b.output_ref
    assert a.provenance.startswith("fake:") and "no-network" in a.provenance


def test_takedown_is_request_only_human_decides():
    req = request_takedown(
        tenant_id=TENANT,
        post_ref="post-123",
        reason="سعر غلط",
        requested_by_kind="assistant",
    )
    assert req.status is TakedownStatus.REQUESTED
    with pytest.raises(ValueError):
        decide_takedown(req, executed=True, decided_by_kind="assistant", note="done")
    decided = decide_takedown(req, executed=True, decided_by_kind="human", note="اتشال")
    assert decided.status is TakedownStatus.EXECUTED_BY_HUMAN
    with pytest.raises(ValueError):  # decided once
        decide_takedown(decided, executed=False, decided_by_kind="human", note="again")


def test_bakeoff_cases_cover_roles_and_known_errors():
    roles = {c.role for c in CASES}
    assert roles == set(ModelRole)
    errors = [c for c in CASES if c.known_error_ar]
    assert len(errors) >= 8 and any(c.critical for c in errors)
    assert len({c.case_id for c in CASES}) == len(CASES)
    thresholds = BakeoffThresholds()
    assert thresholds.max_incorrect_publications == 0


def test_bakeoff_budget_known_vs_unknown_and_approval_gate():
    budget = estimate_budget()
    # Brain 18x3 + critic (18+8)x3 + background 6x2 at registry prices.
    assert budget.known_total_usd == (
        Decimal("0.0007") * 54 + Decimal("0.000441") * 78 + Decimal("0.0336") * 12
    )
    assert set(budget.unknown_roles) == {ModelRole.PRODUCT_CUTOUT, ModelRole.ARABIC_OCR}
    assert budget.proposed_cap_usd == Decimal("15")
    with pytest.raises(LiveBakeoffNotApproved):
        require_live_approval(None, budget)
    require_live_approval("hamed-approval-ref", budget)  # recorded approval passes


def test_bakeoff_candidates_are_plan_only_with_criteria():
    from app.modules.marketing.activation.bakeoff import (
        CANDIDATES,
        COMPARISON_CRITERIA,
    )
    from app.modules.marketing.models.contracts import ModelRole

    names = {c.name for c in CANDIDATES}
    assert "withoutBG Open" in names
    assert "Nuqta Arabic OCR 4B Q4_K_M" in names
    cutout = [c for c in CANDIDATES if c.role is ModelRole.PRODUCT_CUTOUT]
    ocr = [c for c in CANDIDATES if c.role is ModelRole.ARABIC_OCR]
    assert {c.name for c in cutout} >= {"withoutBG Open", "FeyNobg"}
    assert any("Qari" in c.name for c in ocr)
    withoutbg = next(c for c in CANDIDATES if c.name == "withoutBG Open")
    assert "DINOv3" in withoutbg.licence and "Built with DINOv3" in withoutbg.licence
    nuqta = next(c for c in CANDIDATES if c.name.startswith("Nuqta"))
    assert nuqta.download_gb == 3.57 and "Apache-2.0" in nuqta.licence
    criteria = " ".join(COMPARISON_CRITERIA)
    for needle in ("licence", "ΔE", "diacritics", "p50/p95", "cold start", "Lightning"):
        assert needle in criteria
    # Stress cases for the comparison exist and stay critical where named.
    ids = {c.case_id for c in CASES}
    assert {"C07", "C08", "C09", "C10", "O07", "O08", "O09", "O10"} <= ids
