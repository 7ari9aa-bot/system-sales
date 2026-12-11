"""First contracts, all shipped dark (rollout OFF). These prove the contract
shape against real Phase-0 inventory entries; they enable nothing.

- ``analytics.sales_summary``: L1 read (Phase 1 re-registration pattern).
- ``settings.set_single``: the inventory's best first Execute candidate
  (OCC via expected_history_id, reversible). Registered L3/OFF; execution
  does not exist in this kernel yet.
- ``tenant.delete``: L5, recorded so refusal is explicit, never a catalog item.
- ``purchase.plan_draft`` (Phase 4C): L2 prepare-only draft, rollout OFF.
- ``import.session.start`` (Phase 4B): L4 bulk import, rollout OFF here
  (its staging-local registry uses SHADOW; the shared seed stays dark so
  registering it changes no behaviour until a flag flip).
"""

from __future__ import annotations

from .contract import (
    CapabilityContract,
    FieldSpec,
    Idempotency,
    ProbeKind,
    ProbeSpec,
    Reversibility,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from .operations_purchase_draft import purchase_draft_contract
from .registry import CapabilityRegistry


def build_default_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    registry.register(
        CapabilityContract(
            name="analytics.sales_summary",
            description="Net sales summary for a period, from the governed metrics layer.",
            owner="analytics",
            risk=RiskLevel.L1_READ,
            permission="finance:read",
            allowed_skills=frozenset({"analytics", "operations"}),
            input_schema=(
                FieldSpec("period_start", "string"),
                FieldSpec("period_end", "string"),
            ),
            output_schema=(FieldSpec("net_sales_minor", "integer"),),
            verification=Verification.READ_BACK,
            verification_detail="same metrics service as the analytics page",
            rollout=RolloutFlag(flag="cap.analytics.sales_summary"),
        )
    )
    registry.register(
        CapabilityContract(
            name="settings.set_single",
            description="Set one allowlisted workspace setting (closed key list, OCC-checked).",
            owner="system_admin",
            risk=RiskLevel.L3_INTERNAL_WRITE,
            permission="settings:write",
            # One brain: the orchestrator is who talks to the merchant;
            # system_admin is the logical specialty inside it.
            allowed_skills=frozenset({"orchestrator", "system_admin"}),
            input_schema=(
                FieldSpec("key", "string"),
                FieldSpec("value", "object"),
                FieldSpec("expected_history_id", "string"),
            ),
            output_schema=(FieldSpec("history_id", "string"),),
            reversibility=Reversibility.REVERSIBLE,
            idempotency=Idempotency.KERNEL_KEY,
            verification=Verification.READ_BACK,
            verification_detail="re-read setting + history head; OCC expected_history_id",
            probe=ProbeSpec(
                kind=ProbeKind.BY_IDEMPOTENCY_KEY,
                description="look up the settings history entry by kernel idempotency key",
                conclusive_not_found=True,
            ),
            rollout=RolloutFlag(flag="cap.settings.set_single"),
        )
    )
    registry.register(
        CapabilityContract(
            name="tenant.delete",
            description="Delete a tenant. Forbidden for the assistant at any approval level.",
            owner="platform",
            risk=RiskLevel.L5_FORBIDDEN,
            permission="tenant:delete",
            allowed_skills=frozenset({"system_admin"}),
            rollout=RolloutFlag(flag="cap.tenant.delete"),
        )
    )
    registry.register(purchase_draft_contract())
    # Lazy: staging pulls the imports engine; the kernel seed must not
    # import it at module load (cycle + weight). Built dark (OFF), unlike
    # the staging-local SHADOW registry, so this registration alone
    # enables nothing.
    from app.modules.ai.product_import_staging.staging import build_import_contract

    registry.register(build_import_contract(stage=RolloutStage.OFF))
    registry.freeze()
    return registry
