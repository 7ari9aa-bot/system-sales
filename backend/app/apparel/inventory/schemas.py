"""Apparel Inventory Pydantic Schemas."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class ApparelInventorySettings(BaseModel):
    """Control settings for apparel inventory."""

    allow_negative_stock: bool = Field(default=False)
    low_stock_threshold_per_size: int = Field(default=2, ge=0)
    enable_low_stock_notifications: bool = Field(default=True)
    default_warehouse_code: str = Field(default="WH-MAIN")
    auto_quarantine_damaged_returns: bool = Field(default=True)


class InventoryBalanceItem(BaseModel):
    variant_id: uuid.UUID
    product_id: uuid.UUID
    product_title: str
    size: str | None
    color: str | None
    sku: str | None
    barcode: str | None
    warehouse_id: uuid.UUID
    warehouse_name: str
    on_hand: int
    reserved: int
    available: int
    price: float
    is_low_stock: bool


class StockAdjustmentIn(BaseModel):
    variant_id: uuid.UUID
    warehouse_id: uuid.UUID | None = None
    adjustment_type: str = Field(default="set")  # set | add | subtract
    quantity: int = Field(ge=0)
    reason: str | None = None


class TransferLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)


class StockTransferCreateIn(BaseModel):
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    lines: list[TransferLineIn]
    notes: str | None = None
