"""RFM scoring — pure functions over per-customer order aggregates.

Recency (days since last order, lower is better), Frequency (order count)
and Monetary (total spent) are each scored 1-5 by quintile across the
customers who actually ordered in the window. Quintiles are computed from
the shop's own distribution, never from invented thresholds: a small shop
and a large one each get scores relative to their own customers. Ties
share one score: customers with the same value are the same customer
for scoring purposes, and splitting them by id would invent a
difference the orders do not show.

Segment names are the standard RFM vocabulary, decided from the scores
alone. This module does no I/O: the service aggregates orders in SQL and
hands rows in, which keeps the arithmetic testable without a database.
"""

from __future__ import annotations

import uuid
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal
from math import ceil


@dataclass(frozen=True, slots=True)
class CustomerAggregate:
    customer_id: uuid.UUID
    recency_days: int
    frequency: int
    monetary: Decimal


@dataclass(frozen=True, slots=True)
class RfmScore:
    customer_id: uuid.UUID
    recency_days: int
    frequency: int
    monetary: Decimal
    recency_score: int
    frequency_score: int
    monetary_score: int
    segment: str


def _quintile_scores(values: list[tuple[uuid.UUID, Decimal]], *, higher_is_better: bool) -> dict:
    """Map each customer to a 1-5 score by quintile of ``values``.

    The score is the quintile band of the tied group's MIDPOINT
    percentile: (customers strictly worse + half the tied group) / n.
    Counting only strictly-better customers (competition rank) scored
    a tied majority as the best — 90 of 100 customers who bought once
    all got frequency 5 and read as "loyal", and a fully tied shop was
    all "champions". The midpoint puts a tied majority in the middle
    bands where it belongs, while distinct values still spread 1-5.
    One sort + bisect per customer — O(n log n).
    """
    if not values:
        return {}
    n = len(values)
    ordered = sorted(value for _customer_id, value in values)
    scores: dict[uuid.UUID, int] = {}
    for customer_id, value in values:
        tied = bisect_right(ordered, value) - bisect_left(ordered, value)
        if higher_is_better:
            worse = bisect_left(ordered, value)
        else:
            worse = n - bisect_right(ordered, value)
        percentile = (worse + tied / 2) / n
        scores[customer_id] = min(5, max(1, ceil(percentile * 5)))
    return scores


def segment_for(recency: int, frequency: int, monetary: int) -> str:
    """The standard RFM segment for one score triple."""
    if recency >= 4 and frequency >= 4 and monetary >= 4:
        return "champions"
    if frequency >= 4 and recency >= 3:
        return "loyal"
    if recency >= 4 and frequency <= 2:
        return "new"
    if recency <= 2 and frequency >= 3:
        return "at_risk"
    if recency == 1 and frequency <= 2:
        return "lost"
    if recency >= 3 and monetary >= 4:
        return "big_spenders"
    return "regular"


def score_customers(aggregates: list[CustomerAggregate]) -> list[RfmScore]:
    """Score every aggregate; result sorted best-first (R+F+M, then spend)."""
    if not aggregates:
        return []
    recency = _quintile_scores(
        [(a.customer_id, Decimal(a.recency_days)) for a in aggregates],
        higher_is_better=False,
    )
    frequency = _quintile_scores(
        [(a.customer_id, Decimal(a.frequency)) for a in aggregates],
        higher_is_better=True,
    )
    monetary = _quintile_scores(
        [(a.customer_id, a.monetary) for a in aggregates],
        higher_is_better=True,
    )
    scored = [
        RfmScore(
            customer_id=a.customer_id,
            recency_days=a.recency_days,
            frequency=a.frequency,
            monetary=a.monetary,
            recency_score=recency[a.customer_id],
            frequency_score=frequency[a.customer_id],
            monetary_score=monetary[a.customer_id],
            segment=segment_for(
                recency[a.customer_id], frequency[a.customer_id], monetary[a.customer_id]
            ),
        )
        for a in aggregates
    ]
    return sorted(
        scored,
        key=lambda s: (
            -(s.recency_score + s.frequency_score + s.monetary_score),
            -s.monetary,
            str(s.customer_id),
        ),
    )
