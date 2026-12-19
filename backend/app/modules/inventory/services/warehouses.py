"""Warehouse CRUD: a shop with two stockrooms can represent both (D26, round 2).

The model always supported many warehouses, but no route created one — only
``ensure-default`` bootstrapped a single "Main". Transfers, per-warehouse
policies and locations all assumed several, so the second warehouse is what
makes the transfers screen real (``visible_screens`` already hides transfers
while there is only one warehouse, and shows them again once a second
exists).

Rules:
- ``code`` is the short stockroom code (``MAIN``, ``WH-2``): unique per
  tenant, upper-cased, derived from the name when the caller gives none.
- A code the caller spells out that already exists is a 409, never a silent
  rename — the code is printed on stock documents.
- Deactivation is a soft off, not a delete: rows that point at the warehouse
  (balances, movements, policies) keep their history, and the row can be
  reactivated. Two guards: the last active warehouse stays (a shop with no
  warehouse cannot sell), and a warehouse holding stock stays (its units
  would vanish from every screen while still sitting in the ledger — move
  the stock first, with a transfer).
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import InventoryBalance, Warehouse

_CODE_OK = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,30}$")


def _derive_code(name: str) -> str:
    """A stockroom code from a name: letters and digits only, upper-cased."""
    code = re.sub(r"[^A-Z0-9]+", "-", name.strip().upper()).strip("-")
    return code or "WH"


def _clean_code(raw: object, *, what: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationError(f"{what} must not be empty")
    code = raw.strip().upper()
    if not _CODE_OK.match(code):
        raise ValidationError(
            f"{what} must look like a stockroom code (letters, digits, dash): {raw!r}"
        )
    return code


class WarehouseService:
    """Create, read and rename/deactivate a shop's warehouses."""

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        name: str,
        code: str | None = None,
        address: str | None = None,
    ) -> Warehouse:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 255:
            raise ValidationError("a warehouse needs a name of 1-255 characters")
        clean_address = address.strip() if isinstance(address, str) and address.strip() else None
        if code is None:
            base = _derive_code(name.strip())
            candidate = base
            suffix = 2
            while await _by_code(session, tenant_id, candidate) is not None:
                candidate = f"{base}-{suffix}"
                if len(candidate) > 31:
                    raise ConflictError(f"no free code near {base!r}")
                suffix += 1
            code = candidate
        else:
            code = _clean_code(code, what="warehouse code")
            if await _by_code(session, tenant_id, code) is not None:
                raise ConflictError(f"warehouse code {code!r} already exists")
        row = Warehouse(tenant_id=tenant_id, name=name.strip(), code=code, address=clean_address)
        session.add(row)
        await session.flush()
        return row

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, warehouse_id: uuid.UUID
    ) -> Warehouse:
        row = (
            await session.execute(
                select(Warehouse).where(
                    Warehouse.tenant_id == tenant_id, Warehouse.id == warehouse_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("warehouse not found", details={"warehouse_id": str(warehouse_id)})
        return row

    @staticmethod
    async def update(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        warehouse_id: uuid.UUID,
        *,
        name: str | None = None,
        address: str | None = None,
        is_active: bool | None = None,
    ) -> Warehouse:
        row = await WarehouseService.get(session, tenant_id, warehouse_id)
        if name is not None:
            if not name.strip() or len(name.strip()) > 255:
                raise ValidationError("a warehouse needs a name of 1-255 characters")
            row.name = name.strip()
        if address is not None:
            row.address = address.strip() or None
        if is_active is not None and bool(is_active) != row.is_active:
            if not is_active:
                await _refuse_unsafe_deactivation(session, tenant_id, row)
            row.is_active = bool(is_active)
        await session.flush()
        return row


async def _by_code(session: AsyncSession, tenant_id: uuid.UUID, code: str) -> Warehouse | None:
    return (
        await session.execute(
            select(Warehouse).where(Warehouse.tenant_id == tenant_id, Warehouse.code == code)
        )
    ).scalar_one_or_none()


async def _refuse_unsafe_deactivation(
    session: AsyncSession, tenant_id: uuid.UUID, row: Warehouse
) -> None:
    """The last active warehouse, and a warehouse holding stock, stay active."""
    active = (
        await session.execute(
            select(func.count())
            .select_from(Warehouse)
            .where(Warehouse.tenant_id == tenant_id, Warehouse.is_active.is_(True))
        )
    ).scalar_one()
    if active <= 1:
        raise ConflictError(
            "the last active warehouse cannot be deactivated: a shop with no warehouse cannot sell"
        )
    stocked = (
        await session.execute(
            select(func.count())
            .select_from(InventoryBalance)
            .where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.warehouse_id == row.id,
                (InventoryBalance.on_hand > 0)
                | (InventoryBalance.reserved > 0)
                | (InventoryBalance.quarantined > 0),
            )
        )
    ).scalar_one()
    if stocked:
        raise ConflictError(
            "this warehouse still holds stock: move it to another warehouse "
            "with a transfer before deactivating"
        )
