"""CATALOG domain models — products blueprint.

brands/categories/products/product_variants form the catalog core;
product_images and product_prices are append-only (no updated_at).
Enum-like columns are String with allowed values documented inline — never
sa.Enum (avoids PG ENUM migration churn).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    MONEY,
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)


class Brand(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "brands"

    name: Mapped[str] = mapped_column(String(255))

    __table_args__ = (
        # Scoped to the workspace, not the account: two workspaces may each keep this value.
        # A row with no workspace belongs to the account and must still be unique among
        # itself, which a plain (tenant, workspace, value) constraint would not enforce —
        # Postgres treats NULLs as distinct — so the index coalesces the NULL to the nil UUID.
        Index(
            "uq_brands_tenant_workspace_name",
            "tenant_id",
            text("COALESCE(workspace_id, '00000000-0000-0000-0000-000000000000')"),
            "name",
            unique=True,
        ),
    )


class Category(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "categories"

    name: Mapped[str] = mapped_column(String(255))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )


class Product(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "products"

    title: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("brands.id", ondelete="SET NULL"),
        nullable=True,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    # allowed: draft | active | archived
    status: Mapped[str] = mapped_column(String(15), server_default="draft")
    # The tax treatment of this product (taxation.tax_classes). NULL means the shop's default
    # class. No foreign key on purpose: catalog does not import taxation, and a class is only ever
    # deactivated, never deleted, so the id stays resolvable.
    tax_class_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    attributes: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # The owner's own label for the season this product belongs to (SS26, AW26...). Free text on
    # purpose: a shop names its seasons, the system does not. NULL means not seasonal.
    season: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # The fabric of the garment (cotton, linen, polyester...), in the owner's own words. Free text
    # for the same reason as season: a shop names its materials. NULL means not recorded.
    material: Mapped[str | None] = mapped_column(String(60), nullable=True)

    # §20: the apparel attributes the owner actually needs, structured instead of loose JSONB.
    # apparel/attributes.py validates every one of them before the row is written: fibers must add
    # up to 100, care codes and fit come from closed vocabularies, and the country is ISO alpha-2.
    fiber_composition: Mapped[list] = mapped_column(JSONB, server_default="[]")
    care_codes: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # allowed: FITS in apparel/attributes.py
    fit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # allowed: FABRIC_TYPES in apparel/attributes.py
    fabric_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The owner's own name for the drop (Ramadan 26, Back to School), like season.
    collection: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # ISO 3166-1 alpha-2, uppercased. Printed on the customs card, grouped in reports.
    country_of_origin: Mapped[str | None] = mapped_column(String(2), nullable=True)

    # §45 full text — DATABASE-DERIVED, never assign. `simple` is pinned because
    # a GENERATED column needs an IMMUTABLE expression and the 1-argument
    # to_tsvector is only STABLE; it is also the only configuration that treats
    # mixed Arabic+Latin titles without stemming one of them. Migration
    # b2e3d4f5a6c7 carries the reasoning. `sku`/variant titles are deliberately
    # NOT here — they are substring lookups, which is trigram work, not tsvector.
    search_ts: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "(setweight(to_tsvector('simple', coalesce(title, '')), 'A') "
            "|| setweight(to_tsvector('simple', coalesce(description, '')), 'B'))",
            persisted=True,
        ),
        nullable=True,
    )

    __table_args__ = (
        # Scoped to the workspace, not the account: two workspaces may each keep this value.
        # A row with no workspace belongs to the account and must still be unique among
        # itself, which a plain (tenant, workspace, value) constraint would not enforce —
        # Postgres treats NULLs as distinct — so the index coalesces the NULL to the nil UUID.
        Index(
            "uq_products_tenant_workspace_slug",
            "tenant_id",
            text("COALESCE(workspace_id, '00000000-0000-0000-0000-000000000000')"),
            "slug",
            unique=True,
        ),
        Index("ix_products_tenant_status", "tenant_id", "status"),
        Index(
            "ix_products_tenant_season",
            "tenant_id",
            "season",
            postgresql_where=text("season IS NOT NULL"),
        ),
        Index(
            "ix_products_tenant_material",
            "tenant_id",
            "material",
            postgresql_where=text("material IS NOT NULL"),
        ),
    )


class ProductVariant(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "product_variants"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )
    sku: Mapped[str | None] = mapped_column(String(63), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    option_values: Mapped[dict] = mapped_column(JSONB, server_default="{}")  # e.g. {"size": "M"}
    price: Mapped[Decimal] = mapped_column(MONEY)
    compare_at_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")

    __table_args__ = (
        # Scoped to the workspace, not the account: two workspaces may each keep this value.
        # A row with no workspace belongs to the account and must still be unique among
        # itself, which a plain (tenant, workspace, value) constraint would not enforce —
        # Postgres treats NULLs as distinct — so the index coalesces the NULL to the nil UUID.
        Index(
            "uq_product_variants_tenant_workspace_sku",
            "tenant_id",
            text("COALESCE(workspace_id, '00000000-0000-0000-0000-000000000000')"),
            "sku",
            unique=True,
        ),
        Index("ix_product_variants_tenant_product", "tenant_id", "product_id"),
    )


class SkuCounter(TenantMixin, TimestampMixin, IdMixin, Base):
    """The shop's SKU number line, one row per shop.

    ``GET /products/next-sku`` used to answer ``max(SKU-nnnn) + 1`` with nothing reserved, so two
    employees who opened the add-product screen together were handed the same number and the second
    save hit a conflict. The counter is bumped with one atomic
    ``INSERT ... ON CONFLICT DO UPDATE ... RETURNING``, so a number is never handed out twice.
    """

    __tablename__ = "sku_counters"

    last_number: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)

    __table_args__ = (UniqueConstraint("tenant_id", name="uq_sku_counters_tenant"),)


class ProductImage(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Append-only image gallery entries."""

    __tablename__ = "product_images"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )
    # Nullable: a product-level gallery shot; SET NULL keeps the gallery when
    # a variant is removed (§179 media binding, gap CC3).
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    url: Mapped[str] = mapped_column(Text)
    alt: Mapped[str | None] = mapped_column(String(255), nullable=True)
    position: Mapped[int] = mapped_column(Integer, server_default="0")


