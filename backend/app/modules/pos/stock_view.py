"""The stock screen's read model: one joined row per variant.

/inventory/balances is (variant, warehouse, on_hand, reserved): a table of numbers with no names.
The screen needs the product, its options, its scan code, its price and cost and the reorder rule
next to the quantity. They are joined HERE (pos is already the read-model adapter over
catalog / orders / inventory) and the status is decided by `inventory.stock_view.stock_status`,
once, so the grid, the CSV export and the dashboard alert count cannot drift apart.

on_hand is summed over warehouses (one shop first); reserved is reported on its own. When the
screen picks ONE warehouse, the same rows are read with the balance subquery scoped to it, so a
branch's shelf is never the sum of the other branches'. The cost is the moving average. An UNKNOWN
cost stays null (never 0): a zero would value the shelf at nothing and make every margin look
like 100%.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, case, column, func, or_, select, table, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import arabic_regex
from app.modules.catalog.models import Category, Product, ProductIdentifier, ProductVariant
from app.modules.errors import NotFoundError, ValidationError
from app.modules.inventory.stock_view import (
    DEFAULT_REORDER_LEVEL,
    StockLevelService,
    StocktakeGateway,
    shop_default_level,
    stock_status,
)
from app.modules.orders.money import to_money

# The option axis a shop typed is not always spelled the same way: a variant's ``option_values``
# carries whatever key the shop used, and clothing shops here use «مقاس»/«لون» as often as
# ``size``/``color``. A size filter that only knew ``size`` would answer an empty shelf for a shop
# that typed Arabic, which is the same lie as ignoring the filter (U/I-01).
_SIZE_KEYS = ("size", "مقاس", "المقاس")
_COLOR_KEYS = ("color", "colour", "لون", "اللون")


def _option_matches(option_values, keys: tuple[str, ...], wanted: str):
    """``wanted`` equals the variant's value on ANY of the axis spellings, trimmed and caseless."""
    lowered = wanted.strip().lower()
    return or_(*[func.btrim(func.lower(option_values.op("->>")(key))) == lowered for key in keys])


def variant_token_condition(tenant_id, token: str):
    """One search word against ONE variant row, matched-variant scoped.

    «بيج» is in the hoodie's NAME, so title matching returned its grey
    variants too and every count inflated. A word that matches some
    variant's colour/size/SKU/barcode is variant-scoped: only variants it
    actually matches pass, the name cannot vouch for the others. A word no
    variant matches (هودي، قميص) may still match the product/variant title.
    """
    spelled = arabic_regex(token)
    from sqlalchemy.orm import aliased

    sibling = aliased(ProductVariant)
    sibling_codes = (
        select(ProductIdentifier.variant_id)
        .where(
            ProductIdentifier.tenant_id == tenant_id,
            # Scan codes only: an egs/gs1/external token is not a barcode.
            ProductIdentifier.type.in_(("ean", "gtin", "upc", "barcode")),
            ProductIdentifier.value.op("~*")(spelled),
        )
        .scalar_subquery()
    )

    def option_value_matches(variant):
        # Values only: casting JSONB to text also matched its keys.
        each = func.jsonb_each_text(variant.option_values).table_valued("key", "value")
        return select(1).select_from(each).where(each.c.value.op("~*")(spelled)).exists()

    own = or_(
        func.coalesce(ProductVariant.sku, "").op("~*")(spelled),
        option_value_matches(ProductVariant),
        ProductVariant.id.in_(sibling_codes),
    )
    scoped_elsewhere = (
        select(sibling.id)
        .where(
            sibling.tenant_id == tenant_id,
            sibling.product_id == Product.id,
            or_(
                func.coalesce(sibling.sku, "").op("~*")(spelled),
                option_value_matches(sibling),
                sibling.id.in_(sibling_codes),
            ),
        )
        .exists()
    )
    by_title = or_(
        Product.title.op("~*")(spelled),
        func.coalesce(ProductVariant.title, "").op("~*")(spelled),
        # Material/season/category words recall by attribute at the till
        # too («كتان», «شتوي»); category by tenant-scoped IN-subquery so
        # every caller query shape stays correct.
        func.coalesce(Product.material, "").op("~*")(spelled),
        func.coalesce(Product.season, "").op("~*")(spelled),
        Product.category_id.in_(
            select(Category.id).where(
                Category.tenant_id == tenant_id,
                Category.name.op("~*")(spelled),
            )
        ),
    )
    return or_(own, and_(by_title, ~scoped_elsewhere))


# `variant_costs` is purchasing's table. Importing its model would add a pos -> purchasing edge and
# close the {expenses, pos, purchasing} import cycle (purchasing already imports pos), so the one
# column this read needs is declared as a lightweight table instead. The schema stays owned by
# purchasing; test_the_cost_table_shape_matches_purchasing pins the two together.
VariantCost = table(  # noqa: N816
    "variant_costs",
    column("tenant_id"),
    column("variant_id"),
    column("avg_cost"),
)

