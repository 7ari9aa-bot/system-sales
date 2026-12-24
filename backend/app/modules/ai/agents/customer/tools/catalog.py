"""Catalog and vision tools.

search_catalog, get_product_details, get_product_photos and find_product_by_image.

Split out of the former single-file ``customer/tools.py``; the code is unchanged.
"""

from __future__ import annotations

import itertools
import operator
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import reduce
from typing import Literal

from pydantic import Field
from sqlalchemy import case, func, literal_column, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.apparel_axes import axis_for_key, axis_keys, axis_value_variants
from app.core.errors import DomainError, NotFoundError
from app.core.sql import LIKE_ESCAPE, like_pattern
from app.core.storage import get_storage
from app.modules.ai.agents.customer.tools._shared import (
    _money,
    _StrictArgs,
    sellable_product_statuses,
)
from app.modules.ai.agents.customer.vision.schemas import ImageKind
from app.modules.ai.models import IncomingStock


# Cross-module seams, one lazy import site per module (module-boundary
# ratchet): function-scope so no import cycle is created at load time,
# single accessor so the coupling is declared once, not per call site.
def _catalog_models():
    from app.modules.catalog import models

    return models


def _settings_service():
    from app.modules.settings import service

    return service


def _inventory_models():
    from app.modules.inventory import models

    return models


#: "قليل" is the top of the low-stock band. A constant, like the vision
#: thresholds — the model never derives scarcity itself.
LOW_STOCK_THRESHOLD = 5


#: Western digits ON PURPOSE: grounding folds Arabic-Indic digits in the
#: REPLY, but matches FACT strings verbatim — an Arabic-Indic label would
#: never ground the numeral the model writes.
_ARABIC_MONTHS = {
    1: "يناير",
    2: "فبراير",
    3: "مارس",
    4: "أبريل",
    5: "مايو",
    6: "يونيو",
    7: "يوليو",
    8: "أغسطس",
    9: "سبتمبر",
    10: "أكتوبر",
    11: "نوفمبر",
    12: "ديسمبر",
}


def _restock_label(expected_on: date, confidence: str) -> str:
    """The ready-to-say restock phrase (ISO dates are NOT quotable facts).

    The fact ledger excludes ISO date strings, so a raw ``2026-10-25`` would
    leave the model's "25 أكتوبر" ungrounded and the reply blocked. The tool
    phrases the date itself, with the certainty baked in: confirmed rows say
    so, expected rows get the hedge. The model only repeats it.
    """
    label = f"{expected_on.day} {_ARABIC_MONTHS[expected_on.month]} {expected_on.year}"
    if confidence == "confirmed":
        return f"مؤكد: {label}"
    return f"متوقع حوالي {label}"


async def _selling_warehouse_ids(
    session: AsyncSession, tenant_id: uuid.UUID
) -> list[uuid.UUID] | None:
    """The shelves the cashier actually sells from, or None when no till exists.

    The POS reads ONE warehouse per profile (``PosProfile.warehouse_id``). The
    agent must quote the same shelves, otherwise a second warehouse (back
    store, returns) makes it say "متوفر" for goods the till cannot sell. A shop
    with no active POS profile yet keeps the old behaviour (all warehouses).
    """
    # A parameter-bound read of the till's table, not an import of pos.models:
    # `ai -> pos` would close a module cycle (tests/test_module_boundaries.py).
    result = await session.execute(
        text(
            "SELECT DISTINCT warehouse_id FROM pos_profiles "
            "WHERE tenant_id = :tenant_id AND is_active"
        ),
        {"tenant_id": tenant_id},
    )
    return list(result.scalars()) or None


async def _unit_prices(
    session: AsyncSession, tenant_id: uuid.UUID, variants: list
) -> dict[uuid.UUID, Decimal]:
    """Price for ONE unit, exactly as the cashier prices it (tier ladder, qty 1)."""
    from app.core.tenancy import resolve_tenant_currency
    from app.modules.catalog.service import CatalogService

    if not variants:
        return {}
    currency = await resolve_tenant_currency(session, tenant_id)
    ladders = await CatalogService.price_tiers_for_many(
        session, tenant_id, [v.id for v in variants], currency=currency
    )
    return {
        v.id: CatalogService.tiered_unit_price(v.price, ladders.get(v.id, []), 1) for v in variants
    }


