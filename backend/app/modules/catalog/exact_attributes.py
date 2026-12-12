"""Exact Attribute Engine — one structured rule engine for variant attributes.

Search, the merchant assistant, the cashier and the customer agent all ask
the same kind of question — «مقاس M، لون بيج، خامة قطن، تحت ٥٠٠، متوفر في
الفرع» — and until now each surface re-derived the answer with its own
filters (core/search.py, pos/stock_view.py, the customer catalog tool, the
sales-intelligence stock read). Four derivations drift: one forgets
``quarantined``, another lets a colour in the product TITLE vouch for a
variant of a different colour, a third prices from the base price while the
till charges the tier price. This module is the single derivation.

Rules that hold here, by construction:

* **The variant is the grain.** Every attribute predicate is evaluated on
  ONE ``product_variants`` row joined to its product. A beige-L variant plus
  a grey-M variant can never satisfy «beige + M» between them, and a colour
  word in the product title is never evidence about a variant — only the
  variant's own ``option_values`` are.
* **Tenant and branch come from the server, never from the caller.**
  ``ExactAttributeQuery`` is a closed schema: ``tenant_id``, ``branch_id``,
  ``warehouse_id``, ``workspace_id`` and friends are refused as undeclared
  fields, whether they arrive from a model or a client. The tenant, the
  caller's permissions, the currency and the allowed warehouses travel in
  ``ExactScope``, which only server code constructs (from the authenticated
  ``TenantContext`` and a server-resolved warehouse set — a POS profile's
  shelf, a validated branch selection). Every table read is additionally
  filtered by ``tenant_id`` explicitly, on top of RLS.
* **Price and stock are hydrated fresh, in the same statement.** The price
  is the effective unit price the till charges (deepest ``product_prices``
  tier for quantity 1 in the tenant currency, else the variant price) and
  the price filter applies to THAT price, so a boundary answer can never
  disagree with the number shown. Availability is per warehouse
  ``greatest(on_hand - quarantined - reserved, 0)`` summed over the scoped
  warehouses — an oversold or inspection-held shelf never eats another
  branch's stock, and quarantined units are never sellable. Nothing is
  cached; ``hydrated_at`` stamps the read.
* **Untracked is not out of stock.** A variant with no balance row in scope
  has UNKNOWN stock. ``out_of_stock`` matches tracked variants at zero only.
* **Exact codes first.** A SKU or barcode predicate matches one variant
  (tenant-unique), and exact code equality outranks every other ordering.
  Barcode matching only accepts scan codes — the tax-authority identifiers
  (``egs``/``gs1``) are never a barcode.
* **Every answer explains itself.** Each row carries one reason per
  requested attribute: what was wanted, what this variant actually holds,
  and whether it matched — computed from the same SQL predicates that
  filtered the search, so the explanation cannot drift from the filter.
  ``explain`` runs those predicates against one variant and reports the
  failures too, which is how a surface answers «ليه ده مش ظاهر؟» without
  returning rows the filters excluded.
* **Surfaces differ only in scope and redaction.** ``search`` /
  ``assistant`` / ``cashier`` require a merchant read permission in scope.
  ``customer`` requires none and inherits none: quantities and branch
  breakdown are masked to an availability status, exactly as the customer
  catalog tool already presents stock. The customer agent stays separate
  from the merchant assistant.

Flag: ``PRODUCT_EXACT_ATTRIBUTES_ENABLED`` (default off). While off, every
entry point refuses with :class:`ExactAttributesDisabled` and callers keep
their current paths untouched — this module changes no live behaviour until
HAMED turns it on and a surface is wired to it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import and_, case, column, func, or_, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.sql import arabic_regex, normalize_digits
from app.modules.catalog.models import Product, ProductIdentifier, ProductPrice, ProductVariant
from app.modules.errors import NotFoundError, PermissionDeniedError

ExactSurface = Literal["search", "assistant", "cashier", "customer"]
Availability = Literal["any", "in_stock", "out_of_stock"]

# A merchant surface must hold at least one of these in its server-built
# scope. The cashier reads stock under orders:read / inventory:read, search
# and the assistant under products:read; none of them is implied by another.
_MERCHANT_READ_PERMISSIONS = frozenset({"products:read", "inventory:read", "orders:read"})

# The option axis a shop typed is not always spelled the same way (the
# pos/stock_view precedent): «مقاس»/«لون» are as common as size/color, and a
# filter that only knew the English key would answer an empty shelf.
_SIZE_KEYS = ("size", "مقاس", "المقاس")
_COLOR_KEYS = ("color", "colour", "لون", "اللون")

# Scan codes in label preference order. egs/gs1 name the item to the tax
# authority; they are on no label and must never resolve as a barcode.
_SCAN_TYPES = ("ean", "gtin", "upc", "barcode", "qr_token", "external")

_MAX_VALUES = 20
_MAX_VALUE_LENGTH = 60
_MAX_LIMIT = 100
_MAX_OFFSET = 10_000
_MAX_HYDRATE_IDS = 100

# inventory's tables, declared light (the pos/stock_view precedent): this
# read joins balances with the catalog, and importing inventory.models from
# catalog would add a catalog -> inventory edge for a handful of columns.
# Inventory still owns the schema.
_InventoryBalance = table(  # noqa: N816
    "inventory_balances",
    column("tenant_id"),
    column("variant_id"),
    column("warehouse_id"),
    column("on_hand"),
    column("reserved"),
    column("quarantined"),
)
_Warehouse = table(  # noqa: N816
    "warehouses",
    column("id"),
    column("tenant_id"),
)


class ExactAttributesDisabled(RuntimeError):
    """The engine is flag-off; the caller must use its current path."""


def exact_attributes_enabled() -> bool:
    """The one flag read, so surfaces gate on the same answer the engine does."""
    return bool(get_settings().product_exact_attributes_enabled)


# ---------------------------------------------------------------------------
# Query schema — what a model or a client may ask. Closed on purpose.
# ---------------------------------------------------------------------------


def _clean_values(raw: Any, *, field_name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{field_name} must be a list of strings")
    if len(raw) > _MAX_VALUES:
        raise ValueError(f"{field_name} accepts at most {_MAX_VALUES} values")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{field_name} values must be strings")
        value = normalize_digits(item).strip()
        if not value:
            # A blank filter silently dropped reads exactly like a filter
            # that matched nothing (or everything) — refuse it instead.
            raise ValueError(f"{field_name} values must not be blank")
        if len(value) > _MAX_VALUE_LENGTH:
            raise ValueError(f"{field_name} values must be at most {_MAX_VALUE_LENGTH} characters")
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(value)
    return cleaned


def _clean_code(raw: Any, *, field_name: str, max_length: int) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string")
    value = normalize_digits(raw).strip()
    if not value:
        raise ValueError(f"{field_name} must not be blank")
    if len(value) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters")
    return value


def _clean_price(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("price bounds must be numbers")
    try:
        # A model sends 199.99 as a float; Decimal(str(...)) keeps the value
        # the model meant instead of the binary expansion of the float.
        value = Decimal(str(raw)) if isinstance(raw, float) else Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("price bounds must be numbers") from None
    if not value.is_finite() or value < 0 or value > Decimal("999999999"):
        raise ValueError("price bounds must be between 0 and 999999999")
    return value


class ExactAttributeQuery(BaseModel):
    """Structured attribute filters. No tenant, no branch, no permissions.

    ``extra="forbid"`` is the security boundary, not tidiness: a model or a
    client that slips ``tenant_id`` / ``warehouse_id`` / ``branch_id`` into
    the arguments gets a refusal, never a wider read. Scope is injected by
    the server through :class:`ExactScope`.
    """

    model_config = ConfigDict(extra="forbid")

    sizes: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list)
    seasons: list[str] = Field(default_factory=list)
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    availability: Availability = "any"
    min_available: int = Field(default=0, strict=True, ge=0, le=1_000_000)
    sku: str | None = None
    barcode: str | None = None
    limit: int = Field(default=20, strict=True, ge=1, le=_MAX_LIMIT)
    offset: int = Field(default=0, strict=True, ge=0, le=_MAX_OFFSET)

    @field_validator("sizes", "colors", "materials", "seasons", mode="before")
    @classmethod
    def _values(cls, raw: Any, info) -> list[str]:
        return _clean_values(raw, field_name=info.field_name)

    @field_validator("sku", mode="before")
    @classmethod
    def _sku(cls, raw: Any) -> str | None:
        return _clean_code(raw, field_name="sku", max_length=63)

    @field_validator("barcode", mode="before")
    @classmethod
    def _barcode(cls, raw: Any) -> str | None:
        value = _clean_code(raw, field_name="barcode", max_length=127)
        if value is not None and all(ch.isdigit() or ch in " -" for ch in value):
            # A numeric scan code typed with grouping spaces/dashes is the
            # same code; the stored identifier never carries them.
            value = value.replace(" ", "").replace("-", "")
        return value

    @field_validator("price_min", "price_max", mode="before")
    @classmethod
    def _price(cls, raw: Any) -> Decimal | None:
        return _clean_price(raw)

    @model_validator(mode="after")
    def _consistent(self) -> ExactAttributeQuery:
        if (
            self.price_min is not None
            and self.price_max is not None
            and self.price_min > self.price_max
        ):
            raise ValueError("price_min must not exceed price_max")
        if self.availability == "out_of_stock" and self.min_available > 0:
            raise ValueError("out_of_stock cannot be combined with min_available")
        return self


# ---------------------------------------------------------------------------
# Scope — what only the server may decide.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExactScope:
    """Server-built read scope: tenant, surface, permissions, branch, currency.

    ``warehouse_ids=None`` means every warehouse of the tenant (a tenant-wide
    merchant read). A tuple restricts stock to those branches; an empty
    tuple is an explicit "no branch access" and fails closed. The ids must
    already be server-resolved (POS profile, validated selection, selling
    warehouses); the engine still verifies each one belongs to the tenant,
    so a foreign id reads as not-found, never as an empty shelf.
    """

    tenant_id: uuid.UUID
    surface: ExactSurface
    permission_codes: frozenset[str] = frozenset()
    warehouse_ids: tuple[uuid.UUID, ...] | None = None
    currency: str = "EGP"

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, uuid.UUID):
            raise TypeError("tenant_id must be a UUID resolved by the server")
        if self.surface not in ("search", "assistant", "cashier", "customer"):
            raise ValueError(f"unknown surface {self.surface!r}")
        currency = str(self.currency or "").strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("currency must be a 3-letter code resolved by the server")
        object.__setattr__(self, "currency", currency)
        object.__setattr__(self, "permission_codes", frozenset(self.permission_codes or ()))
        if self.warehouse_ids is not None:
            ids = tuple(dict.fromkeys(self.warehouse_ids))
            if any(not isinstance(w, uuid.UUID) for w in ids):
                raise TypeError("warehouse_ids must be UUIDs resolved by the server")
            object.__setattr__(self, "warehouse_ids", ids)

    @classmethod
    def from_context(
        cls,
        ctx: Any,
        surface: ExactSurface,
        *,
        warehouse_ids: Sequence[uuid.UUID] | None = None,
    ) -> ExactScope:
        """Build scope from an authenticated TenantContext.

        Tenant, permissions and currency are read off the context the auth
        layer built — never off request/model arguments. ``warehouse_ids``
        is the one caller input and must be server-resolved before it gets
        here; the engine re-verifies tenant ownership regardless.
        """
        return cls(
            tenant_id=ctx.tenant_id,
            surface=surface,
            permission_codes=frozenset(getattr(ctx, "permission_codes", ()) or ()),
            warehouse_ids=None if warehouse_ids is None else tuple(warehouse_ids),
            currency=getattr(ctx, "currency", "EGP") or "EGP",
        )


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExactReason:
    """One attribute verdict: wanted vs what THIS variant actually holds."""

    attribute: str
    wanted: Any
    actual: Any
    matched: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "attribute": self.attribute,
            "wanted": self.wanted,
            "actual": self.actual,
            "matched": self.matched,
        }


@dataclass(frozen=True)
class ExactVariant:
    variant_id: uuid.UUID
    product_id: uuid.UUID
    title: str
    sku: str | None
    barcode: str | None
    size: str | None
    color: str | None
    options: dict[str, Any]
    material: str | None
    season: str | None
    price: str
    compare_at_price: str | None
    currency: str
    # in_stock | out_of_stock | unknown (untracked is never "out")
    availability: str
    tracked: bool
    # Quantities are None on the customer surface (status only, no numbers).
    on_hand: int | None
    reserved: int | None
    quarantined: int | None
    available: int | None
    branch_ids_with_stock: tuple[uuid.UUID, ...] = ()
    reasons: tuple[ExactReason, ...] = ()
    hydrated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "variant_id": str(self.variant_id),
            "product_id": str(self.product_id),
            "title": self.title,
            "sku": self.sku,
            "barcode": self.barcode,
            "size": self.size,
            "color": self.color,
            "options": dict(self.options),
            "material": self.material,
            "season": self.season,
            "price": self.price,
            "compare_at_price": self.compare_at_price,
            "currency": self.currency,
            "availability": self.availability,
            "tracked": self.tracked,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "quarantined": self.quarantined,
            "available": self.available,
            "branch_ids_with_stock": [str(b) for b in self.branch_ids_with_stock],
            "reasons": [r.to_dict() for r in self.reasons],
            "hydrated_at": self.hydrated_at.isoformat(),
        }


@dataclass(frozen=True)
class ExactPage:
    items: tuple[ExactVariant, ...]
    total: int
    limit: int
    offset: int

    @property
    def has_more(self) -> bool:
        return self.offset + len(self.items) < self.total

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": [item.to_dict() for item in self.items],
            "total": self.total,
            "limit": self.limit,
            "offset": self.offset,
            "has_more": self.has_more,
        }


@dataclass(frozen=True)
class ExactExplanation:
    """Why one variant is (or is not) in the answer, predicate by predicate."""

    variant: ExactVariant
    matched: bool

    @property
    def reasons(self) -> tuple[ExactReason, ...]:
        return self.variant.reasons

    def to_dict(self) -> dict[str, Any]:
        return {"matched": self.matched, "variant": self.variant.to_dict()}


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


def _money(value: Any) -> str:
    return str(Decimal(value).quantize(Decimal("0.01")))


def _option_actual(options: Mapping[str, Any], keys: Sequence[str]) -> str | None:
    for key in keys:
        value = options.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


class ExactAttributeEngine:
    """Stateless; every call re-reads price and stock from the database."""

    # -- public entry points ------------------------------------------------

    @staticmethod
    def parse_query(raw: Mapping[str, Any]) -> ExactAttributeQuery:
        """Strict-parse model/client arguments (tenant/branch refused)."""
        return ExactAttributeQuery.model_validate(dict(raw))

    @staticmethod
    async def search(
        session: AsyncSession, scope: ExactScope, query: ExactAttributeQuery
    ) -> ExactPage:
        """Variants satisfying EVERY requested attribute, exact codes first."""
        await ExactAttributeEngine._gate(session, scope)
        held = ExactAttributeEngine._held(scope)
        predicates = ExactAttributeEngine._predicates(scope, query, held)
        where = [expr for expr, _wanted in predicates.values()]
        counted = (
            select(ProductVariant.id)
            .join(
                Product,
                and_(
                    Product.id == ProductVariant.product_id,
                    Product.tenant_id == ProductVariant.tenant_id,
                ),
            )
            .outerjoin(held, held.c.variant_id == ProductVariant.id)
            .where(
                ProductVariant.tenant_id == scope.tenant_id,
                Product.tenant_id == scope.tenant_id,
                *where,
            )
            .subquery()
        )
        total = int(
            (await session.execute(select(func.count()).select_from(counted))).scalar_one()
        )
        stmt = (
            ExactAttributeEngine._base_select(scope, predicates, held)
            .where(
                ProductVariant.tenant_id == scope.tenant_id,
                Product.tenant_id == scope.tenant_id,
                *where,
            )
            .order_by(*ExactAttributeEngine._ordering(scope, query, held))
            .limit(query.limit)
            .offset(query.offset)
        )
        rows = (await session.execute(stmt)).all()
        items = await ExactAttributeEngine._rows_to_variants(session, scope, query, rows)
        return ExactPage(items=tuple(items), total=total, limit=query.limit, offset=query.offset)

    @staticmethod
    async def hydrate(
        session: AsyncSession,
        scope: ExactScope,
        variant_ids: Sequence[uuid.UUID],
    ) -> list[ExactVariant]:
        """Fresh price/stock for candidate ids from any retriever.

        The retriever (text search, vision, a card the owner has open)
        proposes; this decides what is true NOW. Input order is preserved,
        duplicates collapse, and ids from another tenant — or inactive /
        archived rows — are omitted without revealing which case it was.
        """
        await ExactAttributeEngine._gate(session, scope)
        ids = list(dict.fromkeys(variant_ids))
        if len(ids) > _MAX_HYDRATE_IDS:
            raise ValueError(f"hydrate accepts at most {_MAX_HYDRATE_IDS} variant ids")
        if any(not isinstance(v, uuid.UUID) for v in ids):
            raise TypeError("variant_ids must be UUIDs")
        if not ids:
            return []
        held = ExactAttributeEngine._held(scope)
        stmt = ExactAttributeEngine._base_select(scope, {}, held).where(
            ProductVariant.tenant_id == scope.tenant_id,
            Product.tenant_id == scope.tenant_id,
            ProductVariant.id.in_(ids),
            ProductVariant.is_active.is_(True),
            Product.status == "active",
        )
        rows = (await session.execute(stmt)).all()
        variants = await ExactAttributeEngine._rows_to_variants(session, scope, None, rows)
        by_id = {v.variant_id: v for v in variants}
        return [by_id[v] for v in ids if v in by_id]

    @staticmethod
    async def explain(
        session: AsyncSession,
        scope: ExactScope,
        query: ExactAttributeQuery,
        variant_id: uuid.UUID,
    ) -> ExactExplanation:
        """Predicate-by-predicate verdict for ONE variant of this tenant.

        A variant of another tenant is not-found, indistinguishable from a
        missing one. An archived/inactive variant explains itself through
        the ``sellable`` reason instead of vanishing.
        """
        await ExactAttributeEngine._gate(session, scope)
        held = ExactAttributeEngine._held(scope)
        predicates = ExactAttributeEngine._predicates(scope, query, held)
        stmt = ExactAttributeEngine._base_select(scope, predicates, held).where(
            ProductVariant.tenant_id == scope.tenant_id,
            Product.tenant_id == scope.tenant_id,
            ProductVariant.id == variant_id,
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            raise NotFoundError("variant not found")
        (variant,) = await ExactAttributeEngine._rows_to_variants(session, scope, query, [row])
        return ExactExplanation(
            variant=variant, matched=all(r.matched for r in variant.reasons)
        )

    # -- gates ---------------------------------------------------------------

    @staticmethod
    async def _gate(session: AsyncSession, scope: ExactScope) -> None:
        if not exact_attributes_enabled():
            raise ExactAttributesDisabled(
                "exact attribute engine is disabled; use the current path"
            )
        if scope.surface != "customer" and not (
            _MERCHANT_READ_PERMISSIONS & scope.permission_codes
        ):
            raise PermissionDeniedError(
                f"surface {scope.surface!r} requires a merchant read permission"
            )
        if scope.warehouse_ids is not None:
            if not scope.warehouse_ids:
                raise PermissionDeniedError("no branch access in scope")
            found = set(
                (
                    await session.execute(
                        select(_Warehouse.c.id).where(
                            _Warehouse.c.tenant_id == scope.tenant_id,
                            _Warehouse.c.id.in_(scope.warehouse_ids),
                        )
                    )
                ).scalars()
            )
            if found != set(scope.warehouse_ids):
                # A foreign or stale branch id must not read as an empty
                # shelf (the pos stock-view precedent): not found.
                raise NotFoundError("warehouse not found")

    # -- query construction ---------------------------------------------------

    @staticmethod
    def _held(scope: ExactScope):
        """Per-variant stock aggregates over the scoped warehouses only."""
        balance = _InventoryBalance.c
        available_each = func.greatest(
            balance.on_hand - balance.quarantined - balance.reserved, 0
        )
        stmt = (
            select(
                balance.variant_id.label("variant_id"),
                func.count().label("balance_rows"),
                func.coalesce(func.sum(balance.on_hand), 0).label("on_hand"),
                func.coalesce(func.sum(balance.reserved), 0).label("reserved"),
                func.coalesce(func.sum(balance.quarantined), 0).label("quarantined"),
                func.coalesce(func.sum(available_each), 0).label("available"),
                func.array_agg(balance.warehouse_id)
                .filter(available_each > 0)
                .label("branch_ids_with_stock"),
            )
            .where(balance.tenant_id == scope.tenant_id)
            .group_by(balance.variant_id)
        )
        if scope.warehouse_ids is not None:
            stmt = stmt.where(balance.warehouse_id.in_(scope.warehouse_ids))
        return stmt.subquery()

    @staticmethod
    def _effective_price(scope: ExactScope):
        """The unit price the till charges: deepest qty-1 tier, else base."""
        tier = (
            select(ProductPrice.unit_price)
            .where(
                ProductPrice.tenant_id == scope.tenant_id,
                ProductPrice.variant_id == ProductVariant.id,
                ProductPrice.currency == scope.currency,
                ProductPrice.min_quantity <= 1,
            )
            .order_by(ProductPrice.min_quantity.desc(), ProductPrice.id)
            .limit(1)
            .scalar_subquery()
        )
        return func.coalesce(tier, ProductVariant.price)

    @staticmethod
    def _base_select(scope: ExactScope, predicates: Mapping[str, tuple[Any, Any]], held):
        columns = [
            ProductVariant.id.label("variant_id"),
            ProductVariant.product_id.label("product_id"),
            Product.title.label("title"),
            Product.season.label("season"),
            Product.material.label("material"),
            Product.status.label("status"),
            ProductVariant.sku.label("sku"),
            ProductVariant.option_values.label("option_values"),
            ProductVariant.is_active.label("is_active"),
            ProductVariant.compare_at_price.label("compare_at_price"),
            ExactAttributeEngine._effective_price(scope).label("effective_price"),
            func.coalesce(held.c.balance_rows, 0).label("balance_rows"),
            func.coalesce(held.c.on_hand, 0).label("on_hand"),
            func.coalesce(held.c.reserved, 0).label("reserved"),
            func.coalesce(held.c.quarantined, 0).label("quarantined"),
            func.coalesce(held.c.available, 0).label("available"),
            held.c.branch_ids_with_stock.label("branch_ids_with_stock"),
        ]
        for name, (expr, _wanted) in predicates.items():
            columns.append(func.coalesce(expr, False).label(f"pred_{name}"))
        return (
            select(*columns)
            .join(
                Product,
                and_(
                    Product.id == ProductVariant.product_id,
                    Product.tenant_id == ProductVariant.tenant_id,
                ),
            )
            .outerjoin(held, held.c.variant_id == ProductVariant.id)
        )

    @staticmethod
    def _digit_fold(expr):
        """Stored Arabic-Indic/Persian digits read as ASCII (مقاس ٣٢ = 32)."""
        return func.translate(expr, "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

    @staticmethod
    def _option_predicate(keys: Sequence[str], wanted: Sequence[str]):
        """This variant's own option value equals a wanted value.

        Anchored Arabic-tolerant equality (أحمر = احمر, بيج = beige, the
        core/sql synonym rules) — never a substring, never the title, never
        a sibling variant. Values only: the JSONB keys themselves match
        nothing.
        """
        arms = []
        for value in wanted:
            pattern = f"^{arabic_regex(value)}$"
            for key in keys:
                arms.append(
                    ExactAttributeEngine._digit_fold(
                        func.btrim(ProductVariant.option_values.op("->>")(key))
                    ).op("~*")(pattern)
                )
        return or_(*arms)

    @staticmethod
    def _predicates(
        scope: ExactScope, query: ExactAttributeQuery, held
    ) -> dict[str, tuple[Any, Any]]:
        """name -> (SQL predicate on one variant row, wanted-for-explanation).

        The same expressions filter the search AND fill the reasons, so an
        explanation can never disagree with the filter that produced it.
        """
        available = func.coalesce(held.c.available, 0)
        tracked = func.coalesce(held.c.balance_rows, 0) > 0
        predicates: dict[str, tuple[Any, Any]] = {
            # Sellable truth for every surface: an archived product or an
            # inactive variant is not an answer, whatever else matches.
            "sellable": (
                and_(ProductVariant.is_active.is_(True), Product.status == "active"),
                "active product and variant",
            )
        }
        if query.sizes:
            predicates["size"] = (
                ExactAttributeEngine._option_predicate(_SIZE_KEYS, query.sizes),
                list(query.sizes),
            )
        if query.colors:
            predicates["color"] = (
                ExactAttributeEngine._option_predicate(_COLOR_KEYS, query.colors),
                list(query.colors),
            )
        if query.materials:
            predicates["material"] = (
                func.lower(func.btrim(func.coalesce(Product.material, ""))).in_(
                    [m.casefold() for m in query.materials]
                ),
                list(query.materials),
            )
        if query.seasons:
            predicates["season"] = (
                func.lower(func.btrim(func.coalesce(Product.season, ""))).in_(
                    [s.casefold() for s in query.seasons]
                ),
                list(query.seasons),
            )
        if query.price_min is not None or query.price_max is not None:
            price = ExactAttributeEngine._effective_price(scope)
            arms = []
            if query.price_min is not None:
                arms.append(price >= query.price_min)
            if query.price_max is not None:
                arms.append(price <= query.price_max)
            predicates["price"] = (
                and_(*arms),
                {
                    "min": None if query.price_min is None else _money(query.price_min),
                    "max": None if query.price_max is None else _money(query.price_max),
                    "currency": scope.currency,
                },
            )
        if query.sku is not None:
            predicates["sku"] = (
                ExactAttributeEngine._digit_fold(
                    func.coalesce(ProductVariant.sku, "")
                ).op("~*")(f"^{arabic_regex(query.sku)}$"),
                query.sku,
            )
        if query.barcode is not None:
            predicates["barcode"] = (
                select(ProductIdentifier.id)
                .where(
                    ProductIdentifier.tenant_id == scope.tenant_id,
                    ProductIdentifier.variant_id == ProductVariant.id,
                    ProductIdentifier.type.in_(_SCAN_TYPES),
                    ProductIdentifier.value == query.barcode,
                )
                .exists(),
                query.barcode,
            )
        if query.availability == "in_stock" or query.min_available > 0:
            floor = max(1, query.min_available)
            predicates["availability"] = (available >= floor, {"min_available": floor})
        elif query.availability == "out_of_stock":
            # Tracked at zero. Untracked (no balance row in scope) is
            # unknown stock, and calling it "out" would be a lie.
            predicates["availability"] = (
                and_(tracked, available == 0),
                {"state": "out_of_stock"},
            )
        return predicates

    @staticmethod
    def _ordering(scope: ExactScope, query: ExactAttributeQuery, held):
        available = func.coalesce(held.c.available, 0)
        arms = []
        if query.sku is not None:
            arms.append(
                func.lower(func.btrim(func.coalesce(ProductVariant.sku, "")))
                == query.sku.casefold()
            )
        if query.barcode is not None:
            arms.append(
                select(ProductIdentifier.id)
                .where(
                    ProductIdentifier.tenant_id == scope.tenant_id,
                    ProductIdentifier.variant_id == ProductVariant.id,
                    ProductIdentifier.type.in_(_SCAN_TYPES),
                    ProductIdentifier.value == query.barcode,
                )
                .exists()
            )
        ordering = []
        if arms:
            ordering.append(case((or_(*arms), 1), else_=0).desc())
        ordering.extend(
            [
                case((available > 0, 1), else_=0).desc(),
                func.lower(Product.title),
                ProductVariant.sku.asc().nulls_last(),
                ProductVariant.id,
            ]
        )
        return tuple(ordering)

    # -- row shaping ------------------------------------------------------------

    @staticmethod
    async def _barcodes(
        session: AsyncSession, scope: ExactScope, variant_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        if not variant_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    ProductIdentifier.variant_id,
                    ProductIdentifier.type,
                    ProductIdentifier.value,
                ).where(
                    ProductIdentifier.tenant_id == scope.tenant_id,
                    ProductIdentifier.variant_id.in_(list(variant_ids)),
                    ProductIdentifier.type.in_(_SCAN_TYPES),
                )
            )
        ).all()
        best: dict[uuid.UUID, tuple[int, str]] = {}
        for variant_id, kind, value in rows:
            rank = _SCAN_TYPES.index(kind)
            if variant_id not in best or rank < best[variant_id][0]:
                best[variant_id] = (rank, value)
        return {vid: value for vid, (_rank, value) in best.items()}

    @staticmethod
    async def _rows_to_variants(
        session: AsyncSession,
        scope: ExactScope,
        query: ExactAttributeQuery | None,
        rows: Sequence[Any],
    ) -> list[ExactVariant]:
        barcodes = await ExactAttributeEngine._barcodes(
            session, scope, [row.variant_id for row in rows]
        )
        hydrated_at = datetime.now(UTC)
        customer = scope.surface == "customer"
        variants: list[ExactVariant] = []
        for row in rows:
            options = dict(row.option_values or {})
            tracked = int(row.balance_rows) > 0
            available = int(row.available)
            availability = (
                "unknown" if not tracked else "in_stock" if available > 0 else "out_of_stock"
            )
            barcode = barcodes.get(row.variant_id)
            if query is not None and query.barcode is not None and barcode != query.barcode:
                # The variant matched the asked code even when a higher-
                # priority label code exists; report the code that matched.
                barcode = query.barcode if getattr(row, "pred_barcode", False) else barcode
            reasons: tuple[ExactReason, ...] = ()
            if query is not None:
                reasons = ExactAttributeEngine._reasons(
                    scope, query, row, options, barcode, availability, available, tracked
                )
            variants.append(
                ExactVariant(
                    variant_id=row.variant_id,
                    product_id=row.product_id,
                    title=row.title,
                    sku=row.sku,
                    barcode=barcode,
                    size=_option_actual(options, _SIZE_KEYS),
                    color=_option_actual(options, _COLOR_KEYS),
                    options=options,
                    material=row.material,
                    season=row.season,
                    price=_money(row.effective_price),
                    compare_at_price=(
                        None if row.compare_at_price is None else _money(row.compare_at_price)
                    ),
                    currency=scope.currency,
                    availability=availability,
                    tracked=tracked,
                    on_hand=None if customer else int(row.on_hand),
                    reserved=None if customer else int(row.reserved),
                    quarantined=None if customer else int(row.quarantined),
                    available=None if customer else available,
                    branch_ids_with_stock=(
                        ()
                        if customer
                        else tuple(uuid.UUID(str(b)) for b in (row.branch_ids_with_stock or ()))
                    ),
                    reasons=reasons,
                    hydrated_at=hydrated_at,
                )
            )
        return variants

    @staticmethod
    def _reasons(
        scope: ExactScope,
        query: ExactAttributeQuery,
        row: Any,
        options: Mapping[str, Any],
        barcode: str | None,
        availability: str,
        available: int,
        tracked: bool,
    ) -> tuple[ExactReason, ...]:
        customer = scope.surface == "customer"
        actuals: dict[str, Any] = {
            "sellable": (
                "active" if row.is_active and row.status == "active" else f"{row.status}/"
                f"{'active' if row.is_active else 'inactive'} variant"
            ),
            "size": _option_actual(options, _SIZE_KEYS),
            "color": _option_actual(options, _COLOR_KEYS),
            "material": row.material,
            "season": row.season,
            "price": _money(row.effective_price),
            "sku": row.sku,
            "barcode": barcode,
            "availability": (
                availability
                if customer
                else {"state": availability, "available": available, "tracked": tracked}
            ),
        }
        wanted: dict[str, Any] = {
            "sellable": "active product and variant",
            "size": list(query.sizes),
            "color": list(query.colors),
            "material": list(query.materials),
            "season": list(query.seasons),
            "price": {
                "min": None if query.price_min is None else _money(query.price_min),
                "max": None if query.price_max is None else _money(query.price_max),
                "currency": scope.currency,
            },
            "sku": query.sku,
            "barcode": query.barcode,
            "availability": (
                {"min_available": max(1, query.min_available)}
                if query.availability == "in_stock" or query.min_available > 0
                else {"state": "out_of_stock"}
            ),
        }
        reasons = []
        for name in (
            "sellable",
            "size",
            "color",
            "material",
            "season",
            "price",
            "sku",
            "barcode",
            "availability",
        ):
            matched = getattr(row, f"pred_{name}", None)
            if matched is None:
                continue  # attribute not requested: no verdict to explain
            reasons.append(
                ExactReason(
                    attribute=name,
                    wanted=wanted[name],
                    actual=actuals[name],
                    matched=bool(matched),
                )
            )
        return tuple(reasons)


async def search_exact_attributes(
    session: AsyncSession,
    ctx: Any,
    surface: ExactSurface,
    raw_query: Mapping[str, Any],
    *,
    warehouse_ids: Sequence[uuid.UUID] | None = None,
) -> ExactPage:
    """One-call adapter for search / assistant / cashier / customer surfaces.

    ``raw_query`` is the untrusted part (model or client arguments) and is
    strict-parsed; tenant, permissions, currency and branch come from the
    authenticated context and the server-resolved ``warehouse_ids``.
    """
    scope = ExactScope.from_context(ctx, surface, warehouse_ids=warehouse_ids)
    return await ExactAttributeEngine.search(
        session, scope, ExactAttributeEngine.parse_query(raw_query)
    )
