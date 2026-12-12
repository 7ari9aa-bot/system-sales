"""Catalog facts — the only source of prices, availability, and offers.

The compiler never trusts a number that arrived inside a spec or copy. It
asks a ``FactsProvider`` (the catalog, in production) for a snapshot at
compile time — late binding — and fingerprints exactly what it used, so an
approval can later prove which price was on the asset.

Each fact carries when it was fetched; staleness is judged against the
binding's ``max_age_seconds`` and handled by the binding's policy
(block / hold_and_ask / refresh). Refresh means asking the provider again,
once, and re-evaluating honestly — never reusing the stale value quietly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from .canonical import hash_canonical
from .spec import FactBinding, FactPolicy, decimal_str


@dataclass(frozen=True)
class FactValue:
    fact_key: str
    value: str | int | Decimal | None  # None = catalog has no such fact
    fetched_at: datetime
    source_ref: str  # e.g. "product_variants:<id>" — where the truth lives


@dataclass(frozen=True)
class FactsSnapshot:
    tenant_id: str
    product_id: str | None
    values: dict[str, FactValue]

    def fingerprint(self) -> str:
        """Hash of the fact values actually used (not fetch times: the same
        price fetched twice is the same fact for approval purposes)."""
        return hash_canonical(
            {
                "tenant_id": self.tenant_id,
                "product_id": self.product_id,
                "values": {
                    key: _value_str(fv.value) for key, fv in sorted(self.values.items())
                },
            }
        )


def _value_str(value: str | int | Decimal | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return decimal_str(value)
    return str(value)


class FactsProvider(Protocol):
    """Implemented over the real catalog; faked in tests with fixed data."""

    def fetch(
        self, *, tenant_id: str, product_id: str | None, fact_keys: tuple[str, ...]
    ) -> FactsSnapshot: ...


class FactsBlocked(Exception):
    """A fact policy refused compilation. Carries the offending keys."""

    def __init__(self, reason: str, fact_keys: tuple[str, ...]):
        super().__init__(reason)
        self.reason = reason
        self.fact_keys = fact_keys


class FactsHoldAndAsk(Exception):
    """Policy says: stop and ask the owner instead of guessing."""

    def __init__(self, fact_keys: tuple[str, ...], detail: str):
        super().__init__(detail)
        self.fact_keys = fact_keys
        self.detail = detail


def resolve_facts(
    *,
    provider: FactsProvider,
    tenant_id: str,
    product_id: str | None,
    bindings: tuple[FactBinding, ...],
    now: datetime,
) -> FactsSnapshot:
    """Fetch once, apply policies, refresh at most once per REFRESH binding."""
    keys = tuple(sorted({b.fact_key for b in bindings}))
    snapshot = provider.fetch(tenant_id=tenant_id, product_id=product_id, fact_keys=keys)
    problems = _problems(snapshot, bindings, now)
    if not problems:
        return snapshot
    refresh_keys = tuple(
        key for key, binding in problems.items() if binding.policy is FactPolicy.REFRESH
    )
    if refresh_keys:
        refreshed = provider.fetch(
            tenant_id=tenant_id, product_id=product_id, fact_keys=refresh_keys
        )
        merged = dict(snapshot.values)
        merged.update(refreshed.values)
        snapshot = FactsSnapshot(
            tenant_id=snapshot.tenant_id, product_id=snapshot.product_id, values=merged
        )
        problems = _problems(snapshot, bindings, now)
        # A refresh that still returns stale/missing data is a hard block:
        # the catalog could not produce the truth, so we do not publish.
        still = tuple(
            key for key, b in problems.items() if b.policy is FactPolicy.REFRESH
        )
        if still:
            raise FactsBlocked(
                f"facts still missing/stale after refresh: {', '.join(still)}", still
            )
    hold = tuple(
        key for key, b in problems.items() if b.policy is FactPolicy.HOLD_AND_ASK
    )
    if hold:
        raise FactsHoldAndAsk(
            hold, f"owner decision needed for facts: {', '.join(hold)}"
        )
    block = tuple(key for key, b in problems.items() if b.policy is FactPolicy.BLOCK)
    if block:
        raise FactsBlocked(f"facts missing/stale (block policy): {', '.join(block)}", block)
    return snapshot


def _problems(
    snapshot: FactsSnapshot, bindings: tuple[FactBinding, ...], now: datetime
) -> dict[str, FactBinding]:
    problems: dict[str, FactBinding] = {}
    for binding in bindings:
        fv = snapshot.values.get(binding.fact_key)
        if fv is None or fv.value is None:
            # discount_percent is derived by the compiler; absence here is
            # fine when price/compare-at are present.
            if binding.fact_key == "discount_percent":
                continue
            problems[binding.fact_key] = binding
            continue
        age = (now - fv.fetched_at).total_seconds()
        if age > binding.max_age_seconds:
            problems[binding.fact_key] = binding
    return problems
