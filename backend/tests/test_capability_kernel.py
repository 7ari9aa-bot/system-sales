"""Thin capability registry/kernel: contract invariants, deterministic
authorization, approval binding, shadow prepare-only, UNKNOWN machine.
Pure unit tests -- no DB, no LLM, no write execution exists to test."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.ai.kernel import (
    Approval,
    ApprovalKind,
    CallerContext,
    CapabilityContract,
    CapabilityRegistry,
    ExecutionKernel,
    FieldSpec,
    Idempotency,
    Impact,
    Outcome,
    ProbeKind,
    ProbeOutcome,
    ProbeSpec,
    RegistryError,
    ResolutionState,
    Reversibility,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
    build_default_registry,
    canonical_fingerprint,
    derive_idempotency_key,
    resolve,
)

NOW = datetime(2026, 12, 11, 21, 0, tzinfo=UTC)


def write_contract(**overrides) -> CapabilityContract:
    base = dict(
        name="inventory.adjust_stock",
        description="Adjust stock for one variant in one branch.",
        owner="operations",
        risk=RiskLevel.L3_INTERNAL_WRITE,
        permission="inventory:write",
        allowed_skills=frozenset({"operations"}),
        input_schema=(FieldSpec("variant_id", "string"), FieldSpec("delta", "integer")),
        reversibility=Reversibility.REVERSIBLE,
        idempotency=Idempotency.KERNEL_KEY,
        verification=Verification.READ_BACK,
        verification_detail="re-read inventory balance for variant+branch",
        probe=ProbeSpec(
            kind=ProbeKind.BY_IDEMPOTENCY_KEY,
            description="movement lookup by kernel idempotency key",
            conclusive_not_found=True,
        ),
        rollout=RolloutFlag(flag="cap.inventory.adjust_stock", stage=RolloutStage.GA),
        bulk_row_threshold=50,
    )
    base.update(overrides)
    return CapabilityContract(**base)


def ctx(**overrides) -> CallerContext:
    base = dict(
        user_id="u1",
        tenant_id="t1",
        workspace_id="w1",
        skill="operations",
        permissions=frozenset({"inventory:write", "finance:read"}),
    )
    base.update(overrides)
    return CallerContext(**base)


def kernel_with(contract: CapabilityContract) -> ExecutionKernel:
    registry = CapabilityRegistry()
    registry.register(contract)
    registry.freeze()
    return ExecutionKernel(registry)


ARGS = {"variant_id": "v1", "delta": 5}


# -- contract invariants ----------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"external": True},  # external is L4, never L3
        {"moves_money": True},
        {"reversibility": Reversibility.IRREVERSIBLE, "point_of_no_return": "sent"},
        {"idempotency": Idempotency.NOT_REQUIRED},
        {"verification": Verification.NONE},
        {"probe": ProbeSpec()},
        {"owner": ""},
        {"permission": "inventory"},
        {"name": "AdjustStock"},
        {"input_schema": (FieldSpec("tenant_id", "string"),)},
        {"reversibility": Reversibility.COMPENSATABLE},  # no compensation named
    ],
)
def test_invalid_write_contracts_cannot_register(overrides):
    registry = CapabilityRegistry()
    with pytest.raises(RegistryError):
        registry.register(write_contract(**overrides))


def test_external_without_provider_idempotency_auto_classifies_l4():
    contract = write_contract(
        name="marketing.publish_post",
        external=True,
        idempotency=Idempotency.NONE_EXTERNAL,
        probe=ProbeSpec(
            kind=ProbeKind.BY_EXTERNAL_ID,
            description="provider lookup by post id",
            conclusive_not_found=True,  # cannot prove not-found: must reject
        ),
    )
    with pytest.raises(RegistryError):
        CapabilityRegistry().register(contract)


def test_l5_can_never_roll_out_and_never_lists_for_a_skill():
    registry = build_default_registry()
    assert "tenant.delete" not in [c.name for c in registry.for_skill("system_admin")]
    kernel = ExecutionKernel(registry)
    decision = kernel.authorize(
        "tenant.delete", ctx(skill="system_admin", permissions=frozenset({"tenant:delete"})), {}
    )
    assert decision.outcome is Outcome.DENY
    assert "l5_forbidden" in decision.reasons


def test_registry_duplicate_unknown_and_freeze():
    registry = CapabilityRegistry()
    registry.register(write_contract())
    with pytest.raises(RegistryError):
        registry.register(write_contract())
    registry.freeze()
    with pytest.raises(RegistryError):
        registry.register(write_contract(name="inventory.transfer_stock"))
    with pytest.raises(RegistryError):
        registry.get("inventory.nope")


def test_seed_contracts_ship_dark():
    registry = build_default_registry()
    assert all(c.rollout.stage is RolloutStage.OFF for c in registry.all())
    snapshot = registry.snapshot()
    assert [s["name"] for s in snapshot] == sorted(s["name"] for s in snapshot)
    settings = registry.get("settings.set_single")
    assert settings.risk is RiskLevel.L3_INTERNAL_WRITE
    assert settings.approval_ttl_seconds == 3600


# -- authorization ----------------------------------------------------------


def test_unknown_capability_and_flag_off_deny():
    kernel = kernel_with(write_contract())
    assert kernel.authorize("nope.nope", ctx(), {}).outcome is Outcome.DENY
    dark = kernel_with(
        write_contract(rollout=RolloutFlag(flag="cap.inventory.adjust_stock"))  # OFF
    )
    decision = dark.authorize("inventory.adjust_stock", ctx(), ARGS)
    assert decision.outcome is Outcome.DENY
    assert "rollout_flag_off" in decision.reasons


def test_auth_skill_permission_and_injected_fields_deny():
    kernel = kernel_with(write_contract())
    cases = [
        (ctx(skill="analytics"), ARGS, "skill_not_allowed"),
        (ctx(permissions=frozenset()), ARGS, "permission_not_held"),
        (ctx(user_id=""), ARGS, "missing_authenticated_context"),
        (ctx(), {**ARGS, "tenant_id": "other"}, "invalid_args"),
        (ctx(), {**ARGS, "surprise": 1}, "invalid_args"),
        (ctx(), {"variant_id": "v1"}, "invalid_args"),  # missing delta
        (ctx(), {"variant_id": "v1", "delta": True}, "invalid_args"),  # bool is not int
    ]
    for caller, args, reason in cases:
        decision = kernel.authorize("inventory.adjust_stock", caller, args)
        assert decision.outcome is Outcome.DENY, (caller, args)
        assert any(r.startswith(reason) for r in decision.reasons), decision.reasons


def test_pilot_allowlist_and_shadow_prepare_only():
    pilot = kernel_with(
        write_contract(
            rollout=RolloutFlag(
                flag="cap.inventory.adjust_stock",
                stage=RolloutStage.PILOT,
                pilot_tenant_ids=frozenset({"t-other"}),
            )
        )
    )
    assert "tenant_not_in_pilot" in pilot.authorize("inventory.adjust_stock", ctx(), ARGS).reasons

    shadow = kernel_with(
        write_contract(
            rollout=RolloutFlag(flag="cap.inventory.adjust_stock", stage=RolloutStage.SHADOW)
        )
    )
    decision = shadow.authorize("inventory.adjust_stock", ctx(), ARGS)
    assert decision.outcome is Outcome.PREPARE_ONLY
    prepared = shadow.prepare(
        "inventory.adjust_stock", ctx(), ARGS, task_id="task1", step_id="step1"
    )
    assert prepared.status == "prepared_not_executed"
    assert prepared.approval_kind is ApprovalKind.GROUPED


def test_l3_requires_fingerprint_bound_unexpired_approval():
    kernel = kernel_with(write_contract())
    assert kernel.authorize("inventory.adjust_stock", ctx(), ARGS).outcome is (
        Outcome.REQUIRE_APPROVAL
    )
    fingerprint = canonical_fingerprint("inventory.adjust_stock", "t1", ARGS)
    good = Approval(
        capability="inventory.adjust_stock",
        fingerprint=fingerprint,
        approver_user_id="u1",
        tenant_id="t1",
        expires_at=NOW + timedelta(minutes=30),
        kind=ApprovalKind.GROUPED,
    )
    assert kernel.authorize("inventory.adjust_stock", ctx(), ARGS, approval=good, now=NOW).allowed
    # Material change after approval: different fingerprint, approval void.
    changed = kernel.authorize(
        "inventory.adjust_stock", ctx(), {**ARGS, "delta": 500}, approval=good, now=NOW
    )
    assert changed.outcome is Outcome.REQUIRE_APPROVAL
    assert "approval_fingerprint_mismatch" in changed.reasons
    expired = Approval(**{**good.__dict__, "expires_at": NOW - timedelta(seconds=1)})
    assert (
        "approval_expired"
        in kernel.authorize(
            "inventory.adjust_stock", ctx(), ARGS, approval=expired, now=NOW
        ).reasons
    )


def test_bulk_impact_escalates_l3_to_explicit():
    kernel = kernel_with(write_contract())
    decision = kernel.authorize("inventory.adjust_stock", ctx(), ARGS, impact=Impact(rows=500))
    assert decision.approval_kind is ApprovalKind.EXPLICIT


def test_l4_voice_requires_screen_confirm():
    contract = write_contract(
        name="orders.refund",
        risk=RiskLevel.L4_EXTERNAL_OR_MONEY,
        moves_money=True,
        external=True,
        idempotency=Idempotency.PROVIDER_KEY,
        reversibility=Reversibility.IRREVERSIBLE,
        point_of_no_return="provider refund submitted",
        permission="finance:write",
        rollout=RolloutFlag(flag="cap.orders.refund", stage=RolloutStage.GA),
    )
    kernel = kernel_with(contract)
    fingerprint = canonical_fingerprint("orders.refund", "t1", ARGS)
    approval = Approval(
        capability="orders.refund",
        fingerprint=fingerprint,
        approver_user_id="u1",
        tenant_id="t1",
        expires_at=NOW + timedelta(minutes=10),
        kind=ApprovalKind.EXPLICIT,
        screen_confirmed=False,
    )
    voice_ctx = ctx(channel="voice", permissions=frozenset({"finance:write"}))
    decision = kernel.authorize("orders.refund", voice_ctx, ARGS, approval=approval, now=NOW)
    assert "l4_voice_requires_screen_confirm" in decision.reasons
    confirmed = Approval(**{**approval.__dict__, "screen_confirmed": True})
    assert kernel.authorize("orders.refund", voice_ctx, ARGS, approval=confirmed, now=NOW).allowed


def test_idempotency_key_is_stable_per_intent_not_per_attempt():
    fp = canonical_fingerprint("inventory.adjust_stock", "t1", ARGS)
    assert derive_idempotency_key("task1", "step1", fp) == derive_idempotency_key(
        "task1", "step1", fp
    )
    other_fp = canonical_fingerprint("inventory.adjust_stock", "t1", {**ARGS, "delta": 6})
    assert derive_idempotency_key("task1", "step1", fp) != derive_idempotency_key(
        "task1", "step1", other_fp
    )


def test_kernel_has_no_execute_path():
    kernel = kernel_with(write_contract())
    assert not hasattr(kernel, "execute")


# -- UNKNOWN machine ----------------------------------------------------------


def test_unknown_resolution_honesty():
    conclusive = ProbeSpec(
        kind=ProbeKind.BY_IDEMPOTENCY_KEY, description="lookup", conclusive_not_found=True
    )
    assert resolve(conclusive, ProbeOutcome.FOUND, attempt=1, elapsed_seconds=5).state is (
        ResolutionState.RESOLVED_APPLIED
    )
    assert resolve(conclusive, ProbeOutcome.NOT_FOUND, attempt=1, elapsed_seconds=5).state is (
        ResolutionState.RESOLVED_NOT_APPLIED
    )
    inconclusive = ProbeSpec(kind=ProbeKind.BY_EXTERNAL_ID, description="provider lookup")
    # Not-found the probe cannot prove stays UNKNOWN, never a failure claim.
    pending = resolve(inconclusive, ProbeOutcome.NOT_FOUND, attempt=1, elapsed_seconds=5)
    assert pending.state is ResolutionState.UNKNOWN
    assert pending.merchant_message_key == "verifying"
    assert pending.next_probe_delay_seconds is not None
    exhausted = resolve(
        inconclusive,
        ProbeOutcome.INCONCLUSIVE,
        attempt=inconclusive.max_attempts,
        elapsed_seconds=10,
    )
    assert exhausted.state is ResolutionState.ESCALATED
    assert exhausted.escalate_ops is True
    assert exhausted.next_probe_delay_seconds is None
