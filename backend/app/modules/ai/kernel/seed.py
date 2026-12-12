"""First contracts, all shipped dark (rollout OFF). These prove the contract
shape against real Phase-0 inventory entries; they enable nothing.

- ``analytics.sales_summary``: L1 read (Phase 1 re-registration pattern).
- ``settings.set_single``: the inventory's best first Execute candidate
  (OCC via expected_history_id, reversible). Registered L3/OFF; the
  Phase-8 handler lives in ``settings_capability.py`` behind
  ``AI_V2_SETTINGS_EXECUTE`` (off) and is not wired live.
- ``tenant.delete``: L5, recorded so refusal is explicit, never a catalog item.
- ``purchase.plan_draft`` (Phase 4C): L2 prepare-only draft, rollout OFF.
- ``product.plan_update`` / ``product.plan_variant_add`` (Phase 9A): L2
  prepare-only catalog diffs, rollout OFF; no executor handler exists.
- ``stock.adjustment_prepare`` (Phase 9B): L2 prepare-only count plan, rollout OFF.
- ``import.session.start`` (Phase 4B): L4 bulk import, rollout OFF here
  (its staging-local registry uses SHADOW; the shared seed stays dark so
  registering it changes no behaviour until a flag flip).
"""

from __future__ import annotations

from .contract import (
    CapabilityContract,
    FieldSpec,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from .operations_purchase_draft import purchase_draft_contract
from .operations_stock_adjustment import stock_adjustment_contract
from .product_prepare import product_prepare_contracts
from .registry import CapabilityRegistry
from .settings_capability import settings_set_single_contract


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
    registry.register(settings_set_single_contract())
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
    for contract in product_prepare_contracts():
        registry.register(contract)
    registry.register(stock_adjustment_contract())
    # Lazy: staging pulls the imports engine; the kernel seed must not
    # import it at module load (cycle + weight). Built dark (OFF), unlike
    # the staging-local SHADOW registry, so this registration alone
    # enables nothing.
    from app.modules.ai.product_import_staging.staging import build_import_contract

    registry.register(build_import_contract(stage=RolloutStage.OFF))
    registry.freeze()
    return registry