# inventory's tables, declared light for the same reason: this read-model joins them with the
# catalog, and importing inventory.models from here would be one more pos -> inventory edge for
# four column names. inventory still owns the schema; the two tests below pin the shapes together.
InventoryBalance = table(  # noqa: N816
    "inventory_balances",
    column("tenant_id"),
    column("variant_id"),
    column("warehouse_id"),
    column("on_hand"),
    column("reserved"),
    column("quarantined"),
)
VariantStockSetting = table(  # noqa: N816
    "variant_stock_settings",
    column("tenant_id"),
    column("variant_id"),
    column("reorder_level"),
)
# The per-branch reorder truth (inventory.stock_view.branch_level): a policy's
# min_stock for the picked branch, summed across branches for the chain view.
InventoryPolicy = table(  # noqa: N816
    "inventory_policies",
    column("tenant_id"),
    column("variant_id"),
    column("warehouse_id"),
    column("min_stock"),
)
# Incoming stock («وارد»): goods already on their way to the shelf — shipped
# transfers not yet received, and open purchase orders not yet fully received.
# Declared light like the tables above; inventory/purchasing own the schema.
InventoryTransfer = table(  # noqa: N816
    "inventory_transfers",
    column("id"),
    column("tenant_id"),
    column("to_warehouse_id"),
    column("status"),
)
InventoryTransferLine = table(  # noqa: N816
    "inventory_transfer_lines",
    column("tenant_id"),
    column("transfer_id"),
    column("variant_id"),
    column("quantity_shipped"),
    column("quantity_received"),
)
PurchaseOrder = table(  # noqa: N816
    "purchase_orders",
    column("id"),
    column("tenant_id"),
    column("warehouse_id"),
    column("status"),
)
PurchaseOrderLine = table(  # noqa: N816
    "purchase_order_lines",
    column("tenant_id"),
    column("purchase_order_id"),
    column("variant_id"),
    column("quantity"),
    column("quantity_received"),
    column("quantity_closed_short"),
    column("removed_at"),
)
#: Purchase orders with goods still to arrive. A draft is pending incoming
#: (there is no approval step between writing and sending any more); a
#: received/cancelled order has nothing left to arrive.
OPEN_PO_STATUSES = ("draft", "sent", "partially_received")
# inventory's warehouses, declared light for the same reason: a warehouse id typed into the filter
# has to be checked against THIS shop's branches, and that is not worth a pos -> inventory.models
# edge. Only the columns the check reads are declared.
Warehouse = table(  # noqa: N816
    "warehouses",
    column("id"),
    column("tenant_id"),
    column("is_active"),
)

# A scan code a person would print on a label: prefer a retail code over an internal token.
_BARCODE_PRIORITY = ("ean", "gtin", "upc", "barcode")
# These name the item to the tax authority (Egypt's e-receipt); they are on no label and nobody
# scans them, so they must never be passed off as the item's barcode.
_NOT_A_SCAN_CODE = frozenset({"egs", "gs1"})