async def _price_currency(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    """The currency every price fact is denominated in.

    A bare price number forces the model to guess جنيه/ريال (team2
    customer P2-9 residual): every price this module emits carries its
    currency beside it, resolved the same way ``_unit_prices`` resolves
    the tier ladder's currency.
    """
    from app.core.tenancy import resolve_tenant_currency

    return await resolve_tenant_currency(session, tenant_id)


async def _availability_map(
    session: AsyncSession, tenant_id: uuid.UUID, variant_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict]:
    """Stock status + restock phrase per variant, computed SERVER-SIDE.

    Status vocabulary: متوفر / قليل / خلص / هيتجدد. The model phrases what
    this returns; it never derives the raw quantity. In the low band
    (قليل/خلص/هيتجدد) the exact sellable count rides along as
    ``available_quantity``: "عايز 10" against 3 on the shelf is a quantity
    question a status word cannot answer honestly, and grounding rightly
    withheld every reply that stated the 3 no tool had returned. Above
    the band the count stays hidden — متوفر is the whole answer there, and
    the shop's full depth is not the customer's business. The restock
    label rides the earliest OPEN incoming_stock row, certainty included.
    Available is on_hand − quarantined − reserved (inventory/models.py):
    units held for inspection are on the shelf but NOT sellable, and
    counting them told customers «متوفر» for stock the till cannot sell.
    """
    out: dict[uuid.UUID, dict] = {}
    if not variant_ids:
        return out

    InventoryBalance = _inventory_models().InventoryBalance

    selling = await _selling_warehouse_ids(session, tenant_id)
    balance_conditions = [
        InventoryBalance.tenant_id == tenant_id,
        InventoryBalance.variant_id.in_(variant_ids),
    ]
    if selling is not None:
        balance_conditions.append(InventoryBalance.warehouse_id.in_(selling))
    balance_rows = (
        await session.execute(
            select(
                InventoryBalance.variant_id,
                func.coalesce(
                    func.sum(
                        InventoryBalance.on_hand
                        - InventoryBalance.quarantined
                        - InventoryBalance.reserved
                    ),
                    0,
                ),
                func.max(InventoryBalance.updated_at),
            )
            .where(*balance_conditions)
            .group_by(InventoryBalance.variant_id)
        )
    ).all()
    available = {row[0]: (int(row[1]), row[2]) for row in balance_rows}

    restock_rows = (
        await session.execute(
            select(IncomingStock)
            .where(
                IncomingStock.tenant_id == tenant_id,
                IncomingStock.variant_id.in_(variant_ids),
                IncomingStock.status == "open",
            )
            .order_by(IncomingStock.expected_on.asc())
        )
    ).scalars()
    earliest: dict[uuid.UUID, IncomingStock] = {}
    for row in restock_rows:
        earliest.setdefault(row.variant_id, row)

    for variant_id in variant_ids:
        qty, updated_at = available.get(variant_id, (0, None))
        restock = earliest.get(variant_id)
        if qty > LOW_STOCK_THRESHOLD:
            status = "متوفر"
        elif qty > 0:
            status = "قليل"
        elif restock is not None:
            status = "هيتجدد"
        else:
            status = "خلص"
        # The restock label only matters when the shelf is empty — attaching
        # it to an in-stock variant invites the model to promise an incoming
        # shipment for something the customer can buy today. The day count
        # obeys the same gate, and an overdue expectation (expected_on in
        # the past, still "open") yields no count at all: "after -3 days"
        # is not a fact the model may quote.
        restock_days = (
            (restock.expected_on - datetime.now(UTC).date()).days
            if restock is not None and status in ("خلص", "هيتجدد")
            else None
        )
        out[variant_id] = {
            "status": status,
            # Exact count only where it decides the answer (see docstring);
            # None above the low band so no figure exists to quote.
            "available_quantity": qty if qty <= LOW_STOCK_THRESHOLD else None,
            "restock_label": _restock_label(restock.expected_on, restock.confidence)
            if restock is not None and status in ("خلص", "هيتجدد")
            else None,
            # The model can only say "after 7 days" if 7 is a fact — a raw
            # integer here is what makes the arithmetic quotable.
            "restock_in_days": restock_days
            if restock_days is not None and restock_days >= 0
            else None,
            "updated_at": updated_at.isoformat() if updated_at is not None else None,
        }
    return out


def _axis_condition(jsonb_column, axis: str, value: object):
    """One size/colour filter against a JSONB column, in any spelling.

    The model passes what the customer said (المقاس: لارج، اللون: الأسود);
    the variant may store {"size": "L", "color": "black"}. Exact JSONB
    containment between those worlds matched nothing. The resolver
    (app.core.apparel_axes) expands the requested value to every stored
    spelling and the axis to every stored key; matching stays whole-value
    (lower(trim(...)) IN (...)), so size L never admits XL.
    """
    variants = axis_value_variants(axis, value)
    return or_(
        *(func.lower(func.trim(jsonb_column[key].astext)).in_(variants) for key in axis_keys(axis))
    )


class SearchCatalogArgs(_StrictArgs):
    query: str = Field(min_length=1, max_length=255)
    attributes: dict[str, str | int | float | bool] | None = None
    option_values: dict[str, str | int | float | bool] | None = None
    limit: int = Field(default=5, ge=1, le=20)


async def _search_catalog_unified(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    query: str,
    attributes: dict[str, object] | None,
    option_values: dict[str, object] | None,
    limit: int,
) -> dict | None:
    """Unified-contract customer search, or None to stay on legacy.

    Only when a search flag is on (both off by default = legacy
    byte-for-byte) and the request is expressible in the contract:
    arbitrary product ``attributes`` and non-colour/size option axes
    stay on the legacy path rather than being silently dropped.
    Tiered pricing, selling-warehouse availability bands and restock
    labels remain the surface post-steps they are today, hydrated for
    the contract's matched variants in contract order.
    """
    from app.modules.catalog.services.product_search import (
        search_products_unified,
        unified_search_enabled,
    )

    if attributes or not unified_search_enabled("customer_agent"):
        return None
    colors: tuple[str, ...] = ()
    sizes: tuple[str, ...] = ()
    for key, value in (option_values or {}).items():
        axis = axis_for_key(key)
        if axis is None:
            return None
        # Expand to every stored spelling (لارج → L/large/لارج, الأسود →
        # black/سوداء/…): neither unified engine knows Arabic size/colour
        # synonyms, and the filter tuples are OR within an axis.
        variants = axis_value_variants(axis, value)
        if axis == "color":
            colors = (*colors, *variants)
        else:
            sizes = (*sizes, *variants)

    SettingsService = _settings_service().SettingsService

    settings = SettingsService(session, tenant_id)
    show_prices = await settings.value("customer_agent.show_prices")
    show_stock = await settings.value("customer_agent.show_stock")
    show_out_of_stock = await settings.value("catalog.show_out_of_stock")

    from app.core.product_search_contract import (
        Audience,
        ProductSearchFilters,
        ProductSearchRequest,
        SearchContext,
        Surface,
    )

    # Over-fetch when out-of-stock rows will be dropped below: the contract
    # filters on ITS availability (every warehouse), but the drop here is
    # on the SELLING shelves (quarantine included), so filtering after a
    # `limit`-sized page returned short pages while in-stock matches sat
    # beyond the cut.
    fetch_limit = max(1, min(limit, 200)) if show_out_of_stock else max(1, min(limit * 4, 200))
    result = await search_products_unified(
        session,
        SearchContext(
            tenant_id=tenant_id,
            surface=Surface.CUSTOMER_AGENT,
            audience=Audience.CUSTOMER,
            show_prices=bool(show_prices),
            show_stock=bool(show_stock),
            show_out_of_stock=bool(show_out_of_stock),
        ),
        ProductSearchRequest(
            query=query,
            filters=ProductSearchFilters(colors=colors, sizes=sizes),
            limit=fetch_limit,
        ),
    )
    if result.abstained or not result.hits:
        return {
            "total_matches": 0,
            "results": [],
            "hint": "مفيش مطابق — جرب كلمة واحدة بس، أو تهجئة مختلفة للكلمة، أو شيل الفلاتر.",
        }
    Product = _catalog_models().Product
    ProductVariant = _catalog_models().ProductVariant

    variant_ids = [
        h.matched_variant.variant_id for h in result.hits if h.matched_variant.variant_id
    ]
    rows = (
        await session.execute(
            select(ProductVariant, Product.title)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.id.in_(variant_ids),
                ProductVariant.is_active.is_(True),
                Product.status.in_(sellable_product_statuses()),
            )
        )
    ).all()
    by_variant = {variant.id: (variant, title) for variant, title in rows}
    ordered = [by_variant[vid] for vid in variant_ids if vid in by_variant]
    availability = await _availability_map(
        session, tenant_id, [variant.id for variant, _ in ordered]
    )
    total_is_minimum = False
    if not show_out_of_stock:
        ordered = [
            (variant, title)
            for variant, title in ordered
            if availability.get(variant.id, {}).get("status") not in ("خلص", "هيتجدد")
        ]
        # total_matches must count what the customer may actually see:
        # distinct in-stock PRODUCTS in the fetched window (the legacy
        # path's semantics). candidates_considered counts pre-filter
        # candidates, out-of-stock included, so it overstated the shelf.
        # A full window means more may sit beyond it — say so instead of
        # presenting a lower bound as the total.
        total_matches = len({variant.product_id for variant, _ in ordered})
        total_is_minimum = result.truncated or len(result.hits) >= fetch_limit
        ordered = ordered[:limit]
    else:
        # E13 honesty: candidates_considered counts pre-filter
        # candidates (inactive/withdrawn variants included), so
        # max(len, candidates) presented a number larger than anything
        # the customer could be shown as the total. Count distinct
        # sellable PRODUCTS actually in the fetched window — the same
        # semantics as the out-of-stock-hidden branch — and flag the
        # total as a minimum when the fetch window filled/truncated,
        # because more matches may sit beyond the cap.
        total_matches = len({variant.product_id for variant, _ in ordered})
        total_is_minimum = result.truncated or len(result.hits) >= fetch_limit
        ordered = ordered[:limit]
    prices = (
        await _unit_prices(session, tenant_id, [variant for variant, _ in ordered])
        if show_prices
        else {}
    )
    currency = await _price_currency(session, tenant_id) if prices else None
    out = {
        "total_matches": total_matches,
        **({"total_matches_is_minimum": True} if total_is_minimum else {}),
        "results": [
            {
                "variant_id": str(variant.id),
                "product_id": str(variant.product_id),
                "title": variant.title or product_title,
                # The product's own name: variant.title is often just
                # the size ("M"), so without this the model never sees
                # what the product IS — and entity grounding rightly
                # refuses a material/colour word from its name.
                "product_title": product_title,
                "sku": variant.sku,
                # The variant's identity: without it two sizes/colours of
                # one title are indistinguishable and prices swap freely.
                "option_values": variant.option_values or {},
                **(
                    {"price": _money(prices[variant.id]), "currency": currency}
                    if show_prices
                    else {}
                ),
                **({"availability": availability.get(variant.id)} if show_stock else {}),
            }
            for variant, product_title in ordered
        ],
    }
    if not ordered:
        out["hint"] = "مفيش مطابق — جرب كلمة واحدة بس، أو تهجئة مختلفة للكلمة، أو شيل الفلاتر."
    elif total_is_minimum and len(ordered) < limit:
        # The fetch window filled but drops left a short page: in-stock
        # matches may exist beyond the cap. Say so instead of letting
        # the model present this page as everything there is.
        out["results_may_be_incomplete"] = True
        out["hint"] = (
            "دي مش كل النتائج بالضرورة — فيه مطابقات تانية ممكن تكون بره "
            "نطاق البحث الحالي، جرّب تضيّق البحث بكلمة أو فلتر."
        )
    return out