class ProductPrice(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Append-only price history per variant/currency/quantity tier."""

    __tablename__ = "product_prices"

    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    min_quantity: Mapped[int] = mapped_column(Integer, server_default="1")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "variant_id",
            "currency",
            "min_quantity",
            name="uq_product_prices_tenant_variant_currency_min_qty",
        ),
    )


class ProductIdentifier(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Append-only scan code on one sellable unit (Commerce Core v1.0 §179).

    `type` is the closed vocabulary {gtin, ean, upc, barcode, qr_token, external, egs, gs1}
    enforced in CatalogService, never sa.Enum. `egs` / `gs1` are the item codes the Egyptian Tax
    Authority registers per taxpayer; a till scan never matches them. (tenant, type, value) is
    unique so the resolver returns exactly one variant or nothing.
    Corrections delete and re-add; the rows are facts, not state.
    """

    __tablename__ = "product_identifiers"

    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(31))
    value: Mapped[str] = mapped_column(String(127))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "type",
            "value",
            name="uq_product_identifiers_tenant_type_value",
        ),
    )


class ProductOption(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One option axis on a product (§179) — e.g. "size", "color"."""

    __tablename__ = "product_options"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(63))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "product_id", "name", name="uq_product_options_tenant_product_name"
        ),
    )


class ProductOptionValue(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One selectable value of an option axis — "M" of "size"."""

    __tablename__ = "product_option_values"

    option_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_options.id", ondelete="CASCADE")
    )
    value: Mapped[str] = mapped_column(String(127))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "option_id", "value", name="uq_product_option_values_tenant_option_value"
        ),
    )


class ProductVariantOptionValue(
    TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base
):
    """The variant link (§179): one value per option per sellable unit.

    UNIQUE (tenant, variant, option) makes size=M and size=L on one variant
    unrepresentable. option_id is denormalized onto the link so that
    constraint is expressible.
    """

    __tablename__ = "product_variant_option_values"

    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    option_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_options.id", ondelete="CASCADE")
    )
    option_value_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_option_values.id", ondelete="CASCADE")
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "variant_id",
            "option_id",
            name="uq_product_variant_option_values_tenant_variant_option",
        ),
    )


class ProductBundle(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """A bundle/kit: a product sold as a fixed set of components.

    Selling a bundle must decrement EACH component exactly once. If the
    decrement is written twice the shop sells stock it does not have; if it is
    written once per sale but the bundle is sold through the wrong path, the
    component is never decremented and the shop creates phantom stock. The
    component list is therefore data (the lines below), not a JSONB blob, so
    the sale path can walk it and count it.

    `bundle_type` says how the components relate:
      bundle | kit

    allowed bundle_type values:
      bundle | kit
    """

    __tablename__ = "product_bundles"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(255))
    # allowed: bundle | kit
    bundle_type: Mapped[str] = mapped_column(String(15), server_default="bundle")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "product_id", "name", name="uq_product_bundles_tenant_product_name"
        ),
    )


class ProductBundleLine(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One component of a bundle: how many units of it one bundle consumes.

    `quantity` is how many units of the component ONE bundle takes (a bundle
    of 2x A and 1x B has quantity 2 on the A line). UNIQUE (tenant, bundle,
    variant) means a component cannot appear twice, so the sale path cannot
    decrement it twice by accident.
    """

    __tablename__ = "product_bundle_lines"

    bundle_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_bundles.id", ondelete="CASCADE")
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT")
    )
    quantity: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "bundle_id",
            "variant_id",
            name="uq_product_bundle_lines_tenant_bundle_variant",
        ),
    )


class ShopSizeSet(TenantMixin, TimestampMixin, IdMixin, Base):
    """One named size set the shop offers (men's, babies', shoes), its sizes in rack order.

    A shop that saved none is shown the built-in sets, so a row here means the owner chose. The
    sizes are stored in the order the owner gave and read back in that order.
    """

    __tablename__ = "shop_size_sets"

    name: Mapped[str] = mapped_column(String(63))
    sizes: Mapped[list] = mapped_column(JSONB, server_default="[]")
    position: Mapped[int] = mapped_column(Integer, server_default="0")

    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_shop_size_sets_tenant_name"),)


class ShopColour(TenantMixin, TimestampMixin, IdMixin, Base):
    """One colour the shop sells, with an optional swatch, in the order the owner gave."""

    __tablename__ = "shop_colours"

    name: Mapped[str] = mapped_column(String(63))
    hex: Mapped[str | None] = mapped_column(String(7), nullable=True)
    position: Mapped[int] = mapped_column(Integer, server_default="0")

    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_shop_colours_tenant_name"),)