class StockViewService:
    @staticmethod
    async def set_reorder_level(
        session: AsyncSession, tenant_id: UUID, variant_id: UUID, level: int
    ) -> int:
        """Save a variant's reorder level and answer with what the database now holds.

        The router goes through here so `pos` reaches `inventory.stock_view` from ONE file.
        """
        await StockLevelService.set_reorder_level(session, tenant_id, variant_id, level)
        return await StockLevelService.get_reorder_level(session, tenant_id, variant_id)

    @staticmethod
    async def set_reorder_level_for_product(
        session: AsyncSession, tenant_id: UUID, product_id: UUID, level: int
    ) -> int:
        """One reorder level for a whole model (a size run); returns how many sizes took it."""
        return await StockLevelService.set_reorder_level_for_product(
            session, tenant_id, product_id, level
        )

    # ---- physical stocktake: pos reaches inventory through THIS file only ---------------------

    @staticmethod
    async def list_stocktakes(session, tenant_id, *, limit=20):
        return await StocktakeGateway.list_recent(session, tenant_id, limit=limit)

    @staticmethod
    async def open_default_stocktake(session, tenant_id, *, user_id, note):
        return await StocktakeGateway.open_default(session, tenant_id, user_id=user_id, note=note)

    @staticmethod
    async def stocktake_detail(session, tenant_id, stocktake_id):
        return await StocktakeGateway.detail(session, tenant_id, stocktake_id)

    @staticmethod
    async def record_stocktake_counts(session, tenant_id, stocktake_id, counts):
        return await StocktakeGateway.record_counts(session, tenant_id, stocktake_id, counts)

    @staticmethod
    async def approve_stocktake(session, tenant_id, stocktake_id, *, user_id):
        return await StocktakeGateway.approve(session, tenant_id, stocktake_id, user_id=user_id)

    @staticmethod
    async def cancel_stocktake(session, tenant_id, stocktake_id, *, user_id):
        await StocktakeGateway.cancel(session, tenant_id, stocktake_id, user_id=user_id)

    @staticmethod
    async def ensure_warehouse(session: AsyncSession, tenant_id: UUID, warehouse_id: UUID) -> UUID:
        """A warehouse id from the screen must be one of THIS shop's warehouses.

        Without this, a stale link or another shop's id would read as an empty shelf: every row
        still appears, every quantity is zero, and the owner is told the stock is gone. Not found
        is the honest answer. An inactive warehouse is still allowed: its history is real.
        """
        found = (
            await session.execute(
                select(Warehouse.c.id).where(
                    Warehouse.c.tenant_id == tenant_id, Warehouse.c.id == warehouse_id
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError("warehouse not found")
        return found

    @staticmethod
    def _held(tenant_id: UUID, warehouse_id: UUID | None):
        """On-hand/reserved/quarantined per variant, scoped to one warehouse when one is picked."""
        held = (
            select(
                InventoryBalance.c.variant_id.label("variant_id"),
                func.coalesce(func.sum(InventoryBalance.c.on_hand), 0).label("on_hand"),
                func.coalesce(func.sum(InventoryBalance.c.reserved), 0).label("reserved"),
                func.coalesce(func.sum(InventoryBalance.c.quarantined), 0).label("quarantined"),
            )
            .where(InventoryBalance.c.tenant_id == tenant_id)
            .group_by(InventoryBalance.c.variant_id)
        )
        if warehouse_id is not None:
            held = held.where(InventoryBalance.c.warehouse_id == warehouse_id)
        return held.subquery()

    @staticmethod
    def _policy_level(tenant_id: UUID, warehouse_id: UUID | None, default_level: int):
        """Resolved reorder level per variant: one branch's, or the chain's.

        Scoped to a branch this is that branch's policy ``min_stock``
        (``NULL`` when it has none, so the caller falls back to the variant
        level / shop default — ``branch_level``). For the chain it is the
        SUM of the per-branch levels of every branch that stocks the
        variant or holds a policy for it: a branch with a policy counts its
        ``min_stock``, a stocked branch without one counts the variant
        level / shop default. Summing policies alone understated the chain
        need of every branch that never opened policies, and a retired
        branch's policy alone must not invent a shelf. A stored 0 is a real
        answer (stay quiet) and sums as 0, never as NULL.
        """
        if warehouse_id is not None:
            level = (
                select(
                    InventoryPolicy.c.variant_id.label("variant_id"),
                    func.sum(InventoryPolicy.c.min_stock).label("policy_min"),
                )
                .where(
                    InventoryPolicy.c.tenant_id == tenant_id,
                    InventoryPolicy.c.warehouse_id == warehouse_id,
                )
                .group_by(InventoryPolicy.c.variant_id)
            )
            return level.subquery()
        stocked = select(
            InventoryBalance.c.variant_id.label("variant_id"),
            InventoryBalance.c.warehouse_id.label("warehouse_id"),
        ).where(InventoryBalance.c.tenant_id == tenant_id)
        policied = (
            select(
                InventoryPolicy.c.variant_id.label("variant_id"),
                InventoryPolicy.c.warehouse_id.label("warehouse_id"),
            )
            .join(Warehouse, Warehouse.c.id == InventoryPolicy.c.warehouse_id)
            .where(
                InventoryPolicy.c.tenant_id == tenant_id,
                Warehouse.c.tenant_id == tenant_id,
                Warehouse.c.is_active.is_(True),
            )
        )
        branches = union(stocked, policied).subquery()
        level = (
            select(
                branches.c.variant_id.label("variant_id"),
                func.sum(
                    func.coalesce(
                        InventoryPolicy.c.min_stock,
                        VariantStockSetting.c.reorder_level,
                        default_level,
                    )
                ).label("policy_min"),
            )
            .select_from(branches)
            .outerjoin(
                InventoryPolicy,
                (InventoryPolicy.c.tenant_id == tenant_id)
                & (InventoryPolicy.c.variant_id == branches.c.variant_id)
                & (InventoryPolicy.c.warehouse_id == branches.c.warehouse_id),
            )
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.c.tenant_id == tenant_id)
                & (VariantStockSetting.c.variant_id == branches.c.variant_id),
            )
            .group_by(branches.c.variant_id)
        )
        return level.subquery()

    @staticmethod
    def _incoming(tenant_id: UUID, warehouse_id: UUID | None):
        """Incoming («وارد») per variant: in-transit transfers + open purchase orders.

        Scoped to the picked branch when one is picked — goods travelling to
        another branch are not this branch's incoming. The two sources stay
        separate columns so the screen can say where the goods are coming from.
        """
        transfers = (
            select(
                InventoryTransferLine.c.variant_id.label("variant_id"),
                func.coalesce(
                    func.sum(
                        InventoryTransferLine.c.quantity_shipped
                        - InventoryTransferLine.c.quantity_received
                    ),
                    0,
                ).label("qty"),
            )
            .join(
                InventoryTransfer,
                InventoryTransfer.c.id == InventoryTransferLine.c.transfer_id,
            )
            .where(
                InventoryTransferLine.c.tenant_id == tenant_id,
                InventoryTransfer.c.tenant_id == tenant_id,
                InventoryTransfer.c.status.in_(("in_transit", "partially_received")),
            )
            .group_by(InventoryTransferLine.c.variant_id)
        )
        if warehouse_id is not None:
            transfers = transfers.where(InventoryTransfer.c.to_warehouse_id == warehouse_id)
        purchases = (
            select(
                PurchaseOrderLine.c.variant_id.label("variant_id"),
                func.coalesce(
                    func.sum(
                        PurchaseOrderLine.c.quantity
                        - PurchaseOrderLine.c.quantity_received
                        - PurchaseOrderLine.c.quantity_closed_short
                    ),
                    0,
                ).label("qty"),
            )
            .join(PurchaseOrder, PurchaseOrder.c.id == PurchaseOrderLine.c.purchase_order_id)
            .where(
                PurchaseOrderLine.c.tenant_id == tenant_id,
                PurchaseOrderLine.c.removed_at.is_(None),
                PurchaseOrder.c.tenant_id == tenant_id,
                PurchaseOrder.c.status.in_(OPEN_PO_STATUSES),
            )
            .group_by(PurchaseOrderLine.c.variant_id)
        )
        if warehouse_id is not None:
            purchases = purchases.where(PurchaseOrder.c.warehouse_id == warehouse_id)
        return transfers.subquery(), purchases.subquery()

    @staticmethod
    def _stock_query(
        tenant_id: UUID,
        *,
        term: str | None = None,
        category_id: UUID | None = None,
        brand_id: UUID | None = None,
        season: str | None = None,
        material: str | None = None,
        size: str | None = None,
        color: str | None = None,
        status: str | None = None,
        warehouse_id: UUID | None = None,
        variant_id: UUID | None = None,
        variant_ids: list[UUID] | None = None,
        default_reorder_level: int = DEFAULT_REORDER_LEVEL,
    ):
        """The filtered stock view, UNBOUNDED.

        One builder feeds the page, the count and the summary, so a filter typed on screen narrows
        the export and the totals exactly as it narrows the grid. ``warehouse_id`` narrows the
        BALANCE subquery, not the rows: a variant with no stock in the picked branch still shows,
        at zero, so the branch's shelf is complete and its "out" list is honest. The old summary
        called the page reader with ``limit=1000``: a shop with 2,500 variants read totals for the
        first 1,000 and exported the same 1,000, with nothing on screen saying the rest existed.
        """
        if status is not None and status not in {"in", "low", "out"}:
            raise ValidationError("status must be one of in, low, out")
        wanted_season = (season or "").strip()
        wanted_material = (material or "").strip()
        wanted_size = (size or "").strip()
        wanted_color = (color or "").strip()

        held = StockViewService._held(tenant_id, warehouse_id)
        policy = StockViewService._policy_level(tenant_id, warehouse_id, default_reorder_level)
        incoming_transfers, incoming_purchases = StockViewService._incoming(tenant_id, warehouse_id)
        # The per-branch truth first (policy min_stock), then the variant level,
        # then the shop default — branch_level, in SQL.
        level = func.coalesce(
            policy.c.policy_min, VariantStockSetting.c.reorder_level, default_reorder_level
        )
        on_hand = func.coalesce(held.c.on_hand, 0)
        quarantined = func.coalesce(held.c.quarantined, 0)
        sellable = func.greatest(0, on_hand - quarantined)
        query = (
            select(
                ProductVariant,
                Product,
                Category.name.label("category_name"),
                on_hand.label("on_hand"),
                func.coalesce(held.c.reserved, 0).label("reserved"),
                quarantined.label("quarantined"),
                sellable.label("sellable"),
                level.label("reorder_level"),
                VariantCost.c.avg_cost.label("avg_cost"),
                func.coalesce(incoming_transfers.c.qty, 0).label("incoming_transfers"),
                func.coalesce(incoming_purchases.c.qty, 0).label("incoming_purchases"),
            )
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(Category, Category.id == Product.category_id)
            .outerjoin(held, held.c.variant_id == ProductVariant.id)
            .outerjoin(policy, policy.c.variant_id == ProductVariant.id)
            .outerjoin(incoming_transfers, incoming_transfers.c.variant_id == ProductVariant.id)
            .outerjoin(incoming_purchases, incoming_purchases.c.variant_id == ProductVariant.id)
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.c.variant_id == ProductVariant.id)
                & (VariantStockSetting.c.tenant_id == tenant_id),
            )
            .outerjoin(
                VariantCost,
                (VariantCost.c.variant_id == ProductVariant.id)
                & (VariantCost.c.tenant_id == tenant_id),
            )
            .where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.is_active.is_(True),
                # Archiving sets the product's status, not its variants'. The grid and its totals
                # therefore kept counting an archived product forever, so the piece that was
                # archived away stayed on the shelf on screen. A missing status reads as draft.
                func.coalesce(Product.status, "draft") != "archived",
            )
            .order_by(Product.title, ProductVariant.sku, ProductVariant.id)
        )
        if variant_ids is not None:
            # Batch read for a known candidate set (homepage sizes): one
            # IN query instead of paging the whole low/out catalogue.
            query = query.where(ProductVariant.id.in_(variant_ids))
        if variant_id is not None:
            # The route took no variant_id and the screen's row link therefore answered the
            # whole catalogue (104 rows measured live for one variant): a filter the caller
            # asked for and did not get reads exactly like "the stock changed".
            query = query.where(ProductVariant.id == variant_id)
        if category_id is not None:
            query = query.where(Product.category_id == category_id)
        if brand_id is not None:
            query = query.where(Product.brand_id == brand_id)
        if wanted_season:
            # Same rule as the product list: SS26, ss26 and ' SS26' are one season.
            query = query.where(func.lower(Product.season) == wanted_season.lower())
        if wanted_material:
            # Same rule again: قطن,  قطن and ' COTTON ' are one fabric.
            query = query.where(func.lower(Product.material) == wanted_material.lower())
        if wanted_size:
            # The size axis lives in the variant's option_values, under whatever key the shop
            # typed. Ignoring this filter silently answered the whole catalogue (measured live),
            # so the screen looked filtered while showing every size.
            query = query.where(
                _option_matches(ProductVariant.option_values, _SIZE_KEYS, wanted_size)
            )
        if wanted_color:
            query = query.where(
                _option_matches(ProductVariant.option_values, _COLOR_KEYS, wanted_color)
            )
        # Every typed word must match somewhere — product/variant title, SKU,
        # barcode, or the variant's colour/size in option_values
        # ({"color": "بيج", "size": "M"} in production) — so «قميص بيج» finds
        # the beige shirt variant. Title/SKU-only whole-phrase matching
        # returned nothing for a colour the title does not carry.
        for token in (term or "").split():
            query = query.where(variant_token_condition(tenant_id, token))
        # The status filter reads SELLABLE, the same quantity _row judges: a
        # quarantined shelf is not stock the shop can sell, and filtering on
        # on_hand hid it from the "out" list the row itself was labelled with.
        if status == "out":
            query = query.where(sellable <= 0)
        elif status == "low":
            query = query.where(sellable > 0, sellable <= level)
        elif status == "in":
            query = query.where(sellable > 0, sellable > level)
        return query

    @staticmethod
    async def list_stock(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        term: str | None = None,
        category_id: UUID | None = None,
        brand_id: UUID | None = None,
        season: str | None = None,
        material: str | None = None,
        size: str | None = None,
        color: str | None = None,
        status: str | None = None,
        warehouse_id: UUID | None = None,
        variant_id: UUID | None = None,
        variant_ids: list[UUID] | None = None,
        limit: int = 500,
        offset: int = 0,
        default_reorder_level: int | None = None,
        include_barcodes: bool = True,
    ) -> list[dict]:
        limit = max(1, min(int(limit), 1000))
        offset = max(0, int(offset))
        if default_reorder_level is None:
            # The shop-wide default, not the hardcoded 2: the owner's
            # inventory.low_stock_threshold setting (settings map D22, phase 6).
            default_reorder_level = await shop_default_level(session, tenant_id)
        if warehouse_id is not None:
            await StockViewService.ensure_warehouse(session, tenant_id, warehouse_id)
        query = StockViewService._stock_query(
            tenant_id,
            term=term,
            category_id=category_id,
            brand_id=brand_id,
            season=season,
            material=material,
            size=size,
            color=color,
            status=status,
            warehouse_id=warehouse_id,
            variant_id=variant_id,
            variant_ids=variant_ids,
            default_reorder_level=default_reorder_level,
        )
        rows = (await session.execute(query.limit(limit).offset(offset))).all()
        barcodes = (
            await StockViewService._barcodes(session, tenant_id, [r[0].id for r in rows])
            if include_barcodes
            else {}
        )
        return [StockViewService._row(r, barcodes.get(r[0].id)) for r in rows]

    @staticmethod
    async def count_stock(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        term: str | None = None,
        category_id: UUID | None = None,
        brand_id: UUID | None = None,
        season: str | None = None,
        material: str | None = None,
        size: str | None = None,
        color: str | None = None,
        status: str | None = None,
        warehouse_id: UUID | None = None,
        variant_id: UUID | None = None,
    ) -> int:
        """How many rows the SAME filters match, without reading them."""
        if warehouse_id is not None:
            await StockViewService.ensure_warehouse(session, tenant_id, warehouse_id)
        query = StockViewService._stock_query(
            tenant_id,
            term=term,
            category_id=category_id,
            brand_id=brand_id,
            season=season,
            material=material,
            size=size,
            default_reorder_level=await shop_default_level(session, tenant_id),
            color=color,
            status=status,
            warehouse_id=warehouse_id,
            variant_id=variant_id,
        )
        stmt = select(func.count()).select_from(query.order_by(None).subquery())
        return int((await session.execute(stmt)).scalar_one())

    @staticmethod
    async def list_stock_page(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        term: str | None = None,
        category_id: UUID | None = None,
        brand_id: UUID | None = None,
        season: str | None = None,
        material: str | None = None,
        size: str | None = None,
        color: str | None = None,
        status: str | None = None,
        warehouse_id: UUID | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> dict:
        """One window of the view PLUS the total, so a screen or export can say what it left out.

        ``has_more`` is computed from the total, not guessed from the page being full: the last
        full page of a 2,000-row shop must not promise a page that does not exist.
        """
        limit = max(1, min(int(limit), 1000))
        offset = max(0, int(offset))
        filters = {
            "term": term,
            "category_id": category_id,
            "brand_id": brand_id,
            "season": season,
            "material": material,
            "size": size,
            "color": color,
            "status": status,
            "warehouse_id": warehouse_id,
        }
        total = await StockViewService.count_stock(session, tenant_id, **filters)
        items = await StockViewService.list_stock(
            session, tenant_id, limit=limit, offset=offset, **filters
        )
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(items) < total,
        }

    @staticmethod
    async def names_for(
        session: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]
    ) -> dict[UUID, tuple[str | None, str | None, str, str]]:
        """``{variant_id: (product title, sku, colour, size)}``: the labels a report row shows.

        Colour and size ride along because the report ranks VARIANTS: three sizes of one
        jeans model are three rows, and the product title alone made them read as the same
        row repeated three times (live review). The axis spellings are the ones the stock
        screen already accepts (``_COLOR_KEYS`` / ``_SIZE_KEYS``).
        """
        if not variant_ids:
            return {}
        found = (
            await session.execute(
                select(
                    ProductVariant.id,
                    Product.title,
                    ProductVariant.sku,
                    ProductVariant.option_values,
                )
                .join(Product, Product.id == ProductVariant.product_id)
                .where(ProductVariant.tenant_id == tenant_id, ProductVariant.id.in_(variant_ids))
            )
        ).all()

        def axis(option_values, keys) -> str:
            values = option_values if isinstance(option_values, dict) else {}
            for key in keys:
                text = str(values.get(key) or "").strip()
                if text:
                    return text
            return ""

        return {
            vid: (title, sku, axis(options, _COLOR_KEYS), axis(options, _SIZE_KEYS))
            for vid, title, sku, options in found
        }

    @staticmethod
    async def _barcodes(session: AsyncSession, tenant_id: UUID, ids: list[UUID]) -> dict:
        if not ids:
            return {}
        found = (
            await session.execute(
                select(
                    ProductIdentifier.variant_id, ProductIdentifier.type, ProductIdentifier.value
                ).where(
                    ProductIdentifier.tenant_id == tenant_id, ProductIdentifier.variant_id.in_(ids)
                )
            )
        ).all()
        best: dict = {}
        for variant_id, kind, value in found:
            if kind in _NOT_A_SCAN_CODE:
                continue
            rank = _BARCODE_PRIORITY.index(kind) if kind in _BARCODE_PRIORITY else 99
            if variant_id not in best or rank < best[variant_id][0]:
                best[variant_id] = (rank, value)
        return {k: v[1] for k, v in best.items()}

    @staticmethod
    def _row(r, barcode: str | None) -> dict:
        (
            variant,
            product,
            category_name,
            on_hand,
            reserved,
            quarantined,
            sellable,
            level,
            avg_cost,
            incoming_transfers,
            incoming_purchases,
        ) = r
        on_hand, reserved, quarantined, sellable, level = (
            int(on_hand),
            int(reserved),
            int(quarantined),
            int(sellable),
            int(level),
        )
        incoming_transfers, incoming_purchases = int(incoming_transfers), int(incoming_purchases)
        price = Decimal(variant.price)
        cost_value = None if avg_cost is None else to_money(Decimal(avg_cost) * on_hand)
        available = max(0, sellable - reserved)
        return {
            "variant_id": str(variant.id),
            "product_id": str(product.id),
            "product_title": product.title,
            "category_id": str(product.category_id) if product.category_id else None,
            "category": category_name,
            "brand_id": str(product.brand_id) if product.brand_id else None,
            "season": product.season,
            "material": product.material,
            "sku": variant.sku,
            "options": variant.option_values or {},
            "barcode": barcode,
            "price": str(to_money(price)),
            "avg_cost": None if avg_cost is None else str(avg_cost),
            "on_hand": on_hand,
            "quarantined": quarantined,
            "sellable": sellable,
            "reserved": reserved,
            "available": available,
            # «وارد»: already on its way to this shelf (in-transit transfers +
            # open purchase orders), never counted in on_hand until it lands.
            "incoming": incoming_transfers + incoming_purchases,
            "incoming_transfers": incoming_transfers,
            "incoming_purchases": incoming_purchases,
            "reorder_level": level,
            "status": stock_status(sellable, level),
            "stock_cost_value": None if cost_value is None else str(cost_value),
            "stock_retail_value": str(to_money(price * on_hand)),
        }

    @staticmethod
    async def summary(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        default_reorder_level: int | None = None,
    ) -> dict:
        """Totals over EVERY active variant, in ONE aggregate.

        This used to sum ``list_stock(limit=1000)``: the docstring said "every variant" but the
        number was the first 1,000, so a 2,500-variant shop read shelf values and alert counts for
        40% of its stock with no hint that the rest was missing. With ``warehouse_id`` the totals
        are that branch's: the card above a filtered grid must not describe the whole chain. The
        aggregate runs over the same joins with no page, and the status rule is the same CASE as
        ``stock_status``.
        """
        if default_reorder_level is None:
            # Same default as the grid: the owner's inventory.low_stock_threshold
            # setting (settings map D22, phase 6), never the hardcoded 2.
            default_reorder_level = await shop_default_level(session, tenant_id)
        if warehouse_id is not None:
            await StockViewService.ensure_warehouse(session, tenant_id, warehouse_id)
        held = StockViewService._held(tenant_id, warehouse_id)
        policy = StockViewService._policy_level(tenant_id, warehouse_id, default_reorder_level)
        incoming_transfers, incoming_purchases = StockViewService._incoming(tenant_id, warehouse_id)
        on_hand = func.coalesce(held.c.on_hand, 0)
        quarantined = func.coalesce(held.c.quarantined, 0)
        sellable = func.greatest(0, on_hand - quarantined)
        level = func.coalesce(
            policy.c.policy_min, VariantStockSetting.c.reorder_level, default_reorder_level
        )
        base = (
            select(
                ProductVariant.id.label("variant_id"),
                on_hand.label("on_hand"),
                sellable.label("sellable"),
                level.label("reorder_level"),
                VariantCost.c.avg_cost.label("avg_cost"),
                ProductVariant.price.label("price"),
                (
                    func.coalesce(incoming_transfers.c.qty, 0)
                    + func.coalesce(incoming_purchases.c.qty, 0)
                ).label("incoming"),
            )
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(held, held.c.variant_id == ProductVariant.id)
            .outerjoin(policy, policy.c.variant_id == ProductVariant.id)
            .outerjoin(incoming_transfers, incoming_transfers.c.variant_id == ProductVariant.id)
            .outerjoin(incoming_purchases, incoming_purchases.c.variant_id == ProductVariant.id)
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.c.variant_id == ProductVariant.id)
                & (VariantStockSetting.c.tenant_id == tenant_id),
            )
            .outerjoin(
                VariantCost,
                (VariantCost.c.variant_id == ProductVariant.id)
                & (VariantCost.c.tenant_id == tenant_id),
            )
            .where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.is_active.is_(True),
                func.coalesce(Product.status, "draft") != "archived",
            )
            .subquery()
        )
        b = base.c
        out = b.sellable <= 0
        low = and_(b.sellable > 0, b.sellable <= b.reorder_level)
        row = (
            await session.execute(
                select(
                    func.count().label("variants"),
                    func.coalesce(func.sum(b.on_hand), 0).label("pieces"),
                    func.coalesce(func.sum(case((out, 1), else_=0)), 0).label("out"),
                    func.coalesce(func.sum(case((low, 1), else_=0)), 0).label("low"),
                    func.coalesce(func.sum(case((b.avg_cost.is_(None), 1), else_=0)), 0).label(
                        "unknown"
                    ),
                    func.coalesce(func.sum(b.avg_cost * b.on_hand), 0).label("cost_value"),
                    func.coalesce(func.sum(b.price * b.on_hand), 0).label("retail_value"),
                    func.coalesce(func.sum(b.incoming), 0).label("incoming"),
                ).select_from(base)
            )
        ).one()
        out_count, low_count = int(row.out), int(row.low)
        return {
            "variants": int(row.variants),
            "pieces": int(row.pieces),
            "out": out_count,
            "low": low_count,
            "alerts": out_count + low_count,
            "incoming": int(row.incoming),
            # The default that was actually applied (the owner's
            # ``inventory.low_stock_threshold`` setting when the caller passed none):
            # the analytics band reads it back instead of resolving it a second time.
            "default_reorder_level": int(default_reorder_level),
            "cost_value": str(to_money(Decimal(row.cost_value or 0))),
            "retail_value": str(to_money(Decimal(row.retail_value or 0))),
            "unknown_cost_variants": int(row.unknown),
        }

    @staticmethod
    async def summaries_by_warehouse(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        default_reorder_level: int | None = None,
    ) -> list[dict]:
        """Every branch's summary in ONE aggregate.

        The branches page used to call ``summary(warehouse_id=...)`` once
        per branch — an N+1 that grew with the chain. Same arithmetic as
        ``summary`` scoped to one branch (the unified per-branch level,
        incoming counted apart from the shelf), grouped by warehouse.
        Retired branches are included: the page lists them, and their
        shelf history is real.
        """
        if default_reorder_level is None:
            default_reorder_level = await shop_default_level(session, tenant_id)
        incoming_transfers = (
            select(
                InventoryTransfer.c.to_warehouse_id.label("warehouse_id"),
                InventoryTransferLine.c.variant_id.label("variant_id"),
                func.sum(
                    InventoryTransferLine.c.quantity_shipped
                    - InventoryTransferLine.c.quantity_received
                ).label("qty"),
            )
            .join(
                InventoryTransferLine,
                (InventoryTransferLine.c.transfer_id == InventoryTransfer.c.id)
                & (InventoryTransferLine.c.tenant_id == tenant_id),
            )
            .where(
                InventoryTransfer.c.tenant_id == tenant_id,
                InventoryTransfer.c.status.in_(("in_transit", "partially_received")),
                InventoryTransferLine.c.quantity_shipped
                > InventoryTransferLine.c.quantity_received,
            )
            .group_by(InventoryTransfer.c.to_warehouse_id, InventoryTransferLine.c.variant_id)
            .subquery()
        )
        incoming_purchases = (
            select(
                PurchaseOrder.c.warehouse_id.label("warehouse_id"),
                PurchaseOrderLine.c.variant_id.label("variant_id"),
                func.sum(
                    PurchaseOrderLine.c.quantity
                    - PurchaseOrderLine.c.quantity_received
                    - PurchaseOrderLine.c.quantity_closed_short
                ).label("qty"),
            )
            .join(
                PurchaseOrderLine,
                (PurchaseOrderLine.c.purchase_order_id == PurchaseOrder.c.id)
                & (PurchaseOrderLine.c.tenant_id == tenant_id),
            )
            .where(
                PurchaseOrder.c.tenant_id == tenant_id,
                PurchaseOrder.c.status.in_(OPEN_PO_STATUSES),
                PurchaseOrderLine.c.removed_at.is_(None),
                PurchaseOrderLine.c.quantity > PurchaseOrderLine.c.quantity_received,
            )
            .group_by(PurchaseOrder.c.warehouse_id, PurchaseOrderLine.c.variant_id)
            .subquery()
        )
        on_hand = func.coalesce(InventoryBalance.c.on_hand, 0)
        sellable = func.greatest(0, on_hand - func.coalesce(InventoryBalance.c.quarantined, 0))
        level = func.coalesce(
            InventoryPolicy.c.min_stock,
            VariantStockSetting.c.reorder_level,
            default_reorder_level,
        )
        base = (
            select(
                Warehouse.c.id.label("warehouse_id"),
                ProductVariant.id.label("variant_id"),
                on_hand.label("on_hand"),
                sellable.label("sellable"),
                level.label("reorder_level"),
                VariantCost.c.avg_cost.label("avg_cost"),
                ProductVariant.price.label("price"),
                (
                    func.coalesce(incoming_transfers.c.qty, 0)
                    + func.coalesce(incoming_purchases.c.qty, 0)
                ).label("incoming"),
            )
            .select_from(Warehouse)
            # LEFT join: a branch of a shop with zero variants still gets
            # its row of zeros instead of vanishing from the page. The
            # variant universe is the same as summary()'s: active variants
            # of non-archived products.
            .outerjoin(
                ProductVariant,
                (ProductVariant.tenant_id == tenant_id)
                & ProductVariant.is_active.is_(True)
                & ProductVariant.product_id.in_(
                    select(Product.id).where(func.coalesce(Product.status, "draft") != "archived")
                ),
            )
            .outerjoin(
                InventoryBalance,
                (InventoryBalance.c.tenant_id == tenant_id)
                & (InventoryBalance.c.variant_id == ProductVariant.id)
                & (InventoryBalance.c.warehouse_id == Warehouse.c.id),
            )
            .outerjoin(
                InventoryPolicy,
                (InventoryPolicy.c.tenant_id == tenant_id)
                & (InventoryPolicy.c.variant_id == ProductVariant.id)
                & (InventoryPolicy.c.warehouse_id == Warehouse.c.id),
            )
            .outerjoin(
                incoming_transfers,
                (incoming_transfers.c.variant_id == ProductVariant.id)
                & (incoming_transfers.c.warehouse_id == Warehouse.c.id),
            )
            .outerjoin(
                incoming_purchases,
                (incoming_purchases.c.variant_id == ProductVariant.id)
                & (incoming_purchases.c.warehouse_id == Warehouse.c.id),
            )
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.c.variant_id == ProductVariant.id)
                & (VariantStockSetting.c.tenant_id == tenant_id),
            )
            .outerjoin(
                VariantCost,
                (VariantCost.c.variant_id == ProductVariant.id)
                & (VariantCost.c.tenant_id == tenant_id),
            )
            .where(Warehouse.c.tenant_id == tenant_id)
            .subquery()
        )
        b = base.c
        out = and_(b.variant_id.isnot(None), b.sellable <= 0)
        low = and_(b.variant_id.isnot(None), b.sellable > 0, b.sellable <= b.reorder_level)
        rows = (
            await session.execute(
                select(
                    b.warehouse_id,
                    func.count(b.variant_id).label("variants"),
                    func.coalesce(func.sum(b.on_hand), 0).label("pieces"),
                    func.coalesce(func.sum(case((out, 1), else_=0)), 0).label("out"),
                    func.coalesce(func.sum(case((low, 1), else_=0)), 0).label("low"),
                    func.coalesce(
                        func.sum(
                            case((and_(b.variant_id.isnot(None), b.avg_cost.is_(None)), 1), else_=0)
                        ),
                        0,
                    ).label("unknown"),
                    func.coalesce(func.sum(b.avg_cost * b.on_hand), 0).label("cost_value"),
                    func.coalesce(func.sum(b.price * b.on_hand), 0).label("retail_value"),
                    func.coalesce(func.sum(b.incoming), 0).label("incoming"),
                )
                .select_from(base)
                .group_by(b.warehouse_id)
            )
        ).all()
        summaries = []
        for row in rows:
            out_count, low_count = int(row.out), int(row.low)
            summaries.append(
                {
                    "warehouse_id": str(row.warehouse_id),
                    "variants": int(row.variants),
                    "pieces": int(row.pieces),
                    "out": out_count,
                    "low": low_count,
                    "alerts": out_count + low_count,
                    "incoming": int(row.incoming),
                    "default_reorder_level": int(default_reorder_level),
                    "cost_value": str(to_money(Decimal(row.cost_value or 0))),
                    "retail_value": str(to_money(Decimal(row.retail_value or 0))),
                    "unknown_cost_variants": int(row.unknown),
                }
            )
        return summaries
