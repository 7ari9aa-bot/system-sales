"""Apparel Purchasing Pydantic Schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, Field


class ApparelPurchasingSettings(BaseModel):
    """Control settings for apparel purchasing and garment suppliers."""

    default_payment_terms: str = Field(default="credit")  # cash | credit | installments
    require_receipt_confirmation: bool = Field(default=True)
    auto_update_cost_average: bool = Field(default=True)
    notify_on_expected_delivery: bool = Field(default=True)


class SupplierCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    company: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    city: str | None = None
    address: str | None = None
    notes: str | None = None


class POLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    unit_cost: Decimal = Field(gt=0)


class PurchaseOrderCreateIn(BaseModel):
    supplier_id: uuid.UUID
    warehouse_id: uuid.UUID | None = None
    lines: list[POLineIn]
    note: str | None = None
