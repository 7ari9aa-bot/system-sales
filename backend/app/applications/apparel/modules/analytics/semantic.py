"""Semantic layer (spec §6) — the metric registry, on the REAL schema.

Every definition below is derived from the actual orders-domain columns
(app/modules/orders/models.py) — attribution events and timestamps are the
tables' real ones, not the spec's guesses. §6.2's VERIFY items are thereby
resolved:

* ``order_status_history`` EXISTS (order_id, from_status, to_status,
  created_at) — the recorded time of a transition is its only time column,
  so the event view uses it with that caveat; same-age resolution curves
  can be built from it going forward.
* ``orders.placed_at`` is NULLABLE — the attribution timestamp for
  placed-based metrics is COALESCE(placed_at, created_at), declared here
  once, in the definition.
* delivered/shipped live on ``shipments`` (delivered_at, shipped_at,
  carrier); collected lives on ``payments`` (paid_at); refunds carry
  ``processed_at``.

The registry compiles to queries (compiler.py) — it is a product decision,
not a data dictionary.
"""

from __future__ import annotations

from app.applications.apparel.modules.analytics.contracts import (
    Assumption,
    FreshnessPolicy,
    MaturityPolicy,
    MetricDefinition,
)

_PLACED_TS = "COALESCE(placed_at, created_at)"

METRIC_REGISTRY_VERSION = "1"

_registry: dict[str, MetricDefinition] = {}


def _register(definition: MetricDefinition) -> None:
    _registry[definition.name] = definition


def metric(name: str) -> MetricDefinition:
    """The definition, or KeyError naming the unknown metric — an unknown
    metric must fail the REQUEST loudly, never degrade silently."""
    if name not in _registry:
        raise KeyError(f"unknown metric: {name} (registry v{METRIC_REGISTRY_VERSION})")
    return _registry[name]


def all_metrics() -> dict[str, MetricDefinition]:
    return dict(_registry)


# The store's sellable-to-ship vocabulary, mirrored from the checkout gate's
# real order status vocabulary (orders/service.py). Placed-based metrics
# count every non-deleted order — an order that was later cancelled was
# still PLACED; its cancellation shows in the delivered/collected metrics.
_PLACED_LIFECYCLE = ["all_non_deleted"]

_register(
    MetricDefinition(
        name="orders_placed",
        description="Orders placed in the period (any later status; soft-deletes excluded).",
        semantic_type="count",
        value_definition="count of non-deleted orders",
        attribution_event="order created",
        attribution_timestamp=_PLACED_TS,
        lifecycle_filter=_PLACED_LIFECYCLE,
        maturity_policy=MaturityPolicy(kind="immediate"),
        dimensions_allowed=["channel", "product", "governorate"],
        source="orders",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="delivered_revenue",
        description="Grand total of orders with a DELIVERED shipment in the period.",
        semantic_type="money",
        value_definition="sum of orders.grand_total",
        attribution_event="shipment delivered",
        attribution_timestamp="shipments.delivered_at",
        lifecycle_filter=["shipment_status=delivered"],
        maturity_policy=MaturityPolicy(kind="carrier_curve", settle_days=7),
        dimensions_allowed=["product", "channel", "governorate", "carrier"],
        source="orders+shipments",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="shipped_orders",
        description="Orders with a SHIPPED shipment in the period.",
        semantic_type="count",
        value_definition="count of shipments with shipped_at",
        attribution_event="shipment shipped",
        attribution_timestamp="shipments.shipped_at",
        lifecycle_filter=["shipment_status in (picked_up,in_transit,delivered)"],
        maturity_policy=MaturityPolicy(kind="fast", settle_days=2),
        dimensions_allowed=["carrier"],
        source="shipments",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="collected_revenue",
        description="Payments captured in the period (paid_at set).",
        semantic_type="money",
        value_definition="sum of payments.amount with a paid_at",
        attribution_event="payment captured",
        attribution_timestamp="payments.paid_at",
        lifecycle_filter=["payment captured"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=14),
        dimensions_allowed=["method"],
        source="order_payments",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="refund_amount",
        description="Processed refunds in the period.",
        semantic_type="money",
        value_definition="sum of refunds.amount with processed_at",
        attribution_event="refund processed",
        attribution_timestamp="refunds.processed_at",
        lifecycle_filter=["refund processed"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=30),
        dimensions_allowed=["reason"],
        source="refunds",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="net_revenue",
        description="delivered_revenue minus processed refunds (composite).",
        semantic_type="money",
        value_definition="delivered_revenue - refund_amount",
        attribution_event="delivered minus processed refund",
        attribution_timestamp="shipments.delivered_at",
        lifecycle_filter=["composite"],
        maturity_policy=MaturityPolicy(kind="composite", settle_days=30),
        dimensions_allowed=[],
        source="composite",
        version=METRIC_REGISTRY_VERSION,
    )
)
_register(
    MetricDefinition(
        name="aov",
        description="Average order value: orders revenue over orders count.",
        semantic_type="money",
        value_definition="revenue / non-zero order count",
        attribution_event="follows its revenue component",
        attribution_timestamp="follows its revenue component",
        lifecycle_filter=["composite"],
        maturity_policy=MaturityPolicy(kind="composite", settle_days=7),
        dimensions_allowed=["channel"],
        source="composite",
        version=METRIC_REGISTRY_VERSION,
    )
)

