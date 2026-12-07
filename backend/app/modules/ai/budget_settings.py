"""Owner-facing AI budget policy + model gating (Settings Phase 5, G8).

The budget-policy TABLE (``ai_budget_policies``) existed with a full
reserve/settle enforcement engine behind it (``budget.py``) but NO endpoint:
the owner could neither see nor change the monthly cap. The per-model
allow-list (``ai_provider_policies.allowed_models``) was likewise enforced by
the §43 gateway check but had no owner surface.

This module is the owner surface for both, following the Notion AI pattern
(Controls / Credits / Usage, expensive models off by default) with GitHub's
separation of who-pays from who-uses: the caps live on the tenant (who pays),
the usage read is per-agent (who uses).

Design decisions, each pinned by a test:

* **No new table.** The monthly tenant policy row and the provider-policy rows
  already exist; this module upserts them. No migration.
* **Fail-closed default, unchanged.** A tenant with no policy row still gets
  the deployment default cap (``budget._default_cap``), never "unlimited".
* **Expensive models off by default — at opt-in time.** The aliases the
  platform runs are ``fast``/``cheap``/``embedding``/``fallback`` (cheap)
  and ``strong`` (the sales assistant's reasoning model) / ``omni`` (the
  voice model). Gating is fail-open while the owner never touches it (house
  default, and the assistant/voice must keep working for a fresh tenant).
  The moment the owner ENABLES gating with no explicit list, the server seeds
  the allow-list with the cheap aliases only — strong/omni stay OFF until
  the owner opts in. The gateway's existing §43 check then refuses them.
* **Cap raise clears a hard stop; cap lower never does.** The durable
  ``hard_stopped_at`` is stamped by enforcement; the owner resuming service
  by raising the cap above current spend clears it WITHOUT stamping a lift
  period — a fresh breach of the NEW cap must be able to stop again (unlike
  ``lift_hard_stop``, which honours a renewal for the rest of the period).
* **The service never commits** — the caller owns the transaction; flush only.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.ai import budget as budget_module
from app.modules.ai.models import Agent, AIProviderPolicy, AIUsage, BudgetPolicy

#: Aliases whose model is expensive (reasoning / multimodal). The sales
#: assistant analyses on ``strong``; voice replies on ``omni`` — gating
#: either off has a visible product consequence the UI must name.
EXPENSIVE_ALIASES: frozenset[str] = frozenset({"strong", "omni"})

#: Aliases whose model is cheap. Seeded into the allow-list when the owner
#: enables gating without choosing (see module docstring).
CHEAP_ALIASES: frozenset[str] = frozenset({"fast", "cheap", "embedding", "fallback"})

_ON_EXCEED_MODES: frozenset[str] = frozenset({"block", "warn", "fallback"})

_POLICY_FIELDS: frozenset[str] = frozenset(
    {"hard_cap", "soft_cap", "warning_threshold", "on_exceed", "fallback_alias"}
)


def _month_start() -> datetime:
    return datetime.now(UTC).date().replace(day=1)


def _as_decimal(value: Any, field: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise ValidationError(f"invalid {field}: {value!r}", details={"field": field}) from exc


async def _tenant_policy(session: AsyncSession, tenant_id: uuid.UUID) -> BudgetPolicy | None:
    return (
        await session.execute(
            select(BudgetPolicy).where(
                BudgetPolicy.tenant_id == tenant_id,
                BudgetPolicy.period == "monthly",
                BudgetPolicy.agent_id.is_(None),
            )
        )
    ).scalar_one_or_none()


async def _provider_rows(session: AsyncSession, tenant_id: uuid.UUID) -> list[AIProviderPolicy]:
    return list(
        (
            await session.execute(
                select(AIProviderPolicy)
                .where(AIProviderPolicy.tenant_id == tenant_id)
                .order_by(AIProviderPolicy.provider.asc())
            )
        )
        .scalars()
        .all()
    )


async def _provider_row(
    session: AsyncSession, tenant_id: uuid.UUID, provider: str
) -> AIProviderPolicy:
    row = (
        await session.execute(
            select(AIProviderPolicy).where(
                AIProviderPolicy.tenant_id == tenant_id,
                AIProviderPolicy.provider == provider,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = AIProviderPolicy(tenant_id=tenant_id, provider=provider)
        session.add(row)
    return row


async def _month_spend_by_agent(
    session: AsyncSession, tenant_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Month-to-date ai_usage cost per bucket, with agent names resolved."""
    month_start = _month_start()
    rows = (
        await session.execute(
            select(
                AIUsage.agent_id,
                func.coalesce(func.sum(AIUsage.cost), 0),
            )
            .where(
                AIUsage.tenant_id == tenant_id,
                AIUsage.period_date >= month_start,
            )
            .group_by(AIUsage.agent_id)
            .order_by(func.sum(AIUsage.cost).desc())
        )
    ).all()
    agent_ids = [agent_id for agent_id, _ in rows if agent_id is not None]
    names: dict[uuid.UUID, str] = {}
    if agent_ids:
        names = {
            row.id: row.name
            for row in (await session.execute(select(Agent).where(Agent.id.in_(agent_ids))))
            .scalars()
            .all()
        }
    out: list[dict[str, Any]] = []
    for agent_id, cost in rows:
        out.append(
            {
                "agent_id": str(agent_id) if agent_id is not None else None,
                "name": names.get(agent_id, "platform") if agent_id is not None else "platform",
                "cost": Decimal(cost or 0),
            }
        )
    return out