async def _search_catalog(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    query: str,
    attributes: dict[str, object] | None = None,
    option_values: dict[str, object] | None = None,
    limit: int = 5,
) -> dict:
    """Search + price + availability in ONE call (consolidation by design).

    The three old reads (search, price, stock) were always called together;
    one round trip is cheaper and removes the model's tool-choice burden.
    """
    Product = _catalog_models().Product
    ProductVariant = _catalog_models().ProductVariant

    unified = await _search_catalog_unified(
        session,
        tenant_id,
        query=query,
        attributes=attributes,
        option_values=option_values,
        limit=limit,
    )
    if unified is not None:
        return unified

    # OR per word, not AND across the phrase: "تيشرت أسود مقاس اكس" must
    # still surface the تيشرت even when مقاس اكس matches nothing — the model
    # decides ask-vs-show from total_matches, not from an empty result.
    #
    # Each word gets normalization arms on the LIKE side: the raw form, the
    # form with a leading ال stripped ("الأسود" -> "أسود" — customers write
    # the definite article, catalogs usually don't), and the TAIL with the
    # first two characters dropped ("%حمر%" matches "أحمر" and "احمر" — the
    # hamza only touches the first letter). Words of four characters or more
    # ALSO get a trigram arm (pg_trgm): the near-match is what bridges a
    # mid-word spelling insertion — "تيشرت" finds "تيشيرت" — which prefix
    # and substring arms structurally cannot.
    #
    # Rows are RANKED by how many of the customer's words they matched, so a
    # black-t-shirt ask never opens with chinos that merely share the color.
    def _word_arms(word: str) -> list[str]:
        arms = [word]
        if len(word) >= 4:
            # Drop the first character: the hamza sits there ("احمر" -> "%حمر%"
            # matches "أحمر" and "احمر" alike).
            arms.append(word[1:])
        if len(word) >= 5:
            # Drop two: the definite article ("الأسود" -> "%أسود%").
            arms.append(word[2:])
        return list(dict.fromkeys(arms))

    words = [w for w in query.split() if w][:6] or [query]
    _param_counter = itertools.count()

    def _word_expr(word: str):
        arms = [
            Product.search_ts.op("@@")(func.plainto_tsquery(literal_column("'simple'"), word)),
            Product.title.ilike(like_pattern(word), escape=LIKE_ESCAPE),
            ProductVariant.title.ilike(like_pattern(word), escape=LIKE_ESCAPE),
            ProductVariant.sku.ilike(like_pattern(word), escape=LIKE_ESCAPE),
        ]
        for pattern in _word_arms(word):
            arms += [
                Product.title.ilike(like_pattern(pattern), escape=LIKE_ESCAPE),
                ProductVariant.title.ilike(like_pattern(pattern), escape=LIKE_ESCAPE),
            ]
        if len(word) >= 4:
            # pg_trgm near-match — the migration installs the extension and
            # the GIN trgm indexes; the threshold is loosened to 0.2 because
            # Arabic trigram overlap on a one-letter insertion lands ~0.29.
            arms += [Product.title.op("%")(word), ProductVariant.title.op("%")(word)]
            # Title-LEVEL trigram dilutes as titles grow (a short query word
            # against a long title scores ~0.28, under every threshold). The
            # WORD-to-word comparison is where the signal lives: تيشرت vs
            # تيشيرت scores 0.44 token-to-token on the live catalog — so an
            # EXISTS over the title's own words carries the real match.
            # Unindexed by construction (per-row word split) — fine at
            # catalog scale, revisited if catalogs grow orders of magnitude.
            for col in ("products.title", "product_variants.title"):
                # The column names are OUR constants, never user input; the
                # word rides as a bound parameter. The bindparam name is
                # UNIQUE per (word, column): shared names across arms let a
                # later arm's value leak into an earlier one's text().
                # Deterministic enumeration, NOT hash(): str hash is
                # randomized per process and two words can collide on the
                # same %99999 bucket, silently reusing one word's value.
                param = f"trgm_{next(_param_counter)}_{col.split('.')[0]}"
                arms.append(
                    text(
                        f"EXISTS (SELECT 1 FROM unnest(regexp_split_to_array("
                        f"{col}, '[[:space:]]+')) AS t(w) WHERE w % :{param})"
                    ).bindparams(**{param: word})
                )
        return or_(*arms)

    word_exprs = [_word_expr(word) for word in words]
    conditions = [
        ProductVariant.tenant_id == tenant_id,
        ProductVariant.is_active.is_(True),
        Product.status.in_(sellable_product_statuses()),
        or_(*word_exprs),
    ]
    # Size/colour specs resolve through the Arabic axis resolver (المقاس:
    # لارج finds {"size": "L"}); any other spec keeps exact containment.
    for column, specs in (
        (Product.attributes, attributes),
        (ProductVariant.option_values, option_values),
    ):
        if not specs:
            continue
        exact: dict[str, object] = {}
        for key, value in specs.items():
            axis = axis_for_key(key)
            if axis is None:
                exact[key] = value
            else:
                conditions.append(_axis_condition(column, axis, value))
        if exact:
            conditions.append(column.contains(exact))

    # §settings: read BEFORE counting/fetching — the out-of-stock drop
    # belongs in the query conditions, not after LIMIT. Filtering a
    # limit-sized page in Python returned short (or empty) pages and a
    # total_matches counting products the customer never sees, while
    # in-stock matches sat beyond the cut.
    SettingsService = _settings_service().SettingsService

    show_prices = await SettingsService(session, tenant_id).value("customer_agent.show_prices")
    show_stock = await SettingsService(session, tenant_id).value("customer_agent.show_stock")
    show_out_of_stock = await SettingsService(session, tenant_id).value("catalog.show_out_of_stock")
    if not show_out_of_stock:
        # Same shelf arithmetic as _availability_map, quarantine included:
        # summed (on_hand − quarantined − reserved) over the selling
        # warehouses must be positive. No balance row = out of stock.
        InventoryBalance = _inventory_models().InventoryBalance

        selling = await _selling_warehouse_ids(session, tenant_id)
        balance_conditions = [
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.variant_id == ProductVariant.id,
        ]
        if selling is not None:
            balance_conditions.append(InventoryBalance.warehouse_id.in_(selling))
        in_stock = (
            select(InventoryBalance.variant_id)
            .where(*balance_conditions)
            .group_by(InventoryBalance.variant_id)
            .having(
                func.coalesce(
                    func.sum(
                        InventoryBalance.on_hand
                        - InventoryBalance.quarantined
                        - InventoryBalance.reserved
                    ),
                    0,
                )
                > 0
            )
            .exists()
        )
        conditions.append(in_stock)

    # §settings: customer_agent.show_prices / show_stock gate whether the
    # agent may quote prices or stock to customers, and
    # catalog.show_out_of_stock whether empty shelves may be shown at all.
    # Read BEFORE counting/fetching: the out-of-stock drop belongs in the
    # query conditions, not after LIMIT — filtering a limit-sized page in
    # Python returned short (or empty) pages and a total_matches that
    # counted products the customer was never going to see, while in-stock
    # matches sat beyond the cut. Function-scope import keeps the
    # module-boundary ratchet intact (settings is cross-cutting).
    SettingsService = _settings_service().SettingsService

    show_prices = await SettingsService(session, tenant_id).value("customer_agent.show_prices")
    show_stock = await SettingsService(session, tenant_id).value("customer_agent.show_stock")
    show_out_of_stock = await SettingsService(session, tenant_id).value("catalog.show_out_of_stock")
    if not show_out_of_stock:
        # Same shelf arithmetic as _availability_map: summed
        # (on_hand - reserved) over the selling warehouses must be
        # positive. A variant with no balance row is out of stock.
        InventoryBalance = _inventory_models().InventoryBalance

        selling = await _selling_warehouse_ids(session, tenant_id)
        balance_conditions = [
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.variant_id == ProductVariant.id,
        ]
        if selling is not None:
            balance_conditions.append(InventoryBalance.warehouse_id.in_(selling))
        in_stock = (
            select(InventoryBalance.variant_id)
            .where(*balance_conditions)
            .group_by(InventoryBalance.variant_id)
            .having(
                func.coalesce(func.sum(InventoryBalance.on_hand - InventoryBalance.reserved), 0) > 0
            )
            .exists()
        )
        conditions.append(in_stock)

    # The threshold is transaction-local: the % operator above reads it, and
    # the default 0.3 would miss the very insertions this arm exists for.
    await session.execute(text("SET LOCAL pg_trgm.similarity_threshold = 0.2"))

    # total_matches counts PRODUCTS — "how many things match" is a product
    # question; counting variants inflated it with size/color duplicates.
    total_matches = (
        await session.execute(
            select(func.count(func.distinct(Product.id)))
            .select_from(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(*conditions)
        )
    ).scalar_one()

    # Rank: most of the customer's words matched first, then alphabetical.
    match_score = reduce(operator.add, (case((expr, 1), else_=0) for expr in word_exprs))
    rows = (
        await session.execute(
            select(ProductVariant, Product.title)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(*conditions)
            .order_by(match_score.desc(), Product.title.asc(), ProductVariant.id.asc())
            .limit(limit)
        )
    ).all()
    # Availability bands for display only — the out-of-stock drop already
    # happened in the query above, before LIMIT and before total_matches.
    availability = (
        await _availability_map(session, tenant_id, [variant.id for variant, _ in rows])
        if show_stock
        else {}
    )
    prices = (
        await _unit_prices(session, tenant_id, [variant for variant, _ in rows])
        if show_prices
        else {}
    )
    currency = await _price_currency(session, tenant_id) if prices else None
    result = {
        "total_matches": int(total_matches),
        "results": [
            {
                "variant_id": str(variant.id),
                "product_id": str(variant.product_id),
                "title": variant.title or product_title,
                # The product's own name: variant.title is often just
                # the size ("M"), so without this the model never sees
                # what the product IS — and entity grounding rightly
                # refuses a material/colour word from its name.
                "product_title": product_title,
                "sku": variant.sku,
                # The variant's identity (size/colour): without it the
                # model cannot tell two variants of one title apart.
                "option_values": variant.option_values or {},
                **(
                    {"price": _money(prices[variant.id]), "currency": currency}
                    if show_prices
                    else {}
                ),
                **({"availability": availability.get(variant.id)} if show_stock else {}),
            }
            for variant, product_title in rows
        ],
    }
    if not rows:
        result["hint"] = "مفيش مطابق — جرب كلمة واحدة بس، أو تهجئة مختلفة للكلمة، أو شيل الفلاتر."
    # Restore the trgm threshold INSIDE the same transaction: SET LOCAL is
    # tx-scoped, not statement-scoped, so the loosened 0.2 would otherwise
    # stay in force for every later `%` query in this run (vision retrieval,
    # other tools) — a cross-tool behavior leak the deep review flagged.
    await session.execute(text("SET LOCAL pg_trgm.similarity_threshold = DEFAULT"))
    return result


class GetProductDetailsArgs(_StrictArgs):
    product_id: uuid.UUID


async def _get_product_details(
    session: AsyncSession, tenant_id: uuid.UUID, *, product_id: uuid.UUID
) -> dict:
    """Material, attributes and every ACTIVE variant with price and availability.

    Inactive variants are excluded entirely: search_catalog never surfaces
    them, and listing one here (priced, with no availability band) invited
    the model to offer a size/colour the shop had withdrawn.
    """
    Product = _catalog_models().Product
    ProductVariant = _catalog_models().ProductVariant

    product = (
        await session.execute(
            select(Product).where(
                Product.tenant_id == tenant_id,
                Product.id == product_id,
                Product.status.in_(sellable_product_statuses()),
            )
        )
    ).scalar_one_or_none()
    if product is None:
        raise NotFoundError(f"product {product_id} not found")

    variants = (
        await session.execute(
            select(ProductVariant)
            .where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.product_id == product_id,
                ProductVariant.is_active.is_(True),
            )
            .order_by(ProductVariant.id.asc())
        )
    ).scalars()
    variant_rows = list(variants.all())
    # §settings: same show_prices / show_stock gating as search_catalog.
    SettingsService = _settings_service().SettingsService

    show_prices = await SettingsService(session, tenant_id).value("customer_agent.show_prices")
    show_stock = await SettingsService(session, tenant_id).value("customer_agent.show_stock")
    availability = (
        await _availability_map(session, tenant_id, [v.id for v in variant_rows])
        if show_stock
        else {}
    )
    prices = await _unit_prices(session, tenant_id, variant_rows) if show_prices else {}
    currency = await _price_currency(session, tenant_id) if prices else None
    attrs = product.attributes or {}
    return {
        "product_id": str(product.id),
        "title": product.title,
        "description": product.description,
        "season": product.season,
        "material": product.material,
        "fit": attrs.get("fit"),
        "size_chart": attrs.get("size_chart"),
        "care_instructions": attrs.get("care_instructions"),
        "attributes": attrs,
        "variants": [
            {
                "variant_id": str(variant.id),
                "title": variant.title or product.title,
                "sku": variant.sku,
                **(
                    {"price": _money(prices[variant.id]), "currency": currency}
                    if show_prices
                    else {}
                ),
                "is_active": variant.is_active,
                "option_values": variant.option_values or {},
                **({"availability": availability.get(variant.id)} if show_stock else {}),
            }
            for variant in variant_rows
        ],
    }


