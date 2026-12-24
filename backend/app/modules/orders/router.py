"""ORDERS routes — order list, lifecycle actions.

Re-export aggregator for decomposed orders routers package.
"""

from __future__ import annotations

from app.modules.orders.routers import router
from app.modules.orders.routers._deps import (
    _ORDER_PII_FIELDS,
    _history_out,
    _order_detail_out,
    _payment_out,
    _redact_order_pii,
    _shipment_out,
)
from app.modules.orders.routers.deposits import (
    DepositPolicyCreateRequest,
    _policy_out,
    create_deposit_policy,
    get_order_deposit,
    list_deposit_policies,
)
from app.modules.orders.routers.orders import (
    CreateOrderRequest,
    OrderItemRequest,
    ReturnRequest,
    StatusChangeRequest,
    cancel_order,
    change_status,
    create_order,
    get_order,
    get_order_stages,
    list_orders,
    return_order,
)
from app.modules.orders.routers.payments import (
    CodCollectionRequest,
    CodSettlementRequest,
    PaymentCreateRequest,
    PaymentReconciliationRequest,
    RefundCreateRequest,
    create_payment,
    create_refund,
    list_order_payments,
    list_order_status_history,
    reconcile_payment,
    record_cod_collection,
    settle_cod_collection,
)
from app.modules.orders.routers.shipments import (
    ShipmentCreateRequest,
    ShipmentStatusRequest,
    ShippingUpdateRequest,
    create_shipment,
    list_shipments,
    set_shipment_status,
    update_shipping,
)

# Preserve module qualification for introspection and test sweeps
for _endpoint in (
    list_deposit_policies,
    create_deposit_policy,
    get_order_deposit,
    list_orders,
    get_order_stages,
    get_order,
    change_status,
    reconcile_payment,
    list_order_payments,
    list_order_status_history,
    create_payment,
    create_refund,
    record_cod_collection,
    settle_cod_collection,
    cancel_order,
    return_order,
    list_shipments,
    update_shipping,
    create_shipment,
    set_shipment_status,
    create_order,
):
    _endpoint.__module__ = "app.modules.orders.router"

__all__ = [
    "CodCollectionRequest",
    "CodSettlementRequest",
    "CreateOrderRequest",
    "DepositPolicyCreateRequest",
    "OrderItemRequest",
    "PaymentCreateRequest",
    "PaymentReconciliationRequest",
    "RefundCreateRequest",
    "ReturnRequest",
    "ShipmentCreateRequest",
    "ShipmentStatusRequest",
    "ShippingUpdateRequest",
    "StatusChangeRequest",
    "_ORDER_PII_FIELDS",
    "_history_out",
    "_order_detail_out",
    "_payment_out",
    "_policy_out",
    "_redact_order_pii",
    "_shipment_out",
    "cancel_order",
    "change_status",
    "create_deposit_policy",
    "create_order",
    "create_payment",
    "create_refund",
    "create_shipment",
    "get_order",
    "get_order_stages",
    "get_order_deposit",
    "list_deposit_policies",
    "list_order_payments",
    "list_order_status_history",
    "list_orders",
    "list_shipments",
    "reconcile_payment",
    "record_cod_collection",
    "return_order",
    "settle_cod_collection",
    "router",
    "set_shipment_status",
    "update_shipping",
]
