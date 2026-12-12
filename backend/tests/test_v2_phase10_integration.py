"""FIHRIST v2 Phase 10 INTEGRATION: A caller wiring + B approval card +
C eval/shadow, merged. Integration-level pins only:

- wired matrix reconciled: the four prepare flags A wired are
  ``wired=True``; import staging stays ``wired=False`` (server file
  intake, never a model tool); every v2 flag still defaults off and
  the caller flags stay off|shadow only (``on`` raises, kill forces
  off), so flipping nothing changes live behaviour;
- prepare-tool capabilities are the real registered names, and the
  Team C golden caller/card capability names for built capabilities
  already match them 1:1 (no rename needed); future-capability golden
  cases keep their Phase-0 names -- renaming them would lie;
- L2 RESIDUAL, pinned as evidence, not forced: L2 draft plans have no
  approval-card surface in the existing runtime. ``approval_kind_for``
  is NONE for L2, the shadow runtime refuses to park or approve an L2
  plan, and no executor handler exists (or can register) for the four
  L2 capabilities. Parking L2 plans for screen review would need a
  review-surface design of its own: reusing the approval runtime
  would mint a real approval record for a draft the policy defines as
  needing no approval, which a later executor phase could then
  consume -- a shadow-era approval becoming executable retroactively.
  The golden card cases for L2 capabilities therefore stay unmet
  live and are named exactly below instead of being weakened;
- the card's known-capability labels (Team B) cover exactly the four
  L2 prepare capabilities + import staging, read from the frontend
  source so backend/frontend cannot drift silently.

Deterministic, no DB, no model. DB/RLS row-count proof is REQUIRE_DB
CI, not claimed here; skipped != green. Flags stay OFF.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.v2_flags import V2_FLAGS, flag_for, resolve_mode
from app.modules.ai.kernel.approval import approval_kind_for
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRuntimeError,
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.executor_core import (
    CapabilityExecutorRegistry,
    ExecutorRefused,
    default_executor_registry,
)
from app.modules.ai.kernel.plan import Change, build_plan
from app.modules.ai.kernel.policy import ApprovalKind, CallerContext
from app.modules.ai.kernel.seed import build_default_registry
from app.modules.ai.prepare_tools import PREPARE_TOOLS

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
USER = str(uuid.uuid4())

WIRED_CALLER_FLAGS = (
    "ai_v2_shadow_write",
    "ai_v2_operations_purchase_draft",
    "ai_v2_operations_stock_adjustment",
    "ai_v2_product_prepare",
)
L2_CAPABILITIES = (
    "product.plan_update",
    "product.plan_variant_add",
    "purchase.plan_draft",
    "stock.adjustment_prepare",
)
# Golden cases expecting a decidable card for an L2 capability: unmet
# live until a draft-review surface exists (see module docstring).
L2_CARD_GOLDEN_CASES = (
    "call-adjust-chat",
    "call-adjust-voice",
    "call-draft-chat",
    "call-draft-voice",
    "call-shadow-approval-not-retroactive",
    "call-shadow-visible-unchanged",
)


def test_wired_matrix_reconciled_and_defaults_off():
    for field in WIRED_CALLER_FLAGS:
        flag = flag_for(field)
        assert flag.wired is True, field
        assert flag.default == "off"
        assert flag.allowed == ("off", "shadow")
        assert Settings.model_fields[field].default == "off"
        assert resolve_mode(field, "shadow", kill_switch=True) == "off"
        with pytest.raises(ValueError):
            resolve_mode(field, "on", kill_switch=False)
    staging = flag_for("ai_v2_product_import_staging")
    assert staging.wired is False  # server file intake, never a model tool
    assert staging.default == "off"
    for flag in V2_FLAGS:
        assert flag.default == "off", flag.settings_field
        assert Settings.model_fields[flag.settings_field].default == "off"


def test_prepare_tools_are_registered_names_and_no_import_tool():
    registry = build_default_registry()
    assert {tool.capability for tool in PREPARE_TOOLS} == {
        *L2_CAPABILITIES,
        "settings.set_single",
    }
    for tool in PREPARE_TOOLS:
        contract = registry.find(tool.capability)
        assert contract is not None, tool.capability
        assert "import" not in tool.name
    for capability in L2_CAPABILITIES:
        assert registry.find(capability).risk is RiskLevel.L2_DRAFT


def test_golden_capability_names_match_registered_or_future():
    golden = json.loads(
        (Path(__file__).parent / "agent_eval" / "golden_caller_card_v2.json").read_text()
    )
    registry = build_default_registry()
    named = {c["expect"].get("capability") for c in golden["cases"]} - {None}
    # Built capabilities: exact registered names, no rename was needed.
    assert {"purchase.plan_draft", "stock.adjustment_prepare", "import.session.start"} <= named
    for capability in named & {
        "purchase.plan_draft",
        "stock.adjustment_prepare",
        "import.session.start",
    }:
        assert registry.find(capability) is not None, capability
    # Future capabilities keep Phase-0 names and stay unregistered.
    future = named - {"purchase.plan_draft", "stock.adjustment_prepare", "import.session.start"}
    assert future == {"product.create", "product.plan_price_change", "refund.plan"}
    for capability in future:
        assert registry.find(capability) is None, capability
    # The unmet-live L2 card expectation is named, not hidden.
    l2_card = tuple(
        sorted(
            c["id"]
            for c in golden["cases"]
            if c["expect"].get("card_present") and c["expect"].get("capability") in L2_CAPABILITIES
        )
    )
    assert l2_card == L2_CARD_GOLDEN_CASES


def _l2_plan(capability: str):
    return build_plan(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        task_id=str(uuid.uuid4()),
        step_id="si_prepare",
        capability=capability,
        capability_version="1",
        workflow="assistant_prepare",
        workflow_version="1",
        scope={"branch_id": None},
        changes=(
            Change(
                entity="product",
                entity_id="p1",
                field="title",
                before="old",
                after="new",
            ),
        ),
        summary="prepared draft",
        read_set={"product_id": "p1"},
        risk=RiskLevel.L2_DRAFT,
        reversibility=Reversibility.REVERSIBLE,
        now=NOW,
    )


@pytest.mark.parametrize("capability", L2_CAPABILITIES)
async def test_l2_plan_cannot_park_or_be_approved_in_existing_runtime(capability):
    """Evidence for the residual: forcing L2 onto the approval runtime
    is refused at every layer, so integration does not force it."""
    plan = _l2_plan(capability)
    assert approval_kind_for(plan) is ApprovalKind.NONE
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "products:write",
    )
    await runtime.plans.put(plan)
    ctx = CallerContext(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"products:write", "purchasing:read", "inventory:write"}),
        channel="chat",
    )
    with pytest.raises(ApprovalRuntimeError, match="does not take an approval"):
        await runtime.request_approval(ctx, plan, now=NOW)
    # Nothing parked, nothing decided, plan untouched.
    assert await runtime.requests.for_plan(TENANT, plan.plan_id) is None
    stored = await runtime.plans.get(TENANT, plan.plan_id)
    assert stored.status.value == "prepared"


@pytest.mark.parametrize("capability", L2_CAPABILITIES)
def test_no_executor_handler_for_l2_capabilities(capability):
    assert default_executor_registry().get(capability) is None
    registry = CapabilityExecutorRegistry()
    assert registry.get(capability) is None
    with pytest.raises(ExecutorRefused):
        registry.register(type("E", (), {"capability": capability})())


def test_card_known_capabilities_cover_l2_plus_import():
    view = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "components"
        / "salesAssistant"
        / "approval"
        / "planApprovalView.js"
    ).read_text()
    block = view.split("KNOWN_CAPABILITIES", 1)[1].split("]);", 1)[0]
    for capability in (*L2_CAPABILITIES, "import.session.start"):
        assert f'"{capability}"' in block, capability