class GetProductPhotosArgs(_StrictArgs):
    product_id: uuid.UUID
    selection: Literal["primary", "all"] = "primary"


async def _get_product_photos(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    product_id: uuid.UUID,
    selection: Literal["primary", "all"] = "primary",
) -> dict:
    """Gallery image ids only — the server mints and attaches the URLs."""
    Product = _catalog_models().Product
    ProductImage = _catalog_models().ProductImage

    product_exists = (
        await session.execute(
            select(Product.id).where(
                Product.tenant_id == tenant_id,
                Product.id == product_id,
                Product.status.in_(sellable_product_statuses()),
            )
        )
    ).scalar_one_or_none()
    if product_exists is None:
        raise NotFoundError(f"product {product_id} not found")

    stmt = (
        select(ProductImage.id, ProductImage.alt, ProductImage.position)
        .where(
            ProductImage.tenant_id == tenant_id,
            ProductImage.product_id == product_id,
        )
        .order_by(ProductImage.position.asc(), ProductImage.id.asc())
    )
    if selection == "primary":
        stmt = stmt.limit(1)
    rows = (await session.execute(stmt)).all()
    return {
        "media": [
            {"image_id": str(image_id), "alt": alt, "position": position}
            for image_id, alt, position in rows
        ]
    }


class FindProductByImageArgs(_StrictArgs):
    image_kind: ImageKind
    hints: str | None = Field(default=None, max_length=500)