#: §6.3 — StoreMetricProfile. The store's "how do you measure sales" choice.
#: Until onboarding captures it, D15's fallback applies and every answer
#: surfaces it as an assumption: non-cancelled ordered revenue by placed_at
#: (earliest available, least exposed to maturity lag).
DEFAULT_PRIMARY_SALES_METRIC = "orders_placed"


class StoreMetricProfile:
    """Per-store measurement choice (v1: in-memory; onboarding persists it
    to a store_metric_profiles table when it lands)."""

    def __init__(
        self,
        *,
        primary_sales_metric: str = DEFAULT_PRIMARY_SALES_METRIC,
        version: str = "1",
    ):
        if primary_sales_metric not in _registry:
            raise KeyError(f"unknown metric: {primary_sales_metric}")
        self.primary_sales_metric = primary_sales_metric
        self.version = version

    def as_assumption(self) -> Assumption:
        return Assumption(
            key="primary_sales_metric",
            statement=(
                f"المقياس الأساسي للمبيعات افتراضي ({self.primary_sales_metric}) "
                "لأن المتجر لم يختار بعد — اختره من الإعدادات."
            ),
        )


# ── The apparel metrics ─────────────────────────────────────────────────────
# A clothing shop is not measured by revenue alone: the questions an owner asks
# are which size sold out, which colour came back, and what a season is worth
# after markdown. These are declared on the same registry so they compile like
# every other metric and carry a formula instead of living in a report script.
#
# Honest sources: units sold live on order_items, stock on inventory_balances,
# movement on inventory_movements, variant attributes (size, colour, season) on
# product_variants. Where a figure needs a join the source names both tables.
_APPAREL_DIMENSIONS = ["product", "variant", "size", "colour", "season", "brand", "channel"]

