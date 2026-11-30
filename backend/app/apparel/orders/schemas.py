"""Apparel Orders Pydantic Schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, Field


class ApparelOrdersSettings(BaseModel):
    """Control settings for apparel orders and fulfillment."""

    exchange_window_days: int = Field(default=14, ge=1)
    allow_exchanges_without_tag: bool = Field(default=False)
    default_shipping_fee: Decimal = Field(default=Decimal("50.00"), ge=0)
    cairo_giza_shipping_fee: Decimal = Field(default=Decimal("40.00"), ge=0)
    provinces_shipping_fee: Decimal = Field(default=Decimal("65.00"), ge=0)
    auto_reserve_stock_on_order: bool = Field(default=True)
    require_customer_phone: bool = Field(default=True)


class OrderItemOut(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    title: str
    sku: str | None
    size: str | None = None
    color: str | None = None
    quantity: int
    unit_price: Decimal
    total: Decimal


class OrderListItemOut(BaseModel):
    id: uuid.UUID
    number: str
    customer_name: str | None
    customer_phone: str | None
    status: str
    channel: str | None
    grand_total: Decimal
    items_count: int
    placed_at: str | None


class OrderDetailOut(BaseModel):
    id: uuid.UUID
    number: str
    customer_id: uuid.UUID
    customer_name: str | None
    customer_phone: str | None
    status: str
    channel: str | None
    currency: str
    subtotal: Decimal
    discount_total: Decimal
    shipping_total: Decimal
    grand_total: Decimal
    placed_at: str | None
    items: list[OrderItemOut]


class OrderStatusUpdateIn(BaseModel):
    status: str
    notes: str | None = None