async def _find_product_by_image(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    image_kind: ImageKind,
    hints: str | None = None,
    context: dict | None = None,
) -> dict:
    from app.modules.ai.agents.customer.vision.classifier import classify
    from app.modules.ai.agents.customer.vision.pipeline import run_vision_match

    # The server-side pre-classification (when the coordinator ran it) is the
    # AUTHORITY on what this photo is: the model cannot re-propose "product"
    # for a photo the server classified as something else, and sensitive kinds
    # are refused outright (§12.5 — deterministic, not model-dependent).
    server_kind = (context or {}).get("image_kind_classified")
    if server_kind is not None and server_kind != ImageKind.PRODUCT.value:
        if server_kind in ("payment_proof", "complaint"):
            raise DomainError(f"image requires handover: {server_kind}_requires_human")
        raise DomainError(
            f"the photo was classified server-side as {server_kind} — it is not a product photo"
        )

    allowed, handoff_reason = classify(image_kind)
    if not allowed:
        raise DomainError(f"image requires handover: {handoff_reason}")
    image_url = (context or {}).get("customer_image")
    if not image_url:
        raise DomainError("no customer image in this turn")

    # The coordinator's pipeline result is reused when present: the paid
    # embedding+rerank runs ONCE per photo, not again per tool call.
    precomputed = (context or {}).get("vision_match")
    if precomputed is not None:
        return {
            "confidence": precomputed.confidence.value,
            "candidates": precomputed.candidates,
            "reason": precomputed.reason,
        }

    result = await run_vision_match(session, tenant_id, image_url=image_url, text_hint=hints)
    return {
        "confidence": result.confidence.value,
        "candidates": result.candidates,
        "reason": result.reason,
    }


async def media_payload_for_ids(
    session: AsyncSession, tenant_id: uuid.UUID, image_ids: list[str]
) -> list[dict]:
    ProductImage = _catalog_models().ProductImage

    if not image_ids:
        return []
    rows = (
        await session.execute(
            select(ProductImage.id, ProductImage.url, ProductImage.alt)
            .where(
                ProductImage.tenant_id == tenant_id,
                ProductImage.id.in_([uuid.UUID(str(i)) for i in image_ids]),
            )
            .order_by(ProductImage.position.asc(), ProductImage.id.asc())
        )
    ).all()
    return [
        {
            "image_id": str(image_id),
            "image_url": get_storage().resolve_product_image_url(url, tenant_id=tenant_id),
            "alt": alt,
        }
        for image_id, url, alt in rows
    ]
