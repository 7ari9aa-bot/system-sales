"""Cost quotas and cost-per-accepted-post for marketing activation.

Quotas are per tenant per day, enforced *before* a provider call by
reserving an estimate and settling with the real usage afterwards (the
ai budget pattern). A role whose price is unverified (cutout/OCR hosted
endpoints today) has unknown cost: it cannot reserve against a cost
ceiling, so it stays fail-closed until a price is recorded — unknown
is never treated as zero.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.modules.marketing.models.contracts import ModelRole, Usage
from app.modules.marketing.models.registry import spec_for


class QuotaRefused(RuntimeError):
    """Reservation would breach a call/cost quota, or cost is unknown."""


@dataclass(frozen=True)
class TenantQuota:
    """Daily ceilings for one store. Defaults mirror the model registry
    per-role quotas summed conservatively; a plan may tighten, and only
    an operator decision may widen."""

    max_calls_per_day: int = 200
    max_cost_usd_per_day: Decimal = Decimal("5")
    # Hard stop for a bakeoff/shadow run, independent of the daily quota.
    run_budget_usd: Decimal | None = None


@dataclass
class CostLedger:
    """In-memory ledger with the semantics a DB store must keep.

    Keyed by (tenant, day); reservations hold budget until settled or
    released, so concurrent workers cannot each spend the full quota.
    """

    quota: TenantQuota = field(default_factory=TenantQuota)
    _calls: dict[tuple[uuid.UUID, date], int] = field(default_factory=dict)
    _reserved_usd: dict[tuple[uuid.UUID, date], Decimal] = field(default_factory=dict)
    _settled_usd: dict[tuple[uuid.UUID, date], Decimal] = field(default_factory=dict)
    _accepted_posts: dict[uuid.UUID, int] = field(default_factory=dict)
    _run_spent_usd: Decimal = Decimal("0")

    def estimate(self, role: ModelRole, usage: Usage) -> Decimal | None:
        return spec_for(role).price.estimate(usage)

    def reserve(
        self, tenant_id: uuid.UUID, role: ModelRole, usage: Usage, *, day: date
    ) -> Decimal:
        """Reserve the estimated cost before the call. Returns it."""
        cost = self.estimate(role, usage)
        if cost is None:
            raise QuotaRefused(
                f"{role.value}: price unverified, cost unknown — fail-closed "
                "until a hosted endpoint + price are recorded"
            )
        key = (tenant_id, day)
        calls = self._calls.get(key, 0)
        if calls + usage.calls > self.quota.max_calls_per_day:
            raise QuotaRefused(f"daily call quota {self.quota.max_calls_per_day} reached")
        committed = self._reserved_usd.get(key, Decimal("0")) + self._settled_usd.get(
            key, Decimal("0")
        )
        if committed + cost > self.quota.max_cost_usd_per_day:
            raise QuotaRefused(
                f"daily cost quota ${self.quota.max_cost_usd_per_day} would be breached"
            )
        if (
            self.quota.run_budget_usd is not None
            and self._run_spent_usd + cost > self.quota.run_budget_usd
        ):
            raise QuotaRefused(f"run budget ${self.quota.run_budget_usd} would be breached")
        self._calls[key] = calls + usage.calls
        self._reserved_usd[key] = self._reserved_usd.get(key, Decimal("0")) + cost
        self._run_spent_usd += cost
        return cost

    def settle(
        self,
        tenant_id: uuid.UUID,
        reserved_usd: Decimal,
        actual_usd: Decimal,
        *,
        day: date,
        accepted_post: bool = False,
    ) -> None:
        key = (tenant_id, day)
        self._reserved_usd[key] = self._reserved_usd.get(key, Decimal("0")) - reserved_usd
        self._settled_usd[key] = self._settled_usd.get(key, Decimal("0")) + actual_usd
        self._run_spent_usd += actual_usd - reserved_usd
        if accepted_post:
            self._accepted_posts[tenant_id] = self._accepted_posts.get(tenant_id, 0) + 1

    def release(self, tenant_id: uuid.UUID, reserved_usd: Decimal, *, day: date) -> None:
        """The call never happened / failed before billing: give it back."""
        key = (tenant_id, day)
        self._reserved_usd[key] = self._reserved_usd.get(key, Decimal("0")) - reserved_usd
        self._run_spent_usd -= reserved_usd

    def cost_per_accepted_post(self, tenant_id: uuid.UUID) -> Decimal | None:
        accepted = self._accepted_posts.get(tenant_id, 0)
        if not accepted:
            return None
        settled = sum(
            (v for (t, _), v in self._settled_usd.items() if t == tenant_id),
            Decimal("0"),
        )
        return settled / accepted
