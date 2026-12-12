"""Automatic marketing opportunities from catalog events.

The batching consumer answers "a burst happened"; this module answers
"what, if anything, is worth marketing because of it" — and, just as
importantly, "which existing approvals did this burst just kill".

Coalescing rules (per product, over one debounced batch):
- Net effect wins. Price 500->450->480 is one price_drop to 480, not
  two initiatives; stock out-then-in is back_in_stock; created-then-
  archived in one import is nothing to market at all.
- Suppression is explicit, never silent: out_of_stock / archived /
  offer_ended produce a suppressed record with the reason, and they
  invalidate affected approvals (below) instead of becoming posts.
- A price INCREASE alone is not an opportunity. It still invalidates
  approvals that claim the old price.
- Readiness gates selection, not existence: a blocked opportunity
  (no assessed image, draft product, no price) stays in the
  inventory with its blockers so the merchant can fix the cause.
- Weekly cap: ready opportunities are selected by priority up to the
  cap; the rest are deferred inventory, deduped against what was
  already selected this week. A 200-product import cannot flood the
  week, and nothing is dropped without a record.

Approval invalidation: price change, stock-out, archive, or offer
end for a product drops every approval that claims its old facts —
studio specs go back to in_review with an ``invalidated`` decision
row, plan items block, and scheduled publish records are cancelled
through the Publish Gate (the one gate; never a direct status flip
behind its back). The gate's own pre-publish re-check remains the
last line of defence; this is the early, merchant-visible one.

Pure classification/planning at the top (no I/O, unit-testable);
the DB invalidation service is at the bottom.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

# Priority: higher markets first when the weekly cap bites.
PRIORITY = {
    "offer_started": 90,
    "price_drop": 80,
    "back_in_stock": 70,
    "new_product": 60,
    "product_activated": 55,
    "seasonal_product": 50,
    "media_added": 40,
    "product_updated": 30,
    "low_stock": 20,
}

SUPPRESSING_KINDS = ("out_of_stock", "product_archived", "offer_ended", "price_increase")

DEFAULT_WEEKLY_CAP = 7
DEFAULT_LOW_STOCK_THRESHOLD = 5


@dataclass(frozen=True)
class Opportunity:
    kind: str
    product_id: str | None
    offer_id: str | None = None
    priority: int = 0
    status: str = "ready"  # ready | blocked | suppressed | deferred
    reasons: tuple[str, ...] = ()  # blockers / suppression reasons
    evidence: dict = field(default_factory=dict)

    @property
    def dedupe_key(self) -> tuple[str, str]:
        return (self.kind, self.product_id or self.offer_id or "")

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "product_id": self.product_id,
            "offer_id": self.offer_id,
            "priority": self.priority,
            "status": self.status,
            "reasons": list(self.reasons),
            "evidence": self.evidence,
        }


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def classify_batch(
    events: list[dict],
    *,
    low_stock_threshold: int = DEFAULT_LOW_STOCK_THRESHOLD,
) -> list[Opportunity]:
    """Coalesce one batch's events into opportunities + suppressions.

    ``events`` are ``{event_type, payload, occurred_at}`` dicts in
    arrival order (the consumer's batch_events evidence).
    """
    per_product: dict[str, dict] = {}
    offers: dict[str, dict] = {}

    def bucket(product_id: str) -> dict:
        return per_product.setdefault(
            product_id,
            {
                "created": False,
                "activated": False,
                "archived": False,
                "updated_fields": set(),
                "season": None,
                "media": 0,
                "price_first_old": None,
                "price_last_new": None,
                "stock_first": None,
                "stock_last": None,
                "event_count": 0,
            },
        )

    for event in events:
        payload = event.get("payload") or {}
        event_type = event.get("event_type") or ""
        product_id = payload.get("product_id")
        if event_type in ("offers.started", "offers.ended"):
            offer_id = str(payload.get("discount_rule_id") or "")
            if offer_id:
                offers[offer_id] = {
                    "live": event_type == "offers.started",
                    "target_id": payload.get("target_id"),
                    "name": payload.get("name"),
                    "ends_on": payload.get("ends_on"),
                }
            continue
        if not product_id:
            continue
        state = bucket(str(product_id))
        state["event_count"] += 1
        if event_type == "catalog.product.created":
            state["created"] = True
            state["season"] = payload.get("season") or state["season"]
            if payload.get("status") == "archived":
                state["archived"] = True
        elif event_type == "catalog.product.updated":
            changed = payload.get("changed_fields") or []
            state["updated_fields"].update(changed)
            status = payload.get("status")
            if status == "archived":
                state["archived"] = True
            elif status == "active" and payload.get("previous_status") in (
                "draft",
                "archived",
            ):
                state["activated"] = True
                state["archived"] = False
            if "season" in changed:
                state["season"] = payload.get("season") or state["season"] or "season"
        elif event_type == "catalog.product.media_added":
            state["media"] += 1
        elif event_type == "pricing.price_changed":
            old, new = _decimal(payload.get("old_price")), _decimal(payload.get("new_price"))
            if state["price_first_old"] is None and old is not None:
                state["price_first_old"] = old
            if new is not None:
                state["price_last_new"] = new
        elif event_type == "inventory.stock_changed":
            balance = payload.get("balance_after")
            if isinstance(balance, int | float) and not isinstance(balance, bool):
                if state["stock_first"] is None:
                    # balance_before = balance_after - signed quantity
                    quantity = payload.get("quantity")
                    direction = payload.get("direction")
                    if isinstance(quantity, int | float) and direction in ("in", "out"):
                        signed = quantity if direction == "in" else -quantity
                        state["stock_first"] = balance - signed
                    else:
                        state["stock_first"] = balance
                state["stock_last"] = balance

    opportunities: list[Opportunity] = []
    for product_id, state in per_product.items():
        evidence = {"event_count": state["event_count"]}
        if state["archived"]:
            opportunities.append(
                Opportunity(
                    kind="product_archived",
                    product_id=product_id,
                    status="suppressed",
                    reasons=("product_archived",),
                    evidence=evidence,
                )
            )
            continue
        stock_last, stock_first = state["stock_last"], state["stock_first"]
        if stock_last is not None and stock_last <= 0:
            opportunities.append(
                Opportunity(
                    kind="out_of_stock",
                    product_id=product_id,
                    status="suppressed",
                    reasons=("out_of_stock",),
                    evidence={**evidence, "balance_after": stock_last},
                )
            )
            continue
        kinds: list[tuple[str, dict]] = []
        old, new = state["price_first_old"], state["price_last_new"]
        if old is not None and new is not None and new != old:
            if new < old:
                pct = int(((old - new) / old * 100).to_integral_value()) if old > 0 else 0
                kinds.append(
                    (
                        "price_drop",
                        {"old_price": str(old), "new_price": str(new), "drop_percent": pct},
                    )
                )
            else:
                opportunities.append(
                    Opportunity(
                        kind="price_increase",
                        product_id=product_id,
                        status="suppressed",
                        reasons=("price_increase_not_marketable",),
                        evidence={**evidence, "old_price": str(old), "new_price": str(new)},
                    )
                )
        if stock_first is not None and stock_last is not None:
            if stock_first <= 0 < stock_last and not state["created"]:
                # Initial stocking of a just-created product is not a
                # restock; new_product already carries that signal.
                kinds.append(("back_in_stock", {"balance_after": stock_last}))
            elif 0 < stock_last <= low_stock_threshold:
                kinds.append(("low_stock", {"balance_after": stock_last}))
        if state["created"]:
            kinds.append(("new_product", {}))
        if state["activated"]:
            kinds.append(("product_activated", {}))
        if state["season"]:
            kinds.append(("seasonal_product", {"season": state["season"]}))
        if state["media"]:
            kinds.append(("media_added", {"images_added": state["media"]}))
        if state["updated_fields"] - {"status", "season"} and not kinds:
            kinds.append(
                ("product_updated", {"changed_fields": sorted(state["updated_fields"])})
            )
        if not kinds:
            continue
        # One opportunity per product per batch: the strongest signal
        # carries the rest as evidence, so an import that creates,
        # prices, stocks and photographs a product is ONE initiative.
        kinds.sort(key=lambda item: PRIORITY.get(item[0], 0), reverse=True)
        top_kind, top_evidence = kinds[0]
        opportunities.append(
            Opportunity(
                kind=top_kind,
                product_id=product_id,
                priority=PRIORITY.get(top_kind, 0),
                evidence={
                    **evidence,
                    **top_evidence,
                    "also": [kind for kind, _ in kinds[1:]],
                },
            )
        )

    for offer_id, offer in offers.items():
        if offer["live"]:
            opportunities.append(
                Opportunity(
                    kind="offer_started",
                    product_id=str(offer["target_id"]) if offer["target_id"] else None,
                    offer_id=offer_id,
                    priority=PRIORITY["offer_started"],
                    evidence={"name": offer["name"], "ends_on": offer["ends_on"]},
                )
            )
        else:
            opportunities.append(
                Opportunity(
                    kind="offer_ended",
                    product_id=str(offer["target_id"]) if offer["target_id"] else None,
                    offer_id=offer_id,
                    status="suppressed",
                    reasons=("offer_ended",),
                    evidence={"name": offer["name"]},
                )
            )
    opportunities.sort(key=lambda opp: (-opp.priority, opp.kind, opp.product_id or ""))
    return opportunities


def apply_readiness(
    opportunities: list[Opportunity],
    readiness: dict[str, tuple[bool, tuple[str, ...]]],
) -> list[Opportunity]:
    """Attach readiness verdicts: ready, or blocked with named reasons.

    Unknown readiness is blocked, never assumed ready — marketing on
    unverified product data is the failure this gate exists to stop.
    Suppressed opportunities pass through untouched.
    """
    out: list[Opportunity] = []
    for opp in opportunities:
        if opp.status == "suppressed" or opp.product_id is None:
            out.append(opp)
            continue
        verdict = readiness.get(opp.product_id)
        if verdict is None:
            out.append(
                Opportunity(
                    **{
                        **opp.__dict__,
                        "status": "blocked",
                        "reasons": ("readiness_unknown",),
                    }
                )
            )
        elif verdict[0]:
            out.append(opp)
        else:
            out.append(
                Opportunity(
                    **{**opp.__dict__, "status": "blocked", "reasons": tuple(verdict[1])}
                )
            )
    return out


def plan_weekly_selection(
    opportunities: list[Opportunity],
    *,
    already_selected_this_week: int = 0,
    weekly_cap: int = DEFAULT_WEEKLY_CAP,
    seen_keys: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[list[Opportunity], list[Opportunity]]:
    """Split into (selected, inventory) under the weekly cap.

    Only ready opportunities consume cap. Blocked/suppressed/already-
    seen-this-week and over-cap ready ones stay in inventory with
    their status/reason — deferred, never silently dropped.
    """
    remaining = max(0, weekly_cap - already_selected_this_week)
    selected: list[Opportunity] = []
    inventory: list[Opportunity] = []
    for opp in opportunities:
        if opp.status != "ready":
            inventory.append(opp)
        elif opp.dedupe_key in seen_keys:
            inventory.append(
                Opportunity(
                    **{**opp.__dict__, "status": "deferred", "reasons": ("already_this_week",)}
                )
            )
        elif len(selected) < remaining:
            selected.append(opp)
        else:
            inventory.append(
                Opportunity(
                    **{**opp.__dict__, "status": "deferred", "reasons": ("weekly_cap",)}
                )
            )
    return selected, inventory


def invalidation_signals(opportunities: list[Opportunity]) -> dict[str, tuple[str, ...]]:
    """product_id -> reasons its approvals must drop, from a batch."""
    signals: dict[str, set[str]] = {}
    for opp in opportunities:
        if not opp.product_id:
            continue
        reasons = signals.setdefault(opp.product_id, set())
        if opp.kind in ("out_of_stock", "product_archived"):
            reasons.add(opp.kind)
        elif opp.kind in ("price_drop", "price_increase"):
            reasons.add("price_changed")
        elif opp.kind == "offer_ended":
            reasons.add("offer_ended")
        elif opp.kind == "offer_started":
            reasons.add("offer_changed")
    return {pid: tuple(sorted(r)) for pid, r in signals.items() if r}


# ---------------------------------------------------------------- DB --
async def invalidate_affected_approvals(
    session,
    *,
    tenant_id: uuid.UUID,
    signals: dict[str, tuple[str, ...]],
    now: datetime | None = None,
    gate=None,
) -> dict:
    """Drop approvals whose claimed facts this batch just changed.

    Studio specs (approved) -> in_review via an ``invalidated``
    decision row; plan items (planned/approved) -> blocked with the
    reason as note; scheduled/blocked publish records -> cancelled
    THROUGH the gate. Returns counts per surface. Flush-only.
    """
    from sqlalchemy import select

    from app.modules.marketing.studio.models import MarketingStudioSpec
    from app.modules.marketing.studio.store import StudioStore
    from app.modules.marketing.workspace_models import MarketingPlanItem

    now = now or datetime.now(UTC)
    result = {"specs_invalidated": 0, "plan_items_blocked": 0, "publishes_cancelled": 0}
    if not signals:
        return result
    store = StudioStore(session)
    specs = list(
        (
            await session.execute(
                select(MarketingStudioSpec).where(
                    MarketingStudioSpec.tenant_id == tenant_id,
                    MarketingStudioSpec.product_id.in_(list(signals)),
                    MarketingStudioSpec.status == "approved",
                )
            )
        )
        .scalars()
        .all()
    )
    for row in specs:
        await store.record_decision(
            tenant_id=tenant_id,
            row=row,
            decision="invalidated",
            decided_by="system:catalog-events",
            decided_at=now,
            reason=",".join(signals.get(row.product_id or "", ())),
        )
        result["specs_invalidated"] += 1
    items = list(
        (
            await session.execute(
                select(MarketingPlanItem).where(
                    MarketingPlanItem.tenant_id == tenant_id,
                    MarketingPlanItem.product_id.in_(list(signals)),
                    MarketingPlanItem.status.in_(("planned", "approved")),
                )
            )
        )
        .scalars()
        .all()
    )
    for item in items:
        # Only hard stops block a plan item; a price change re-opens
        # the spec approval but the plan slot itself can stay.
        reasons = signals.get(item.product_id or "", ())
        if {"out_of_stock", "product_archived"} & set(reasons):
            item.status = "blocked"
            item.note = ",".join(reasons)
            result["plan_items_blocked"] += 1
    await session.flush()

    # Publish records: cancel through the one gate, never directly.
    from app.modules.marketing.publishing.models import MarketingPublishRecord

    records = list(
        (
            await session.execute(
                select(MarketingPublishRecord).where(
                    MarketingPublishRecord.tenant_id == tenant_id,
                    MarketingPublishRecord.status.in_(("scheduled", "blocked")),
                )
            )
        )
        .scalars()
        .all()
    )
    affected = [
        record
        for record in records
        if set((record.approved_facts or {}).get("product_refs") or ()) & set(signals)
    ]
    if affected:
        if gate is None:
            from app.modules.marketing.fact_provider import PublishFactProvider
            from app.modules.marketing.publishing.adapters import default_adapters
            from app.modules.marketing.publishing.effects import DbEffectRecorder
            from app.modules.marketing.publishing.gate import PublishGate
            from app.modules.marketing.publishing.store import DbPublishStore

            gate = PublishGate(
                DbPublishStore(session),
                default_adapters(),
                PublishFactProvider(session),
                DbEffectRecorder(session),
            )
        for record in affected:
            await gate.cancel(tenant_id, record.id, now=now)
            result["publishes_cancelled"] += 1
    return result
