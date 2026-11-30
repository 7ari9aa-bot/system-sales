"""Apparel Catalog Pydantic Schemas."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, Field


class ApparelColor(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    hex: str = Field(default="#000000", max_length=7)


class ApparelCatalogSettings(BaseModel):
    """Control settings for the apparel catalog."""

    sku_prefix_format: str = Field(default="APP", max_length=10)
    sku_separator: str = Field(default="-", max_length=2)
    default_size_set: str = Field(default="alpha")  # alpha | numeric | shoes | kids
    available_size_sets: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "alpha": ["XS", "S", "M", "L", "XL", "XXL", "3XL"],
            "numeric": ["30", "32", "34", "36", "38", "40", "42"],
            "shoes": ["39", "40", "41", "42", "43", "44", "45"],
            "kids": ["2", "4", "6", "8", "10", "12", "14"],
        }
    )
    available_colors: list[ApparelColor] = Field(
        default_factory=lambda: [
            ApparelColor(name="أسود", hex="#111827"),
            ApparelColor(name="أبيض", hex="#FFFFFF"),
            ApparelColor(name="كحلي", hex="#1E3A8A"),
            ApparelColor(name="رمادي", hex="#6B7280"),
            ApparelColor(name="زيتي", hex="#365314"),
            ApparelColor(name="بيج", hex="#D4B996"),
            ApparelColor(name="أحمر", hex="#DC2626"),
            ApparelColor(name="أزرق", hex="#2563EB"),
            ApparelColor(name="بني", hex="#78350F"),
        ]
    )
    seasons: list[str] = Field(
        default_factory=lambda: ["صيف 2026", "شتاء 2026", "ربيع/خريف 2026", "تصفيات"]
    )
    materials: list[str] = Field(
        default_factory=lambda: [
            "قطن 100%",
            "كتان",
            "جينز / دنيم",
            "بوليستر",
            "صوف",
            "مخلوط",
            "حرير",
        ]
    )
    fits: list[str] = Field(
        default_factory=lambda: ["Regular Fit", "Slim Fit", "Oversized", "Relaxed"]
    )


class MatrixVariantIn(BaseModel):
    size: str
    color: str
    price: Decimal = Field(gt=0)
    sku: str | None = None
    barcode: str | None = None
    stock_quantity: int = Field(default=0, ge=0)


class ProductCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=255)
    category_id: uuid.UUID | None = None
    season: str | None = None
    material: str | None = None
    fit: str | None = None
    base_price: Decimal = Field(gt=0)
    description: str | None = None
    sizes: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)
    sku_prefix: str | None = None


class ProductUpdateIn(BaseModel):
    title: str | None = None
    category_id: uuid.UUID | None = None
    season: str | None = None
    material: str | None = None
    fit: str | None = None
    description: str | None = None


class ProductVariantOut(BaseModel):
    id: uuid.UUID
    sku: str | None
    barcode: str | None
    title: str | None
    size: str | None
    color: str | None
    price: Decimal
    stock_quantity: int = 0


class ProductListItemOut(BaseModel):
    id: uuid.UUID
    title: str
    category_name: str | None
    season: str | None
    material: str | None
    base_price: Decimal
    variant_count: int
    sizes: list[str]
    colors: list[str]
    total_stock: int
    status: str
