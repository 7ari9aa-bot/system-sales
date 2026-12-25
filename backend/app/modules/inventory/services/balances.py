"""Balance operations and warehouse access for InventoryService."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.inventory.services.stockouts import note_stockout_baseline, sync_stockout


class BalanceServiceMixin:
    """Balance queries, locking, warehouse bootstrapping, and catalog variant lookup."""

    @staticmethod
    async def get_balance(
        session: AsyncSession, tenant_id: UUID, variant_id: UUID, warehouse_id: UUID
    ) -> InventoryBalance:
        """Current position (created with zeros on first sight, no lock)."""
        balance = (
            await session.execute(
                select(InventoryBalance).where(
                    InventoryBalance.tenant_id == tenant_id,
                    InventoryBalance.warehouse_id == warehouse_id,
                    InventoryBalance.variant_id == variant_id,
                )
            )
        ).scalar_one_or_none()
        if balance is not None:
            return balance
        await BalanceServiceMixin._ensure_balance_row(session, tenant_id, variant_id, warehouse_id)
        return (
            await session.execute(
                select(InventoryBalance).where(
                    InventoryBalance.tenant_id == tenant_id,
                    InventoryBalance.warehouse_id == warehouse_id,
                    InventoryBalance.variant_id == variant_id,
                )
            )
        ).scalar_one()

    @staticmethod
    async def total_on_hand(session: AsyncSession, tenant_id: UUID, variant_id: UUID) -> int:
        """Units of a variant on the shelf across ALL warehouses (0 if never stocked).

        Read-only and unlocked: a caller that needs a stable figure (moving-average cost)
        takes its own lock first. May be negative: stock can be sold before the receipt is entered.
        """
        total = (
            await session.execute(
                select(func.coalesce(func.sum(InventoryBalance.on_hand), 0)).where(
                    InventoryBalance.tenant_id == tenant_id,
                    InventoryBalance.variant_id == variant_id,
                )
            )
        ).scalar_one()
        return int(total)

    @staticmethod
    async def available_for_many(
        session: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]
    ) -> dict[UUID, int]:
        """What can be sold of each variant, across all warehouses, in ONE query.

        ``available = on_hand - quarantined - reserved`` (the rule every reader of availability
        must follow). A variant never stocked is simply absent from the result, so callers use
        ``.get(id, 0)``. A negative figure is kept as it is: hiding an oversold variant behind a 0
        would tell a cashier there is nothing wrong.
        """
        if not variant_ids:
            return {}
        rows = await session.execute(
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
            )
            .where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.variant_id.in_(variant_ids),
            )
            .group_by(InventoryBalance.variant_id)
        )
        return {vid: int(total) for vid, total in rows.all()}

    @staticmethod
    async def sellable_available_by_warehouse(
        session: AsyncSession,
        tenant_id: UUID,
        variant_ids: list[UUID],
    ) -> dict[tuple[UUID, UUID], int]:
        """Units a selling surface may promise, per (warehouse, variant).

        This is ``reserve()``'s own arithmetic, batched: only ACTIVE
        warehouses count (stock in a closed branch cannot be promised),
        expired-batch units are subtracted exactly when the shop tracks
        expiry (``sellable_quantity``'s rule), then quarantined and reserved
        come off, floored at zero per warehouse — a negative position in one
        branch never eats another branch's shelf. A variant with no balance
        row in an active warehouse is absent: never counted is not zero,
        and the caller decides what unknown means on its surface.

        """
        if not variant_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    InventoryBalance.warehouse_id,
                    InventoryBalance.variant_id,
                    InventoryBalance.on_hand,
                    InventoryBalance.quarantined,
                    InventoryBalance.reserved,
                )
                .join(
                    Warehouse,
                    (Warehouse.id == InventoryBalance.warehouse_id)
                    & (Warehouse.tenant_id == InventoryBalance.tenant_id),
                )
                .where(
                    InventoryBalance.tenant_id == tenant_id,
                    InventoryBalance.variant_id.in_(variant_ids),
                    Warehouse.is_active.is_(True),
                )
            )
        ).all()
        if not rows:
            return {}

        from app.modules.inventory.services.expiry import expired_quantities_for_many

        expired = await expired_quantities_for_many(session, tenant_id, variant_ids)

        available: dict[tuple[UUID, UUID], int] = {}
        for warehouse_id, variant_id, on_hand, quarantined, reserved in rows:
            sellable = max(on_hand - expired.get((warehouse_id, variant_id), 0), 0)
            pool = max(sellable - (quarantined or 0), 0)
            figure = max(pool - reserved, 0)
            available[(warehouse_id, variant_id)] = figure
        return available

    @staticmethod
    async def list_balances(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID | None = None,
        warehouse_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list:
        """The tenant's balance rows, optionally narrowed to one item or one warehouse.

        U-06 (measured live): the route took only ``limit``, so ``?variant_id=`` was silently
        dropped and a shop asking for ONE item's balance got the whole catalogue back — the first
        row of which is some other product. A filter that is accepted must be applied, and paging
        must be ordered, or rows repeat and disappear between pages.
        """
        query = select(InventoryBalance).where(InventoryBalance.tenant_id == tenant_id)
        if variant_id is not None:
            query = query.where(InventoryBalance.variant_id == variant_id)
        if warehouse_id is not None:
            query = query.where(InventoryBalance.warehouse_id == warehouse_id)
        query = query.order_by(InventoryBalance.variant_id, InventoryBalance.warehouse_id)
        rows = (await session.execute(query.limit(limit).offset(offset))).scalars().all()
        return list(rows)

    @staticmethod
    async def get_warehouse(
        session: AsyncSession, tenant_id: UUID, warehouse_id: UUID
    ) -> Warehouse:
        """Public cross-module accessor — delegates to the private helper (§8)."""
        return await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)

    @staticmethod
    async def get_default_warehouse(session: AsyncSession, tenant_id: UUID) -> Warehouse:
        """The tenant's first active warehouse, bootstrapping 'Main' if needed.

        Moved here from OrderService so orders never touches the Warehouse
        model directly (§8 module-boundary rule).
        """
        warehouse = (
            await session.execute(
                select(Warehouse)
                .where(
                    Warehouse.tenant_id == tenant_id,
                    Warehouse.is_active.is_(True),
                )
                .order_by(Warehouse.created_at.asc(), Warehouse.name.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if warehouse is not None:
            return warehouse

        # No warehouse yet — create "Main" (race-safe: converge on one row).
        # ON CONFLICT DO NOTHING waits out a competing bootstrap transaction:
        # if it commits, its row is the one read below; if it rolls back, this
        # insert lands. NEVER roll back here (INV-05): the session belongs to
        # the caller, and rolling it back discarded every prior write in the
        # caller's transaction (e.g. the purchase order being created).
        await session.execute(
            pg_insert(Warehouse)
            .values(tenant_id=tenant_id, name="Main", code="MAIN")
            .on_conflict_do_nothing(index_elements=["tenant_id", "code"])
        )
        warehouse = (
            await session.execute(
                select(Warehouse).where(
                    Warehouse.tenant_id == tenant_id,
                    Warehouse.code == "MAIN",
                )
            )
        ).scalar_one_or_none()
        if warehouse is None:
            from app.modules.errors import ConflictError

            raise ConflictError("default warehouse is being created; retry")
        return warehouse

    @staticmethod
    def _catalog():
        """The catalog's service, imported on demand: inventory's ONE edge into the catalog (§8)."""
        from app.modules.catalog.service import CatalogService

        return CatalogService

    @staticmethod
    async def _get_variant(session: AsyncSession, tenant_id: UUID, variant_id: UUID):
        """Existence + tenant check (inactive variants still hold stock).

        §8: delegates to CatalogService instead of importing catalog models.
        """
        return await BalanceServiceMixin._catalog().get_variant(
            session, tenant_id, variant_id, include_inactive=True
        )

    @staticmethod
    async def _active_variant_ids(session: AsyncSession, tenant_id: UUID) -> list[UUID]:
        """Every active variant of the tenant (what a physical count walks through).

        §8: delegates to CatalogService, like `_get_variant` above (one inventory -> catalog edge).
        """
        return await BalanceServiceMixin._catalog().active_variant_ids(session, tenant_id)

    @staticmethod
    async def _get_warehouse(
        session: AsyncSession, tenant_id: UUID, warehouse_id: UUID
    ) -> Warehouse:
        warehouse = (
            await session.execute(
                select(Warehouse).where(
                    Warehouse.id == warehouse_id,
                    Warehouse.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if warehouse is None:
            raise NotFoundError("warehouse not found", details={"warehouse_id": str(warehouse_id)})
        return warehouse

    @staticmethod
    async def _locked_balance(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
    ) -> InventoryBalance:
        """Fetch the balance row FOR UPDATE, creating it with zeros if absent."""
        stmt = select(InventoryBalance).where(
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.warehouse_id == warehouse_id,
            InventoryBalance.variant_id == variant_id,
        )
        balance = (
            await session.execute(stmt.with_for_update().execution_options(populate_existing=True))
        ).scalar_one_or_none()
        if balance is not None:
            return balance
        await BalanceServiceMixin._ensure_balance_row(session, tenant_id, variant_id, warehouse_id)
        return (
            await session.execute(stmt.with_for_update().execution_options(populate_existing=True))
        ).scalar_one()

    @staticmethod
    async def quarantine_units(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
    ) -> None:
        """Park on-hand units unsellable, awaiting inspection.

        The caller books the physical ``in`` first (or releases a
        reservation); this only moves units into the quarantined subset
        so availability never offers a returned garment nobody checked.
        """
        if quantity <= 0:
            raise ValidationError("quarantine quantity must be positive")
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, variant_id, warehouse_id
        )
        previous = note_stockout_baseline(session, tenant_id, balance)
        if int(balance.quarantined or 0) + quantity > int(balance.on_hand or 0):
            raise ConflictError("cannot quarantine more units than are on hand")
        balance.quarantined = int(balance.quarantined or 0) + quantity
        await session.flush()
        await sync_stockout(
            session, tenant_id, balance, previous_sellable=previous, cause="quarantine"
        )

    @staticmethod
    async def release_quarantine(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
    ) -> None:
        """Inspection passed: quarantined units become sellable again."""
        if quantity <= 0:
            raise ValidationError("release quantity must be positive")
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, variant_id, warehouse_id
        )
        previous = note_stockout_baseline(session, tenant_id, balance)
        if quantity > int(balance.quarantined or 0):
            raise ConflictError("cannot release more units than are quarantined")
        balance.quarantined = int(balance.quarantined or 0) - quantity
        await session.flush()
        await sync_stockout(
            session, tenant_id, balance, previous_sellable=previous, cause="quarantine"
        )

    @staticmethod
    async def _ensure_balance_row(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
    ) -> None:
        """Create the zeroed balance row; concurrent creators converge."""
        await session.execute(
            pg_insert(InventoryBalance)
            .values(
                tenant_id=tenant_id,
                warehouse_id=warehouse_id,
                variant_id=variant_id,
                on_hand=0,
                reserved=0,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "warehouse_id", "variant_id"])
        )