for _definition in (
    MetricDefinition(
        name="units_sold",
        description="Units sold in the period, before returns are netted out.",
        semantic_type="count",
        value_definition="sum of order_items.quantity on non-cancelled orders",
        attribution_event="order created",
        attribution_timestamp=_PLACED_TS,
        lifecycle_filter=_PLACED_LIFECYCLE,
        maturity_policy=MaturityPolicy(kind="immediate"),
        dimensions_allowed=_APPAREL_DIMENSIONS,
        source="orders+order_items+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="sell_through",
        description=(
            "Units sold divided by units received for the same variant in the "
            "period: the share of what was bought that actually left the shelf."
        ),
        semantic_type="ratio",
        value_definition="units_sold / units_received (inventory_movements receipts)",
        attribution_event="inventory received and units sold",
        attribution_timestamp="inventory_movements.created_at",
        lifecycle_filter=["movement_kind=receipt"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=30),
        dimensions_allowed=_APPAREL_DIMENSIONS,
        source="inventory_movements+order_items+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="sell_through_by_size",
        description="Sell-through split by size, so a broken size curve is visible per model.",
        semantic_type="ratio",
        value_definition="units_sold(size) / units_received(size)",
        attribution_event="inventory received and units sold",
        attribution_timestamp="inventory_movements.created_at",
        lifecycle_filter=["movement_kind=receipt"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=30),
        dimensions_allowed=["product", "size", "season", "brand"],
        source="inventory_movements+order_items+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="sell_through_by_colour",
        description="Sell-through split by colour, for the colours that linger.",
        semantic_type="ratio",
        value_definition="units_sold(colour) / units_received(colour)",
        attribution_event="inventory received and units sold",
        attribution_timestamp="inventory_movements.created_at",
        lifecycle_filter=["movement_kind=receipt"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=30),
        dimensions_allowed=["product", "colour", "season", "brand"],
        source="inventory_movements+order_items+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="size_stockout_rate",
        description=(
            "Share of variant-size rows whose sellable quantity hit zero while the "
            "rest of the model still had stock: the size that blocks the sale."
        ),
        semantic_type="ratio",
        value_definition="variants with available=0 / variants in the model",
        attribution_event="inventory balance observed",
        attribution_timestamp="inventory_balances.updated_at",
        lifecycle_filter=["available = on_hand - quarantined - reserved"],
        maturity_policy=MaturityPolicy(kind="immediate"),
        dimensions_allowed=["product", "size", "season", "brand"],
        source="inventory_balances+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="return_rate_by_variant",
        description="Returned units over sold units, split by size and colour and by reason.",
        semantic_type="ratio",
        value_definition="refunded/returned units / units_sold",
        attribution_event="return completed",
        attribution_timestamp="refunds.processed_at",
        lifecycle_filter=["return processed"],
        maturity_policy=MaturityPolicy(kind="carrier_curve", settle_days=7),
        dimensions_allowed=["product", "variant", "size", "colour", "season", "reason"],
        source="refunds+order_items+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="variant_gross_margin",
        description="Money margin per variant after discount and cost of goods, not revenue.",
        semantic_type="money",
        value_definition="sum(net line total) - sum(unit cost x quantity)",
        attribution_event="shipment delivered",
        attribution_timestamp="shipments.delivered_at",
        lifecycle_filter=["shipment_status=delivered"],
        maturity_policy=MaturityPolicy(kind="carrier_curve", settle_days=7),
        dimensions_allowed=_APPAREL_DIMENSIONS,
        source="orders+order_items+product_variants+inventory_cost_layers",
        version=METRIC_REGISTRY_VERSION,
    ),
    MetricDefinition(
        name="season_aging",
        description="Unsold units older than the season window, split by season and size.",
        semantic_type="count",
        value_definition="sum of on_hand for receipts older than the season window",
        attribution_event="inventory received",
        attribution_timestamp="inventory_movements.created_at",
        lifecycle_filter=["movement_kind=receipt", "on_hand > 0"],
        maturity_policy=MaturityPolicy(kind="long_tail", settle_days=30),
        dimensions_allowed=["product", "size", "colour", "season", "brand"],
        source="inventory_movements+inventory_balances+product_variants",
        version=METRIC_REGISTRY_VERSION,
    ),
):
    _register(_definition)


def freshness_policies() -> dict[str, FreshnessPolicy]:
    return {name: d.freshness_policy for name, d in _registry.items()}


async def load_store_metric_profile(session: object, tenant_id: object) -> StoreMetricProfile:
    """The store's own measurement choice, read from the settings store.

    ``primary_sales_metric`` is a real setting (``analytics_agent.primary_sales_metric``) with a
    real writer in the Settings Center, so the answer is the merchant's and not a constant. It
    used to be an in-memory default with no writer at all, which meant every store was measured
    as "orders placed" and no one could say otherwise.

    A store that has not chosen yet, an unreadable value, or a settings read that fails all fall
    back to the documented default — and the assumption is surfaced with the answer, so a
    fallback is never mistaken for a decision.
    """
    from app.platform.settings.service import SettingsService

    try:
        resolved = await SettingsService(session, tenant_id).resolve_many(
            ["analytics_agent.primary_sales_metric"], scope="tenant"
        )
        chosen = resolved.get("analytics_agent.primary_sales_metric")
        value = getattr(chosen, "value", None)
        if isinstance(value, str) and value in _registry:
            return StoreMetricProfile(primary_sales_metric=value)
    except Exception:  # noqa: BLE001 — a settings read must never break an analysis
        return StoreMetricProfile()
    return StoreMetricProfile()
