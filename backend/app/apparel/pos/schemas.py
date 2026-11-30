"""Schemas for the Apparel POS Envelope."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field


class PosItemIn(BaseModel):
    variant_id: str
    quantity: int = Field(gt=0, default=1)
    unit_price: Decimal = Field(ge=0)


class PosPaymentIn(BaseModel):
    method: str = Field(default="cash")  # "cash", "card", "mixed"
    amount: Decimal = Field(ge=0)


class PosCheckoutIn(BaseModel):
    items: list[PosItemIn]
    payments: list[PosPaymentIn]
    customer_id: str | None = None
    discount: Decimal = Field(default=Decimal("0.00"), ge=0)
    notes: str | None = None


class ShiftOpenIn(BaseModel):
    starting_cash: Decimal = Field(default=Decimal("0.00"), ge=0)
    notes: str | None = None


class ShiftCloseIn(BaseModel):
    actual_cash: Decimal = Field(ge=0)
    notes: str | None = None


class ApparelPosSettings(BaseModel):
    printer_type: str = "thermal_80mm"
    auto_print_receipt: bool = True
    shop_display_name: str = ""
    receipt_header_note: str = "أهلاً بكم في متجرنا"
    receipt_footer_note: str = "شكراً لزيارتكم - نتمنى لكم يوماً سعيداً"
    show_tax_number: bool = True
    tax_number: str = ""
    return_policy_enabled: bool = True
    return_days_limit: int = 14
    exchange_days_limit: int = 30
    policy_notice_text: str = (
        "الاستبدال والاسترجاع خلال 14 يوماً مع وجود بطاقة السعر (التكت) والفاتورة الأصلية. "
        "الملابس الداخلية ومستحضرات العناية غير قابلة للاسترجاع."
    )
    allow_manual_discount: bool = True
    max_discount_percentage: int = 15
    allow_price_override: bool = False
    require_shift_starting_cash: bool = True
    blind_shift_closing: bool = True