async def get_budget_policy_view(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    """The tenant's monthly budget policy + live spend, in one read.

    No policy row reads as the deployment default (never "unlimited"); the
    ``cap_source`` says which, so the UI can label a default cap as such
    instead of presenting it as the owner's choice.
    """
    policy = await _tenant_policy(session, tenant_id)
    if policy is not None:
        cap = Decimal(policy.hard_cap)
        on_exceed = policy.on_exceed
        cap_source = "tenant_policy"
    else:
        cap = budget_module._default_cap()
        on_exceed = "block"
        cap_source = "default"
    month_spend = await budget_module._month_spend(session, tenant_id)
    day_spend = await budget_module._day_spend(session, tenant_id)
    ratio = float(month_spend / cap * 100) if cap > 0 else 0.0
    soft_cap = (
        Decimal(policy.soft_cap) if policy is not None and policy.soft_cap is not None else None
    )
    return {
        "hard_cap": cap,
        "soft_cap": soft_cap,
        "warning_threshold": policy.warning_threshold if policy is not None else 80,
        "on_exceed": on_exceed,
        "fallback_alias": policy.fallback_alias if policy is not None else None,
        "cap_source": cap_source,
        "month_spend": month_spend,
        "day_spend": day_spend,
        "ratio_percent": ratio,
        "hard_stopped": bool(policy is not None and policy.hard_stopped_at is not None),
        "agents": await _month_spend_by_agent(session, tenant_id),
    }


async def update_budget_policy(
    session: AsyncSession, tenant_id: uuid.UUID, **fields: Any
) -> dict[str, Any]:
    """Upsert the tenant's monthly budget policy (partial update).

    Only the keys passed are changed; anything else keeps its stored value
    (or the default when no row exists yet). Validation runs against the
    EFFECTIVE pair — a soft cap sent alone is checked against the stored hard
    cap, not against nothing.

    Raises the hard stop when the new hard cap exceeds current month spend:
    the owner just raised the ceiling, so service resumes. A lower cap never
    clears a stop — the stop is enforcement's state, not the owner's edit.
    """
    unknown = set(fields) - _POLICY_FIELDS
    if unknown:
        raise ValidationError(
            f"unknown budget policy fields: {sorted(unknown)}",
            details={"fields": sorted(unknown)},
        )
    policy = await _tenant_policy(session, tenant_id)
    effective_hard = (
        Decimal(policy.hard_cap) if policy is not None else budget_module._default_cap()
    )
    effective_soft = policy.soft_cap if policy is not None else None
    effective_threshold = policy.warning_threshold if policy is not None else 80
    effective_on_exceed = policy.on_exceed if policy is not None else "block"
    effective_fallback = policy.fallback_alias if policy is not None else None

    if "hard_cap" in fields:
        hard_cap = fields["hard_cap"]
        if hard_cap is None:
            raise ValidationError("hard_cap is required", details={"field": "hard_cap"})
        hard_cap = _as_decimal(hard_cap, "hard_cap")
        if hard_cap < 0:
            raise ValidationError("hard_cap must be >= 0", details={"field": "hard_cap"})
        effective_hard = hard_cap
    if "soft_cap" in fields:
        soft_cap = fields["soft_cap"]
        if soft_cap is None:
            effective_soft = None
        else:
            soft_cap = _as_decimal(soft_cap, "soft_cap")
            if soft_cap < 0:
                raise ValidationError("soft_cap must be >= 0", details={"field": "soft_cap"})
            if soft_cap > effective_hard:
                raise ValidationError(
                    "soft_cap must not exceed hard_cap",
                    details={"soft_cap": str(soft_cap), "hard_cap": str(effective_hard)},
                )
            effective_soft = soft_cap
    elif effective_soft is not None and Decimal(effective_soft) > effective_hard:
        # The hard cap moved under a stored soft cap — the pair must stay
        # consistent, and silently keeping soft > hard would warn past the
        # ceiling it is meant to precede.
        raise ValidationError(
            "soft_cap must not exceed hard_cap",
            details={"soft_cap": str(effective_soft), "hard_cap": str(effective_hard)},
        )
    if "warning_threshold" in fields:
        threshold = fields["warning_threshold"]
        if threshold is None or not isinstance(threshold, int) or isinstance(threshold, bool):
            raise ValidationError(
                "warning_threshold must be an integer percent",
                details={"field": "warning_threshold"},
            )
        if not 0 <= threshold <= 100:
            raise ValidationError(
                "warning_threshold must be between 0 and 100",
                details={"field": "warning_threshold"},
            )
        effective_threshold = threshold
    if "on_exceed" in fields:
        on_exceed = fields["on_exceed"]
        if on_exceed not in _ON_EXCEED_MODES:
            raise ValidationError(
                f"invalid on_exceed: {on_exceed!r}",
                details={"allowed": sorted(_ON_EXCEED_MODES)},
            )
        effective_on_exceed = on_exceed
    if "fallback_alias" in fields:
        from app.modules.ai.gateway import ALIASES

        fallback_alias = fields["fallback_alias"]
        if fallback_alias is not None and fallback_alias not in ALIASES:
            raise ValidationError(
                f"unknown model alias: {fallback_alias!r}",
                details={"allowed": sorted(ALIASES)},
            )
        effective_fallback = fallback_alias

    if policy is None:
        policy = BudgetPolicy(
            tenant_id=tenant_id,
            scope="tenant",
            period="monthly",
            agent_id=None,
        )
        session.add(policy)
    policy.hard_cap = effective_hard
    policy.soft_cap = effective_soft
    policy.warning_threshold = effective_threshold
    policy.on_exceed = effective_on_exceed
    policy.fallback_alias = effective_fallback
    await session.flush()

    # The owner raised the ceiling past what the tenant already spent: the
    # hard stop (if one was stamped) lifts. No lift period is stamped — a
    # fresh breach of the NEW cap must be able to stop again in this month.
    if policy.hard_stopped_at is not None:
        month_spend = await budget_module._month_spend(session, tenant_id)
        if effective_hard > month_spend:
            policy.hard_stopped_at = None
            await session.flush()
    return await get_budget_policy_view(session, tenant_id)


# ---------------------------------------------------------------------------
# Model gating
# ---------------------------------------------------------------------------


async def _resolve_aliases(
    session: AsyncSession, tenant_id: uuid.UUID
) -> dict[str, dict[str, Any] | None]:
    """Alias -> resolved {provider, model}, or None when unconfigured.

    Resolution is per-alias and failure-tolerant: one unconfigured alias must
    not hide the rest of the list from the owner.
    """
    from app.modules.ai.gateway import ALIASES, resolve_model_config

    resolved: dict[str, dict[str, Any] | None] = {}
    for alias in sorted(ALIASES):
        try:
            resolved[alias] = await resolve_model_config(session, tenant_id, alias)
        except ValidationError:
            resolved[alias] = None
    return resolved


def _allowed_state(
    config: dict[str, Any] | None, policies: dict[str, AIProviderPolicy]
) -> tuple[bool | None, str, str | None]:
    """(allowed, reason, provider_status) for one resolved alias.

    * no policy row  -> allowed by the fail-open house default (``no_policy``);
    * provider denied -> denied, whatever the list says (``provider_denied``);
    * non-empty list without the model -> denied (``not_listed``);
    * listed / empty list -> allowed (``listed`` / ``any``).
    """
    if config is None:
        return None, "unconfigured", None
    row = policies.get(config["provider"])
    if row is None:
        return True, "no_policy", None
    if row.status == "denied":
        return False, "provider_denied", row.status
    allowed_models = list(row.allowed_models or [])
    if allowed_models and config["model"] not in allowed_models:
        return False, "not_listed", row.status
    return True, ("listed" if allowed_models else "any"), row.status


async def list_model_gating(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    """Every model alias the tenant can run, with tier + allowed state.

    ``gating_enabled`` is True when any provider row carries a non-empty
    allow-list — the state the gateway actually enforces. ``providers`` lists
    every provider-policy row, including ones no known alias maps to
    (``managed: false``), so a row the UI cannot show as an alias is never
    silently hidden from the owner.
    """
    policies = {row.provider: row for row in await _provider_rows(session, tenant_id)}
    resolved = await _resolve_aliases(session, tenant_id)
    models: list[dict[str, Any]] = []
    managed_providers: set[str] = set()
    for alias, config in resolved.items():
        allowed, reason, provider_status = _allowed_state(config, policies)
        if config is not None:
            managed_providers.add(config["provider"])
        models.append(
            {
                "alias": alias,
                "tier": "expensive" if alias in EXPENSIVE_ALIASES else "cheap",
                "provider": config["provider"] if config is not None else None,
                "model": config["model"] if config is not None else None,
                "configured": config is not None,
                "allowed": allowed,
                "allowed_reason": reason,
                "provider_status": provider_status,
            }
        )
    return {
        "gating_enabled": any(bool(row.allowed_models) for row in policies.values()),
        "models": models,
        "providers": [
            {
                "provider": row.provider,
                "status": row.status,
                "allowed_models": sorted(row.allowed_models or []),
                "managed": row.provider in managed_providers,
            }
            for row in policies.values()
        ],
    }


async def update_model_gating(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    gating_enabled: bool,
    allowed_aliases: list[str] | None = None,
) -> dict[str, Any]:
    """Write the per-model allow-list, then return the effective view.

    * ``gating_enabled=False`` clears every provider allow-list (empty =
      "any model", the §43 fail-open) and returns to ungated.
    * ``gating_enabled=True`` with no list seeds the CHEAP aliases only —
      expensive models stay OFF until the owner opts in (Notion pattern).
    * An explicit list is stored exactly as given, mapped alias -> model per
      provider. A provider's ``status`` and every other field are untouched:
      this endpoint gates models, it does not re-decide provider trust.
    """
    from app.modules.ai.gateway import ALIASES

    if allowed_aliases is not None:
        unknown = sorted(set(allowed_aliases) - set(ALIASES))
        if unknown:
            raise ValidationError(
                f"unknown model aliases: {unknown}",
                details={"allowed": sorted(ALIASES)},
            )
    if not gating_enabled:
        for row in await _provider_rows(session, tenant_id):
            row.allowed_models = []
        await session.flush()
        return await list_model_gating(session, tenant_id)

    wanted = set(allowed_aliases) if allowed_aliases is not None else set(CHEAP_ALIASES)
    resolved = await _resolve_aliases(session, tenant_id)
    by_provider: dict[str, set[str]] = {}
    for alias in wanted:
        config = resolved.get(alias)
        if config is None:
            continue  # unconfigured alias: no model exists to gate.
        by_provider.setdefault(config["provider"], set()).add(config["model"])
    for provider, models in by_provider.items():
        row = await _provider_row(session, tenant_id, provider)
        row.allowed_models = sorted(models)
    await session.flush()
    return await list_model_gating(session, tenant_id)
