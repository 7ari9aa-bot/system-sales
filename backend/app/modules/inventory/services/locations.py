"""Warehouse internal locations (D4, §4 Phase 3).

Warehouse locations are physical places inside a warehouse:
    zones, racks, shelves, bins, and functional areas (receiving, qc, storage,
    picking, packing, returns, quarantine, damaged).

The relocate/putaway stock moves between locations were removed as
dormant; the location layout CRUD stays.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import (
    WarehouseLocation,
)
from app.modules.inventory.services.balances import BalanceServiceMixin

_VALID_LOCATION_KINDS = frozenset(
    {
        "receiving",
        "qc",
        "storage",
        "picking",
        "packing",
        "returns",
        "quarantine",
        "damaged",
        "zone",
        "rack",
        "shelf",
        "bin",
    }
)


class WarehouseLocationService:
    """Internal warehouse storage layout."""

    # ----------------------------------------------------- location CRUD --

    @staticmethod
    async def create_location(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID,
        code: str,
        name: str,
        kind: str,
        parent_id: UUID | None = None,
        capacity: int | None = None,
        notes: str | None = None,
    ) -> WarehouseLocation:
        """Create a new bin, shelf, rack, zone, or functional area."""
        from app.modules.inventory.services.screens import get_setting_value

        track_locations = await get_setting_value(session, tenant_id, "inventory.track_locations")
        if not track_locations:
            raise ValidationError(
                "warehouse location tracking is disabled; enable it in inventory settings first"
            )

        await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)

        kind_clean = kind.lower().strip()
        if kind_clean not in _VALID_LOCATION_KINDS:
            raise ValidationError(
                f"kind must be one of {sorted(_VALID_LOCATION_KINDS)}",
                details={"kind": kind},
            )
        code_clean = code.strip().upper()
        if not code_clean:
            raise ValidationError("code is required")

        if parent_id:
            parent = (
                await session.execute(
                    select(WarehouseLocation).where(
                        WarehouseLocation.tenant_id == tenant_id,
                        WarehouseLocation.warehouse_id == warehouse_id,
                        WarehouseLocation.id == parent_id,
                    )
                )
            ).scalar_one_or_none()
            if parent is None:
                raise NotFoundError(f"parent location {parent_id} not found in this warehouse")

        existing = (
            await session.execute(
                select(WarehouseLocation.id).where(
                    WarehouseLocation.tenant_id == tenant_id,
                    WarehouseLocation.warehouse_id == warehouse_id,
                    WarehouseLocation.code == code_clean,
                )
            )
        ).first()
        if existing:
            raise ConflictError(f"location code '{code_clean}' already exists in this warehouse")

        loc = WarehouseLocation(
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            code=code_clean,
            name=name.strip(),
            kind=kind_clean,
            parent_id=parent_id,
            capacity=capacity if (capacity is not None and capacity >= 0) else None,
            notes=(notes or "").strip() or None,
            is_active=True,
        )
        session.add(loc)
        await session.flush()
        return loc

    @staticmethod
    async def get_location(
        session: AsyncSession, tenant_id: UUID, location_id: UUID
    ) -> WarehouseLocation:
        loc = (
            await session.execute(
                select(WarehouseLocation).where(
                    WarehouseLocation.tenant_id == tenant_id,
                    WarehouseLocation.id == location_id,
                )
            )
        ).scalar_one_or_none()
        if loc is None:
            raise NotFoundError(f"location {location_id} not found")
        return loc

    @staticmethod
    async def list_locations(
        session: AsyncSession,
        tenant_id: UUID,
        warehouse_id: UUID,
        *,
        kind: str | None = None,
        is_active: bool = True,
    ) -> list[WarehouseLocation]:
        q = select(WarehouseLocation).where(
            WarehouseLocation.tenant_id == tenant_id,
            WarehouseLocation.warehouse_id == warehouse_id,
            WarehouseLocation.is_active == is_active,
        )
        if kind:
            q = q.where(WarehouseLocation.kind == kind.lower().strip())
        q = q.order_by(WarehouseLocation.code)
        return list((await session.execute(q)).scalars())
