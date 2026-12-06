"""AI budget policy + model gating routes (Settings Phase 5, G8).

The owner-facing cost surface for the agent section:

* ``GET/PUT /ai/budget/policy`` — the monthly spend cap on the tenant's
  ``ai_budget_policies`` row (created on first PUT), plus the live month/day
  spend against it. Reads and writes are billing-gated (owner +
  billing_manager), like the billing section — the caps are money, not
  settings an admin or manager may rewrite.
* ``GET/PUT /ai/budget/models`` — per-model gating on
  ``ai_provider_policies.allowed_models``. Enabling gating with no explicit
  list seeds the cheap aliases only; the expensive ones (strong, omni) stay
  OFF until the owner opts in. The §43 gateway check enforces the list on
  the real send path — this endpoint only writes it.

Routers parse + authorise and call the service; they never write rows.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.ai.budget_settings import (
    get_budget_policy_view,
    list_model_gating,
    update_budget_policy,
    update_model_gating,
)
from app.modules.ai.routers._deps import BillingReadCtx, BillingWriteCtx
from app.modules.ai.schemas import (
    BudgetPolicyOut,
    BudgetPolicyUpdate,
    ModelGatingOut,
    ModelGatingUpdate,
)

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/budget/policy", response_model=BudgetPolicyOut)
async def get_budget_policy(ctx: BillingReadCtx):
    return await get_budget_policy_view(ctx.session, ctx.tenant_id)


@router.put("/budget/policy", response_model=BudgetPolicyOut)
async def put_budget_policy(body: BudgetPolicyUpdate, ctx: BillingWriteCtx):
    return await update_budget_policy(
        ctx.session, ctx.tenant_id, **body.model_dump(exclude_unset=True)
    )


@router.get("/budget/models", response_model=ModelGatingOut)
async def get_model_gating(ctx: BillingReadCtx):
    return await list_model_gating(ctx.session, ctx.tenant_id)


@router.put("/budget/models", response_model=ModelGatingOut)
async def put_model_gating(body: ModelGatingUpdate, ctx: BillingWriteCtx):
    return await update_model_gating(
        ctx.session,
        ctx.tenant_id,
        gating_enabled=body.gating_enabled,
        allowed_aliases=body.allowed_aliases,
    )
