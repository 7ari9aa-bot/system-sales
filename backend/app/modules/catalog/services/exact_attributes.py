"""Exact Attribute Engine — hard structured filters over the live catalogue.

This is the structured half of product search (HAMED, 2026-12-12: "BM25 +
PostgreSQL + Trigram وExact Attribute Engine"). The lexical half
(``app.core.search`` / the BM25-like re-ranker) finds candidates by words;
this engine answers the questions words cannot: this size, this colour,
this fabric, this season, at most this price, actually in stock at this
branch, this SKU, this barcode. Every condition here is a HARD filter —
a variant that violates one is never returned, however well its title
matches — and price/stock are read fresh from ``product_variants.price``
and ``inventory_balances`` in the same query that returns the hit, so a
result can never quote a stale indexed price or a stock level copied
into an embedding. Price and stock must never enter any text index or
embedding document; they live here and only here.

Semantics, deliberately narrow:

- Colour/size match the variant's ``option_values`` under either key
  spelling the catalogue uses (``color``/``اللون``, ``size``/``المقاس``),
  value equality after trim + case-fold. No synonyms, no stemming, no
  fuzzy: «أحمر» does not match «نبيتي» here. Bridging spellings is the
  lexical/trigram arm's job; this engine is the part that must not guess.
- Material/season match the product columns the same way (trim +
  case-fold equality), mirroring ``CatalogService.search_products``.
- Availability is ``on_hand - quarantined - reserved`` summed over the
  requested warehouses (all warehouses when none are named) — the same
  definition ``InventoryBalance`` documents. A variant with no balance
  row has availability 0, not "unknown".
- SKU matches case-insensitively and exactly; barcode matches a
  ``product_identifiers.value`` exactly. Either one pins its variant to
  the front of the result (exact-first), ahead of every other ordering.
- Tenant comes from the caller (server-side session context), never from
  query text, and every table in the query carries an explicit
  ``tenant_id`` filter on top of row-level security.

Fusion contract for the semantic/visual channels that arrive later from
the second Lightning account (Qwen3-Embedding / MODA / PP-OCR — NOT
installed or called from here): those channels produce ranked variant
ids; :func:`merge_external_channels` fuses them with reciprocal rank
fusion and, when hard filters were applied, drops any candidate outside
the exact-attribute allowed set, so a semantic hit can never resurrect
a variant the filters excluded (wrong size, out of stock, another
tenant's product — another tenant's id is simply never in the set).
No live connection to those models exists in this module.

Behind ``PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED`` (default off): no
route or agent tool calls this yet; the flag gates the future surface,
the engine itself is a pure read.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_COLOR_KEYS = ("color", "اللون")
_SIZE_KEYS = ("size", "المقاس")
_MAX_LIMIT = 200


@dataclass(frozen=True)
class ExactAttributeQuery:
    """Hard filters. Every field set is a condition a hit must satisfy."""

    colors: tuple[str, ...] = ()
    sizes: tuple[str, ...] = ()
    material: str | None = None
    season: str | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    in_stock_only: bool = False
    min_available: int = 0
    warehouse_ids: tuple[uuid.UUID, ...] = ()
    sku: str | None = None
    barcode: str | None = None
    status: str = "active"
    limit: int = 50

    def validate(self) -> None:
        if self.price_min is not None and self.price_max is not None:
            if self.price_min > self.price_max:
                raise ValueError("price_min must not exceed price_max")
        if self.min_available < 0:
            raise ValueError("min_available must not be negative")
        if not self.status.strip():
            raise ValueError("status must not be blank")


@dataclass(frozen=True)
class ExactVariantHit:
    product_id: uuid.UUID
    variant_id: uuid.UUID
    title: str
    sku: str | None
    option_values: dict
    price: Decimal  # fresh from product_variants, never indexed
    available: int  # fresh from inventory_balances, never indexed
    exact_pin: bool  # SKU/barcode exact match — always ordered first
    matched: tuple[str, ...] = field(default_factory=tuple)


def _option_clause(keys: tuple[str, ...], values: tuple[str, ...], prefix: str, binds: dict) -> str:
    """One of ``keys`` in option_values equals one of ``values``.

    Written as direct ``option_values->>'key'`` expressions, not
    ``jsonb_each_text`` EXISTS, so the functional indexes in migration
    fe2026121208 (tenant + lower(trim(option_values->>'color')) etc.)
    can serve each arm. Keys are our constants, never user input;
    values ride as bound parameters.
    """
    value_binds = []
    for i, value in enumerate(values):
        binds[f"{prefix}_v{i}"] = value.strip().lower()
        value_binds.append(f":{prefix}_v{i}")
    arms = [
        f"lower(trim(coalesce(v.option_values->>'{key}', ''))) IN ({', '.join(value_binds)})"
        for key in keys
    ]
    return f"({' OR '.join(arms)})"


async def exact_attribute_search(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: ExactAttributeQuery,
) -> list[ExactVariantHit]:
    """Variants satisfying EVERY hard filter, exact SKU/barcode first.

    One query, tenant-scoped on every table. Deterministic order:
    exact pin, then title, then variant id.
    """
    query.validate()
    binds: dict = {
        "t": tenant_id,
        "status": query.status,
        "limit": max(1, min(query.limit, _MAX_LIMIT)),
    }
    clauses = [
        "p.tenant_id = :t",
        "v.tenant_id = :t",
        "v.product_id = p.id",
        "p.status = :status",
        "v.is_active IS TRUE",
    ]
    matched: list[str] = []

    colors = tuple(c for c in (c.strip() for c in query.colors) if c)
    if colors:
        clauses.append(_option_clause(_COLOR_KEYS, colors, "color", binds))
        matched.append("color")
    sizes = tuple(s for s in (s.strip() for s in query.sizes) if s)
    if sizes:
        clauses.append(_option_clause(_SIZE_KEYS, sizes, "size", binds))
        matched.append("size")
    if query.material and query.material.strip():
        binds["material"] = query.material.strip().lower()
        clauses.append("lower(trim(coalesce(p.material, ''))) = :material")
        matched.append("material")
    if query.season and query.season.strip():
        binds["season"] = query.season.strip().lower()
        clauses.append("lower(trim(coalesce(p.season, ''))) = :season")
        matched.append("season")
    if query.price_min is not None:
        binds["price_min"] = query.price_min
        clauses.append("v.price >= :price_min")
        matched.append("price_min")
    if query.price_max is not None:
        binds["price_max"] = query.price_max
        clauses.append("v.price <= :price_max")
        matched.append("price_max")

    pin_terms: list[str] = []
    if query.sku and query.sku.strip():
        binds["sku"] = query.sku.strip().lower()
        clauses.append("lower(coalesce(v.sku, '')) = :sku")
        pin_terms.append("lower(coalesce(v.sku, '')) = :sku")
        matched.append("sku")
    if query.barcode and query.barcode.strip():
        binds["barcode"] = query.barcode.strip()
        barcode_exists = (
            "EXISTS (SELECT 1 FROM product_identifiers pi "
            "WHERE pi.tenant_id = :t AND pi.variant_id = v.id AND pi.value = :barcode)"
        )
        clauses.append(barcode_exists)
        pin_terms.append(barcode_exists)
        matched.append("barcode")
    pin_expr = f"({' OR '.join(pin_terms)})" if pin_terms else "FALSE"

    warehouse_clause = ""
    if query.warehouse_ids:
        wh_binds = []
        for i, warehouse_id in enumerate(query.warehouse_ids):
            binds[f"wh{i}"] = warehouse_id
            wh_binds.append(f":wh{i}")
        warehouse_clause = f" AND ib.warehouse_id IN ({', '.join(wh_binds)})"
        matched.append("warehouse")

    min_available = max(query.min_available, 1 if query.in_stock_only else 0)
    if min_available > 0:
        matched.append("in_stock")

    sql = (
        "SELECT p.id AS product_id, v.id AS variant_id, p.title, v.sku, "
        "v.option_values, v.price, "
        "coalesce(stock.available, 0) AS available, "
        f"{pin_expr} AS exact_pin "
        "FROM products p JOIN product_variants v ON v.product_id = p.id "
        "LEFT JOIN ("
        "SELECT ib.variant_id, "
        "sum(ib.on_hand - ib.quarantined - ib.reserved) AS available "
        "FROM inventory_balances ib "
        f"WHERE ib.tenant_id = :t{warehouse_clause} "
        "GROUP BY ib.variant_id"
        ") stock ON stock.variant_id = v.id "
        f"WHERE {' AND '.join(clauses)} "
        "AND coalesce(stock.available, 0) >= :min_available "
        "ORDER BY exact_pin DESC, p.title ASC, v.id ASC LIMIT :limit"
    )
    binds["min_available"] = min_available
    rows = (await session.execute(text(sql), binds)).all()
    return [
        ExactVariantHit(
            product_id=r.product_id,
            variant_id=r.variant_id,
            title=r.title,
            sku=r.sku,
            option_values=dict(r.option_values or {}),
            price=Decimal(str(r.price)),
            available=int(r.available),
            exact_pin=bool(r.exact_pin),
            matched=tuple(matched),
        )
        for r in rows
    ]


@dataclass(frozen=True)
class ExternalCandidate:
    """One ranked candidate from a future semantic/visual/OCR channel.

    The channel name is the producer's own label (e.g. ``"text_embedding"``,
    ``"image"``, ``"ocr"``); this contract does not know or call the model
    behind it. ``rank`` is 1-based within that channel.
    """

    variant_id: uuid.UUID
    channel: str
    rank: int


@dataclass(frozen=True)
class FusedHit:
    variant_id: uuid.UUID
    score: float
    channels: tuple[str, ...]


def merge_external_channels(
    candidates: list[ExternalCandidate],
    *,
    allowed_variant_ids: set[uuid.UUID] | None = None,
    channel_weights: dict[str, float] | None = None,
    rrf_k: int = 60,
    min_score: float = 0.0,
) -> list[FusedHit]:
    """Reciprocal-rank fusion of external channels, hard-filter safe.

    ``allowed_variant_ids`` is the exact-attribute result set when hard
    filters were applied: candidates outside it are dropped, never
    resurrected. ``None`` means no hard filters were applied. Abstention:
    hits scoring below ``min_score`` are omitted, so a weak semantic
    neighbourhood returns empty instead of dressed-up guesses.
    Deterministic: score desc, then variant id.
    """
    weights = channel_weights or {}
    scores: dict[uuid.UUID, float] = {}
    channels: dict[uuid.UUID, set[str]] = {}
    for candidate in candidates:
        if candidate.rank < 1:
            raise ValueError("candidate rank is 1-based")
        if allowed_variant_ids is not None and candidate.variant_id not in allowed_variant_ids:
            continue
        weight = weights.get(candidate.channel, 1.0)
        scores[candidate.variant_id] = scores.get(candidate.variant_id, 0.0) + weight / (
            rrf_k + candidate.rank
        )
        channels.setdefault(candidate.variant_id, set()).add(candidate.channel)
    hits = [
        FusedHit(variant_id=vid, score=score, channels=tuple(sorted(channels[vid])))
        for vid, score in scores.items()
        if score >= min_score
    ]
    hits.sort(key=lambda h: (-h.score, str(h.variant_id)))
    return hits
